"""Genera docs/informe.md con las cifras reales de la base de datos y de la evidencia en docs/.

Uso (desde backend/), después de correr el replay, la validación y el diagnóstico:
    python -m app.informe
Si docs/informe.md ya tiene tus conclusiones, se conservan.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .comparacion import N_AZAR, comparar_bd
from .config import RAIZ, cargar
from .db import BD
from .llm import PROMPT_VERSION
from .metricas import acierto_equilibrio_teorico
from .modelo import cargar_predictor

ERRORES = [  # (captura esperada, palabras para reconocer otra captura, error provocado, comportamiento esperado)
    ("01_mexc_sin_respuesta.png", ("mexc_sin",), "API de MEXC sin respuesta o con límite de solicitudes",
     "el ciclo se omite y se registra el error; no se opera con datos incompletos"),
    ("02_dato_atrasado.png", ("atrasado",), "Dato atrasado", "la vela con más de ANTIGUEDAD_MAX_H horas se rechaza"),
    ("03_ollama_detenido.png", ("ollama",), "Ollama detenido", "se registra el error y la acción final es MANTENER"),
    ("04_json_invalido.png", ("json",), "JSON inválido del LLM", "la propuesta se rechaza por la validación y no se opera"),
    ("05_clave_incorrecta.png", ("clave",), "Clave incorrecta", "la API responde 401 y el intento queda en errores"),
    ("06_saldo_insuficiente.png", ("saldo",), "Saldo insuficiente", "la orden se rechaza por monto mínimo o falta de efectivo"),
    ("07_evento_duplicado.png", ("duplicado",), "Evento duplicado", "la misma vela no se decide dos veces"),
    ("08_reinicio_backend.png", ("reinicio",), "Reinicio del backend", "la cartera se recupera desde SQLite sin duplicar operaciones"),
    ("09_boton_detener.png", ("detener",), "Botón de detener", "el ciclo se detiene y no se toman más decisiones"),
]

# Resultados del avance 2 (Colab, VA, media de 3 semillas para las redes). Justifican el modelo del bot.
MODELOS_AVANCE2 = [("Pronóstico cero", 0.025113, "—"), ("Regresión lineal (ML clásico)", 0.025192, "segundos"),
                   ("MLP16 (DL)", 0.025082, "~3 s en T4"), ("LSTM32 (DL)", 0.024981, "~4 s en T4")]

PLANTILLA_CONCLUSIONES = "_[Escribe aquí 3–5 líneas con tu interpretación de los resultados y qué cambiarías en una siguiente versión.]_"


def _pct(v) -> str:
    return "—" if v is None else f"{v:.2%}"


def _num(v, n=2) -> str:
    return "—" if v is None else ("∞" if v == float("inf") else f"{v:.{n}f}")


def _tabla_comparacion(res: dict) -> str:
    if not res["ciclos"]:
        return "_Todavía no hay ciclos para comparar._\n"
    filas = ["| Estrategia | Rendimiento neto | Máx. drawdown | Operaciones | Win rate (IC 95 %) | Expectativa | "
             "Profit factor | Sharpe |", "|---|---|---|---|---|---|---|---|"]
    for f in res["estrategias"]:
        ic = f.get("win_rate_ic95")
        wr = _pct(f.get("win_rate")) + (f" ({ic[0]:.0%}–{ic[1]:.0%})" if ic else "")
        rend = _pct(f["rendimiento_neto"]) + (f" (p5 {_pct(f['percentil_5'])}, p95 {_pct(f['percentil_95'])})"
                                              if "percentil_5" in f else "")
        ops = f.get("operaciones")
        filas.append(f"| {f['estrategia']} | {rend} | {_pct(f.get('max_drawdown'))} | {'—' if ops is None else ops} | "
                     f"{wr} | {_pct(f.get('expectativa'))} | {_num(f.get('profit_factor'))} | {_num(f.get('sharpe'))} |")
    return "\n".join(filas) + "\n"


def _fila(res: dict, prefijo: str) -> dict | None:
    return next((f for f in res["estrategias"] if f["estrategia"].startswith(prefijo)), None)


def _lectura(res: dict) -> str:
    if not res["ciclos"]:
        return ""
    ag = res["estrategias"][0]
    bh, sl = _fila(res, "Comprar y mantener"), _fila(res, "Señal técnica sin LLM")
    frases = [f"En {res['ciclos']} ciclos ({res['periodo'][0]} a {res['periodo'][1]}) el agente obtuvo "
              f"{_pct(ag['rendimiento_neto'])} contra {_pct(bh['rendimiento_neto'])} de comprar y mantener "
              f"y {_pct(sl['rendimiento_neto'])} de la señal técnica sin LLM."]
    frases.append("Superó a comprar y mantener." if ag["rendimiento_neto"] > bh["rendimiento_neto"]
                  else "No superó a comprar y mantener en este periodo.")
    frases.append(f"Contra el azar: valor p = {res['p_valor_azar']:.1%} ("
                  + ("la diferencia no se explica por suerte)." if res["p_valor_azar"] < 0.05
                     else "con este número de ciclos la diferencia se puede explicar por suerte)."))
    if ag.get("max_drawdown") is not None and bh.get("max_drawdown") is not None and ag["max_drawdown"] > bh["max_drawdown"]:
        frases.append(f"El agente tuvo una caída máxima menor ({_pct(ag['max_drawdown'])} vs. {_pct(bh['max_drawdown'])}), "
                      "por el SL y el tamaño de posición.")
    if ag.get("latencia_media_s") is not None:
        frases.append(f"Latencia media del LLM: {ag['latencia_media_s']:.1f} s; decisiones no aprobadas: {ag['rechazadas']}.")
    if res.get("diferencia_backtest_paper") is not None:
        frases.append(f"Consistencia backtest ↔ paper: diferencia de {res['diferencia_backtest_paper']:+.2%} del capital.")
    return " ".join(frases) + "\n"


def _resumen_md(ruta: Path, patron: str) -> str | None:
    if not ruta.exists():
        return None
    m = re.search(patron, ruta.read_text(encoding="utf-8"))
    return m.group(1).strip().rstrip(".") if m else "ver archivo"


def _conclusiones_previas(docs: Path) -> str:
    ruta = docs / "informe.md"
    if not ruta.exists():
        return PLANTILLA_CONCLUSIONES
    m = re.search(r"## \d+\. Conclusiones\n(.*?)\n\n_Informe generado", ruta.read_text(encoding="utf-8"), re.S)
    texto = m.group(1).strip() if m else ""
    return texto if texto and not texto.startswith("_[") else PLANTILLA_CONCLUSIONES


def _atr_medio(bd: BD, origen: str) -> float | None:
    vals = []
    for d in bd.decisiones_cronologicas(origen):
        try:
            v = json.loads(d["variables"] or "{}").get("indicadores", {}).get("atr14_pct")
        except ValueError:
            v = None
        if v:
            vals.append(v)
    return sum(vals) / len(vals) if vals else None


def generar(cfg, bd: BD, docs: Path) -> str:
    pred = cargar_predictor(cfg.modelo_path)
    m_vivo, m_rep = bd.metricas("vivo"), bd.metricas("replay")
    origen = "replay" if m_rep["ciclos"] >= m_vivo["ciclos"] else "vivo"
    res = comparar_bd(bd, cfg, origen)
    validacion = _resumen_md(docs / "validacion_mexc.md", r"Cambio de RMSE frente al pronóstico cero: ([^\n]+)")
    entorno = _resumen_md(docs / "entorno_llm.md", r"\| Tiempo de respuesta \(propuesta de prueba\) \| ([^|]+) \|")
    pruebas = _resumen_md(docs / "pruebas_automaticas.txt", r"=+ (\d+ passed[^=]*) =+")
    capturas, carpeta_err = docs / "capturas", docs / "errores"
    archivos_cap = sorted(p.name for p in capturas.iterdir()) if capturas.exists() else []

    def evidencia(i: int, archivo: str, claves: tuple) -> str:
        partes = []
        md = next(iter(sorted(carpeta_err.glob(f"{i:02d}_*.md"))), None) if carpeta_err.exists() else None
        if md is not None:
            partes.append(("✔ " if "✔" in md.read_text(encoding="utf-8") else "✘ ") + f"errores/{md.name}")
        cap = archivo if archivo in archivos_cap else next((a for a in archivos_cap if any(k in a.lower() for k in claves)), None)
        if cap:
            partes.append(f"captura {cap}")
        return " · ".join(partes) or "pendiente"

    filas_err = "\n".join(f"| {i} | {nombre} | {esperado} | {evidencia(i, archivo, claves)} |"
                          for i, (archivo, claves, nombre, esperado) in enumerate(ERRORES, 1))
    meta = pred.meta or {}
    atr = _atr_medio(bd, origen)
    costo_iv = 2 * (cfg.costo + cfg.deslizamiento)
    equilibrio = acierto_equilibrio_teorico(cfg.sl_atr, cfg.tp_atr, atr, costo_iv) if atr else None
    bit_v, bit_r = bd.verificar_bitacora("vivo"), bd.verificar_bitacora("replay")
    tabla_modelos = "\n".join(f"| {n} | {r:.6f} | {100 * (1 - r / MODELOS_AVANCE2[0][1]):+.2f} % | {t} |" for n, r, t in MODELOS_AVANCE2)
    ag = res["estrategias"][0] if res["ciclos"] else {}
    return f"""# Informe del agente de trading {cfg.simbolo} · v{__version__}

