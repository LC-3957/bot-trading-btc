# Error 4: JSON inválido del LLM

**Resultado:** ✔ comportamiento correcto

**Cómo se provocó:** Falla inyectada: se reemplazó la respuesta del LLM por un JSON cortado.

**Respuesta del agente:**

```
{'resultado': 'decision registrada', 'creado': '2026-12-01T00:53:20+00:00', 'fecha_vela': '2026-11-30', 'precio_ejecucion': 59607.11, 'contexto': {'cierre': 59607.11, 'pronostico': 0.0018796023321809067, 'dist_sma20': -0.0535802741133351, 'vol20': 0.02343393767498395, 'rsi14': 27.773415543658032, 'macd': -4057.1686930923897, 'macd_hist': 324.8804861300541, 'bb_media': 62981.686, 'bb_sup': 71128.42505910186, 'bb_inf': 54834.94694089813, 'bb_pct_b': 0.29288792880693876, 'atr14': 2803.0371476805044, 'atr14_pct': 0.04702521473831736, 'vwap20': 62233.97808165542, 'dist_vwap': -0.04220954794515597}, 'senal': 'COMPRAR', 'razon_senal': 'pronóstico +0.188% > umbral y RSI 27.8 < 70', 'propuesta': None, 'confianza': None, 'justificacion': 'Propuesta rechazada: JSON inválido del LLM: \'{"accion": "COMPRAR", "simbolo": \'', 'latencia_s': 0.0, 'accion_final': 'MANTENER', 'aprobada': False, 'motivo': 'Propuesta rechazada: JSON inválido del LLM: \'{"accion": "COMPRAR", "simbolo": \'', 'stop': None, 'objetivo': None, 'tamano': None, 'pnl': None, 'prompt_version': 'v2-confirma-veta (2026-11-30)', 'mexc_prueba': None, 'telegram': None}
```

**Registros en la tabla de errores:**

| Hora (UTC) | Etapa | Tipo | Mensaje |
|---|---|---|---|
| 2026-12-01T00:53:20+00:00 | validacion | PropuestaInvalida | JSON inválido del LLM: '{"accion": "COMPRAR", "simbolo": ' |

_Generado el 2026-12-01 00:53 UTC con `python -m app.provocar 4`._
