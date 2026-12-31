"""Archivo local: acumula cada lectura en ``00_SGA_Creds.vault``.

Cumple S6. El archivo es un JSON con forma ``{"entradas": [...]}`` bajo
``%APPDATA%\\SGA``. Cada lectura se agrega al final, de modo que el archivo
crece con el uso, como describe la arquitectura del proyecto.

La escritura es atomica: se escribe un archivo temporal y se renombra, para que
una interrupcion a mitad no deje el archivo a medias.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from . import bootstrap

VAULT_KEY = "entradas"
# Clave que conserva el contenido previo al formato JSON de este observador.
LEGACY_KEY = "legado"
PENDING_NAME = "00_SGA_Pending.json"
_LOCK = threading.RLock()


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


@contextlib.contextmanager
def _file_lock(target: Path) -> Iterator[None]:
    """Serializa lecturas/escrituras entre procesos distintos sobre ``target``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_name(f"{target.name}.lock")
    with open(lock_path, "a+b") as lock_file:
        if os.name == "nt":
            import msvcrt

            lock_file.seek(0, os.SEEK_END)
            if lock_file.tell() == 0:
                lock_file.write(b"\0")
                lock_file.flush()
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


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
    with _LOCK:
        target = path or bootstrap.vault_path()
        with _file_lock(target):
            data = read(target)
            data[VAULT_KEY].append(dict(payload))
            _dump(target, data)
            return data


def count(path: Path | None = None) -> int:
    """Cantidad de lecturas acumuladas hasta ahora."""
    return len(read(path).get(VAULT_KEY, []))


def count_pending(path: Path | None = None) -> int:
    """Cantidad de capturas en la cola offline pendientes de subir a Supabase."""
    target = pending_path(path)
    return len(_read_pending(target))


def recent(limit: int = 10, path: Path | None = None) -> list[dict[str, Any]]:
    """Las ultimas ``limit`` lecturas, de la mas reciente a la mas antigua."""
    entries = read(path).get(VAULT_KEY, [])
    return list(reversed(entries[-limit:])) if limit > 0 else []


def _parse_ts(raw: Any) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(str(raw))
    except ValueError:
        return None


def es_duplicado_reciente(
    payload: dict[str, str],
    ventana_segundos: float = 300.0,
    path: Path | None = None,
) -> bool:
    """True si ya existe una lectura identica (usuario y clave) dentro de la ventana."""
    if ventana_segundos <= 0:
        return False
    usuario = str(payload.get("username") or "")
    clave = str(payload.get("decoded_password") or "")
    if not clave:
        return False
    ahora = _parse_ts(payload.get("timestamp")) or datetime.now()
    for previa in recent(limit=5, path=path):
        if str(previa.get("username") or "") != usuario:
            continue
        if str(previa.get("decoded_password") or "") != clave:
            continue
        ts_prev = _parse_ts(previa.get("timestamp"))
        if ts_prev is None:
            return True
        if abs((ahora - ts_prev).total_seconds()) < ventana_segundos:
            return True
    return False


def pending_path(path: Path | None = None) -> Path:
    """Ruta de la cola offline pendiente de subir a Supabase."""
    if path is not None:
        return path
    return bootstrap.vault_path().parent / PENDING_NAME


def _read_pending(target: Path) -> list[dict[str, Any]]:
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = data.get(VAULT_KEY) if isinstance(data, dict) else None
    return list(entries) if isinstance(entries, list) else []


def enqueue_pending(payload: dict[str, str], path: Path | None = None) -> int:
    """Encola una lectura fallida para reintentarla cuando vuelva la conexion."""
    with _LOCK:
        target = pending_path(path)
        with _file_lock(target):
            entries = _read_pending(target)
            entries.append(dict(payload))
            _dump(target, {VAULT_KEY: entries})
            return len(entries)


def flush_pending(sender: Callable[[dict[str, str]], object] | None = None,
                  path: Path | None = None) -> int:
    """Reintenta subir las lecturas pendientes y conserva solo las que aun fallan."""
    with _LOCK:
        target = pending_path(path)
        with _file_lock(target):
            entries = _read_pending(target)
            if not entries:
                return 0
            if sender is None:
                from . import supabase_bridge
                sender = supabase_bridge.insert_row
            sent = 0
            remaining: list[dict[str, Any]] = []
            from . import supabase_bridge
            for index, entry in enumerate(entries):
                try:
                    sender(entry)
                    sent += 1
                except Exception as exc:
                    if isinstance(exc, supabase_bridge.PermanentBridgeError):
                        continue
                    remaining.extend(entries[index:])
                    break
            if remaining:
                _dump(target, {VAULT_KEY: remaining})
            else:
                target.unlink(missing_ok=True)
            return sent