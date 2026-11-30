# Bot de trading BTC/USDT con LLM local

![versión](https://img.shields.io/badge/versión-0.5.0-blue) ![modo](https://img.shields.io/badge/modo-Paper-orange) ![licencia](https://img.shields.io/badge/licencia-MIT-green)
![CI](https://github.com/LC-3957/bot-trading-btc/actions/workflows/ci.yml/badge.svg)

Agente académico que cada día lee la vela cerrada de **BTC/USDT en MEXC**, calcula un pronóstico con una red neuronal (MLP) y le pide a un **LLM que corre en la propia computadora (Ollama)** una propuesta de compra, venta o mantener. La propuesta se valida, pasa por controles de riesgo fijos y se ejecuta en un **simulador Paper** (sin dinero real).

Proyecto final de la práctica de Deep Learning para Finanzas (Prof. Rubén Miguel Rodríguez Rangel), Ingeniería en Inteligencia Artificial, Universidad Iberoamericana León.

> **Aviso:** proyecto académico. No es asesoría financiera. Las órdenes reales están bloqueadas.

![Panel v0.2 (captura con datos simulados)](docs/captura-v0.2.png)

## Versión

**v0.5.0** (30 de noviembre de 2026): estrategia explícita, stop-loss y take-profit con ATR, tamaño de posición por riesgo, indicadores técnicos, kill switch, líneas base, métricas con intervalo de confianza, bitácora encadenada y gráfica de velas. Ver [CHANGELOG.md](CHANGELOG.md).

## Ejecución rápida (Windows)

Guía completa paso a paso, con solución de problemas: [docs/GUIA_EJECUCION.md](docs/GUIA_EJECUCION.md).

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\1_instalar.ps1    # una vez: dependencias, .env y modelo de Ollama
powershell -ExecutionPolicy Bypass -File scripts\windows\2_iniciar.ps1     # enciende Ollama, backend y panel
powershell -ExecutionPolicy Bypass -File scripts\windows\3_evidencia.ps1   # pruebas, LLM local, validación, errores, replay e informe
```

En Mac o Linux, usa los equivalentes de `scripts/mac-linux/` con `bash`.

## Tecnologías aplicadas

| Capa | Tecnología | Versión |
|---|---|---|
| Interfaz | Vue 3 + TypeScript | Vue 3.5, TypeScript 5.9 |
| Herramienta de compilación | Vite | 7.3 |
| Backend / API | Python + FastAPI + Uvicorn | Python 3.11 a 3.14, FastAPI 0.121, Uvicorn 0.38 |
| Validación de datos | Pydantic | 2.12 |
| Cliente HTTP | HTTPX | 0.28 |
| LLM local | Ollama + Qwen2.5 7B (configurable) | Ollama 0.x |
| Modelo de pronóstico | MLP (PyTorch en Colab, inferencia con NumPy) | NumPy 2.3+ |
| Base de datos | SQLite | incluida en Python |
| Datos de mercado | API pública spot v3 de MEXC | — |
| Pruebas | pytest | 8.3 |
| Integración continua | GitHub Actions | — |

## Arquitectura

```mermaid
flowchart LR
    UI["Panel<br/>Vue + Vite + TS"] -- "REST + X-API-Key" --> API["Backend FastAPI<br/>127.0.0.1:8000"]
    API --> AG["Ciclo del agente<br/>(vivo o replay)"]
    AG -- "GET /api/v3/klines (público)" --> MEXC[("MEXC API")]
    AG --> IND["Indicadores<br/>RSI · MACD · BB · ATR · VWAP"]
    AG --> MLP["MLP<br/>pronóstico t+1"]
    IND --> SEN["Señal técnica<br/>(propone)"]
    MLP --> SEN
    SEN -- "solo datos de mercado" --> LLM["Ollama local<br/>confirma o veta"]
    LLM --> RISK["Riesgo<br/>SL/TP · tamaño · kill switch"]
    RISK --> PAPER["Simulador Paper"]
    PAPER -- "POST /api/v3/order/test (firmado)" --> MEXC
    PAPER -- "sendMessage" --> TG["Telegram"]
    AG --> DB[("SQLite<br/>+ bitácora encadenada")]
    DB --> CMP["Comparación, líneas base<br/>y métricas"]
```

**Ciclo diario** (una sola decisión por vela, todas las fechas en UTC):
1. Lee las velas diarias de MEXC y separa las cerradas de la vela en curso. Rechaza el dato si la última vela cerrada tiene más de `ANTIGUEDAD_MAX_H` horas.
2. Calcula las variables del MLP (20 rendimientos, SMA 20, volatilidad 20) y los indicadores RSI(14), MACD(12,26,9), Bollinger(20, 2σ), ATR(14) y VWAP(20).
3. El MLP estima el rendimiento del día siguiente.
4. Con posición abierta revisa primero las salidas deterministas: stop-loss, take-profit y tiempo máximo. Si alguna se cumple, vende sin consultar al LLM.
5. La señal técnica propone COMPRAR, VENDER o MANTENER (ver "Estrategia").
6. El LLM local recibe la señal y los datos y responde en JSON: `accion`, `simbolo`, `fecha_vela`, `confianza` (0 a 1) y `justificacion`. Solo puede confirmar la señal o vetarla.
7. Se valida la respuesta. Si falla, o si la confianza es menor que `CONFIANZA_MIN`, se mantiene sin operar.
8. Riesgo tiene la última palabra: tamaño por riesgo, tope de posición, pérdida diaria y kill switch.
9. Se ejecuta en Paper a la apertura de la vela siguiente, con deslizamiento y comisión, se valida en MEXC con `order/test` y se avisa por Telegram.
10. Se guarda todo en SQLite con su origen (`vivo` o `replay`) y en la bitácora encadenada con SHA-256.

## Estrategia (v0.5)

**Tesis.** El MLP del avance 2 tuvo un MSE apenas menor que el pronóstico cero, así que por sí solo no basta para operar. La tesis es que un pronóstico positivo tiene más probabilidad de acertar cuando el impulso no está agotado (RSI < 70). Por eso el modelo propone, los indicadores filtran, el LLM revisa el contexto y el riesgo limita la pérdida de cada operación.

**Solo largo (long-only).** Es spot sin apalancamiento: compra BTC con USDT y luego lo vende. No hay ventas en corto.

**Jerarquía de decisión y vetos:**

| Paso | Quién | Regla |
|---|---|---|
| 1 | Señal técnica | COMPRAR si pronóstico > `UMBRAL_MODELO` y RSI < `RSI_SOBRECOMPRA`. Con posición, VENDER si pronóstico < 0 y el histograma MACD < 0. |
| 2 | LLM | Confirma la misma acción con confianza ≥ `CONFIANZA_MIN`, o veta (MANTENER). No puede inventar una operación que la señal no propuso. |
| 3 | Riesgo | Veto final: kill switch, pérdida diaria, saldo, mínimo de MEXC. |

**Salidas** (prioridad SL > TP > tiempo > señal contraria):
- Stop-loss = entrada − `SL_ATR` × ATR; take-profit = entrada + `TP_ATR` × ATR.
- Si la vela toca ambos niveles se asume el stop (supuesto conservador).
- Salida por tiempo a los `MAX_DIAS` días.

**Tamaño de posición.** Se arriesga `RIESGO_OPERACION` (1 %) del patrimonio por operación: fracción = riesgo / distancia al stop, con tope de `TOPE_POSICION` (50 %). Con `KELLY_MIN_OPS` operaciones cerradas o más, se usa ½ Kelly con el límite inferior del intervalo de Wilson del win rate, si es menor.

**Kill switch.** Bloquea las compras si el drawdown llega a `DRAWDOWN_MAX` (15 %) o hay `RACHA_MAX` (3) pérdidas seguidas. No se desbloquea solo: hay que presionar **Rearmar** en el panel. **Activar kill switch** bloquea a mano.

**Reentrenamiento.** El MLP no se reentrena dentro del bot. Se reentrena en Colab cuando su MSE en las últimas 60 velas de MEXC (pestaña "Validación del modelo") sea peor que el del pronóstico cero, o cada 3 meses, y se reemplaza `models/modelo_mlp.json`.

**Prompt versionado.** El prompt lleva versión (`PROMPT_VERSION`, se guarda en cada decisión), temperatura 0 y semilla fija para que sea reproducible.

**Bitácora a prueba de cambios.** Cada decisión y orden se encadena con SHA-256 al registro anterior. `GET /api/bitacora/verificar` (botón **Verificar** en el panel) recalcula la cadena y avisa si algún registro se modificó.

**Comparación con líneas base.** El agente se compara contra comprar y mantener, la señal técnica sin LLM, un cruce de medias SMA10/SMA30 y 1000 simulaciones de operar al azar (con p-valor). Cada fila muestra win rate con IC 95 % (Wilson), expectativa, profit factor, RR, Sharpe y drawdown.

**Gráficas.** El panel tiene la gráfica de velas (Bollinger, compras ▲, ventas ▼, líneas de SL/entrada/TP y RSI) y la gráfica de líneas del precio y el patrimonio.

## Avisos por Telegram (v0.4)

Cuando el agente decide **COMPRAR** o **VENDER** con una vela en vivo, te manda un mensaje por Telegram con:
- la recomendación (comprar o vender),
- el **monto a invertir** en USDT y la **cantidad de BTC**, al precio de ejecución,
- el pronóstico del MLP para el día siguiente y la justificación del LLM,
- el patrimonio simulado.

Si pones `TELEGRAM_CAPITAL_REF_USDT` (por ejemplo `1000`), el aviso también dice cuánto invertir con ese capital, en la misma proporción que usa el bot. Los ciclos de replay no mandan avisos.

**Configurarlo (5 minutos):**
1. En Telegram abre **@BotFather**, manda `/newbot`, elige un nombre y copia el **token**.
2. Pégalo en `.env` como `TELEGRAM_BOT_TOKEN=...`.
3. Abre tu bot nuevo en Telegram y escríbele `hola`.
4. Corre `python -m app.telegram` desde `backend/`: imprime tu `TELEGRAM_CHAT_ID`. Pégalo en `.env`.
5. Reinicia el backend y presiona **Enviar mensaje de prueba** en la tarjeta "Avisos por Telegram" del panel.

El token vive solo en `.env`. No llega al LLM ni a la base de datos, y el panel solo muestra el chat enmascarado. Si Telegram no responde, el error queda en la tabla de errores y el ciclo sigue igual.

## Conexión con la cuenta de MEXC (v0.3)

El bot se conecta a tu cuenta **spot** de MEXC con tu API key:
- **Lee tu saldo y permisos** (`GET /api/v3/account`) y los muestra en el panel.
- **Cada compra o venta del bot se manda a `POST /api/v3/order/test`.** MEXC "crea y valida una orden nueva, pero no la manda al motor de ejecución" ([documentación Spot V3](https://mexcdevelop.github.io/apidocs/spot_v3_en/)). La orden pasa por las reglas reales del exchange (firma, permisos, símbolo, tamaño), pero no se mueve dinero. El resultado (aceptada o rechazada, con el motivo de MEXC) queda en la orden.
- **La posición y el patrimonio se llevan en el simulador Paper**, porque las órdenes de prueba no cambian saldos.

**Por qué spot y no futuros:** la demo de futuros de MEXC es solo una función del navegador y no tiene API. MEXC indica que su API se conecta al entorno real y no ofrece sandbox. La validación de órdenes de spot es la forma oficial de probar con la cuenta sin operar dinero real.

**Seguridad:**
- `MEXC_API_KEY` y `MEXC_API_SECRET` viven solo en `.env`.
- Nunca llegan al LLM, al navegador (el panel muestra la clave enmascarada) ni a la base de datos.
- El código no tiene ninguna llamada a `/api/v3/order` (orden real), y una prueba automática lo verifica.
- Crea la key **sin permiso de retiros**.

## Novedades de la v0.2

### Modo replay (evidencia de 20+ ciclos)

Recorre velas diarias históricas de MEXC con **exactamente el mismo ciclo**: el mismo MLP, el mismo LLM, el mismo riesgo y el mismo Paper.
- Cada ciclo corresponde a una vela diaria, así que la frecuencia de decisión no se acelera.
- Todo queda marcado como `replay` y no se mezcla con la operación en vivo.

```bash
cd backend
python -m app.replay --desde 2026-09-01 --ciclos 25     # requiere Ollama corriendo
```

Al terminar escribe `docs/comparacion_replay.md`. En el panel, el botón **Replay histórico** muestra esa evidencia.

### Comparación del protocolo

Compara en el mismo periodo, con el mismo costo, el mismo deslizamiento y el mismo precio de ejecución:
- **Comprar y mantener.**
- **Modelo sin LLM:** comprado si el pronóstico supera `UMBRAL_MODELO`.
- **Agente con LLM.**

Reporta rendimiento neto (con liquidación final), máximo drawdown, operaciones, Win Rate, latencia media del LLM y acciones rechazadas. Está disponible en el panel, en `GET /api/comparacion?origen=vivo|replay` y en el archivo generado por el replay.

### Panel con gráfica, métricas y exportación

- **Gráfica de precio:** muestra las compras (▲) y ventas (▼) en la vela en que se ejecutaron.
- **Evidencia:**
  - Ciclos válidos contra la meta de 20.
  - Latencia media y máxima del LLM.
  - Porcentaje de propuestas rechazadas.
  - Operaciones y errores.
- **Exportación:** botones para descargar en CSV las decisiones, órdenes, patrimonio y errores, como evidencia para el informe.

### Validación del modelo con datos de MEXC

El MLP se entrenó con BTC-USD de Yahoo Finance. Este comando mide su error con los precios reales de BTCUSDT en MEXC y lo compara con el pronóstico cero:

```bash
cd backend && python -m app.validar        # genera docs/validacion_mexc.md
```

### Evidencia automática (v0.2.1)

- `python -m app.diagnostico` → `docs/entorno_llm.md`. Registra hardware, versión de Ollama, modelo y tiempo de respuesta de una propuesta de prueba: demuestra que el LLM es local.
- `python -m app.provocar todos` → `docs/errores/`. Provoca los 9 errores del protocolo contra MEXC y Ollama reales; cada uno usa una base de datos temporal propia.
- `python -m app.informe` → `docs/informe.md`. Arma el informe con las cifras reales de la base de datos y de la evidencia.
- `python -m app.evidencia` corre todo lo anterior, además de las pruebas, la validación y el replay, en un solo paso.

### Integración continua

En cada `push`, GitHub Actions corre las pruebas del backend y compila la interfaz: [.github/workflows/ci.yml](.github/workflows/ci.yml).

## Seguridad

- **No se pasa ninguna API a la IA.** El prompt se arma solo con datos de mercado, el pronóstico y el estado de la cartera, a partir de una lista cerrada de campos. Claves, rutas y variables de entorno nunca llegan al LLM, y una prueba automática lo verifica.
- **Solo LLM local.** El backend no arranca si `OLLAMA_URL` no apunta a `localhost` o `127.0.0.1`.
- **Sin órdenes reales.** Con claves de MEXC solo se leen saldos y se validan órdenes en `/api/v3/order/test`. `MODO` distinto de `PAPER` detiene el arranque.
- **Secretos fuera del repositorio.** `BOT_API_KEY` vive solo en `.env`, que está en `.gitignore`. La interfaz pide la clave al entrar y la guarda únicamente en la pestaña abierta.
- **Token de Telegram protegido.** `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` viven solo en `.env`; no llegan al LLM, al navegador ni a la base de datos (verificado con pruebas).
- **API protegida.** Todas las rutas, salvo `/api/salud`, exigen el encabezado `X-API-Key`. El backend escucha solo en `127.0.0.1`.

## Controles de riesgo (en `.env`)

| Variable | Valor por defecto | Qué controla |
|---|---|---|
| `CAPITAL_INICIAL` | 50000 | USDT simulados al inicio |
| `EXPOSICION_MAX` | 1.0 | Fracción máxima del efectivo por compra (≤ 1: sin apalancamiento) |
| `PERDIDA_DIARIA_MAX` | 0.05 | Si el patrimonio cae 5 % en el día, se bloquean las compras |
| `ANTIGUEDAD_MAX_H` | 26 | Edad máxima de la última vela cerrada |
| `COSTO` | 0.001 | Comisión por operación (0.1 %) |
| `DESLIZAMIENTO` | 0.0005 | Compra 0.05 % más cara y venta 0.05 % más barata |
| `UMBRAL_MODELO` | 0.0 | Pronóstico mínimo para que la señal técnica proponga comprar |
| `RSI_SOBRECOMPRA` | 70 | No se compra con RSI igual o mayor |
| `CONFIANZA_MIN` | 0.6 | Confianza mínima del LLM para confirmar |
| `SL_ATR` / `TP_ATR` | 2.0 / 3.0 | Stop-loss y take-profit en múltiplos de ATR(14) |
| `MAX_DIAS` | 10 | Días máximos con la posición abierta |
| `RIESGO_OPERACION` | 0.01 | Fracción del patrimonio que se arriesga por operación |
| `TOPE_POSICION` | 0.5 | Fracción máxima del patrimonio en una posición |
| `KELLY_MIN_OPS` / `KELLY_FRACCION` | 30 / 0.5 | Operaciones para activar Kelly y fracción usada |
| `DRAWDOWN_MAX` | 0.15 | Kill switch por drawdown |
| `RACHA_MAX` | 3 | Kill switch por pérdidas seguidas |

También se aplican siempre estas reglas:
- No hay ventas en corto.
- No se compra si ya hay una posición abierta.
- La cantidad se redondea hacia abajo a la precisión del par.
- Se respeta el monto mínimo de orden de MEXC.

## Requisitos

- Python 3.11 o superior
- Node.js 20 o superior
- [Ollama](https://ollama.com) instalado en la misma computadora

## Instalación y uso

```bash
# 1. LLM local
ollama pull qwen2.5:7b
ollama serve                     # escucha en 127.0.0.1:11434

# 2. Configuración
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"   # pega el resultado en BOT_API_KEY

# 3. Backend
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000

# 4. Interfaz (en otra terminal)
cd frontend
npm install
npm run dev                      # abre http://127.0.0.1:5173
```

En la interfaz, escribe tu `BOT_API_KEY` y presiona **Iniciar**. **Revisar vela ahora** fuerza la revisión de la última vela; si ya se procesó, no hace nada. **Pausar** deja de revisar y **Detener** termina el ciclo.

**Modelo:** coloca `models/modelo_mlp.json` exportado desde Colab (ver [models/README.md](models/README.md)). Sin ese archivo, el bot usa el pronóstico cero y lo indica en la interfaz.

## API

Documentación interactiva en `http://127.0.0.1:8000/docs`.

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/salud` | Versión y modo (sin clave) |
| GET | `/api/estado` | Estado del bot, modelo, cartera, patrimonio, riesgo y último ciclo |
| POST | `/api/control/{iniciar\|pausar\|detener\|rearmar\|bloquear}` | Control del bot y del kill switch |
| POST | `/api/ciclo` | Revisa la vela ahora |
| GET | `/api/llm` | Versión de Ollama y disponibilidad del modelo |
| GET | `/api/mexc` | Conexión con la cuenta spot de MEXC (clave enmascarada) |
| GET | `/api/telegram` | Estado de los avisos por Telegram (chat enmascarado) |
| POST | `/api/telegram/prueba` | Manda un mensaje de prueba a Telegram |
| GET | `/api/metricas?origen=` | Ciclos, latencia, rechazos, operaciones y errores |
| GET | `/api/comparacion?origen=` | Agente vs. líneas base, con métricas e IC |
| GET | `/api/grafica?origen=` | Velas, órdenes, indicadores y niveles SL/TP |
| GET | `/api/bitacora/verificar?origen=` | Verifica la cadena SHA-256 de la bitácora |
| GET | `/api/exportar/{decisiones\|ordenes\|patrimonio\|errores\|bitacora}?origen=` | Descarga en CSV |
| GET | `/api/decisiones`, `/api/ordenes`, `/api/errores`, `/api/patrimonio` | Historial (`origen=vivo` o `replay`) |

## Pruebas

```bash
cd backend
python -m pytest -q
```

Son 83 pruebas. Entre ellas están los 9 errores provocados que pide el protocolo:
- API de MEXC sin respuesta o con límite de solicitudes
- Dato atrasado
- Ollama detenido
- JSON inválido del LLM
- Clave incorrecta
- Saldo insuficiente
- Evento duplicado
- Reinicio del backend sin duplicar operaciones
- Botón de detener

También cubren los indicadores contra valores de referencia (StockCharts y pandas), SL/TP, tamaño de posición, kill switch, bitácora, la comparación calculada a mano, la separación entre replay y vivo, las métricas, la exportación, la validación, el diagnóstico, el informe y los 9 escenarios de `app.provocar`.

Para provocar los errores contra MEXC y Ollama reales y guardar la evidencia: `python -m app.provocar todos`.

## Estructura

```
├── .github/workflows/ci.yml   # pruebas y build en cada push
├── backend/
│   ├── app/
│   │   ├── main.py         # API FastAPI
│   │   ├── agente.py       # ciclo del agente y control (iniciar/pausar/detener)
│   │   ├── replay.py       # modo replay sobre velas históricas
│   │   ├── comparacion.py  # comparación del protocolo
│   │   ├── validar.py      # validación del MLP con datos de MEXC
│   │   ├── diagnostico.py  # evidencia del LLM local (hardware, versión, latencia)
│   │   ├── provocar.py     # los 9 errores provocados con evidencia
│   │   ├── informe.py      # informe con cifras reales
│   │   ├── evidencia.py    # corre toda la evidencia en orden
│   │   ├── mexc.py         # datos públicos de MEXC
│   │   ├── mexc_cuenta.py  # cuenta spot: saldo y órdenes de prueba firmadas
│   │   ├── telegram.py     # avisos de compra y venta por Telegram (y ayuda para obtener el chat_id)
│   │   ├── modelo.py       # variables y MLP (NumPy)
│   │   ├── llm.py          # Ollama local + validación de la propuesta
│   │   ├── paper.py        # simulador Paper y riesgo
│   │   ├── db.py           # SQLite (con origen vivo/replay) y exportación CSV
│   │   └── config.py       # configuración desde .env
│   ├── tests/
│   └── requirements.txt
├── frontend/               # Vue 3 + Vite + TypeScript
├── models/                 # modelo_mlp.json versionado
├── scripts/                # instalar, iniciar y evidencia (Windows y Mac/Linux) + exportación desde Colab
├── docs/                   # guía de ejecución, evidencia generada e informe
├── .env.example
├── CHANGELOG.md
└── LICENSE
```

## Decisiones de diseño

- **Mercado:** MEXC spot BTC/USDT, porque el modelo de la práctica pronostica rendimientos diarios de BTC. Polymarket se consideró como alternativa, pero opera mercados de predicción sobre eventos, no el precio de un activo como el que pronostica el MLP.
- **Interfaz:** Vue + Vite + TypeScript, según la recomendación del profesor.
- **Replay:** se guarda en la misma base de datos, separado por la columna `origen`, para comparar ambos con las mismas consultas.
- **Base de datos nueva en v0.2** (`data/bot_v2.sqlite`), porque cambió el esquema (columna `origen`).

## Próximos pasos

- [ ] Exportar el MLP del avance 2 desde Colab y versionar `models/modelo_mlp.json`.
- [ ] Correr `scripts\windows\3_evidencia.ps1` y subir la carpeta `docs/` generada.
- [ ] Agregar capturas del panel en `docs/capturas/` y escribir las conclusiones del informe.
- [ ] Agregar un proxy con autenticación delante de Ollama.

## Autora

Lyzzet Valenzuela Cabello. Ingeniería en Inteligencia Artificial, Universidad Iberoamericana León.

## Licencia

[MIT](LICENSE)
