"""Persistencia en SQLite: velas, decisiones, órdenes, patrimonio, errores y estado de la cartera.

Cada registro lleva `origen`: "vivo" (ciclos con la vela recién cerrada) o "replay" (ciclos sobre
velas históricas). Así la evidencia de replay queda marcada y nunca se mezcla con la operación en vivo.
La restricción UNIQUE(simbolo, fecha_vela, origen) impide decidir dos veces la misma vela.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

ORIGENES = ("vivo", "replay")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS velas (
  simbolo TEXT, fecha TEXT, open REAL, high REAL, low REAL, close REAL, volumen REAL,
  PRIMARY KEY (simbolo, fecha));
CREATE TABLE IF NOT EXISTS decisiones (
  id INTEGER PRIMARY KEY AUTOINCREMENT, origen TEXT NOT NULL DEFAULT 'vivo', simbolo TEXT NOT NULL,
  fecha_vela TEXT NOT NULL, creado TEXT NOT NULL, cierre REAL, precio_ejecucion REAL, pronostico REAL,
  variables TEXT, respuesta_llm TEXT, latencia_s REAL, modelo_llm TEXT, accion_propuesta TEXT, justificacion TEXT,
  accion_final TEXT, aprobada INTEGER, motivo TEXT,
  UNIQUE (simbolo, fecha_vela, origen));
CREATE TABLE IF NOT EXISTS ordenes (
  id INTEGER PRIMARY KEY AUTOINCREMENT, origen TEXT NOT NULL DEFAULT 'vivo', decision_id INTEGER REFERENCES decisiones(id),
  fecha_vela TEXT, creado TEXT, accion TEXT, precio REAL, cantidad REAL, costo REAL, modo TEXT DEFAULT 'PAPER');
CREATE TABLE IF NOT EXISTS patrimonio (
  id INTEGER PRIMARY KEY AUTOINCREMENT, origen TEXT NOT NULL DEFAULT 'vivo', creado TEXT, fecha_vela TEXT,
  efectivo REAL, cantidad REAL, precio REAL, patrimonio REAL);
CREATE TABLE IF NOT EXISTS errores (
  id INTEGER PRIMARY KEY AUTOINCREMENT, origen TEXT NOT NULL DEFAULT 'vivo', creado TEXT, etapa TEXT, tipo TEXT, mensaje TEXT);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS bitacora (
  id INTEGER PRIMARY KEY AUTOINCREMENT, origen TEXT NOT NULL, creado TEXT, tipo TEXT, ref_id INTEGER,
  contenido TEXT, hash_prev TEXT, hash TEXT);
"""

# Columnas agregadas después de la v0.1 (migración automática de bases viejas)
MIGRACIONES = {
    "ordenes": {"mexc_prueba": "TEXT", "stop": "REAL", "objetivo": "REAL", "pnl": "REAL", "pnl_pct": "REAL",
                "tamano": "TEXT", "motivo": "TEXT"},
    "decisiones": {"senal": "TEXT", "confianza": "REAL", "prompt_version": "TEXT"},
}
GENESIS = "0" * 64

EXPORTABLES = {
    "decisiones": "SELECT id, origen, simbolo, fecha_vela, creado, cierre, precio_ejecucion, pronostico, modelo_llm, "
                  "senal, accion_propuesta, confianza, justificacion, accion_final, aprobada, motivo, latencia_s, prompt_version "
                  "FROM decisiones "
                  "WHERE origen=? ORDER BY fecha_vela",
    "ordenes": "SELECT * FROM ordenes WHERE origen=? ORDER BY id",
    "patrimonio": "SELECT * FROM patrimonio WHERE origen=? ORDER BY id",
    "errores": "SELECT * FROM errores WHERE origen=? ORDER BY id",
    "bitacora": "SELECT * FROM bitacora WHERE origen=? ORDER BY id",
}