**Autora:** Lyzzet Valenzuela Cabello · **Materia:** Deep Learning para Finanzas · **Fecha:** {datetime.now(timezone.utc):%Y-%m-%d}

## 1. Objetivo
Construir un agente que decida una vez al día sobre {cfg.simbolo} en MEXC combinando el pronóstico de una red neuronal (práctica, caps. 7–10), indicadores técnicos probados y un LLM ejecutado localmente, bajo controles de riesgo deterministas y en modo Paper. El objetivo del modelo (rendimiento del día siguiente) está ligado a la regla de trading: solo se propone comprar si el rendimiento esperado supera el umbral.

## 2. Arquitectura y jerarquía de decisión
Interfaz Vue + Vite + TypeScript → API REST FastAPI protegida con clave → ciclo del agente → SQLite + bitácora con hash encadenado. El navegador nunca habla con MEXC ni con Ollama; el backend es el único que llama a MEXC (datos públicos y órdenes de prueba firmadas) y a Ollama en `127.0.0.1`.

1. **Señal técnica determinista** (MLP + RSI + MACD) propone COMPRAR, VENDER o MANTENER.
2. **LLM local** solo **confirma o veta**, con confianza 0–1 (mínimo {cfg.confianza_min:.2f}) y temperatura 0. No puede proponer otra acción ni tocar tamaños o límites.
3. **Riesgo determinista** tiene veto final: SL/TP, tamaño, pérdida diaria, kill switch. Las salidas por SL, TP o tiempo no consultan al LLM.

