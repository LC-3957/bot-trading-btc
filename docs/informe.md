# Informe del agente de trading BTCUSDT · v0.5.0

**Autora:** Lyzzet Valenzuela Cabello · **Materia:** Deep Learning para Finanzas · **Fecha:** 2026-12-01

## 1. Objetivo
Construir un agente que decida una vez al día sobre BTCUSDT en MEXC combinando el pronóstico de una red neuronal (práctica, caps. 7–10), indicadores técnicos probados y un LLM ejecutado localmente, bajo controles de riesgo deterministas y en modo Paper. El objetivo del modelo (rendimiento del día siguiente) está ligado a la regla de trading: solo se propone comprar si el rendimiento esperado supera el umbral.

## 2. Arquitectura y jerarquía de decisión
Interfaz Vue + Vite + TypeScript → API REST FastAPI protegida con clave → ciclo del agente → SQLite + bitácora con hash encadenado. El navegador nunca habla con MEXC ni con Ollama; el backend es el único que llama a MEXC (datos públicos y órdenes de prueba firmadas) y a Ollama en `127.0.0.1`.

1. **Señal técnica determinista** (MLP + RSI + MACD) propone COMPRAR, VENDER o MANTENER.
2. **LLM local** solo **confirma o veta**, con confianza 0–1 (mínimo 0.60) y temperatura 0. No puede proponer otra acción ni tocar tamaños o límites.
3. **Riesgo determinista** tiene veto final: SL/TP, tamaño, pérdida diaria, kill switch. Las salidas por SL, TP o tiempo no consultan al LLM.

## 3. Estrategia
- **Tesis:** seguimiento de tendencia de corto plazo, solo long. Funciona en regímenes con tendencia; en mercados laterales el pronóstico oscila cerca de cero y los costos pesan, por eso el SL/TP con ATR y el tiempo máximo cortan las operaciones que no avanzan.
- **Entrada:** pronóstico del MLP > 0.00% y RSI(14) < 70, confirmada por el LLM. Orden a mercado en la apertura de la vela siguiente (decisión diaria; una orden límite podría no llenarse y dejar la señal sin ejecutar).
- **Salidas (en este orden de prioridad):** 1) Stop Loss = entrada − 2·ATR14, 2) Take Profit = entrada + 3·ATR14 (RR bruto 1.5), 3) tiempo máximo de 10 días, 4) señal contraria (pronóstico < 0 y MACD hist < 0). Si una vela toca SL y TP se asume el SL.
- **Solo long:** en MEXC spot no hay ventas en corto sin margen y no se usa la API de futuros (indicación del profesor). VENDER solo cierra posiciones.
- **Zona horaria:** velas diarias UTC (cierre 00:00 UTC = 18:00 en León). Solo se decide con velas cerradas; una vela con más de 26 h se rechaza y no se rellenan huecos.

## 4. Modelo de pronóstico
- Modelo del bot: **MLP16** (RMSE de VA en Colab: 0.025028). Entradas: 20 rendimientos diarios pasados; escalador ajustado solo con TR.
- Comparación del avance 2 (validación):

| Modelo | RMSE VA | Mejora vs. cero | Costo de entrenamiento |
|---|---|---|---|
| Pronóstico cero | 0.025113 | +0.00 % | — |
| Regresión lineal (ML clásico) | 0.025192 | -0.31 % | segundos |
| MLP16 (DL) | 0.025082 | +0.12 % | ~3 s en T4 |
| LSTM32 (DL) | 0.024981 | +0.53 % | ~4 s en T4 |

  La LSTM fue la mejor en VA, pero la diferencia con el MLP16 es de 0.4 % del RMSE y el MLP16 se ejecuta en el backend con NumPy (sin PyTorch ni GPU). Por costo y simplicidad se usa el MLP16; la regresión lineal no mejoró al pronóstico cero.
- Validación con precios de MEXC: -1.22%. El MLP NO mejora al pronóstico cero con datos de MEXC: sus pronósticos deben tomarse con cautela.
- Validación temporal: TR/VA/TE en orden cronológico (avance 1) y ventanas crecientes (avance 3). **Reentrenamiento:** cada 30 días o si el RMSE de los últimos 30 días con datos de MEXC supera en 10 % al del pronóstico cero.

