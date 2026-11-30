"""Comparación del agente contra estrategias simples, en el mismo periodo y con los mismos costos.

Filas:
1. Agente con LLM (libro real): sale de las órdenes y la curva de patrimonio que el agente registró.
2. Agente re-simulado (backtest): las mismas decisiones pasadas por el mismo simulador. Su diferencia con
   la fila 1 mide la consistencia backtest ↔ paper (debería ser ~0; si no, hay deslizamiento o reglas distintas).
3. Señal técnica sin LLM: la regla determinista (MLP + RSI + MACD) con el mismo SL/TP, tamaño y costos.
   La diferencia contra el agente muestra qué aporta el LLM.
4. Comprar y mantener.
5. Cruce de medias (SMA10 > SMA30): regla técnica básica.
6. Operar al azar: 1,000 simulaciones (comprado o en efectivo cada día con probabilidad ½). Se reporta la
   media y el valor p = fracción de simulaciones al azar con rendimiento ≥ al del agente. Si p > 0.05, la
   diferencia del agente se puede explicar por suerte.

Las estrategias de referencia 4–6 compran con EXPOSICION_MAX del efectivo (sin SL/TP), como se definen
normalmente. Todas usan el precio de apertura de la vela siguiente a cada decisión y liquidan al final.
"""
from __future__ import annotations

import json
import random
from types import SimpleNamespace

from .indicadores import sma
from .metricas import desempeno
from .mexc import ReglasPar
from .paper import Cartera, SaldoInsuficienteError, ejecutar, revisar_salida

N_AZAR = 1000


def _ind(d: dict) -> dict:
    v = d.get("variables")
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = {}
    return (v or {}).get("indicadores", {}) or {}


def _simular(decisiones: list[dict], objetivo, cfg, reglas: ReglasPar, velas: dict | None = None,
             con_riesgo: bool = False) -> dict:
    """`objetivo(i, d, posicion)` → True (quiere estar comprado), False (quiere salir) o None (sin cambio)."""
    c = Cartera(efectivo=cfg.capital_inicial)
    curva, pnl_pct = [cfg.capital_inicial], []
    ops = 0

    def vender(precio, motivo=None):
        nonlocal ops
        base = c.cantidad * c.precio_entrada + c.costo_entrada
        r = ejecutar("VENDER", c, precio, reglas, cfg, motivo=motivo)
        ops += 1
        pnl_pct.append(r.pnl / base if base else 0.0)

    for i, d in enumerate(decisiones):
        precio = d["precio_ejecucion"]
        vela = (velas or {}).get(d["fecha_vela"])
        if con_riesgo and c.posicion and vela is not None:
            salida = revisar_salida(c, SimpleNamespace(fecha=d["fecha_vela"], **vela), cfg)
            if salida:
                vender(salida[0], salida[1])
                curva.append(c.patrimonio(precio))
                continue
        quiere = objetivo(i, d, c.posicion)
        if quiere is True and not c.posicion:
            try:
                atr = _ind(d).get("atr14") if con_riesgo else None
                ejecutar("COMPRAR", c, precio, reglas, cfg, atr=atr, fecha=d["fecha_vela"], pnl_pct=list(pnl_pct))
                ops += c.posicion
            except SaldoInsuficienteError:
                pass
        elif quiere is False and c.posicion:
            vender(precio)
        curva.append(c.patrimonio(precio))
    marcado = curva[-1]                                             # valor a mercado antes de liquidar
    if c.posicion and decisiones:                                   # liquidación final con costo
        vender(decisiones[-1]["precio_ejecucion"])
        curva[-1] = c.efectivo
    return dict(rendimiento_neto=curva[-1] / cfg.capital_inicial - 1, operaciones=ops, patrimonio_final=curva[-1],
                patrimonio_marcado=marcado,
                **desempeno(pnl_pct, curva))


def _libro_real(ordenes: list[dict], curva: list[dict], cfg) -> dict | None:
    if not curva:
        return None
    valores = [cfg.capital_inicial] + [f["patrimonio"] for f in curva]
    pnl = [o["pnl_pct"] for o in ordenes if o["accion"] == "VENDER" and o.get("pnl_pct") is not None]
    return dict(rendimiento_neto=valores[-1] / cfg.capital_inicial - 1, operaciones=len(ordenes),
                patrimonio_final=valores[-1], **desempeno(pnl, valores))


