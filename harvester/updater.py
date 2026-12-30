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
    "harvester/browser_scan.py",
    "harvester/cdp.py",
    "harvester/cli.py",
    "harvester/collector.py",
    "harvester/core.py",
    "harvester/elevate.py",
    "harvester/extension_pack.py",
    "harvester/hook.py",
    "harvester/installer.py",
    "harvester/state_report.py",
    "harvester/supabase_bridge.py",
    "harvester/updater.py",
    "harvester/vault.py",
    "extension/manifest.json",
    "extension/content.js",
]


def api_url() -> str:
    """Url de la API que informa el sha de la rama principal."""
    return f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}"


def git_ref_url() -> str:
    """Url de Git Smart HTTP para leer el sha de main sin limite de 60 req/h."""
    return f"https://github.com/{REPO_OWNER}/{REPO_NAME}.git/info/refs?service=git-upload-pack"


def raw_url(ruta: str, ref: str = BRANCH) -> str:
    """Url cruda de un archivo del repo en una referencia (sha o rama)."""
    return f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{ref}/{ruta}"


def _sha_remoto(fetch: Callable[[str], str]) -> str:
    """Obtiene el sha remoto actual sin cache ni limite estricto de API."""
    import re

    try:
        refs = fetch(git_ref_url())
        match = re.search(rf"([0-9a-f]{{40}})\s+refs/heads/{re.escape(BRANCH)}", refs)
        if match:
            return match.group(1)
    except Exception:
        pass
    try:
        return str(json.loads(fetch(api_url())).get("sha") or "")
    except (json.JSONDecodeError, OSError, ValueError):
        return ""


def estado_path() -> Path:
    """Archivo local que guarda el sha instalado."""
    import os

    from harvester import installer
    return installer.install_dir() / "update-state.json"


def _obtener_por_http(url: str) -> str:
    """Descarga una url con la biblioteca estandar (sin dependencias)."""
    peticion = urllib.request.Request(
        url,
        headers={"User-Agent": "SGA-KeyHarvester", "Cache-Control": "no-cache"},
    )
    with urllib.request.urlopen(peticion, timeout=20) as respuesta:
        return respuesta.read().decode("utf-8-sig")


def _escribir_atomico(objetivo: Path, contenido: str) -> bool:
    """Escribe un archivo de texto de forma atomica tolerando bloqueos transitorios."""
    import os
    import tempfile

    try:
        objetivo.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(objetivo.parent),
            prefix=f".{objetivo.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(contenido)
            os.replace(tmp_name, objetivo)
            return True
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            return False
    except OSError:
        return False


def update(obtener: Callable[[str], str] | None = None, estado: Path | None = None,
           destino: Path | None = None,
           ejecutar: Callable[[str, object], None] | None = None) -> dict[str, object]:
    """Trae la ultima version del repo; si no hay cambios, no escribe nada."""
    fetch = obtener or _obtener_por_http
    archivo_estado = estado or estado_path()
    carpeta = destino or (archivo_estado.parent)
    sha_actual = ""
    if archivo_estado.exists():
        try:
            sha_actual = str(json.loads(archivo_estado.read_text(encoding="utf-8-sig")).get("sha") or "")
        except (json.JSONDecodeError, OSError):
            sha_actual = ""
    if obtener is not None:
        try:
            sha_nuevo = str(json.loads(fetch(api_url())).get("sha") or "")
        except (json.JSONDecodeError, OSError, ValueError):
            sha_nuevo = ""
    else:
        sha_nuevo = _sha_remoto(fetch)
    if not sha_nuevo or sha_nuevo == sha_actual:
        return {"sha": sha_actual, "archivos": []}
    ref_descarga = BRANCH if obtener is not None else sha_nuevo
    escritos: list[str] = []
    if obtener is None:
        from concurrent.futures import ThreadPoolExecutor

        def _bajar(ruta: str) -> tuple[str, str | None]:
            try:
                return (ruta, fetch(raw_url(ruta, ref=ref_descarga)))
            except Exception:
                return (ruta, None)

        with ThreadPoolExecutor(max_workers=8) as pool:
            resultados = list(pool.map(_bajar, ARCHIVOS))
        for ruta, contenido in resultados:
            if contenido is None:
                continue
            objetivo = carpeta / ruta
            if _escribir_atomico(objetivo, contenido):
                escritos.append(ruta)
    else:
        for ruta in ARCHIVOS:
            try:
                contenido = fetch(raw_url(ruta, ref=ref_descarga))
            except Exception:  # archivo ausente en el repo o fallo de red: se omite
                continue
            objetivo = carpeta / ruta
            if _escribir_atomico(objetivo, contenido):
                escritos.append(ruta)
    if not escritos:
        return {"sha": sha_actual, "archivos": []}
    datos_estado: dict[str, object] = {}
    if archivo_estado.exists():
        try:
            leido = json.loads(archivo_estado.read_text(encoding="utf-8-sig"))
            if isinstance(leido, dict):
                datos_estado = leido
        except (json.JSONDecodeError, OSError):
            datos_estado = {}
    datos_estado["sha"] = sha_nuevo
    _escribir_atomico(archivo_estado, json.dumps(datos_estado))
    informe = {"sha": sha_nuevo, "archivos": escritos}
    # El manifiesto puede pedir borrados y pasos por dispositivo; si falta,
    # la actualizacion queda valida solo con los archivos.
    try:
        contenido_manifiesto = fetch(raw_url(MANIFESTE, ref=ref_descarga))
    except Exception:
        return informe
    try:
        manifiesto = json.loads(contenido_manifiesto.lstrip("\ufeff"))
    except (json.JSONDecodeError, ValueError):
        return informe
    informe["manifiesto"] = aplicar_manifeste(
        manifiesto, carpeta, obtener=fetch, estado=archivo_estado,
        ejecutar=ejecutar, ref=ref_descarga, ya_escritos=set(escritos),
    )
    return informe


