"""Configuración del bot. Todo sale de variables de entorno (.env); nada se escribe en el código.

Los límites de riesgo viven aquí y el LLM no puede cambiarlos.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[2]
load_dotenv(RAIZ / ".env")

HOSTS_LOCALES = {"localhost", "127.0.0.1", "::1"}


class ConfigError(Exception):
    """Configuración inválida: el bot no arranca."""


def _f(nombre: str, defecto: str) -> float:
    try:
        return float(os.getenv(nombre, defecto))
    except ValueError as e:
        raise ConfigError(f"{nombre} debe ser numérico") from e


def _ruta(nombre: str, defecto: str) -> str:
    """Rutas relativas se resuelven desde la raíz del repositorio, no desde la carpeta actual."""
    p = Path(os.getenv(nombre, defecto))
    return str(p if p.is_absolute() else RAIZ / p)


@dataclass(frozen=True)
class Config:
    modo: str = field(default_factory=lambda: os.getenv("MODO", "PAPER").upper())
    simbolo: str = field(default_factory=lambda: os.getenv("SIMBOLO", "BTCUSDT").upper())
    intervalo: str = field(default_factory=lambda: os.getenv("INTERVALO", "1d"))
    mexc_url: str = field(default_factory=lambda: os.getenv("MEXC_URL", "https://api.mexc.com"))

    ollama_url: str = field(default_factory=lambda: os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"))
    ollama_modelo: str = field(default_factory=lambda: os.getenv("OLLAMA_MODELO", "qwen2.5:7b"))
    ollama_timeout_s: float = field(default_factory=lambda: _f("OLLAMA_TIMEOUT_S", "120"))

    api_key: str = field(default_factory=lambda: os.getenv("BOT_API_KEY", ""), repr=False)
    mexc_api_key: str = field(default_factory=lambda: os.getenv("MEXC_API_KEY", "").strip(), repr=False)
    mexc_api_secret: str = field(default_factory=lambda: os.getenv("MEXC_API_SECRET", "").strip(), repr=False)
    mexc_monto_prueba: float = field(default_factory=lambda: _f("MEXC_MONTO_PRUEBA_USDT", "0"))
    telegram_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), repr=False)
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", "").strip(), repr=False)
    telegram_avisar_mantener: bool = field(default_factory=lambda: os.getenv("TELEGRAM_AVISAR_MANTENER", "0").strip() in ("1", "true", "si", "sí"))
    telegram_capital_ref: float = field(default_factory=lambda: _f("TELEGRAM_CAPITAL_REF_USDT", "0"))
    db_path: str = field(default_factory=lambda: _ruta("DB_PATH", "data/bot_v2.sqlite"))
    modelo_path: str = field(default_factory=lambda: _ruta("MODELO_PATH", "models/modelo_mlp.json"))

    capital_inicial: float = field(default_factory=lambda: _f("CAPITAL_INICIAL", "50000"))
    costo: float = field(default_factory=lambda: _f("COSTO", "0.001"))
    deslizamiento: float = field(default_factory=lambda: _f("DESLIZAMIENTO", "0.0005"))
    exposicion_max: float = field(default_factory=lambda: _f("EXPOSICION_MAX", "1.0"))
    perdida_diaria_max: float = field(default_factory=lambda: _f("PERDIDA_DIARIA_MAX", "0.05"))
    antiguedad_max_h: float = field(default_factory=lambda: _f("ANTIGUEDAD_MAX_H", "26"))
    revisar_cada_s: float = field(default_factory=lambda: _f("REVISAR_CADA_S", "60"))
    umbral_modelo: float = field(default_factory=lambda: _f("UMBRAL_MODELO", "0.0"))

    # v0.5: salidas, tamaño de posición, kill switch y filtro del LLM
    sl_atr: float = field(default_factory=lambda: _f("SL_ATR", "2.0"))                # Stop Loss = entrada − 2·ATR
    tp_atr: float = field(default_factory=lambda: _f("TP_ATR", "3.0"))                # Take Profit = entrada + 3·ATR
    max_dias: int = field(default_factory=lambda: int(_f("MAX_DIAS_POSICION", "10")))
    riesgo_operacion: float = field(default_factory=lambda: _f("RIESGO_POR_OPERACION", "0.01"))
    tope_posicion: float = field(default_factory=lambda: _f("TOPE_POSICION", "0.5"))
    kelly_min_ops: int = field(default_factory=lambda: int(_f("KELLY_MIN_OPERACIONES", "30")))
    kelly_fraccion: float = field(default_factory=lambda: _f("KELLY_FRACCION", "0.5"))
    drawdown_max: float = field(default_factory=lambda: _f("DRAWDOWN_MAX", "0.15"))
    racha_max: int = field(default_factory=lambda: int(_f("RACHA_PERDIDAS_MAX", "3")))
    rsi_sobrecompra: float = field(default_factory=lambda: _f("RSI_SOBRECOMPRA", "70"))
    confianza_min: float = field(default_factory=lambda: _f("CONFIANZA_MIN", "0.6"))

    def validar(self) -> "Config":
        if self.modo != "PAPER":
            raise ConfigError("v0.1 solo opera en MODO=PAPER. Las órdenes reales están bloqueadas.")
        if self.api_key.upper().startswith("CAMBIA"):
            raise ConfigError("Cambia BOT_API_KEY en .env: no uses el valor de ejemplo.")
        if len(self.api_key) < 16:
            raise ConfigError("BOT_API_KEY debe tener al menos 16 caracteres (ver .env.example).")
        host = urlparse(self.ollama_url).hostname
        if host not in HOSTS_LOCALES:
            raise ConfigError(f"OLLAMA_URL debe ser local (localhost/127.0.0.1); se recibió '{host}'. "
                              "El bot solo consume un LLM local.")
        if not 0 < self.exposicion_max <= 1:
            raise ConfigError("EXPOSICION_MAX debe estar entre 0 y 1 (sin apalancamiento).")
        if not 0 < self.perdida_diaria_max < 1:
            raise ConfigError("PERDIDA_DIARIA_MAX debe estar entre 0 y 1.")
        if not (0 < self.sl_atr and 0 < self.tp_atr and (self.tp_atr / self.sl_atr) >= 1):
            raise ConfigError("SL_ATR y TP_ATR deben ser positivos y dar una relación TP/SL ≥ 1.")
        if not (0 < self.riesgo_operacion <= 0.05 and 0 < self.tope_posicion <= 1 and 0 < self.kelly_fraccion <= 0.5):
            raise ConfigError("RIESGO_POR_OPERACION ≤ 5 %, TOPE_POSICION ≤ 100 % y KELLY_FRACCION ≤ ½.")
        if not (0 < self.drawdown_max < 1 and self.racha_max >= 1 and 0 <= self.confianza_min <= 1):
            raise ConfigError("DRAWDOWN_MAX entre 0 y 1, RACHA_PERDIDAS_MAX ≥ 1 y CONFIANZA_MIN entre 0 y 1.")
        return self


def cargar() -> Config:
    return Config().validar()


def cargar_sin_validar() -> Config:
    """Para herramientas auxiliares (p. ej. obtener el chat_id) que no arrancan el agente."""
    return Config()
