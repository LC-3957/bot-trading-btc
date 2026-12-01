# Validación del modelo con datos de MEXC (BTCUSDT)

- Modelo: MLP16
- Periodo evaluado: 2025-08-10 a 2026-11-30 (478 pronósticos diarios)

| Métrica | MLP | Pronóstico cero |
|---|---|---|
| MAE | 0.016016 | 0.015761 |
| RMSE | 0.022688 | 0.022415 |
| Precisión direccional | 48.1% | — |

Cambio de RMSE frente al pronóstico cero: -1.22%. El MLP NO mejora al pronóstico cero con datos de MEXC: sus pronósticos deben tomarse con cautela

Nota: parte de este periodo puede coincidir con datos usados para entrenar el modelo en Colab (otra fuente, Yahoo Finance). Lo que se mide aquí es si el modelo se comporta igual con los precios de MEXC.

_Generado el 2026-12-01 00:53 UTC con `python -m app.validar`._