def _hash(prev: str, contenido: str) -> str:
    return hashlib.sha256((prev + contenido).encode("utf-8")).hexdigest()


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BD:
    def __init__(self, ruta: str):
        if ruta != ":memory:":
            Path(ruta).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(ruta, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._con.executescript(ESQUEMA)
            for tabla, cols in MIGRACIONES.items():
                existentes = {r[1] for r in self._con.execute(f"PRAGMA table_info({tabla})")}
                for col, tipo in cols.items():
                    if col not in existentes:
                        self._con.execute(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}")

    def _ex(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock, self._con:
            return self._con.execute(sql, params)

    def _todos(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._con.execute(sql, params).fetchall()]

    # --- bitácora con hash encadenado ---
    def _anotar(self, origen: str, tipo: str, ref_id: int, contenido: dict) -> None:
        """Agrega un registro cuyo hash depende del anterior: cambiar cualquier registro viejo rompe la cadena.
        Se llama con el candado tomado."""
        prev = self._con.execute("SELECT hash FROM bitacora WHERE origen=? ORDER BY id DESC LIMIT 1", (origen,)).fetchone()
        prev = prev[0] if prev else GENESIS
        texto = json.dumps(contenido, sort_keys=True, ensure_ascii=False, default=str)
        self._con.execute("INSERT INTO bitacora (origen, creado, tipo, ref_id, contenido, hash_prev, hash) VALUES (?,?,?,?,?,?,?)",
                          (origen, ahora(), tipo, ref_id, texto, prev, _hash(prev, texto)))

    def verificar_bitacora(self, origen: str = "vivo") -> dict:
        filas = self._todos("SELECT id, contenido, hash_prev, hash FROM bitacora WHERE origen=? ORDER BY id", (origen,))
        prev = GENESIS
        for f in filas:
            if f["hash_prev"] != prev or _hash(prev, f["contenido"]) != f["hash"]:
                return {"ok": False, "registros": len(filas), "roto_en": f["id"],
                        "detalle": f"El registro {f['id']} no coincide con la cadena: fue modificado o borrado."}
            prev = f["hash"]
        return {"ok": True, "registros": len(filas), "ultimo_hash": prev,
                "detalle": f"{len(filas)} registros íntegros (cada hash depende del anterior)."}

    # --- escritura ---
    def guardar_velas(self, simbolo: str, velas) -> None:
        with self._lock, self._con:
            self._con.executemany("INSERT OR REPLACE INTO velas VALUES (?,?,?,?,?,?,?)",
                                  [(simbolo, v.fecha, v.open, v.high, v.low, v.close, v.volumen) for v in velas])

    def existe_decision(self, simbolo: str, fecha_vela: str, origen: str = "vivo") -> bool:
        return bool(self._todos("SELECT 1 FROM decisiones WHERE simbolo=? AND fecha_vela=? AND origen=?",
                                (simbolo, fecha_vela, origen)))

    def guardar_decision(self, d: dict) -> int | None:
        """Devuelve el id, o None si ya existía una decisión para esa vela (evento duplicado)."""
        cols = ["origen", "simbolo", "fecha_vela", "creado", "cierre", "precio_ejecucion", "pronostico", "variables",
                "respuesta_llm", "latencia_s", "modelo_llm", "accion_propuesta", "justificacion", "accion_final",
                "aprobada", "motivo", "senal", "confianza", "prompt_version"]
        d = {"origen": "vivo", **d, "creado": ahora(), "variables": json.dumps(d.get("variables", {}), default=str)}
        try:
            with self._lock, self._con:
                cur = self._con.execute(f"INSERT INTO decisiones ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                        tuple(d.get(c) for c in cols))
                self._anotar(d["origen"], "decision", cur.lastrowid, {c: d.get(c) for c in cols if c != "creado"})
        except sqlite3.IntegrityError:
            return None
        return cur.lastrowid

    def guardar_orden(self, decision_id: int, fecha_vela: str, accion: str, precio: float, cantidad: float,
                      costo: float, origen: str = "vivo", **extra) -> int:
        """`extra`: stop, objetivo, pnl, pnl_pct, tamano, motivo (v0.5)."""
        fila = dict(origen=origen, decision_id=decision_id, fecha_vela=fecha_vela, creado=ahora(), accion=accion,
                    precio=precio, cantidad=cantidad, costo=costo,
                    **{k: extra.get(k) for k in ("stop", "objetivo", "pnl", "pnl_pct", "tamano", "motivo")})
        with self._lock, self._con:
            cur = self._con.execute(f"INSERT INTO ordenes ({','.join(fila)}) VALUES ({','.join('?' * len(fila))})",
                                    tuple(fila.values()))
            self._anotar(origen, "orden", cur.lastrowid, {k: v for k, v in fila.items() if k != "creado"})
        return cur.lastrowid

    def marcar_prueba_mexc(self, orden_id: int, resultado: str) -> None:
        with self._lock, self._con:
            self._con.execute("UPDATE ordenes SET mexc_prueba=? WHERE id=?", (resultado[:300], orden_id))
            origen = self._con.execute("SELECT origen FROM ordenes WHERE id=?", (orden_id,)).fetchone()
            self._anotar(origen[0] if origen else "vivo", "prueba_mexc", orden_id, {"orden_id": orden_id, "resultado": resultado[:300]})

    def guardar_patrimonio(self, fecha_vela: str, efectivo: float, cantidad: float, precio: float,
                           origen: str = "vivo") -> None:
        self._ex("INSERT INTO patrimonio (origen, creado, fecha_vela, efectivo, cantidad, precio, patrimonio) "
                 "VALUES (?,?,?,?,?,?,?)", (origen, ahora(), fecha_vela, efectivo, cantidad, precio, efectivo + cantidad * precio))

    def error(self, etapa: str, exc: BaseException | str, origen: str = "vivo") -> None:
        tipo = type(exc).__name__ if isinstance(exc, BaseException) else "Aviso"
        self._ex("INSERT INTO errores (origen, creado, etapa, tipo, mensaje) VALUES (?,?,?,?,?)",
                 (origen, ahora(), etapa, tipo, str(exc)[:500]))

    def guardar_estado(self, clave: str, valor: dict) -> None:
        self._ex("INSERT OR REPLACE INTO estado VALUES (?,?)", (clave, json.dumps(valor)))

    def borrar_origen(self, origen: str) -> None:
        """Limpia una corrida (se usa antes de repetir un replay)."""
        with self._lock, self._con:
            for t in ("ordenes", "patrimonio", "errores", "decisiones", "bitacora"):
                self._con.execute(f"DELETE FROM {t} WHERE origen=?", (origen,))
            self._con.execute("DELETE FROM estado WHERE clave=?", (f"cartera_{origen}",))

    # --- lectura ---
    def leer_estado(self, clave: str) -> dict | None:
        r = self._todos("SELECT valor FROM estado WHERE clave=?", (clave,))
        return json.loads(r[0]["valor"]) if r else None

    def decisiones(self, n: int = 30, origen: str = "vivo") -> list[dict]:
        return self._todos("SELECT * FROM decisiones WHERE origen=? ORDER BY fecha_vela DESC, id DESC LIMIT ?", (origen, n))

    def decisiones_cronologicas(self, origen: str) -> list[dict]:
        return self._todos("SELECT * FROM decisiones WHERE origen=? ORDER BY fecha_vela", (origen,))

    def pnl_cerradas(self, origen: str = "vivo") -> list[float]:
        """Rendimiento neto (%) de cada operación cerrada, en orden. Alimenta Kelly y las métricas."""
        return [r["pnl_pct"] for r in self._todos("SELECT pnl_pct FROM ordenes WHERE origen=? AND accion='VENDER' "
                                                  "AND pnl_pct IS NOT NULL ORDER BY id", (origen,))]

    def ordenes(self, n: int = 30, origen: str = "vivo") -> list[dict]:
        return self._todos("SELECT * FROM ordenes WHERE origen=? ORDER BY id DESC LIMIT ?", (origen, n))

    def errores(self, n: int = 30, origen: str = "vivo") -> list[dict]:
        return self._todos("SELECT * FROM errores WHERE origen=? ORDER BY id DESC LIMIT ?", (origen, n))

    def curva_patrimonio(self, n: int = 365, origen: str = "vivo") -> list[dict]:
        return self._todos("SELECT fecha_vela, patrimonio FROM patrimonio WHERE origen=? ORDER BY id DESC LIMIT ?",
                           (origen, n))[::-1]

    def velas_guardadas(self, simbolo: str, n: int = 120) -> list[dict]:
        return self._todos("SELECT fecha, open, high, low, close, volumen FROM velas WHERE simbolo=? ORDER BY fecha DESC LIMIT ?",
                           (simbolo, n))[::-1]

    def metricas(self, origen: str = "vivo") -> dict:
        d = self._todos("SELECT COUNT(*) AS ciclos, AVG(latencia_s) AS latencia_media, MAX(latencia_s) AS latencia_max, "
                        "SUM(CASE WHEN accion_propuesta IS NULL THEN 1 ELSE 0 END) AS sin_propuesta_valida, "
                        "SUM(CASE WHEN aprobada = 0 THEN 1 ELSE 0 END) AS rechazadas "
                        "FROM decisiones WHERE origen=?", (origen,))[0]
        d["operaciones"] = self._todos("SELECT COUNT(*) AS n FROM ordenes WHERE origen=?", (origen,))[0]["n"]
        d["errores"] = self._todos("SELECT COUNT(*) AS n FROM errores WHERE origen=?", (origen,))[0]["n"]
        d["pct_rechazadas"] = (d["rechazadas"] or 0) / d["ciclos"] if d["ciclos"] else None
        return d

    def exportar_csv(self, tabla: str, origen: str = "vivo") -> str:
        if tabla not in EXPORTABLES:
            raise KeyError(tabla)
        with self._lock:
            cur = self._con.execute(EXPORTABLES[tabla], (origen,))
            salida = io.StringIO()
            w = csv.writer(salida)
            w.writerow([c[0] for c in cur.description])
            w.writerows(cur.fetchall())
        return salida.getvalue()