## 5. Indicadores técnicos
RSI de Wilder (14), MACD (12-26-9), Bandas de Bollinger (20, 2σ), ATR de Wilder (14) y VWAP de 20 días, calculados solo con velas cerradas y **probados contra referencias** (tabla de StockCharts para el RSI y pandas para MACD, Bollinger y ATR) en `tests/test_indicadores.py`. RSI filtra sobrecompra, MACD confirma la señal contraria, ATR fija SL/TP y tamaño, Bollinger y VWAP se envían al LLM como contexto.

## 6. LLM local
- Ollama en `http://127.0.0.1:11434`, modelo `qwen2.5:7b`, temperatura 0. Tiempo de respuesta de prueba: 1.28 s.
- Prompt versionado (`v2-confirma-veta (2026-11-30)`), guardado con cada decisión. Solo recibe campos de una lista cerrada (datos de mercado, indicadores, cartera); ninguna clave llega al LLM (prueba automática).
- Respuesta en JSON validado (acción, símbolo, vela, confianza 0–1, justificación) y filtro de instrucciones peligrosas en la entrada y la salida. Si Ollama falla o responde mal, no se opera.

## 7. Riesgo y tamaño de posición
Capital 50,000 USDT, costo 0.10% y deslizamiento 0.05% por lado, sin apalancamiento.
- **Tamaño:** riesgo fijo de 1% del patrimonio hasta el SL, con tope de 50% del patrimonio. Con ≥ 30 operaciones cerradas se usa Kelly fraccional (50%) sobre la cota inferior de Wilson del acierto.
- **Límites:** pérdida diaria máxima 5.00%, kill switch con drawdown ≥ 15% o 3 pérdidas seguidas (se rearma a mano en el panel).
- **Acierto de equilibrio:** con SL 2·ATR, TP 3·ATR, ATR medio de 2.81% del precio y costo de ida y vuelta 0.30%, el agente necesita acertar al menos **42.13%** de las operaciones para no perder. Acierto observado: 0.00%.

## 8. Evidencia de ciclos
| Origen | Ciclos | Operaciones | No aprobadas | Sin propuesta válida | Latencia media | Errores |
|---|---|---|---|---|---|---|
| En vivo | 5 | 1 | 1 | 1 | 9.0 s | 1688 |
| Replay | 25 | 6 | 2 | 0 | 1.0 s | 0 |

Se alcanzan los 20 ciclos válidos. Los ciclos de replay usan velas históricas de MEXC, una decisión por vela diaria, y están marcados como replay.

## 9. Comparación (replay, mismo periodo y mismos costos)
| Estrategia | Rendimiento neto | Máx. drawdown | Operaciones | Win rate (IC 95 %) | Expectativa | Profit factor | Sharpe |
|---|---|---|---|---|---|---|---|
| Agente con LLM (libro real) | -3.10% | -3.10% | 6 | 0.00% (0%–56%) | -5.70% | 0.00 | -8.95 |
| Agente re-simulado (backtest) | -2.78% | -2.78% | 6 | 0.00% (0%–56%) | -5.15% | 0.00 | -8.15 |
| Señal técnica sin LLM | -3.78% | -3.78% | 8 | 0.00% (0%–49%) | -5.66% | 0.00 | -9.26 |
| Comprar y mantener | -23.96% | -23.96% | 2 | 0.00% (0%–79%) | -23.96% | 0.00 | -10.68 |
| Cruce de medias SMA10/SMA30 | 0.00% | 0.00% | 0 | — | — | — | — |
| Operar al azar (1000 simulaciones, media) | -14.36% (p5 -21.73%, p95 -6.70%) | — | — | — | — | — | — |

En 25 ciclos (2026-10-21 a 2026-11-14) el agente obtuvo -3.10% contra -23.96% de comprar y mantener y -3.78% de la señal técnica sin LLM. Superó a comprar y mantener. Contra el azar: valor p = 1.3% (la diferencia no se explica por suerte). El agente tuvo una caída máxima menor (-3.10% vs. -23.96%), por el SL y el tamaño de posición. Latencia media del LLM: 1.0 s; decisiones no aprobadas: 2. Consistencia backtest ↔ paper: diferencia de -0.32% del capital.

La fila "al azar" es la media de 1000 simulaciones; el valor p es la fracción que igualó o superó al agente.

