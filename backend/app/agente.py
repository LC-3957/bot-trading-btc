"""Ciclo del agente: datos → variables → pronóstico → propuesta del LLM → validación → riesgo → Paper → registro.

Frecuencia diaria: el bot revisa cada REVISAR_CADA_S segundos si ya cerró una vela nueva y
decide una sola vez por vela. La señal de la vela cerrada en t se ejecuta al precio de
apertura de la vela en curso (t+1), con deslizamiento.
"""
from __future__ import annotations

import copy
import threading
import time
from typing import Callable

from . import __version__
from .db import BD, ahora
from . import indicadores
from .estrategia import decidir, senal
from .llm import PROMPT_VERSION, ClienteOllama, OllamaError, PropuestaInvalida, validar_propuesta
from .mexc import ClienteMEXC, DatoAtrasadoError, MercadoError, ReglasPar, separar_velas
from .modelo import ModeloError, Predictor, variables
from .paper import (Cartera, Resultado, SaldoInsuficienteError, actualizar_kill_switch, ejecutar, niveles, rearmar,
                    revisar_salida)

ESTADOS = ("DETENIDO", "CORRIENDO", "PAUSADO")


class Agente:
    def __init__(self, cfg, bd: BD, mercado: ClienteMEXC, llm: ClienteOllama, predictor: Predictor,
                 reloj_ms: Callable[[], int] = lambda: int(time.time() * 1000), origen: str = "vivo", cuenta=None, telegram=None):
        self.cfg, self.bd, self.mercado, self.llm, self.predictor = cfg, bd, mercado, llm, predictor
        self.reloj_ms = reloj_ms
        self.origen = origen                                 # "vivo" o "replay": separa la evidencia en la BD
        self.cuenta = cuenta                                 # ClienteCuentaMEXC opcional (órdenes de prueba en MEXC)
        self.telegram = telegram                             # ClienteTelegram opcional (avisos de compra/venta)
        self.estado = "DETENIDO"
        self._hilo: threading.Thread | None = None
        self._parar = threading.Event()
        self._lock = threading.Lock()
        self._reglas: ReglasPar | None = None
        self.ultimo: dict | None = None
        guardada = bd.leer_estado(f"cartera_{origen}")       # recuperar tras reinicio
        self.cartera = Cartera.desde_dict(guardada) if guardada else Cartera(efectivo=cfg.capital_inicial)

    # ---------- control ----------
    def iniciar(self) -> str:
        with self._lock:
            if self.estado == "CORRIENDO":
                return self.estado
            self.estado = "CORRIENDO"
            if self._hilo is None or not self._hilo.is_alive():
                self._parar.clear()
                self._hilo = threading.Thread(target=self._bucle, daemon=True, name="agente")
                self._hilo.start()
        return self.estado

    def pausar(self) -> str:
        with self._lock:
            if self.estado == "CORRIENDO":
                self.estado = "PAUSADO"
        return self.estado

    def detener(self) -> str:
        with self._lock:
            self.estado = "DETENIDO"
            self._parar.set()
        return self.estado

    def _bucle(self) -> None:
        while not self._parar.is_set():
            if self.estado == "CORRIENDO":
                try:
                    self.ciclo()
                except Exception as e:                       # el hilo nunca muere en silencio
                    self.bd.error("bucle", e, self.origen)
            self._parar.wait(self.cfg.revisar_cada_s)

    # ---------- ciclo ----------
    def reglas(self) -> ReglasPar:
        if self._reglas is None:
            try:
                self._reglas = self.mercado.reglas(self.cfg.simbolo)
            except MercadoError as e:
                self.bd.error("reglas", e, self.origen)
                return ReglasPar()                           # valores conservadores por defecto
        return self._reglas

    def ciclo(self) -> dict:
        """Ejecuta un ciclo. Es idempotente por vela: si ya se decidió esa vela, no hace nada."""
        with self._lock:
            return self._ciclo()

    def _ciclo(self) -> dict:
        sim = self.cfg.simbolo
        try:
            velas = self.mercado.velas(sim, self.cfg.intervalo, limite=60)
            cerradas, en_curso = separar_velas(velas, self.reloj_ms(), self.cfg.antiguedad_max_h)
        except (MercadoError, DatoAtrasadoError) as e:
            self.bd.error("datos", e, self.origen)
            return {"resultado": "sin datos válidos", "error": str(e)}
        self.bd.guardar_velas(sim, cerradas[-60:])
        ultima = cerradas[-1]; fecha = ultima.fecha
        if self.bd.existe_decision(sim, fecha, self.origen):
            return {"resultado": "vela ya procesada", "fecha_vela": fecha}

        try:
            var = variables([v.close for v in cerradas])
            pron = self.predictor.predecir(var["lags"])
        except ModeloError as e:
            self.bd.error("modelo", e, self.origen)
            return {"resultado": "error de modelo", "error": str(e)}
        ind = indicadores.resumen(cerradas)

        prueba_mexc = None
        precio_exec = en_curso.open if en_curso else ultima.close
        fecha_exec = en_curso.fecha if en_curso else fecha
        c = copy.deepcopy(self.cartera)                      # se confirma solo si la decisión se registra
        if c.dia != fecha:
            c.dia, c.patrimonio_inicio_dia = fecha, c.patrimonio(ultima.close)
        if c.posicion and not c.stop and ind["atr14"]:       # posición abierta antes de v0.5: se le asignan SL/TP
            c.stop, c.objetivo = niveles(c.precio_entrada, ind["atr14"], self.cfg)
            c.fecha_entrada = c.fecha_entrada or fecha
        actualizar_kill_switch(c, c.patrimonio(ultima.close), self.cfg)
        historial = self.bd.pnl_cerradas(self.origen)

        texto = lat = propuesta = confianza = None
        just = None
        salida = revisar_salida(c, ultima, self.cfg)
        if salida:                                           # salidas 1–3: deterministas, sin consultar al LLM
            precio_salida, motivo_salida = salida
            sen, razon = "VENDER", motivo_salida
            propuesta, just = "VENDER", f"Salida por riesgo: {motivo_salida}"
            res = ejecutar("VENDER", c, precio_salida, self.reglas(), self.cfg, motivo=motivo_salida)
            precio_exec = precio_salida
        else:
            sen, razon = senal(pron, ind, c.posicion, self.cfg)
            contexto_llm = self._contexto(sim, fecha, ultima, var, pron, ind, c, sen, razon)
            try:
                texto, lat = self.llm.proponer(contexto_llm)
                p = validar_propuesta(texto, sim, fecha)
                propuesta, confianza, just = p.accion, p.confianza, p.justificacion
            except OllamaError as e:
                self.bd.error("llm", e, self.origen)
                just = "LLM no disponible: se mantiene sin operar"
            except PropuestaInvalida as e:
                self.bd.error("validacion", e, self.origen)
                just = f"Propuesta rechazada: {e}"
            accion, motivo_llm = decidir(sen, propuesta, confianza, self.cfg)
            try:
                if accion == "MANTENER":
                    if propuesta is None:                    # LLM caído o respuesta inválida: no se opera
                        res = Resultado("MANTENER", False, just or "sin propuesta válida")
                    elif sen == "MANTENER":
                        res = Resultado("MANTENER", True, razon)
                    else:                                    # el LLM vetó la señal o tuvo poca confianza
                        res = Resultado("MANTENER", False, motivo_llm)
                else:
                    res = ejecutar(accion, c, precio_exec, self.reglas(), self.cfg, atr=ind["atr14"], fecha=fecha_exec,
                                   pnl_pct=historial, motivo=f"{razon}; {motivo_llm}")
            except SaldoInsuficienteError as e:
                self.bd.error("riesgo", e, self.origen)
                res = Resultado("MANTENER", False, str(e))

        pnl_pct = None
        if res.accion_final == "VENDER" and res.pnl is not None:
            base = res.cantidad * self.cartera.precio_entrada + self.cartera.costo_entrada
            pnl_pct = res.pnl / base if base else None
        if res.accion_final == "VENDER":
            actualizar_kill_switch(c, c.patrimonio(precio_exec), self.cfg, pnl=res.pnl)

        variables_guardadas = {k: v for k, v in var.items() if k != "lags"} | {"indicadores": ind}
        did = self.bd.guardar_decision(dict(
            origen=self.origen, simbolo=sim, fecha_vela=fecha, cierre=ultima.close, precio_ejecucion=precio_exec,
            pronostico=pron, variables=variables_guardadas, respuesta_llm=texto, latencia_s=lat,
            modelo_llm=self.llm.modelo, accion_propuesta=propuesta, justificacion=just, accion_final=res.accion_final,
            aprobada=int(res.aprobada), motivo=res.motivo, senal=sen, confianza=confianza, prompt_version=PROMPT_VERSION))
        if did is None:                                      # evento duplicado: no se toca la cartera
            self.bd.error("duplicado", f"Decisión para {fecha} ya existía; no se ejecuta otra vez", self.origen)
            return {"resultado": "vela ya procesada", "fecha_vela": fecha}

        efectivo_antes = self.cartera.efectivo
        self.cartera = c
        if res.accion_final in ("COMPRAR", "VENDER"):
            oid = self.bd.guardar_orden(did, fecha, res.accion_final, res.precio, res.cantidad, res.costo, self.origen,
                                        stop=res.stop, objetivo=res.objetivo, pnl=res.pnl, pnl_pct=pnl_pct,
                                        tamano=res.tamano, motivo=res.motivo)
            if self.cuenta is not None and self.origen == "vivo":
                prueba_mexc = self._probar_en_mexc(oid, res)
        self.bd.guardar_estado(f"cartera_{self.origen}", self.cartera.dict())
        self.bd.guardar_patrimonio(fecha, c.efectivo, c.cantidad, precio_exec, self.origen)
        aviso = self._avisar(fecha, res, pron, just, precio_exec, efectivo_antes) if self.origen == "vivo" else None
        self.ultimo = dict(creado=ahora(), fecha_vela=fecha, precio_ejecucion=precio_exec,
                           contexto=dict(cierre=ultima.close, pronostico=pron, dist_sma20=var["dist_sma20"],
                                         vol20=var["vol20"], **ind),
                           senal=sen, razon_senal=razon, propuesta=propuesta, confianza=confianza, justificacion=just,
                           latencia_s=lat, accion_final=res.accion_final, aprobada=res.aprobada, motivo=res.motivo,
                           stop=res.stop, objetivo=res.objetivo, tamano=res.tamano, pnl=res.pnl,
                           prompt_version=PROMPT_VERSION, mexc_prueba=prueba_mexc, telegram=aviso)
        return {"resultado": "decision registrada", **self.ultimo}

    def _contexto(self, sim, fecha, ultima, var, pron, ind, c, sen, razon) -> dict:
        r = lambda v, n=6: None if v is None else round(v, n)
        return dict(simbolo=sim, fecha_vela=fecha, cierre=ultima.close, rend_ultimo=r(var["rend_ultimo"]),
                    pronostico=r(pron), dist_sma20=r(var["dist_sma20"]), vol20=r(var["vol20"]),
                    rsi14=r(ind["rsi14"], 2), macd_hist=r(ind["macd_hist"], 2), bb_pct_b=r(ind["bb_pct_b"], 3),
                    atr14_pct=r(ind["atr14_pct"], 5), dist_vwap=r(ind["dist_vwap"], 5),
                    posicion=c.posicion, efectivo=round(c.efectivo, 2), patrimonio=round(c.patrimonio(ultima.close), 2),
                    modelo=self.predictor.nombre, senal_tecnica=sen, razon_senal=razon)

    # ---------- kill switch manual ----------
    def rearmar(self) -> dict:
        with self._lock:
            precio = self.ultimo["precio_ejecucion"] if self.ultimo else (self.cartera.precio_entrada or 0)
            rearmar(self.cartera, self.cartera.patrimonio(precio) if precio else self.cartera.efectivo)
            self.bd.guardar_estado(f"cartera_{self.origen}", self.cartera.dict())
            self.bd.error("kill_switch", "Kill switch rearmado manualmente", self.origen)
        return self.cartera.dict()

    def bloquear(self, motivo: str = "activado manualmente desde el panel") -> dict:
        with self._lock:
            self.cartera.bloqueado, self.cartera.motivo_bloqueo = True, motivo
            self.bd.guardar_estado(f"cartera_{self.origen}", self.cartera.dict())
            self.bd.error("kill_switch", f"Kill switch: {motivo}", self.origen)
        return self.cartera.dict()

    def _probar_en_mexc(self, orden_id: int, res: Resultado) -> str:
        """Envía la orden del simulador al endpoint de prueba de MEXC y guarda si la aceptó."""
        from .mexc_cuenta import CuentaError
        monto = self.cfg.mexc_monto_prueba or (res.cantidad * res.precio)
        try:
            p = self.cuenta.orden_prueba(self.cfg.simbolo, res.accion_final, res.cantidad, monto,
                                         self.reglas().precision_cantidad)
            texto = f"aceptada por MEXC (prueba): {p['side']} {p.get('quoteOrderQty', p.get('quantity'))}"
        except (CuentaError, ValueError) as e:
            texto = f"rechazada por MEXC: {e}"
            self.bd.error("mexc_prueba", e, self.origen)
        self.bd.marcar_prueba_mexc(orden_id, texto)
        return texto

    def _avisar(self, fecha: str, res: Resultado, pron: float, just: str | None, precio_exec: float,
                efectivo_antes: float) -> str | None:
        """Manda el aviso por Telegram. Nunca interrumpe el ciclo: si falla, solo se registra."""
        if self.telegram is None:
            return None
        from .telegram import TelegramError, mensaje_mantener, mensaje_operacion
        if res.accion_final in ("COMPRAR", "VENDER"):
            texto = mensaje_operacion(self.cfg.simbolo, fecha, res.accion_final, res.precio, res.cantidad, pron, just,
                                      self.cartera.patrimonio(precio_exec), self.cfg.capital_inicial, efectivo_antes,
                                      self.cfg.telegram_capital_ref, stop=res.stop, objetivo=res.objetivo,
                                      motivo=res.motivo, pnl=res.pnl)
        elif self.cfg.telegram_avisar_mantener:
            texto = mensaje_mantener(self.cfg.simbolo, fecha, pron, res.motivo if not res.aprobada else (just or res.motivo))
        else:
            return None
        try:
            self.telegram.enviar(texto)
            return "enviado"
        except TelegramError as e:
            self.bd.error("telegram", e, self.origen)
            return f"no enviado: {e}"

    # ---------- lectura ----------
    def resumen(self) -> dict:
        if self.ultimo:
            patrimonio = self.cartera.patrimonio(self.ultimo["precio_ejecucion"])
        else:                                                # tras un reinicio: último registro guardado
            filas = self.bd.curva_patrimonio(1, self.origen)
            patrimonio = filas[-1]["patrimonio"] if filas else self.cartera.efectivo
        return dict(version=__version__, modo=self.cfg.modo, estado=self.estado, simbolo=self.cfg.simbolo,
                    intervalo=self.cfg.intervalo,
                    modelo=dict(nombre=self.predictor.nombre, cargado=self.predictor.cargado,
                                meta=self.predictor.meta or {}),
                    llm=dict(modelo=self.llm.modelo, local=True),
                    cartera=self.cartera.dict(),
                    patrimonio=patrimonio,
                    capital_inicial=self.cfg.capital_inicial,
                    riesgo=dict(exposicion_max=self.cfg.exposicion_max, perdida_diaria_max=self.cfg.perdida_diaria_max,
                                antiguedad_max_h=self.cfg.antiguedad_max_h, costo=self.cfg.costo,
                                deslizamiento=self.cfg.deslizamiento, sl_atr=self.cfg.sl_atr, tp_atr=self.cfg.tp_atr,
                                max_dias=self.cfg.max_dias, riesgo_operacion=self.cfg.riesgo_operacion,
                                tope_posicion=self.cfg.tope_posicion, drawdown_max=self.cfg.drawdown_max,
                                racha_max=self.cfg.racha_max, confianza_min=self.cfg.confianza_min,
                                rsi_sobrecompra=self.cfg.rsi_sobrecompra),
                    prompt_version=PROMPT_VERSION,
                    ultimo=self.ultimo)
