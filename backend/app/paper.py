"""Simulador Paper y controles de riesgo deterministas (el LLM no puede cambiarlos).

- Capital inicial configurable (50,000 USDT), sin apalancamiento ni ventas en corto (spot).
- Costo y deslizamiento en cada compra y venta; el deslizamiento empeora el precio.
- La cantidad se redondea hacia abajo a la precisión del par y se respeta el mínimo de la orden.

v0.5:
- Stop Loss y Take Profit al entrar: SL = entrada − SL_ATR·ATR14, TP = entrada + TP_ATR·ATR14.
- Salidas con prioridad fija: 1) Stop Loss, 2) Take Profit, 3) tiempo máximo, 4) señal contraria.
  Si una vela toca SL y TP, se asume el SL (supuesto conservador: no se sabe cuál ocurrió primero).
- Tamaño de posición: se arriesga RIESGO_POR_OPERACION del patrimonio hasta el SL, con tope TOPE_POSICION.
  Con ≥ KELLY_MIN_OPERACIONES cerradas se usa Kelly fraccional (½) sobre la cota inferior de Wilson.
- Kill switch: drawdown ≥ DRAWDOWN_MAX o racha de RACHA_PERDIDAS_MAX pérdidas bloquea las compras
  hasta que una persona lo rearme. Las salidas (SL, TP, venta) siguen permitidas.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields
from datetime import date

from .mexc import ReglasPar
from .metricas import wilson


class SaldoInsuficienteError(Exception):
    """La orden no alcanza el mínimo del par o no hay saldo."""


@dataclass
class Cartera:
    efectivo: float
    cantidad: float = 0.0
    precio_entrada: float = 0.0
    patrimonio_inicio_dia: float = 0.0
    dia: str = ""
    # v0.5
    stop: float = 0.0
    objetivo: float = 0.0
    fecha_entrada: str = ""
    costo_entrada: float = 0.0
    pico: float = 0.0
    racha: int = 0
    bloqueado: bool = False
    motivo_bloqueo: str = ""

    @classmethod
    def desde_dict(cls, d: dict) -> "Cartera":
        validos = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in validos})

    @property
    def posicion(self) -> int:
        return int(self.cantidad > 0)

    def patrimonio(self, precio: float) -> float:
        return self.efectivo + self.cantidad * precio

    def dict(self) -> dict:
        return asdict(self) | {"posicion": self.posicion}


@dataclass
class Resultado:
    accion_final: str
    aprobada: bool
    motivo: str
    precio: float | None = None
    cantidad: float = 0.0
    costo: float = 0.0
    pnl: float | None = None              # ganancia neta de la operación al vender (USDT)
    stop: float | None = None
    objetivo: float | None = None
    tamano: str | None = None             # cómo se calculó el tamaño de la posición


def _redondear_abajo(x: float, decimales: int) -> float:
    f = 10 ** decimales
    return math.floor(x * f) / f


def niveles(precio: float, atr: float, cfg) -> tuple[float, float]:
    """(Stop Loss, Take Profit) a partir del ATR."""
    return precio - cfg.sl_atr * atr, precio + cfg.tp_atr * atr


def fraccion_posicion(precio: float, stop: float, cfg, pnl_pct: list[float] | None = None) -> tuple[float, str]:
    """Fracción del patrimonio a invertir y cómo se calculó.

    Riesgo fijo: si el precio cae al SL se pierde `riesgo_operacion` del patrimonio → fracción = riesgo / distancia.
    Kelly fraccional: con suficientes operaciones, f = ½·(p − (1−p)/b) usando p = cota inferior de Wilson (95 %)
    y b = ganancia media / pérdida media. f es el riesgo por operación; la posición = f / distancia.
    """
    dist = (precio - stop) / precio
    if not (dist > 0):
        return 0.0, "stop inválido"
    riesgo, metodo = cfg.riesgo_operacion, f"riesgo fijo {cfg.riesgo_operacion:.1%} hasta el SL"
    pnl_pct = pnl_pct or []
    if len(pnl_pct) >= cfg.kelly_min_ops:
        gan = [x for x in pnl_pct if x > 0]; per = [-x for x in pnl_pct if x <= 0]
        if gan and per:
            p = wilson(len(gan), len(pnl_pct))[0]
            b = (sum(gan) / len(gan)) / (sum(per) / len(per))
            k = p - (1 - p) / b
            riesgo = max(0.0, cfg.kelly_fraccion * k)
            metodo = f"Kelly {cfg.kelly_fraccion:.0%} (p Wilson {p:.2f}, b {b:.2f}) → riesgo {riesgo:.2%}"
    frac = min(riesgo / dist, cfg.tope_posicion, cfg.exposicion_max)
    if frac == cfg.tope_posicion:
        metodo += f", tope {cfg.tope_posicion:.0%}"
    return frac, metodo


def revisar_salida(c: Cartera, vela, cfg) -> tuple[float, str] | None:
    """¿La vela cerrada tocó el SL o el TP de la posición abierta? Devuelve (precio de salida, motivo)."""
    if not c.posicion or not c.stop:
        return None
    if vela.low <= c.stop:                                         # 1) Stop Loss (también si ambos se tocan)
        precio = min(vela.open, c.stop)                            # si abrió por debajo del stop, sale a la apertura
        return precio, f"Stop Loss tocado en {vela.fecha} (SL {c.stop:,.2f})"
    if c.objetivo and vela.high >= c.objetivo:                     # 2) Take Profit
        precio = max(vela.open, c.objetivo)
        return precio, f"Take Profit tocado en {vela.fecha} (TP {c.objetivo:,.2f})"
    if c.fecha_entrada:                                            # 3) tiempo máximo
        dias = (date.fromisoformat(vela.fecha) - date.fromisoformat(c.fecha_entrada)).days + 1
        if dias >= cfg.max_dias:
            return vela.close, f"tiempo máximo de {cfg.max_dias} días cumplido"
    return None


def actualizar_kill_switch(c: Cartera, patrimonio: float, cfg, pnl: float | None = None) -> None:
    c.pico = max(c.pico or 0.0, patrimonio)
    if pnl is not None:
        c.racha = c.racha + 1 if pnl < 0 else 0
    dd = 1 - patrimonio / c.pico if c.pico > 0 else 0.0
    if not c.bloqueado:
        if dd >= cfg.drawdown_max:
            c.bloqueado, c.motivo_bloqueo = True, f"drawdown {dd:.2%} ≥ {cfg.drawdown_max:.0%}"
        elif c.racha >= cfg.racha_max:
            c.bloqueado, c.motivo_bloqueo = True, f"{c.racha} pérdidas seguidas (límite {cfg.racha_max})"


def rearmar(c: Cartera, patrimonio: float) -> None:
    """Rearme manual del kill switch: reinicia la racha y el pico de referencia."""
    c.bloqueado, c.motivo_bloqueo, c.racha, c.pico = False, "", 0, patrimonio


def revisar_riesgo(accion: str, cartera: Cartera, precio: float, cfg) -> tuple[bool, str]:
    if accion == "MANTENER":
        return True, "sin operación"
    if accion == "COMPRAR" and cartera.posicion:
        return False, "ya hay una posición abierta (sin piramidar)"
    if accion == "VENDER" and not cartera.posicion:
        return False, "no hay posición que vender (sin ventas en corto)"
    if accion == "COMPRAR":
        if cartera.bloqueado:
            return False, f"kill switch activo: {cartera.motivo_bloqueo}. Rearma el bot en el panel."
        if cartera.patrimonio_inicio_dia > 0:
            caida = 1 - cartera.patrimonio(precio) / cartera.patrimonio_inicio_dia
            if caida >= cfg.perdida_diaria_max:
                return False, f"pérdida diaria {caida:.2%} ≥ límite {cfg.perdida_diaria_max:.2%}: compras bloqueadas"
    return True, "dentro de límites"


def ejecutar(accion: str, cartera: Cartera, precio_ref: float, reglas: ReglasPar, cfg, *, atr: float | None = None,
             fecha: str = "", pnl_pct: list[float] | None = None, motivo: str | None = None) -> Resultado:
    """Ejecuta en el simulador. Con `atr`, la compra fija SL/TP y se dimensiona por riesgo; sin `atr`
    (estrategias de referencia de la comparación) compra con EXPOSICION_MAX del efectivo."""
    ok, motivo_riesgo = revisar_riesgo(accion, cartera, precio_ref, cfg)
    if not ok:
        return Resultado("MANTENER", False, motivo_riesgo)
    if accion == "MANTENER":
        return Resultado("MANTENER", True, motivo_riesgo)
    if not (math.isfinite(precio_ref) and precio_ref > 0):
        return Resultado("MANTENER", False, "precio de ejecución inválido")
    motivo = motivo or motivo_riesgo

    if accion == "COMPRAR":
        precio = precio_ref * (1 + cfg.deslizamiento)
        stop = objetivo = None
        tamano = f"{cfg.exposicion_max:.0%} del efectivo"
        if atr:
            stop, objetivo = niveles(precio, atr, cfg)
            frac, tamano = fraccion_posicion(precio, stop, cfg, pnl_pct)
            if frac <= 0:
                return Resultado("MANTENER", False, f"tamaño de posición 0 ({tamano})")
            monto = min(frac * cartera.patrimonio(precio_ref), cartera.efectivo * cfg.exposicion_max)
        else:
            monto = cartera.efectivo * cfg.exposicion_max
        cantidad = _redondear_abajo(monto / (precio * (1 + cfg.costo)), reglas.precision_cantidad)
        bruto = cantidad * precio
        if cantidad <= 0 or bruto < reglas.minimo_notional:
            raise SaldoInsuficienteError(f"Orden de {bruto:.2f} USDT menor al mínimo {reglas.minimo_notional} USDT")
        costo = bruto * cfg.costo
        if bruto + costo > cartera.efectivo + 1e-9:
            raise SaldoInsuficienteError("Saldo insuficiente para la compra (sin apalancamiento)")
        cartera.efectivo -= bruto + costo
        cartera.cantidad += cantidad
        cartera.precio_entrada, cartera.costo_entrada = precio, costo
        cartera.stop, cartera.objetivo, cartera.fecha_entrada = stop or 0.0, objetivo or 0.0, fecha
        return Resultado("COMPRAR", True, motivo, precio, cantidad, costo, stop=stop, objetivo=objetivo, tamano=tamano)

    precio = precio_ref * (1 - cfg.deslizamiento)                      # VENDER
    cantidad = cartera.cantidad
    bruto = cantidad * precio
    costo = bruto * cfg.costo
    pnl = (bruto - costo) - (cantidad * cartera.precio_entrada + cartera.costo_entrada)
    cartera.efectivo += bruto - costo
    cartera.cantidad = 0.0
    cartera.precio_entrada = cartera.costo_entrada = cartera.stop = cartera.objetivo = 0.0
    cartera.fecha_entrada = ""
    return Resultado("VENDER", True, motivo, precio, cantidad, costo, pnl=pnl)
