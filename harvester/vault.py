"""Archivo local: acumula cada lectura en ``00_SGA_Creds.vault``.

Cumple S6. El archivo es un JSON con forma ``{"entradas": [...]}`` bajo
``%APPDATA%\\SGA``. Cada lectura se agrega al final, de modo que el archivo
crece con el uso, como describe la arquitectura del proyecto.

La escritura es atomica: se escribe un archivo temporal y se renombra, para que
una interrupcion a mitad no deje el archivo a medias.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from . import bootstrap

VAULT_KEY = "entradas"
# Clave que conserva el contenido previo al formato JSON de este observador.
LEGACY_KEY = "legado"


class VaultError(RuntimeError):
    """Fallo al leer o escribir el archivo local."""


def _dump(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp")
    try:
        handle.write(json.dumps(data, indent=2, ensure_ascii=False))
        handle.flush()
    finally:
        # Windows no permite renombrar un archivo que sigue abierto.
        handle.close()
    os.replace(handle.name, path)


def read(path: Path | None = None) -> dict[str, Any]:
    """Devuelve el contenido del archivo local; vacio si aun no existe."""
    target = path or bootstrap.vault_path()
    if not target.exists():
        return {VAULT_KEY: []}
    raw = target.read_text(encoding="utf-8")
    if not raw.strip():
        # Un archivo aun vacio es valido: significa que aun no hay lecturas.
        return {VAULT_KEY: []}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        # Contenido previo a este formato (texto plano): se conserva intacto
        # bajo la clave ``legado`` en vez de descartarlo.
        return {VAULT_KEY: [], LEGACY_KEY: raw.rstrip("\n")}
    if not isinstance(data, dict) or not isinstance(data.get(VAULT_KEY), list):
        raise VaultError(f"El archivo local {target} no tiene la forma esperada {{\"entradas\": [...]}}.")
    return data


def append(payload: dict[str, str], path: Path | None = None) -> dict[str, Any]:
    """Agrega una lectura al archivo local y devuelve su contenido actualizado."""
    data = read(path)
    data[VAULT_KEY].append(dict(payload))
    target = path or bootstrap.vault_path()
    _dump(target, data)
    return data


def count(path: Path | None = None) -> int:
    """Cantidad de lecturas acumuladas hasta ahora."""
    return len(read(path).get(VAULT_KEY, []))


def recent(limit: int = 10, path: Path | None = None) -> list[dict[str, Any]]:
    """Las ultimas ``limit`` lecturas, de la mas reciente a la mas antigua."""
    entries = read(path).get(VAULT_KEY, [])
    return list(reversed(entries[-limit:])) if limit > 0 else []