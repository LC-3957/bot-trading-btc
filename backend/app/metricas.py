"""Métricas de desempeño con su incertidumbre.

- win rate con intervalo de Wilson al 95 % (no se usa la aproximación normal: con pocas operaciones falla),
- expectativa por operación (% neto medio), profit factor, RR neto (ganancia media / pérdida media),
- acierto de equilibrio: el % mínimo de aciertos para no perder con ese RR neto = 1 / (1 + RR),
- Sharpe anualizado de los rendimientos diarios de la curva (√365: cripto opera todos los días),
- drawdown máximo.
"""
from __future__ import annotations

import math


def wilson(exitos: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de Wilson para una proporción."""
    if n == 0:
        return 0.0, 1.0
    p = exitos / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centro - margen), min(1.0, centro + margen)


def max_drawdown(curva: list[float]) -> float:
    pico, dd = -math.inf, 0.0
    for v in curva:
        pico = max(pico, v)
        dd = min(dd, v / pico - 1)
    return dd


def sharpe(curva: list[float], dias_por_anio: int = 365) -> float | None:
    r = [b / a - 1 for a, b in zip(curva, curva[1:]) if a > 0]
    if len(r) < 2:
        return None
    m = sum(r) / len(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1))
    return None if sd == 0 else m / sd * math.sqrt(dias_por_anio)


def desempeno(pnl_pct: list[float], curva: list[float]) -> dict:
    """`pnl_pct`: rendimiento neto de cada operación cerrada (0.02 = +2 %). `curva`: patrimonio diario."""
    n = len(pnl_pct)
    gan = [x for x in pnl_pct if x > 0]
    per = [-x for x in pnl_pct if x <= 0]
    lo, hi = wilson(len(gan), n)
    g_media = sum(gan) / len(gan) if gan else None
    p_media = sum(per) / len(per) if per else None
    rr = (g_media / p_media) if g_media and p_media else None
    return dict(
        operaciones_cerradas=n,
        win_rate=len(gan) / n if n else None,
        win_rate_ic95=[lo, hi] if n else None,
        expectativa=sum(pnl_pct) / n if n else None,
        profit_factor=(sum(gan) / sum(per)) if per and sum(per) > 0 else None,   # sin pérdidas: no definido (JSON no admite ∞)
        rr_neto=rr,
        acierto_equilibrio=(1 / (1 + rr)) if rr else None,
        sharpe=sharpe(curva),
        max_drawdown=max_drawdown(curva) if curva else 0.0,
    )


def acierto_equilibrio_teorico(sl_atr: float, tp_atr: float, atr_pct: float, costo_ida_vuelta: float) -> float:
    """Acierto mínimo para no perder con el SL/TP configurados: p·(TP − c) = (1 − p)·(SL + c)."""
    g, p = tp_atr * atr_pct - costo_ida_vuelta, sl_atr * atr_pct + costo_ida_vuelta
    return p / (g + p) if g + p > 0 else 1.0
