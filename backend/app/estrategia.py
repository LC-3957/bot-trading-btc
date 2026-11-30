"""Tesis y reglas de la estrategia (deterministas). El LLM solo confirma o veta lo que proponen.

Tesis: seguimiento de tendencia de corto plazo en BTC/USDT spot, solo long.
- Se compra cuando el MLP espera un rendimiento positivo para mañana (pronóstico > UMBRAL_MODELO) y el
  RSI no está en sobrecompra (< RSI_SOBRECOMPRA). La idea es acompañar el impulso sin perseguir extremos.
- Funciona en regímenes con tendencia (el rendimiento de mañana se parece algo al de los últimos días).
  No funciona en mercados laterales con mucho ruido: ahí el pronóstico oscila alrededor de cero y los
  costos se comen la ganancia. Por eso el SL/TP con ATR y el tiempo máximo cortan las operaciones que no avanzan.
- Señal contraria (salida 4): pronóstico negativo Y histograma MACD negativo (dos fuentes de acuerdo).
- Solo long: en MEXC spot no hay ventas en corto sin préstamo de margen, y el profesor pidió no usar la API
  de futuros. VENDER solo cierra una posición abierta.
"""
from __future__ import annotations

ACCIONES = ("COMPRAR", "VENDER", "MANTENER")


def senal(pronostico: float, ind: dict, posicion: int, cfg) -> tuple[str, str]:
    """Señal técnica determinista y su razón."""
    rsi, hist, atr = ind.get("rsi14"), ind.get("macd_hist"), ind.get("atr14")
    if not posicion:
        if pronostico <= cfg.umbral_modelo:
            return "MANTENER", f"pronóstico {pronostico:+.3%} ≤ umbral {cfg.umbral_modelo:+.3%}"
        if rsi is None or atr is None:
            return "MANTENER", "faltan velas para RSI/ATR"
        if rsi >= cfg.rsi_sobrecompra:
            return "MANTENER", f"RSI {rsi:.1f} en sobrecompra (≥ {cfg.rsi_sobrecompra:.0f})"
        return "COMPRAR", f"pronóstico {pronostico:+.3%} > umbral y RSI {rsi:.1f} < {cfg.rsi_sobrecompra:.0f}"
    if pronostico < 0 and hist is not None and hist < 0:
        return "VENDER", f"señal contraria: pronóstico {pronostico:+.3%} y MACD hist {hist:+.1f}"
    return "MANTENER", "posición abierta sin señal contraria"


def decidir(senal_tecnica: str, propuesta: str | None, confianza: float | None, cfg) -> tuple[str, str]:
    """Jerarquía: la señal determinista propone, el LLM confirma o veta, el riesgo (paper.py) tiene la última palabra.
    El LLM no puede abrir una operación que la señal no propuso."""
    if senal_tecnica == "MANTENER":
        return "MANTENER", "sin señal técnica"
    if propuesta is None:
        return "MANTENER", "sin confirmación del LLM"
    if propuesta != senal_tecnica:
        return "MANTENER", f"vetada por el LLM (propuso {propuesta})"
    if confianza is None or confianza < cfg.confianza_min:
        return "MANTENER", f"confianza del LLM {confianza or 0:.2f} < {cfg.confianza_min:.2f}"
    return senal_tecnica, f"confirmada por el LLM (confianza {confianza:.2f})"
