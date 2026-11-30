"""Indicadores probados contra referencias externas.

- RSI: tabla publicada de StockCharts (ChartSchool, "Relative Strength Index"). La tabla redondea
  pasos intermedios, por eso se compara con tolerancia de 0.1 puntos.
- MACD, Bollinger y ATR: valores calculados con pandas (implementación independiente, mismas
  convenciones: EMA sembrada con SMA, desviación poblacional, suavizado de Wilder).
"""
import math

import pytest

from app.indicadores import atr_wilder, bollinger, ema, macd, resumen, rsi_wilder, sma, vwap

CIERRES_STOCKCHARTS = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61,
                       46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.45, 45.78, 45.35,
                       44.03, 44.18, 44.22, 44.57, 43.42, 42.66, 43.13]
RSI_STOCKCHARTS = [70.53, 66.32, 66.55, 69.41, 66.36, 57.97, 62.93, 63.26, 56.06, 62.38, 54.71, 50.42, 39.99,
                   41.46, 41.87, 45.46, 37.30, 33.08, 37.77]

C = [100 + 10 * math.sin(i / 5) + i * 0.3 for i in range(60)]
H = [x + 1.5 + 0.5 * math.cos(i) for i, x in enumerate(C)]
L = [x - 1.5 - 0.5 * math.sin(i) for i, x in enumerate(C)]


def test_rsi_coincide_con_stockcharts():
    r = [v for v in rsi_wilder(CIERRES_STOCKCHARTS) if v is not None]
    assert len(r) == len(RSI_STOCKCHARTS)
    for mio, ref in zip(r, RSI_STOCKCHARTS):
        assert mio == pytest.approx(ref, abs=0.1)


def test_rsi_casos_extremos():
    assert rsi_wilder(list(range(1, 20)))[-1] == 100.0            # solo ganancias
    assert rsi_wilder(list(range(20, 1, -1)))[-1] == 0.0          # solo pérdidas
    assert rsi_wilder([5.0] * 20)[-1] == 50.0                     # sin cambios
    assert rsi_wilder([1, 2, 3])[-1] is None                      # datos insuficientes


def test_macd_contra_pandas():
    linea, sen, hist = macd(C)
    assert linea[-1] == pytest.approx(-1.149126, abs=1e-6)
    assert sen[-1] == pytest.approx(-0.630964, abs=1e-6)
    assert hist[-1] == pytest.approx(-0.518162, abs=1e-6)
    assert linea[24] is None and linea[25] is not None and sen[32] is None and sen[33] is not None


def test_bollinger_contra_pandas_y_formula():
    m, sup, inf = bollinger(C)
    assert (m[-1], sup[-1], inf[-1]) == pytest.approx((112.766348, 123.894636, 101.63806), abs=1e-6)
    m2, s2, i2 = bollinger(list(range(1, 21)))                    # 1..20: media 10.5, σ = √(399/12)
    assert m2[-1] == 10.5 and s2[-1] == pytest.approx(10.5 + 2 * math.sqrt(399 / 12))


def test_atr_contra_pandas():
    assert atr_wilder(H, L, C)[-1] == pytest.approx(3.154225, abs=1e-6)
    assert atr_wilder(H[:10], L[:10], C[:10])[-1] is None


def test_ema_sma_y_vwap():
    assert sma([1, 2, 3, 4], 2) == [None, 1.5, 2.5, 3.5]
    e = ema([1, 2, 3, 4, 5], 3)                                   # α = 0.5, semilla 2
    assert e == [None, None, 2.0, 3.0, 4.0]
    v = vwap([2, 2], [0, 0], [1, 1], [1, 3], n=2)                 # precio típico 1 en ambas
    assert v[-1] == pytest.approx(1.0)


def test_resumen_de_velas():
    class V:  # vela mínima
        def __init__(s, h, l, c): s.high, s.low, s.close, s.volumen, s.open = h, l, c, 10.0, c
    r = resumen([V(h, l, c) for h, l, c in zip(H, L, C)])
    assert r["atr14"] == pytest.approx(3.154225, abs=1e-6) and 0 <= r["rsi14"] <= 100
    assert r["bb_pct_b"] is not None and r["atr14_pct"] == pytest.approx(3.154225 / C[-1], rel=1e-6)
