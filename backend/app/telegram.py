"""Avisos por Telegram: cuando el agente decide COMPRAR o VENDER, manda un mensaje con la recomendación.

Usa la Bot API oficial (https://api.telegram.org/bot<token>/sendMessage). El token y el chat_id
viven solo en `.env`; no se envían al LLM, no se guardan en la base de datos y el panel solo ve el
chat_id enmascarado. Si Telegram falla, el error se registra y el ciclo del agente sigue igual.

Para saber tu chat_id (una sola vez), escríbele cualquier mensaje a tu bot y luego corre:
    python -m app.telegram
"""
from __future__ import annotations

import html
import logging
import sys

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)   # httpx registraría la URL, que incluye el token

API = "https://api.telegram.org"


class TelegramError(Exception):
    """Telegram rechazó el mensaje o no respondió."""


def enmascarar(valor: str) -> str:
    v = str(valor)
    return f"{v[:2]}…{v[-3:]}" if len(v) > 6 else "…"


class ClienteTelegram:
    def __init__(self, token: str, chat_id: str, timeout_s: float = 10.0, transport: httpx.BaseTransport | None = None):
        if not token or not chat_id:
            raise ValueError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
        self._token, self.chat_id = token, str(chat_id)
        self._http = httpx.Client(base_url=API, timeout=timeout_s, transport=transport)

    @property
    def chat_visible(self) -> str:
        return enmascarar(self.chat_id)

    def enviar(self, texto: str) -> None:
        try:
            r = self._http.post(f"/bot{self._token}/sendMessage",
                                json={"chat_id": self.chat_id, "text": texto, "parse_mode": "HTML",
                                      "disable_web_page_preview": True})
        except httpx.HTTPError as e:
            raise TelegramError(f"Telegram sin respuesta: {type(e).__name__}") from e
        try:
            datos = r.json()
        except ValueError:
            datos = {}
        if r.status_code >= 400 or not datos.get("ok", False):
            raise TelegramError(f"Telegram respondió {r.status_code}: {datos.get('description', 'sin detalle')}")


# ---------------- mensajes ----------------
def _usd(x: float) -> str:
    return f"{x:,.2f} USDT"


def mensaje_operacion(simbolo: str, fecha_vela: str, accion: str, precio: float, cantidad: float,
                      pronostico: float, justificacion: str | None, patrimonio: float, capital_inicial: float,
                      efectivo_antes: float, capital_ref: float = 0.0, *, stop: float | None = None,
                      objetivo: float | None = None, motivo: str | None = None, pnl: float | None = None) -> str:
    """Texto del aviso. `cantidad` está en la moneda base (BTC); el monto se calcula en USDT."""
    base = simbolo.replace("USDT", "")
    monto = cantidad * precio
    e = html.escape
    if accion == "COMPRAR":
        titulo = f"🟢 <b>Recomendación: COMPRAR {e(base)}</b>"
        fraccion = monto / efectivo_antes if efectivo_antes > 0 else 0.0
        lineas = [f"Monto a invertir: <b>{_usd(monto)}</b> ({fraccion:.0%} del efectivo disponible)",
                  f"Cantidad: <b>{cantidad:.6f} {e(base)}</b> a ~{_usd(precio)}"]
        if capital_ref > 0:
            lineas.append(f"Con tu capital de referencia ({_usd(capital_ref)}): invertir <b>{_usd(capital_ref * fraccion)}</b>")
        if stop and objetivo:
            lineas.append(f"Stop Loss: <b>{_usd(stop)}</b> · Take Profit: <b>{_usd(objetivo)}</b> "
                          f"(RR {(objetivo - precio) / (precio - stop):.1f})")
    else:
        titulo = f"🔴 <b>Recomendación: VENDER {e(base)}</b>"
        lineas = [f"Cantidad a vender: <b>{cantidad:.6f} {e(base)}</b> (toda la posición)",
                  f"Monto aproximado: <b>{_usd(monto)}</b> a ~{_usd(precio)}"]
        if pnl is not None:
            lineas.append(f"Resultado de la operación: <b>{pnl:+,.2f} USDT</b>")
    rend = patrimonio / capital_inicial - 1 if capital_inicial else 0.0
    cuerpo = [titulo, "",
              *lineas, "",
              f"Vela: {e(fecha_vela)} · Pronóstico MLP t+1: {pronostico:+.3%}",
              f"Motivo: {e(motivo)}" if motivo else "",
              f"LLM: <i>{e(justificacion or 'sin justificación')}</i>",
              f"Patrimonio simulado: {_usd(patrimonio)} ({rend:+.2%})", "",
              "Modo Paper: el bot no ejecuta órdenes reales. Revisa antes de operar; no es asesoría financiera."]
    return "\n".join(cuerpo)


def mensaje_mantener(simbolo: str, fecha_vela: str, pronostico: float, motivo: str) -> str:
    e = html.escape
    return (f"⚪ <b>{e(simbolo)}: MANTENER</b>\nVela {e(fecha_vela)} · pronóstico {pronostico:+.3%}\n"
            f"Motivo: <i>{e(motivo)}</i>")


# ---------------- ayuda para obtener el chat_id ----------------
def main() -> None:
    from .config import cargar_sin_validar
    cfg = cargar_sin_validar()
    if not cfg.telegram_token:
        sys.exit("Primero pega TELEGRAM_BOT_TOKEN en .env (te lo da @BotFather).")
    r = httpx.get(f"{API}/bot{cfg.telegram_token}/getUpdates", timeout=10).json()
    if not r.get("ok"):
        sys.exit(f"Telegram rechazó el token: {r.get('description')}")
    chats = {}
    for u in r.get("result", []):
        m = u.get("message") or u.get("channel_post") or {}
        if "chat" in m:
            c = m["chat"]
            chats[c["id"]] = c.get("username") or c.get("title") or c.get("first_name", "")
    if not chats:
        sys.exit("No hay mensajes todavía. Abre tu bot en Telegram, escríbele «hola» y vuelve a correr este comando.")
    for cid, nombre in chats.items():
        print(f"TELEGRAM_CHAT_ID={cid}    ({nombre})")
    print("\nCopia esa línea en tu .env y reinicia el backend.")


if __name__ == "__main__":
    main()
