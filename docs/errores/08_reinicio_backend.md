# Error 8: Reinicio del backend

**Resultado:** ✔ comportamiento correcto

**Cómo se provocó:** Se creó un segundo agente sobre la misma base (equivale a reiniciar el backend).

**Respuesta del agente:**

```
{'cartera_antes': {'efectivo': 44681.04511380331, 'cantidad': 0.08909987, 'precio_entrada': 59636.913555, 'patrimonio_inicio_dia': 50000.0, 'dia': '2026-11-30', 'stop': 54030.83925963899, 'objetivo': 68046.02499804151, 'fecha_entrada': '2026-12-01', 'costo_entrada': 5.313641244951738, 'pico': 50000.0, 'racha': 0, 'bloqueado': False, 'motivo_bloqueo': '', 'posicion': 1}, 'cartera_despues': {'efectivo': 44681.04511380331, 'cantidad': 0.08909987, 'precio_entrada': 59636.913555, 'patrimonio_inicio_dia': 50000.0, 'dia': '2026-11-30', 'stop': 54030.83925963899, 'objetivo': 68046.02499804151, 'fecha_entrada': '2026-12-01', 'costo_entrada': 5.313641244951738, 'pico': 50000.0, 'racha': 0, 'bloqueado': False, 'motivo_bloqueo': '', 'posicion': 1}, 'ciclo_tras_reinicio': 'vela ya procesada'}
```

**Registros en la tabla de errores:**

| Hora (UTC) | Etapa | Tipo | Mensaje |
|---|---|---|---|
| — | — | — | sin registros |

_Generado el 2026-12-01 00:53 UTC con `python -m app.provocar 8`._
