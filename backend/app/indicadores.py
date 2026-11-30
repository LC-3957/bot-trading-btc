"""Indicadores técnicos calculados solo con velas cerradas (sin mirar el futuro).

Cada función devuelve la serie completa (None donde todavía no hay datos suficientes), para poder
dibujarla en el panel y probarla contra valores de referencia (tests/test_indicadores.py).

Por qué cada uno:
- RSI de Wilder (14): impulso. Arriba de 70 el precio subió mucho en poco tiempo (sobrecompra):
  el agente NO abre compras ahí, porque la estrategia busca continuación y no perseguir extremos.
- MACD 12-26-9: tendencia de corto vs. mediano plazo. Histograma negativo = el impulso se debilita;
  se usa como confirmación de la señal de venta.
- Bandas de Bollinger (20, 2σ poblacional): dispersión. %B dice dónde está el cierre dentro de las bandas.
- ATR de Wilder (14): rango verdadero promedio. Mide la volatilidad en dólares y fija el Stop Loss
  y el Take Profit, para que se adapten a qué tanto se mueve BTC.
- VWAP de 20 días: precio promedio ponderado por volumen; referencia de "precio justo" reciente.
"""
from __future__ import annotations

import math
from typing import Sequence

Serie = list[float | None]


def sma(x: Sequence[float], n: int) -> Serie:
    return [None if i + 1 < n else sum(x[i + 1 - n:i + 1]) / n for i in range(len(x))]


def ema(x: Sequence[float], n: int) -> Serie:
    """EMA con α = 2/(n+1), sembrada con la SMA de los primeros n valores (convención clásica)."""
    out: Serie = [None] * len(x)
    if len(x) < n:
        return out
    a = 2 / (n + 1)
    out[n - 1] = sum(x[:n]) / n
    for i in range(n, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rsi_wilder(close: Sequence[float], n: int = 14) -> Serie:
    """RSI de Wilder: promedios de ganancias y pérdidas suavizados con α = 1/n."""
    out: Serie = [None] * len(close)
    if len(close) <= n:
        return out
    d = [close[i] - close[i - 1] for i in range(1, len(close))]
    g = sum(max(v, 0) for v in d[:n]) / n
    p = sum(max(-v, 0) for v in d[:n]) / n

    def valor(g, p):
        if g == 0 and p == 0:
            return 50.0
        return 100.0 * g / (g + p)

    out[n] = valor(g, p)
    for i in range(n + 1, len(close)):
        v = d[i - 1]
        g = (g * (n - 1) + max(v, 0)) / n
        p = (p * (n - 1) + max(-v, 0)) / n
        out[i] = valor(g, p)
    return out


def macd(close: Sequence[float], rapida: int = 12, lenta: int = 26, senal: int = 9) -> tuple[Serie, Serie, Serie]:
    """Devuelve (MACD, señal, histograma). La señal es la EMA9 del MACD desde que el MACD existe."""
    er, el = ema(close, rapida), ema(close, lenta)
    linea: Serie = [None if a is None or b is None else a - b for a, b in zip(er, el)]
    inicio = next((i for i, v in enumerate(linea) if v is not None), None)
    sen: Serie = [None] * len(close)
    if inicio is not None:
        sub = ema([v for v in linea[inicio:]], senal)              # type: ignore[misc]
        sen[inicio:] = sub
    hist: Serie = [None if a is None or b is None else a - b for a, b in zip(linea, sen)]
    return linea, sen, hist


def bollinger(close: Sequence[float], n: int = 20, k: float = 2.0) -> tuple[Serie, Serie, Serie]:
    """(media, banda superior, banda inferior) con desviación poblacional (ddof = 0)."""
    m = sma(close, n)
    sup: Serie = [None] * len(close)
    inf: Serie = [None] * len(close)
    for i in range(n - 1, len(close)):
        ventana = close[i + 1 - n:i + 1]
        sd = math.sqrt(sum((v - m[i]) ** 2 for v in ventana) / n)   # type: ignore[operator]
        sup[i], inf[i] = m[i] + k * sd, m[i] - k * sd               # type: ignore[operator]
    return m, sup, inf


def atr_wilder(high: Sequence[float], low: Sequence[float], close: Sequence[float], n: int = 14) -> Serie:
    """ATR de Wilder: promedio suavizado (α = 1/n) del rango verdadero."""
    tr = [high[0] - low[0]] + [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
                               for i in range(1, len(close))]
    out: Serie = [None] * len(close)
    if len(close) < n:
        return out
    out[n - 1] = sum(tr[:n]) / n
    for i in range(n, len(close)):
        out[i] = (out[i - 1] * (n - 1) + tr[i]) / n             # type: ignore[operator]
    return out


def vwap(high: Sequence[float], low: Sequence[float], close: Sequence[float], volumen: Sequence[float], n: int = 20) -> Serie:
    """VWAP móvil de n velas con precio típico (H+L+C)/3."""
    tp = [(h + l + c) / 3 for h, l, c in zip(high, low, close)]
    out: Serie = [None] * len(close)
    for i in range(n - 1, len(close)):
        v = sum(volumen[i + 1 - n:i + 1])
        out[i] = sum(t * q for t, q in zip(tp[i + 1 - n:i + 1], volumen[i + 1 - n:i + 1])) / v if v > 0 else None
    return out


def ultimo(serie: Serie) -> float | None:
    return serie[-1] if serie else None


def resumen(velas) -> dict:
    """Valores de la última vela cerrada (lo que ve el agente). `velas` = lista de objetos con open/high/low/close/volumen."""
    h = [v.high for v in velas]; l = [v.low for v in velas]; c = [v.close for v in velas]; q = [v.volumen for v in velas]
    _, _, hist = macd(c)
    linea, _, _ = macd(c)
    m, sup, inf = bollinger(c)
    a = ultimo(atr_wilder(h, l, c))
    s, i_ = ultimo(sup), ultimo(inf)
    pct_b = (c[-1] - i_) / (s - i_) if s is not None and i_ is not None and s > i_ else None
    vw = ultimo(vwap(h, l, c, q))
    return dict(rsi14=ultimo(rsi_wilder(c)), macd=ultimo(linea), macd_hist=ultimo(hist), bb_media=ultimo(m),
                bb_sup=s, bb_inf=i_, bb_pct_b=pct_b, atr14=a, atr14_pct=(a / c[-1]) if a else None,
                vwap20=vw, dist_vwap=(c[-1] / vw - 1) if vw else None)


def series_para_grafica(filas: list[dict]) -> dict:
    """Series completas a partir de las velas guardadas (dicts con open/high/low/close)."""
    c = [f["close"] for f in filas]
    m, sup, inf = bollinger(c)
    return {"bb_media": m, "bb_sup": sup, "bb_inf": inf, "rsi14": rsi_wilder(c)}