## 3. Estrategia
- **Tesis:** seguimiento de tendencia de corto plazo, solo long. Funciona en regímenes con tendencia; en mercados laterales el pronóstico oscila cerca de cero y los costos pesan, por eso el SL/TP con ATR y el tiempo máximo cortan las operaciones que no avanzan.
- **Entrada:** pronóstico del MLP > {cfg.umbral_modelo:.2%} y RSI(14) < {cfg.rsi_sobrecompra:.0f}, confirmada por el LLM. Orden a mercado en la apertura de la vela siguiente (decisión diaria; una orden límite podría no llenarse y dejar la señal sin ejecutar).
- **Salidas (en este orden de prioridad):** 1) Stop Loss = entrada − {cfg.sl_atr:g}·ATR14, 2) Take Profit = entrada + {cfg.tp_atr:g}·ATR14 (RR bruto {cfg.tp_atr / cfg.sl_atr:.1f}), 3) tiempo máximo de {cfg.max_dias} días, 4) señal contraria (pronóstico < 0 y MACD hist < 0). Si una vela toca SL y TP se asume el SL.
- **Solo long:** en MEXC spot no hay ventas en corto sin margen y no se usa la API de futuros (indicación del profesor). VENDER solo cierra posiciones.
- **Zona horaria:** velas diarias UTC (cierre 00:00 UTC = 18:00 en León). Solo se decide con velas cerradas; una vela con más de {cfg.antiguedad_max_h:.0f} h se rechaza y no se rellenan huecos.