def comparar(decisiones: list[dict], cfg, umbral: float | None = None, reglas: ReglasPar | None = None,
             velas: list[dict] | None = None, ordenes: list[dict] | None = None, curva: list[dict] | None = None,
             semilla: int = 7) -> dict:
    decisiones = [d for d in sorted(decisiones, key=lambda d: d["fecha_vela"]) if d.get("precio_ejecucion")]
    reglas = reglas or ReglasPar()
    umbral = cfg.umbral_modelo if umbral is None else umbral
    if not decisiones:
        return {"periodo": None, "ciclos": 0, "estrategias": []}
    por_fecha = {v["fecha"]: {k: v[k] for k in ("open", "high", "low", "close")} for v in (velas or [])}

    def agente(i, d, pos):
        return {"COMPRAR": True, "VENDER": False}.get(d["accion_final"])

    def senal_sin_llm(i, d, pos):
        s = d.get("senal")
        if s in ("COMPRAR", "VENDER"):
            return s == "COMPRAR"
        if s is None:                                               # decisiones anteriores a v0.5
            return (d["pronostico"] or 0) > umbral
        return None

    # cruce de medias con todo el historial de cierres disponible (no solo el periodo)
    fechas = sorted(por_fecha) or [d["fecha_vela"] for d in decisiones]
    cierres = [por_fecha[f]["close"] for f in fechas] if por_fecha else [d.get("cierre") or d["precio_ejecucion"] for d in decisiones]
    s10, s30 = sma(cierres, 10), sma(cierres, 30)
    cruce = {f: (a is not None and b is not None and a > b) for f, a, b in zip(fechas, s10, s30)}

    filas = []
    real = _libro_real(ordenes or [], curva or [], cfg)
    simulado = _simular(decisiones, agente, cfg, reglas, por_fecha, con_riesgo=True)
    if real:
        filas.append({"estrategia": "Agente con LLM (libro real)", **real})
    filas.append({"estrategia": "Agente re-simulado (backtest)", **simulado})
    filas.append({"estrategia": "Señal técnica sin LLM", **_simular(decisiones, senal_sin_llm, cfg, reglas, por_fecha, True)})
    filas.append({"estrategia": "Comprar y mantener", **_simular(decisiones, lambda i, d, p: True, cfg, reglas)})
    filas.append({"estrategia": "Cruce de medias SMA10/SMA30",
                  **_simular(decisiones, lambda i, d, p: cruce.get(d["fecha_vela"], False), cfg, reglas)})

    rng = random.Random(semilla)
    azar = [_simular(decisiones, lambda i, d, p: rng.random() < 0.5, cfg, reglas)["rendimiento_neto"] for _ in range(N_AZAR)]
    azar.sort()
    ref = (real or simulado)["rendimiento_neto"]
    p_valor = sum(1 for r in azar if r >= ref) / N_AZAR
    filas.append({"estrategia": f"Operar al azar ({N_AZAR} simulaciones, media)", "rendimiento_neto": sum(azar) / N_AZAR,
                  "percentil_5": azar[int(0.05 * N_AZAR)], "percentil_95": azar[int(0.95 * N_AZAR) - 1],
                  "operaciones": None, "max_drawdown": None, "win_rate": None})

    lat = [d["latencia_s"] for d in decisiones if d.get("latencia_s") is not None]
    principal = filas[0]
    principal["latencia_media_s"] = sum(lat) / len(lat) if lat else None
    principal["rechazadas"] = sum(1 for d in decisiones if not d["aprobada"])
    principal["propuestas_invalidas"] = sum(1 for d in decisiones if d["accion_propuesta"] is None)
    consistencia = (real["patrimonio_final"] - simulado["patrimonio_marcado"]) / cfg.capital_inicial if real else None
    return {"periodo": [decisiones[0]["fecha_vela"], decisiones[-1]["fecha_vela"]], "ciclos": len(decisiones),
            "costo": cfg.costo, "deslizamiento": cfg.deslizamiento, "umbral_modelo": umbral, "estrategias": filas,
            "p_valor_azar": p_valor, "diferencia_backtest_paper": consistencia}


def a_markdown(res: dict, origen: str) -> str:
    if not res["ciclos"]:
        return f"# Comparación ({origen})\n\nNo hay ciclos registrados.\n"
    pct = lambda v: "—" if v is None else f"{v:.2%}"
    num = lambda v, n=2: "—" if v is None else ("∞" if v == float("inf") else f"{v:.{n}f}")
    lineas = [f"# Comparación de estrategias ({origen})", "",
              f"- Periodo: {res['periodo'][0]} a {res['periodo'][1]} ({res['ciclos']} ciclos diarios)",
              f"- Costo por operación: {res['costo']:.2%} · deslizamiento: {res['deslizamiento']:.2%}",
              f"- Umbral de la señal: {res['umbral_modelo']:.2%}", "",
              "| Estrategia | Rend. neto | Máx. drawdown | Operaciones | Win rate (IC 95 % Wilson) | Expectativa | "
              "Profit factor | RR neto | Acierto de equilibrio | Sharpe |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for f in res["estrategias"]:
        ic = f.get("win_rate_ic95")
        wr = pct(f.get("win_rate")) + (f" ({ic[0]:.0%}–{ic[1]:.0%})" if ic else "")
        extra = f" · p5 {pct(f['percentil_5'])}, p95 {pct(f['percentil_95'])}" if "percentil_5" in f else ""
        lineas.append(f"| {f['estrategia']} | {pct(f['rendimiento_neto'])}{extra} | {pct(f.get('max_drawdown'))} | "
                      f"{f.get('operaciones') if f.get('operaciones') is not None else '—'} | {wr} | {pct(f.get('expectativa'))} | "
                      f"{num(f.get('profit_factor'))} | {num(f.get('rr_neto'))} | {pct(f.get('acierto_equilibrio'))} | "
                      f"{num(f.get('sharpe'))} |")
    lineas += ["", f"**Prueba contra el azar:** {res['p_valor_azar']:.1%} de las {N_AZAR} simulaciones al azar igualaron o "
               f"superaron al agente (valor p). " + ("La diferencia **no** se explica por suerte (p < 5 %)."
                                                     if res["p_valor_azar"] < 0.05 else
                                                     "Con p ≥ 5 % la diferencia se puede explicar por suerte.")]
    if res.get("diferencia_backtest_paper") is not None:
        lineas.append(f"\n**Consistencia backtest ↔ paper:** el libro real y la re-simulación difieren en "
                      f"{res['diferencia_backtest_paper']:+.2%} del capital.")
    return "\n".join(lineas) + "\n"


def comparar_bd(bd, cfg, origen: str, reglas: ReglasPar | None = None) -> dict:
    """Atajo: arma la comparación con lo que hay en la base para ese origen."""
    return comparar(bd.decisiones_cronologicas(origen), cfg, reglas=reglas,
                    velas=bd.velas_guardadas(cfg.simbolo, 5000), ordenes=bd.ordenes(100000, origen)[::-1],
                    curva=bd.curva_patrimonio(100000, origen))