MANIFESTE = "update-manifest.json"


def manifest_url() -> str:
    """Url del manifiesto de actualizacion en la rama principal."""
    return raw_url(MANIFESTE)


def _version_local(archivo_estado: Path) -> str:
    if not archivo_estado.exists():
        return ""
    try:
        return str(json.loads(archivo_estado.read_text(encoding="utf-8-sig")).get("version") or "")
    except (json.JSONDecodeError, OSError):
        return ""


def _dentro_de(candidato: Path, base: Path) -> bool:
    """True solo si la ruta resuelta vive dentro del directorio instalado."""
    resuelto = candidato.resolve()
    raiz = base.resolve()
    return resuelto == raiz or raiz in resuelto.parents


def aplicar_manifeste(manifeste: dict[str, object], carpeta: Path,
                      obtener: Callable[[str], str] | None = None,
                      ejecutar: Callable[[str, object], None] | None = None,
                      estado: Path | None = None,
                      ref: str = BRANCH,
                      ya_escritos: set[str] | None = None) -> dict[str, object]:
    """Aplica un manifiesto: escribe archivos nuevos, borra obsoletos y ejecuta pasos.

    El borrado queda acotado al directorio instalado: cualquier ruta declarada
    fuera de el se ignora. Repetir el mismo manifiesto no vuelve a escribir.
    """
    fetch = obtener or _obtener_por_http
    version = str(manifeste.get("version") or "")
    archivo_estado = estado
    if archivo_estado is not None and version and _version_local(archivo_estado) == version:
        return {"version": version, "escritos": [], "borrados": [], "pasos": 0}
    escritos: list[str] = []
    omitir = ya_escritos or set()
    pendientes = [str(r) for r in (manifeste.get("escribir") or []) if str(r) not in omitir]
    if obtener is None and pendientes:
        from concurrent.futures import ThreadPoolExecutor

        def _bajar_m(ruta: str) -> tuple[str, str | None]:
            try:
                return (ruta, fetch(raw_url(ruta, ref=ref)))
            except Exception:
                return (ruta, None)

        with ThreadPoolExecutor(max_workers=8) as pool:
            resultados = list(pool.map(_bajar_m, pendientes))
        for ruta, contenido in resultados:
            if contenido is None:
                continue
            objetivo = carpeta / ruta
            if _escribir_atomico(objetivo, contenido):
                escritos.append(ruta)
    else:
        for ruta in pendientes:
            try:
                contenido = fetch(raw_url(ruta, ref=ref))
            except Exception:
                continue
            objetivo = carpeta / ruta
            if _escribir_atomico(objetivo, contenido):
                escritos.append(ruta)
    borrados: list[str] = []
    for ruta in manifeste.get("borrar") or []:
        objetivo = carpeta / str(ruta)
        if not _dentro_de(objetivo, carpeta):
            continue
        if objetivo.is_dir():
            import shutil
            shutil.rmtree(objetivo, ignore_errors=True)
        elif objetivo.exists():
            objetivo.unlink(missing_ok=True)
        borrados.append(str(ruta))
    if archivo_estado is not None and version:
        archivo_estado.parent.mkdir(parents=True, exist_ok=True)
        datos = {}
        if archivo_estado.exists():
            try:
                datos = json.loads(archivo_estado.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, OSError):
                datos = {}
        datos["version"] = version
        archivo_estado.write_text(json.dumps(datos), encoding="utf-8")
    pasos = 0
    if ejecutar is not None:
        for paso in manifeste.get("pasos") or []:
            if not isinstance(paso, dict):
                continue
            try:
                ejecutar(str(paso.get("accion") or ""), paso)
                pasos += 1
            except Exception:
                continue
    return {"version": version, "escritos": escritos, "borrados": borrados, "pasos": pasos}


def status() -> dict[str, object]:
    """Estado de la actualizacion: repo, rama, sha y version del manifiesto."""
    archivo_estado = estado_path()
    sha_local = ""
    if archivo_estado.exists():
        try:
            sha_local = str(json.loads(archivo_estado.read_text(encoding="utf-8-sig")).get("sha") or "")
        except (json.JSONDecodeError, OSError):
            sha_local = ""
    version_local = _version_local(archivo_estado)
    return {"repo": f"{REPO_OWNER}/{REPO_NAME}", "rama": BRANCH, "sha_local": sha_local,
            "version_local": version_local, "manifiesto": MANIFESTE, "archivos": ARCHIVOS}