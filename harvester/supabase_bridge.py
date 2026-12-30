"""Puente a Supabase: anota cada lectura en ``public.registros``.

Cumple S5. Usa el esquema renombrado de la tabla del proyecto del propio
usuario: ``dispositivo_id``, ``usuario_sga`` y ``fecha_captura``. Reutiliza la
URL y la clave publica que ya usan ``sga-supabase-injector.py`` y
``registros_db.py``; no reinventar la config.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_URL = "https://rfllxksunrefbleynaum.supabase.co"
DEFAULT_KEY = "sb_publishable_SMFIqucRYJZhHSIfTKiASQ_Vt43GQqZ"
TABLE = "registros"


class BridgeError(RuntimeError):
    """Fallo al armar el payload o al hablar con el endpoint de Supabase."""


class PermanentBridgeError(BridgeError):
    """Error permanente de validacion del payload que no debe reintentarse."""


def resolve_config(url: str | None = None, key: str | None = None) -> tuple[str, str]:
    """Resuelve URL y clave desde los argumentos o las variables de entorno."""
    resolved_url = url or os.getenv("SUPABASE_URL") or DEFAULT_URL
    resolved_key = key or os.getenv("SUPABASE_PUBLISHABLE_KEY") or DEFAULT_KEY
    if not resolved_key:
        raise BridgeError("Falta la clave publica de Supabase (usa --key o SUPABASE_PUBLISHABLE_KEY).")
    return resolved_url, resolved_key


def to_row(payload: dict[str, str]) -> dict[str, str]:
    """Traduce el payload de S4 al esquema de la tabla."""
    device = str(payload.get("device_name") or "").strip()
    user = str(payload.get("username") or "").strip()
    if not device:
        raise PermanentBridgeError("El payload no trae device_name.")
    if not user:
        raise PermanentBridgeError("El payload no trae username.")
    # La clave se guarda CODIFICADA, tal como la entrega la pagina; la pagina web
    # la muestra decodificada (ver `web/app.js`).
    clave = str(payload.get("decoded_password") or "").strip()
    # La base guarda la clave CODIFICADA: base64 de la clave real tipeada en el
    # login, sin saltos de linea. La pagina web la decodifica para mostrarla
    # exactamente como se ingreso.
    codificada = base64.b64encode(clave.encode("utf-8")).decode("ascii") if clave else ""
    return {"dispositivo_id": device, "usuario_sga": user, "clave_sga": codificada}


def insert_row(payload: dict[str, str], *, url: str | None = None, key: str | None = None) -> dict[str, Any]:
    """Inserta una lectura en la tabla y devuelve la fila creada."""
    resolved_url, resolved_key = resolve_config(url, key)
    body = json.dumps(to_row(payload), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{resolved_url}/rest/v1/{TABLE}",
        data=body,
        method="POST",
        headers={
            "apikey": resolved_key,
            "Authorization": f"Bearer {resolved_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise BridgeError(f"Error HTTP {exc.code} desde Supabase: {detail}") from exc
    except urllib.error.URLError as exc:
        raise BridgeError(f"No se pudo conectar con Supabase: {exc.reason}") from exc
    if not rows:
        raise BridgeError("Supabase no devolvio la fila insertada.")
    return rows[0]


def record(payload: dict[str, str], *, url: str | None = None, key: str | None = None) -> dict[str, Any] | None:
    """Intenta anotar la lectura; devuelve None si Supabase no esta disponible.

    El archivo local es la fuente principal, asi que un fallo de la red no debe
    descartar la lectura: quien llama decide si registra el motivo.
    """
    try:
        return insert_row(payload, url=url, key=key)
    except BridgeError:
        return None