## 4. Modelo de pronóstico
- Modelo del bot: **{pred.nombre}**{f" (RMSE de VA en Colab: {meta['rmse_va']:.6f})" if 'rmse_va' in meta else ""}. Entradas: 20 rendimientos diarios pasados; escalador ajustado solo con TR.
- Comparación del avance 2 (validación):

| Modelo | RMSE VA | Mejora vs. cero | Costo de entrenamiento |
|---|---|---|---|
{tabla_modelos}

  La LSTM fue la mejor en VA, pero la diferencia con el MLP16 es de 0.4 % del RMSE y el MLP16 se ejecuta en el backend con NumPy (sin PyTorch ni GPU). Por costo y simplicidad se usa el MLP16; la regresión lineal no mejoró al pronóstico cero.
- Validación con precios de MEXC: {validacion or "pendiente (ejecuta `python -m app.validar`)"}.
- Validación temporal: TR/VA/TE en orden cronológico (avance 1) y ventanas crecientes (avance 3). **Reentrenamiento:** cada 30 días o si el RMSE de los últimos 30 días con datos de MEXC supera en 10 % al del pronóstico cero.

## 5. Indicadores técnicos
RSI de Wilder (14), MACD (12-26-9), Bandas de Bollinger (20, 2σ), ATR de Wilder (14) y VWAP de 20 días, calculados solo con velas cerradas y **probados contra referencias** (tabla de StockCharts para el RSI y pandas para MACD, Bollinger y ATR) en `tests/test_indicadores.py`. RSI filtra sobrecompra, MACD confirma la señal contraria, ATR fija SL/TP y tamaño, Bollinger y VWAP se envían al LLM como contexto.

## 6. LLM local
- Ollama en `{cfg.ollama_url}`, modelo `{cfg.ollama_modelo}`, temperatura 0. Tiempo de respuesta de prueba: {entorno or "pendiente (ejecuta `python -m app.diagnostico`)"}.
- Prompt versionado (`{PROMPT_VERSION}`), guardado con cada decisión. Solo recibe campos de una lista cerrada (datos de mercado, indicadores, cartera); ninguna clave llega al LLM (prueba automática).
- Respuesta en JSON validado (acción, símbolo, vela, confianza 0–1, justificación) y filtro de instrucciones peligrosas en la entrada y la salida. Si Ollama falla o responde mal, no se opera.

