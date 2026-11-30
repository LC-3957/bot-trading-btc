"""Avisos por Telegram: mensaje con acción y monto, errores que no rompen el ciclo y secretos protegidos."""
import json
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.telegram import ClienteTelegram, TelegramError, mensaje_operacion

from conftest import CLAVE, crear_agente, transporte_ollama

TOKEN, CHAT = "123456789:AAFakeTokenParaPruebas_abcdefghij", "987654321"


def telegram_falso(registro, estado=200, cuerpo=None):
    def h(req: httpx.Request):
        registro.append(req)
        return httpx.Response(estado, json=cuerpo if cuerpo is not None else {"ok": True, "result": {}})
    return httpx.MockTransport(h)


def cliente(registro, **kw):
    return ClienteTelegram(TOKEN, CHAT, transport=telegram_falso(registro, **kw))


def test_envia_al_chat_correcto():
    reg = []
    cliente(reg).enviar("hola")
    cuerpo = json.loads(reg[0].content)
    assert reg[0].url.path == f"/bot{TOKEN}/sendMessage" and cuerpo["chat_id"] == CHAT and cuerpo["text"] == "hola"


def test_error_de_telegram_se_reporta_sin_mostrar_el_token():
    with pytest.raises(TelegramError, match="chat not found") as e:
        cliente([], estado=400, cuerpo={"ok": False, "description": "Bad Request: chat not found"}).enviar("x")
    assert TOKEN not in str(e.value)


def test_mensaje_de_compra_incluye_monto_y_cantidad():
    m = mensaje_operacion("BTCUSDT", "2026-11-25", "COMPRAR", 60000.0, 0.5, 0.00345, "Pronóstico <positivo>",
                          49925.0, 50000.0, efectivo_antes=30000.0, capital_ref=1000.0)
    assert "COMPRAR BTC" in m and "30,000.00 USDT" in m and "0.500000 BTC" in m and "100% del efectivo" in m
    assert "invertir <b>1,000.00 USDT</b>" in m and "&lt;positivo&gt;" in m and "+0.345%" in m


def test_mensaje_de_venta():
    m = mensaje_operacion("BTCUSDT", "2026-11-30", "VENDER", 62000.0, 0.5, -0.002, "Pronóstico negativo",
                          51000.0, 50000.0, efectivo_antes=0.0)
    assert "VENDER BTC" in m and "0.500000 BTC" in m and "31,000.00 USDT" in m and "+2.00%" in m


def test_agente_avisa_cuando_compra(cfg):
    reg = []
    a = crear_agente(cfg)
    a.telegram = cliente(reg)
    r = a.ciclo()
    assert r["accion_final"] == "COMPRAR" and r["telegram"] == "enviado"
    texto = json.loads(reg[0].content)["text"]
    assert "COMPRAR BTC" in texto and "Monto a invertir" in texto


def test_no_avisa_en_mantener_salvo_que_se_pida(cfg, tmp_path):
    mantener = lambda fecha: json.dumps({"accion": "MANTENER", "simbolo": "BTCUSDT", "fecha_vela": fecha, "confianza": 0.9,
                                         "justificacion": "Sin señal clara."})
    reg = []
    a = crear_agente(cfg, ollama=transporte_ollama(contenido=mantener("2026-11-24")))
    a.telegram = cliente(reg)
    r = a.ciclo()
    if r["accion_final"] == "MANTENER":
        assert r["telegram"] is None and not reg
    reg2 = []
    cfg2 = replace(cfg, telegram_avisar_mantener=True, db_path=str(tmp_path / "otra.sqlite"))
    b = crear_agente(cfg2, ollama=transporte_ollama(caido=True))
    b.telegram = cliente(reg2)
    r2 = b.ciclo()
    assert r2["accion_final"] == "MANTENER" and r2["telegram"] == "enviado" and "MANTENER" in json.loads(reg2[0].content)["text"]


def test_falla_de_telegram_no_rompe_el_ciclo(cfg):
    a = crear_agente(cfg)
    a.telegram = ClienteTelegram(TOKEN, CHAT, transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("sin red"))))
    r = a.ciclo()
    assert r["accion_final"] == "COMPRAR" and a.cartera.posicion == 1 and r["telegram"].startswith("no enviado")
    errs = a.bd.errores()
    assert any(e["etapa"] == "telegram" for e in errs) and TOKEN not in json.dumps(errs)


def test_replay_no_manda_avisos(cfg):
    reg = []
    a = crear_agente(cfg)
    a.origen = "replay"
    a.telegram = cliente(reg)
    a.ciclo()
    assert not reg


def test_token_no_llega_al_llm_ni_al_panel(cfg):
    capturado = []
    a = crear_agente(cfg, ollama=transporte_ollama(registro=capturado))
    a.telegram = cliente([])
    a.ciclo()
    assert TOKEN not in json.dumps(capturado) and CHAT not in json.dumps(capturado)
    h = {"X-API-Key": CLAVE}
    d = TestClient(create_app(cfg, a)).get("/api/telegram", headers=h).json()
    assert d["configurado"] and TOKEN not in json.dumps(d) and CHAT not in json.dumps(d) and d["chat"] == "98…321"
    assert TOKEN not in repr(replace(cfg, telegram_token=TOKEN, telegram_chat_id=CHAT))


def test_endpoint_de_prueba(cfg):
    reg = []
    a = crear_agente(cfg)
    h = {"X-API-Key": CLAVE}
    assert TestClient(create_app(cfg, a)).post("/api/telegram/prueba", headers=h).status_code == 409
    a.telegram = cliente(reg)
    assert TestClient(create_app(cfg, a)).post("/api/telegram/prueba", headers=h).json() == {"enviado": True}
    assert "conectados" in json.loads(reg[0].content)["text"]
