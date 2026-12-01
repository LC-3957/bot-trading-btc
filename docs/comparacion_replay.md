# Comparación de estrategias (replay)

- Periodo: 2026-10-21 a 2026-11-14 (25 ciclos diarios)
- Costo por operación: 0.10% · deslizamiento: 0.05%
- Umbral de la señal: 0.00%

| Estrategia | Rend. neto | Máx. drawdown | Operaciones | Win rate (IC 95 % Wilson) | Expectativa | Profit factor | RR neto | Acierto de equilibrio | Sharpe |
|---|---|---|---|---|---|---|---|---|---|
| Agente con LLM (libro real) | -3.10% | -3.10% | 6 | 0.00% (0%–56%) | -5.70% | 0.00 | — | — | -8.95 |
| Agente re-simulado (backtest) | -2.78% | -2.78% | 6 | 0.00% (0%–56%) | -5.15% | 0.00 | — | — | -8.15 |
| Señal técnica sin LLM | -3.78% | -3.78% | 8 | 0.00% (0%–49%) | -5.66% | 0.00 | — | — | -9.26 |
| Comprar y mantener | -23.96% | -23.96% | 2 | 0.00% (0%–79%) | -23.96% | 0.00 | — | — | -10.68 |
| Cruce de medias SMA10/SMA30 | 0.00% | 0.00% | 0 | — | — | — | — | — | — |
| Operar al azar (1000 simulaciones, media) | -14.36% · p5 -21.73%, p95 -6.70% | — | — | — | — | — | — | — | — |

**Prueba contra el azar:** 1.3% de las 1000 simulaciones al azar igualaron o superaron al agente (valor p). La diferencia **no** se explica por suerte (p < 5 %).

**Consistencia backtest ↔ paper:** el libro real y la re-simulación difieren en -0.32% del capital.

_Generado el 2026-12-01 00:53 UTC con `python -m app.replay`._
