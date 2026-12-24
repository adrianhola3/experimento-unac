"""Actualizacion automatica del harvester desde el repo GitHub.

El programa instalado consulta el sha de la rama ``main`` del repo
``adrianhola3/experimento-unac``; cuando cambia, descarga los archivos del
harvester y los escribe en el directorio instalado, guardando el sha en un
estado local para no repetir descargas.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Callable

REPO_OWNER = "adrianhola3"
REPO_NAME = "experimento-unac"
BRANCH = "main"

# Archivos que el programa instalado puede actualizar solo.
ARCHIVOS = [
    "harvester.py",
    "harvester/__init__.py",
    "harvester/bootstrap.py",
    "harvester/cdp.py",
    "harvester/cli.py",
    "harvester/core.py",
    "harvester/hook.py",
    "harvester/installer.py",
    "harvester/supabase_bridge.py",
    "harvester/updater.py",
    "harvester/vault.py",
]


def api_url() -> str:
    """Url de la API que informa el sha de la rama principal."""
    return f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}"


def raw_url(ruta: str) -> str:
    """Url cruda de un archivo del repo en la rama principal."""
    return f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/{ruta}"


def estado_path() -> Path:
    """Archivo local que guarda el sha instalado."""
    import os

    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "SGAKyHarvester" / "update-state.json"


def _obtener_por_http(url: str) -> str:
    """Descarga una url con la biblioteca estandar (sin dependencias)."""
    peticion = urllib.request.Request(url, headers={"User-Agent": "SGA-KeyHarvester"})
    with urllib.request.urlopen(peticion, timeout=20) as respuesta:
        return respuesta.read().decode("utf-8")


def update(obtener: Callable[[str], str] | None = None, estado: Path | None = None,
           destino: Path | None = None) -> dict[str, object]:
    """Trae la ultima version del repo; si no hay cambios, no escribe nada."""
    fetch = obtener or _obtener_por_http
    archivo_estado = estado or estado_path()
    carpeta = destino or (archivo_estado.parent)
    sha_actual = ""
    if archivo_estado.exists():
        try:
            sha_actual = str(json.loads(archivo_estado.read_text(encoding="utf-8")).get("sha") or "")
        except (json.JSONDecodeError, OSError):
            sha_actual = ""
    sha_nuevo = ""
    try:
        sha_nuevo = str(json.loads(fetch(api_url())).get("sha") or "")
    except (json.JSONDecodeError, OSError, ValueError):
        sha_nuevo = ""
    if not sha_nuevo or sha_nuevo == sha_actual:
        return {"sha": sha_actual, "archivos": []}
    escritos: list[str] = []
    for ruta in ARCHIVOS:
        try:
            contenido = fetch(raw_url(ruta))
        except Exception:  # archivo ausente en el repo o fallo de red: se omite
            continue
        objetivo = carpeta / ruta
        objetivo.parent.mkdir(parents=True, exist_ok=True)
        objetivo.write_text(contenido, encoding="utf-8")
        escritos.append(ruta)
    if not escritos:
        return {"sha": sha_actual, "archivos": []}
    archivo_estado.parent.mkdir(parents=True, exist_ok=True)
    archivo_estado.write_text(json.dumps({"sha": sha_nuevo}), encoding="utf-8")
    return {"sha": sha_nuevo, "archivos": escritos}


def status() -> dict[str, object]:
    """Estado de la actualizacion: repo, rama y sha guardado localmente."""
    archivo_estado = estado_path()
    sha_local = ""
    if archivo_estado.exists():
        try:
            sha_local = str(json.loads(archivo_estado.read_text(encoding="utf-8")).get("sha") or "")
        except (json.JSONDecodeError, OSError):
            sha_local = ""
    return {"repo": f"{REPO_OWNER}/{REPO_NAME}", "rama": BRANCH, "sha_local": sha_local,
            "archivos": ARCHIVOS}