## 10. Errores provocados
| # | Error | Comportamiento esperado | Evidencia |
|---|---|---|---|
| 1 | API de MEXC sin respuesta o con límite de solicitudes | el ciclo se omite y se registra el error; no se opera con datos incompletos | ✔ errores/01_mexc_sin_respuesta.md |
| 2 | Dato atrasado | la vela con más de ANTIGUEDAD_MAX_H horas se rechaza | ✔ errores/02_dato_atrasado.md |
| 3 | Ollama detenido | se registra el error y la acción final es MANTENER | ✔ errores/03_ollama_detenido.md · captura ollama_detenido.png |
| 4 | JSON inválido del LLM | la propuesta se rechaza por la validación y no se opera | ✔ errores/04_json_invalido.md |
| 5 | Clave incorrecta | la API responde 401 y el intento queda en errores | ✔ errores/05_clave_incorrecta.md |
| 6 | Saldo insuficiente | la orden se rechaza por monto mínimo o falta de efectivo | ✔ errores/06_saldo_insuficiente.md |
| 7 | Evento duplicado | la misma vela no se decide dos veces | ✔ errores/07_evento_duplicado.md |
| 8 | Reinicio del backend | la cartera se recupera desde SQLite sin duplicar operaciones | ✔ errores/08_reinicio_backend.md |
| 9 | Botón de detener | el ciclo se detiene y no se toman más decisiones | ✔ errores/09_boton_detener.md |

Pruebas automáticas: 83 passed, 1 warning in 16.05s.

## 11. Bitácora inmutable
Cada decisión, orden y orden de prueba en MEXC se anota con un hash SHA-256 que depende del registro anterior; cambiar o borrar un registro rompe la cadena. Verificación al generar este informe: en vivo **íntegra** (1 registros), replay **íntegra** (31 registros). Exportable en CSV desde el panel.

## 12. Limitaciones
- El MLP se entrenó con BTC-USD de Yahoo Finance y opera con precios de MEXC; la sección 4 indica si su error se mantiene.
- Los rendimientos diarios de BTC tienen mucho ruido: un pronóstico cercano a cero es esperable y el resultado depende del periodo.
- El modelo da un rendimiento esperado, no una probabilidad calibrada; no se reporta Brier.
- El replay reproduce decisiones sobre velas pasadas; no sustituye semanas de operación en vivo. Modo Paper: sin profundidad de mercado real.

## 13. Conclusiones
El agente cumplió el protocolo: 25 ciclos de replay con datos reales de MEXC (21 de octubre al 14 de noviembre de 2026), LLM local (qwen2.5:7b en mi RTX 5080, alrededor de 1 s por respuesta en el replay) y los 9 errores provocados manejados sin operar con datos inválidos. En ese periodo BTC cayó fuerte: comprar y mantener perdió −23.96 %, mientras que el agente perdió −3.10 % con una caída máxima de −3.10 %. Esa diferencia no viene de que el modelo acertara: las 3 operaciones cerradas terminaron en stop loss (0 % de acierto, cuando se necesitaba 42.13 % para no perder). Viene del control de riesgo: el tamaño de posición limitó cada pérdida a cerca de 1 % del capital y el kill switch bloqueó las compras después de 3 pérdidas seguidas. El valor p de 1.3 % contra el azar se explica por lo mismo, porque las simulaciones al azar compran con todo el capital y sin stop. Frente a la señal técnica sin LLM el agente quedó ligeramente mejor (−3.10 % contra −3.78 %, con 6 operaciones contra 8). El MLP16 no mejoró al pronóstico cero con precios de MEXC (RMSE −1.22 % y acierto direccional de 48.1 %), lo que confirma que los rendimientos diarios de BTC tienen mucho ruido. Los errores registrados en vivo vienen de fallas de conexión con MEXC: el DNS de mi proveedor de internet dejó de resolver api.mexc.com; el bot no operó durante esas fallas y lo corregí cambiando el DNS a 1.1.1.1. En una siguiente versión probaría la LSTM (la mejor en VA en el avance 2), agregaría un filtro de tendencia para no comprar durante caídas fuertes y dejaría el bot en vivo varias semanas para comparar con el replay.

_Informe generado el 2026-12-01 00:53 UTC con `python -m app.informe`._