## 7. Riesgo y tamaño de posición
Capital {cfg.capital_inicial:,.0f} USDT, costo {_pct(cfg.costo)} y deslizamiento {_pct(cfg.deslizamiento)} por lado, sin apalancamiento.
- **Tamaño:** riesgo fijo de {cfg.riesgo_operacion:.0%} del patrimonio hasta el SL, con tope de {cfg.tope_posicion:.0%} del patrimonio. Con ≥ {cfg.kelly_min_ops} operaciones cerradas se usa Kelly fraccional ({cfg.kelly_fraccion:.0%}) sobre la cota inferior de Wilson del acierto.
- **Límites:** pérdida diaria máxima {_pct(cfg.perdida_diaria_max)}, kill switch con drawdown ≥ {cfg.drawdown_max:.0%} o {cfg.racha_max} pérdidas seguidas (se rearma a mano en el panel).
- **Acierto de equilibrio:** con SL {cfg.sl_atr:g}·ATR, TP {cfg.tp_atr:g}·ATR{f", ATR medio de {atr:.2%} del precio" if atr else ""} y costo de ida y vuelta {costo_iv:.2%}, el agente necesita acertar al menos **{_pct(equilibrio)}** de las operaciones para no perder.{f" Acierto observado: {_pct(ag.get('win_rate'))}." if ag.get('win_rate') is not None else ""}

## 8. Evidencia de ciclos
| Origen | Ciclos | Operaciones | No aprobadas | Sin propuesta válida | Latencia media | Errores |
|---|---|---|---|---|---|---|
| En vivo | {m_vivo['ciclos']} | {m_vivo['operaciones']} | {m_vivo['rechazadas'] or 0} | {m_vivo['sin_propuesta_valida'] or 0} | {'—' if m_vivo['latencia_media'] is None else f"{m_vivo['latencia_media']:.1f} s"} | {m_vivo['errores']} |
| Replay | {m_rep['ciclos']} | {m_rep['operaciones']} | {m_rep['rechazadas'] or 0} | {m_rep['sin_propuesta_valida'] or 0} | {'—' if m_rep['latencia_media'] is None else f"{m_rep['latencia_media']:.1f} s"} | {m_rep['errores']} |

{"Se alcanzan los 20 ciclos válidos." if max(m_vivo['ciclos'], m_rep['ciclos']) >= 20 else "**Aún no se alcanzan los 20 ciclos válidos.**"} Los ciclos de replay usan velas históricas de MEXC, una decisión por vela diaria, y están marcados como replay.

## 9. Comparación ({origen}, mismo periodo y mismos costos)
{_tabla_comparacion(res)}
{_lectura(res)}
La fila "al azar" es la media de {N_AZAR} simulaciones; el valor p es la fracción que igualó o superó al agente.

## 10. Errores provocados
| # | Error | Comportamiento esperado | Evidencia |
|---|---|---|---|
{filas_err}

Pruebas automáticas: {pruebas or "pendiente (ejecuta el script de evidencia)"}.

## 11. Bitácora inmutable
Cada decisión, orden y orden de prueba en MEXC se anota con un hash SHA-256 que depende del registro anterior; cambiar o borrar un registro rompe la cadena. Verificación al generar este informe: en vivo **{"íntegra" if bit_v["ok"] else "ROTA"}** ({bit_v["registros"]} registros), replay **{"íntegra" if bit_r["ok"] else "ROTA"}** ({bit_r["registros"]} registros). Exportable en CSV desde el panel.

## 12. Limitaciones
- El MLP se entrenó con BTC-USD de Yahoo Finance y opera con precios de MEXC; la sección 4 indica si su error se mantiene.
- Los rendimientos diarios de BTC tienen mucho ruido: un pronóstico cercano a cero es esperable y el resultado depende del periodo.
- El modelo da un rendimiento esperado, no una probabilidad calibrada; no se reporta Brier.
- El replay reproduce decisiones sobre velas pasadas; no sustituye semanas de operación en vivo. Modo Paper: sin profundidad de mercado real.

## 13. Conclusiones
{_conclusiones_previas(docs)}

_Informe generado el {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC con `python -m app.informe`._
"""


def main() -> None:
    cfg = cargar()
    docs = Path(RAIZ) / "docs"
    docs.mkdir(exist_ok=True)
    texto = generar(cfg, BD(cfg.db_path), docs)
    (docs / "informe.md").write_text(texto, encoding="utf-8")
    print(texto + f"\nGuardado en {docs / 'informe.md'}")


if __name__ == "__main__":
    main()
