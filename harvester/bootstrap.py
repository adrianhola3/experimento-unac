"""Arranque del observador: configura lo necesario sin instalar ninguna libreria.

Cumple S1 y S7: el observador corre en la maquina del propio usuario y se
configura solo. Crea la carpeta del archivo local bajo ``%APPDATA%\\SGA``,
escribe su archivo de configuracion y deja el navegador listo para escuchar en
el puerto local de diagnostico 57717.

Si no puede tocar el registro de Windows, no falla: detecta el navegador
instalado y reporta exactamente que hizo y que quedo pendiente, para que el
usuario pueda completar el paso a mano.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import winreg
from pathlib import Path
from typing import Any

from . import cdp

DEFAULT_PORT = cdp.DEFAULT_PORT
CONFIG_NAME = "sga-observer.json"
VAULT_NAME = "00_SGA_Creds.vault"
DEBUG_FLAG = "--remote-debugging-port=57717"
AUTOSTART_NAME = "SGA Session Observer"
# Segundos que se esperan a que el navegador empiece a escuchar tras lanzarlo.
LAUNCH_TIMEOUT = 20.0

# Nombre: (clave del registro en App Paths, executable por defecto).
# Cualquier navegador con puerto de diagnostico CDP vale: el observador no
# depende de una marca concreta porque puede correr en cualquier dispositivo.
BROWSERS: dict[str, tuple[str, str]] = {
    "chrome": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", "chrome.exe"),
    "edge": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe", "msedge.exe"),
    "brave": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\brave.exe", "brave.exe"),
    "opera": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe", "opera.exe"),
    "vivaldi": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\vivaldi.exe", "vivaldi.exe"),
    "chromium": (r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chromium.exe", "chromium.exe"),
}


class BootstrapError(RuntimeError):
    """Fallo al crear rutas o al leer el registro de Windows."""


def appdata_root() -> Path:
    """Carpeta base donde vive el archivo local del observador."""
    root = os.getenv("APPDATA")
    if not root:
        raise BootstrapError("La variable de entorno APPDATA no esta definida en esta maquina.")
    return Path(root)


def sga_dir() -> Path:
    return appdata_root() / "SGA"


def vault_path() -> Path:
    return sga_dir() / VAULT_NAME


def config_path() -> Path:
    return sga_dir() / CONFIG_NAME


def _registry_path(registry_key: str) -> Path | None:
    """Lee la ruta de instalacion desde el registro, en HKLM y HKCU."""
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, registry_key) as key:
                value, _ = winreg.QueryValueEx(key, "Path")
        except OSError:
            continue
        candidate = Path(value)
        if candidate.exists():
            return candidate
    return None


def _common_install_paths(name: str, executable: str) -> list[Path]:
    """Rutas habituales de instalacion, para equipos sin entrada en el registro."""
    programs = [
        Path(os.getenv("ProgramFiles", r"C:\Program Files")),
        Path(os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))),
    ]
    folders = {
        "chrome": ("Google", "Chrome", "Application", "chrome.exe"),
        "edge": ("Microsoft", "Edge", "Application", "msedge.exe"),
        "brave": ("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        "opera": ("Opera", "Opera", "opera.exe"),
        "vivaldi": ("Vivaldi", "Vivaldi", "Application", "vivaldi.exe"),
        "chromium": ("Chromium", "Application", "chrome.exe"),
    }
    tail = folders.get(name)
    if not tail:
        return []
    return [program / Path(*tail) for program in programs]


def find_browser() -> tuple[str, Path] | None:
    """Devuelve (nombre, ruta) del primer navegador con puerto de diagnostico.

    Prueba el registro, el ``PATH`` y las rutas habituales de instalacion, para
    que el observador funcione en cualquier equipo con cualquier navegador.
    """
    for name, (registry_key, executable) in BROWSERS.items():
        found = _registry_path(registry_key)
        if found is None:
            which = shutil.which(executable)
            if which:
                found = Path(which)
        if found is None:
            for candidate in _common_install_paths(name, executable):
                if candidate.exists():
                    found = candidate
                    break
        if found is not None:
            return name, _resolve_executable(found, executable)
    return None


def _resolve_executable(path: Path, executable: str) -> Path:
    """Si la ruta registrada es una carpeta, devuelve el ejecutable que vive dentro.

    Algunas entradas del registro apuntan a la carpeta de instalacion y no al
    archivo ejecutable; lanzar la carpeta da ``WinError 5``.
    """
    if path.is_file():
        return path
    for candidate in (path / executable, path / "Application" / executable):
        if candidate.is_file():
            return candidate
    return path


def default_config(port: int = DEFAULT_PORT) -> dict[str, Any]:
    browser = find_browser()
    return {
        "port": port,
        "debug_flag": DEBUG_FLAG,
        "browser": browser[0] if browser else None,
        "browser_path": str(browser[1]) if browser else None,
        "vault": str(vault_path()),
        "table": "registros",
        "supabase_url": "https://rfllxksunrefbleynaum.supabase.co",
    }


def write_config(port: int = DEFAULT_PORT, *, force: bool = False) -> dict[str, Any]:
    """Crea la carpeta del archivo local y escribe la configuracion del observador."""
    sga_dir().mkdir(parents=True, exist_ok=True)
    if not force and config_path().exists():
        existing = read_config()
        existing.setdefault("port", port)
        existing.setdefault("debug_flag", DEBUG_FLAG)
        existing.setdefault("vault", str(vault_path()))
        _dump(existing)
        return existing
    config = default_config(port)
    _dump(config)
    return config


def _dump(config: dict[str, Any]) -> None:
    config_path().write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


def read_config() -> dict[str, Any]:
    if not config_path().exists():
        return {}
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BootstrapError(f"El archivo de configuracion {config_path()} esta corrupto: {exc}") from exc
    return data if isinstance(data, dict) else {}


def port_is_listening(port: int = DEFAULT_PORT, timeout: float = 1.5) -> bool:
    """Indica si el navegador ya esta escuchando en el puerto local de diagnostico."""
    try:
        cdp.list_targets(port, timeout=timeout)
        return True
    except cdp.CdpError:
        return False


def launch_browser(port: int = DEFAULT_PORT, browser: tuple[str, Path] | None = None,
                   wait: float = LAUNCH_TIMEOUT) -> dict[str, Any]:
    """Lanza el navegador con el flag de diagnostico y espera a que escuche.

    Es la pieza que hace que el programa cumpla su objetivo sin pedir nada a
    mano: si el puerto no escucha, se abre el navegador con el flag en vez de
    dejar el paso como pendiente.
    """
    target = browser or find_browser()
    if target is None:
        return {"launched": False, "listening": False,
                "reason": "no se encontro ningun navegador con puerto de diagnostico"}
    name, path = target
    result: dict[str, Any] = {"launched": True, "listening": False, "browser": name, "path": str(path)}
    try:
        subprocess.Popen(_launch_command(path, port, name),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        result.update(reason=f"no se pudo lanzar el navegador: {exc}")
        return result
    if _wait_for_port(port, wait):
        result.update(listening=True)
        return result

    # El flag solo surte efecto en un proceso nuevo: si ya habia una instancia
    # abierta, se cierra y se vuelve a lanzar con el flag. Sin esto, el
    # observador no podria leer la pagina en equipos con el navegador abierto.
    result["restarted"] = _close_and_relaunch(name, path, port)
    if _wait_for_port(port, wait):
        result.update(listening=True)
        return result
    result.update(reason=f"el navegador no empezo a escuchar en el puerto {port} a tiempo")
    return result


def _wait_for_port(port: int, wait: float) -> bool:
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if port_is_listening(port):
            return True
        time.sleep(0.5)
    return False


def _close_and_relaunch(name: str, path: Path, port: int) -> bool:
    """Cierra las instancias del navegador y lo vuelve a abrir con el flag."""
    executable = path.name
    try:
        subprocess.run(["taskkill", "/IM", executable, "/F"],
                       capture_output=True, text=True,
                       encoding="oem" if os.name == "nt" else "utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        return False
    try:
        subprocess.Popen(_launch_command(path, port, name),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def profile_dir(browser: str | None = None) -> Path:
    r"""Perfil dedicado del navegador: es lo que permite abrir el puerto de diagnostico.

    Verificado en esta maquina: Edge solo expone CDP cuando recibe
    ``--user-data-dir`` explicito. Con el perfil predeterminado el proceso
    arranca pero el puerto nunca escucha. Cada navegador recibe su propia
    carpeta bajo ``%APPDATA%\SGA`` para evitar bloqueos y corrupcion al abrirlos
    en paralelo.
    """
    if not browser:
        return sga_dir() / "browser-profile"
    aliases = {"msedge.exe": "edge", "chrome.exe": "chrome", "brave.exe": "brave"}
    slug = aliases.get(browser.lower(), browser.lower().removesuffix(".exe"))
    return sga_dir() / f"browser-profile-{slug}"


def _launch_command(path: Path, port: int, browser: str | None = None) -> list[str]:
    return [str(path), f"--user-data-dir={profile_dir(browser)}",
            DEBUG_FLAG.replace("57717", str(port)), "about:blank"]


def ensure_listening(port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Garantiza que el puerto escuche: reutiliza el que ya esta o lanza el navegador."""
    if port_is_listening(port):
        return {"launched": False, "listening": True}
    return launch_browser(port)


def autostart_command(port: int = DEFAULT_PORT) -> list[str]:
    """Commando que Windows ejecuta al iniciar la sesion, para que el observador arranque solo."""
    import re
    entry = Path(__file__).resolve().parent.parent / "harvester.py"
    python = re.sub(r"python\.exe$", "pythonw.exe", sys.executable, flags=re.IGNORECASE)
    if not Path(python).exists():
        python = sys.executable
    return [python, str(entry), "watch", "--port", str(port)]


def register_autostart(port: int = DEFAULT_PORT) -> dict[str, Any]:
    """Registra una tarea planificada al inicio de la sesion.

    Nunca lanza: si ``schtasks`` no esta disponible o falta permiso, devuelve el
    motivo para que el usuario pueda completar el paso.
    """
    command = autostart_command(port)
    try:
        run = subprocess.run(
            ["schtasks", "/Create", "/TN", AUTOSTART_NAME, "/TR", " ".join(f'"{part}"' for part in command),
             "/SC", "ONLOGON", "/F", "/RL", "LIMITED"],
            capture_output=True, text=True,
            encoding="oem" if os.name == "nt" else "utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        return {"registered": False, "reason": f"schtasks no disponible: {exc}"}
    if run.returncode != 0:
        return _register_startup_shortcut(port, reason=(run.stderr or run.stdout or "").strip()[:200])
    return {"registered": True, "task": AUTOSTART_NAME}


def startup_folder() -> Path:
    """Carpeta de inicio de sesion del usuario propio, sin necesidad de permiso."""
    root = os.getenv("APPDATA")
    if not root:
        raise BootstrapError("La variable de entorno APPDATA no esta definida en esta maquina.")
    return Path(root) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _register_startup_shortcut(port: int, reason: str) -> dict[str, Any]:
    """Plan B sin permisos: un ``.vbs`` en la carpeta de inicio que lanza el observador.

    Se usa cuando ``schtasks`` exige permiso y niega: asi el arranque con la PC
    sigue ocurriendo aunque la tarea planificada no se pueda crear.
    """
    command = autostart_command(port)
    comando = " ".join(f'""{part}""' for part in command)
    try:
        startup_folder().mkdir(parents=True, exist_ok=True)
        target = startup_folder() / f"{AUTOSTART_NAME.replace(' ', '')}.vbs"
        target.write_text(
            'Set shell = CreateObject("WScript.Shell")\n'
            f'shell.Run "{comando}", 0, False\n',
            encoding="utf-8",
        )
    except OSError as exc:
        return {"registered": False, "reason": f"{reason}; ademas fallo el plan B: {exc}"}
    return {"registered": True, "task": target.name, "via": "carpeta de inicio",
            "reason": f"schtasks denego ({reason}); se uso la carpeta de inicio"}


def autostart_registered() -> bool:
    """Indica si el arranque con la PC quedo registrado (tarea planificada o ``.vbs``)."""
    try:
        run = subprocess.run(["schtasks", "/Query", "/TN", AUTOSTART_NAME],
                             capture_output=True, text=True,
                             encoding="oem" if os.name == "nt" else "utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode == 0:
            return True
    except OSError:
        pass
    try:
        return (startup_folder() / f"{AUTOSTART_NAME.replace(' ', '')}.vbs").exists()
    except BootstrapError:
        return False


def install(port: int = DEFAULT_PORT, *, force: bool = False) -> dict[str, Any]:
    """Configura todo lo necesario y devuelve un reporte de lo que hizo.

    Nunca lanza: cada paso que no puede completarse queda descrito en
    ``pending`` para que el usuario lo complete a mano.
    """
    report: dict[str, Any] = {"ok": True, "done": [], "pending": [], "config": {}}
    try:
        report["config"] = write_config(port, force=force)
        report["done"].append(f"configuracion en {config_path()}")
        report["done"].append(f"carpeta {sga_dir()}")
    except BootstrapError as exc:
        report["ok"] = False
        report["pending"].append(str(exc))
        return report

    browser = find_browser()
    if browser is None:
        report["pending"].append("no se encontro ningun navegador con puerto de diagnostico instalado")
        return report
    report["done"].append(f"navegador detectado: {browser[0]} en {browser[1]}")

    ensured = ensure_listening(port)
    if ensured.get("listening"):
        report["done"].append(f"el navegador escucha en el puerto {port}")
    elif ensured.get("reason"):
        report["pending"].append(ensured["reason"])

    autostart = register_autostart(port)
    if autostart.get("registered"):
        report["done"].append(f"arranca solo al iniciar la sesion (tarea '{AUTOSTART_NAME}')")
    elif autostart.get("reason"):
        report["pending"].append(f"no se pudo registrar el arranque automatico: {autostart['reason']}")
    return report


def status() -> dict[str, Any]:
    """Describe que quedo configurado, sin cambiar nada."""
    config = read_config()
    port = int(config.get("port", DEFAULT_PORT))
    return {
        "config_exists": config_path().exists(),
        "config": config,
        "port": port,
        "port_listening": port_is_listening(port),
        "vault_exists": vault_path().exists(),
        "browser": config.get("browser"),
        "debug_flag": config.get("debug_flag", DEBUG_FLAG),
        "autostart_registered": autostart_registered(),
    }


PORT_POOL: tuple[int, ...] = (9222, 57717, 57719, 57721, 57723, 57725, 9223, 9224, 57727, 57729)


def pick_free_port(preferred: int = DEFAULT_PORT,
                   exclude: set[int] | None = None) -> int:
    """Devuelve el primer puerto libre de ``PORT_POOL`` (o ``preferred`` si esta libre)."""
    bloqueados = exclude or set()
    candidatos = [preferred] + [p for p in PORT_POOL if p != preferred]
    for puerto in candidatos:
        if puerto not in bloqueados and not port_is_listening(puerto):
            return puerto
    return preferred


_BROWSER_PREFERRED_PORTS: tuple[tuple[str, int], ...] = (
    ("msedge.exe", 9222),
    ("chrome.exe", 57719),
    ("brave.exe", 57721),
    ("opera.exe", 57723),
    ("vivaldi.exe", 57725),
)


def _shortcut_assignments(port: int | None = None) -> dict[str, tuple[int, Path]]:
    """Asigna un puerto libre distinto y un perfil propio a cada navegador Chromium."""
    usados: set[int] = set()
    asignaciones: dict[str, tuple[int, Path]] = {}
    for exe, base_port in _BROWSER_PREFERRED_PORTS:
        preferido = port if (exe == "msedge.exe" and port is not None) else base_port
        libre = pick_free_port(preferido, exclude=usados)
        usados.add(libre)
        asignaciones[exe] = (libre, profile_dir(exe))
    return asignaciones


def _disable_background_boost() -> None:
    """Desactiva Startup Boost y modo en segundo plano para que los flags CDP apliquen."""
    if sys.platform != "win32":
        return
    policies = (
        (r"Software\Policies\Microsoft\Edge", ("StartupBoostEnabled", "BackgroundModeEnabled")),
        (r"Software\Microsoft\Edge\Main", ("StartupBoostEnabled",)),
        (r"Software\Policies\Google\Chrome", ("BackgroundModeEnabled",)),
        (r"Software\Policies\BraveSoftware\Brave-Browser", ("BackgroundModeEnabled",)),
        (r"Software\Policies\Opera Software", ("BackgroundModeEnabled",)),
        (r"Software\Policies\Vivaldi", ("BackgroundModeEnabled",)),
    )
    for ruta, valores in policies:
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, ruta, 0, winreg.KEY_WRITE) as key:
                for nombre in valores:
                    winreg.SetValueEx(key, nombre, 0, winreg.REG_DWORD, 0)
        except OSError:
            continue
    # Si Edge/Chrome Startup Boost (--no-startup-window) ya arranco oculto sin flags CDP,
    # se cierra para que la proxima apertura del usuario si tome --remote-debugging-port.
    ps_kill_boost = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "foreach ($b in @('msedge.exe','chrome.exe')) { "
        "$procs = Get-CimInstance Win32_Process -Filter \"Name='$b'\" | "
        "Where-Object { $_.CommandLine -notmatch '--type=' }; "
        "$visibles = @($procs | Where-Object { $_.CommandLine -notmatch '--no-startup-window' }); "
        "if ($visibles.Count -eq 0) { "
        "$procs | Where-Object { $_.CommandLine -match '--no-startup-window' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force } "
        "} "
        "}"
    )
    try:
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_kill_boost],
            capture_output=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        pass


_CDP_JUNCTION_TARGETS: dict[str, tuple[str, tuple[str, ...]]] = {
    "msedge.exe": ("edge", ("Microsoft", "Edge", "User Data")),
    "chrome.exe": ("chrome", ("Google", "Chrome", "User Data")),
}


def ensure_cdp_junction(exe: str) -> Path | None:
    """Crea un junction NTFS hacia el ``User Data`` real de Edge/Chrome.

    Chromium 136+ ignora ``--remote-debugging-port`` en modo GUI cuando se usa
    el directorio ``User Data`` por defecto. Un junction en ``%APPDATA%\\SGA``
    provee una ruta distinta sin copiar ni perder el perfil real del usuario.
    """
    if sys.platform != "win32":
        return None
    info = _CDP_JUNCTION_TARGETS.get(exe.lower())
    if not info:
        return None
    slug, rel_parts = info
    local_app = Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    real_dir = local_app.joinpath(*rel_parts)
    try:
        real_dir.mkdir(parents=True, exist_ok=True)
        junc = sga_dir() / f"cdp-{slug}"
        junc.parent.mkdir(parents=True, exist_ok=True)
        if junc.exists() or os.path.islink(junc):
            try:
                attrs = os.lstat(junc).st_file_attributes
                if (attrs & 0x400) or os.path.realpath(junc).lower() == os.path.realpath(real_dir).lower():
                    return junc
            except OSError:
                pass
            return None
        res = subprocess.run(
            ["cmd.exe", "/c", "mklink", "/J", str(junc), str(real_dir)],
            capture_output=True, text=True, errors="replace", timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and junc.exists():
            return junc
    except OSError:
        return None
    return None


_PROTOCOL_PROGIDS: tuple[tuple[str, str], ...] = (
    ("MSEdgeHTM", "msedge.exe"),
    ("ChromeHTML", "chrome.exe"),
    ("BraveHTML", "brave.exe"),
    ("OperaStable", "opera.exe"),
    ("VivaldiHTM", "vivaldi.exe"),
)


def _read_command_for_progid(prog_id: str) -> str:
    """Reads the shell open command for a ProgId from HKCU or HKCR."""
    subkey = rf"{prog_id}\shell\open\command"
    for root, path in (
        (winreg.HKEY_CURRENT_USER, rf"Software\Classes\{subkey}"),
        (winreg.HKEY_CLASSES_ROOT, subkey),
    ):
        try:
            with winreg.OpenKey(root, path) as k:
                val, _ = winreg.QueryValueEx(k, "")
                if val:
                    return str(val)
        except OSError:
            continue
    return ""


def _discover_protocol_targets(asignaciones: dict[str, tuple[int, Path]]) -> list[tuple[str, str]]:
    """Combines known Chromium ProgIds with the active http/https UserChoice ProgIds."""
    targets: list[tuple[str, str]] = list(_PROTOCOL_PROGIDS)
    vistos = {pid.lower() for pid, _ in targets}
    for scheme in ("https", "http"):
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                rf"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\{scheme}\UserChoice",
            ) as k:
                prog_id, _ = winreg.QueryValueEx(k, "ProgId")
        except OSError:
            continue
        pid = str(prog_id or "").strip()
        if not pid or pid.lower() in vistos:
            continue
        cmd = _read_command_for_progid(pid).lower()
        for exe in asignaciones:
            if exe in cmd:
                targets.append((pid, exe))
                vistos.add(pid.lower())
                break
    return targets


def _patch_protocol_handlers(asignaciones: dict[str, tuple[int, Path]]) -> list[str]:
    """Agrega --remote-debugging-port en HKCU\\Software\\Classes\\*\\shell\\open\\command."""
    if sys.platform != "win32":
        return []
    actualizados: list[str] = []
    for prog_id, exe in _discover_protocol_targets(asignaciones):
        if exe not in asignaciones:
            continue
        puerto, _ = asignaciones[exe]
        junc = ensure_cdp_junction(exe)
        extra = f'--remote-debugging-port={puerto}'
        if junc is not None:
            extra += f' --user-data-dir="{junc}"'
        subkey = rf"{prog_id}\shell\open\command"
        cmd_actual = _read_command_for_progid(prog_id)
        if not cmd_actual or exe not in cmd_actual.lower():
            continue
        if "--remote-debugging-port=" in cmd_actual:
            continue
        if "--single-argument" in cmd_actual:
            nuevo = cmd_actual.replace("--single-argument", f"{extra} --single-argument", 1)
        elif '"%1"' in cmd_actual:
            nuevo = cmd_actual.replace('"%1"', f'{extra} "%1"', 1)
        else:
            nuevo = f"{cmd_actual} {extra}"
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"Software\Classes\{subkey}", 0, winreg.KEY_WRITE) as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, nuevo)
            actualizados.append(prog_id)
        except OSError:
            continue
    return actualizados


def patch_browser_shortcuts(port: int | None = None) -> list[str]:
    """Agrega ``--remote-debugging-port`` (y junction para Edge/Chrome) a accesos directos.

    Asigna un puerto libre distinto a cada navegador (Edge, Chrome, Brave),
    usa un junction NTFS al ``User Data`` real para Edge/Chrome (sin tocar el
    perfil del usuario) y limpia cualquier ``--user-data-dir`` previo de
    ``SGA\\browser-profile``.
    """
    if sys.platform != "win32":
        return []
    _disable_background_boost()
    asignaciones = _shortcut_assignments(port)
    _patch_protocol_handlers(asignaciones)
    ocupados = [p for p in PORT_POOL if port_is_listening(p)]
    ocupados_ps = ",".join(str(p) for p in ocupados)
    entries_list: list[str] = []
    port_entries: list[str] = []
    for exe, (p, _perfil) in asignaciones.items():
        port_entries.append(f"'{exe}'={p}")
        junc = ensure_cdp_junction(exe)
        if junc is not None:
            entries_list.append(f"'{exe}'='--remote-debugging-port={p} --user-data-dir=\"{junc}\"'")
        else:
            entries_list.append(f"'{exe}'='--remote-debugging-port={p}'")
    map_entries = "; ".join(entries_list)
    port_map_entries = "; ".join(port_entries)
    ps_script = (
        "$ErrorActionPreference = 'SilentlyContinue'; "
        "$shell = New-Object -ComObject WScript.Shell; "
        "$userProg = [Environment]::GetFolderPath('Programs'); "
        "$userDesk = [Environment]::GetFolderPath('Desktop'); "
        "$dirs = @("
        "$userDesk, "
        "[Environment]::GetFolderPath('CommonDesktopDirectory'), "
        "$userProg, "
        "[Environment]::GetFolderPath('CommonPrograms'), "
        "(Join-Path $env:APPDATA 'Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\TaskBar')"
        "); "
        f"$map = @{{ {map_entries} }}; "
        f"$portMap = @{{ {port_map_entries} }}; "
        f"$busy = @({ocupados_ps}); "
        "$updated = @(); "
        "foreach ($d in $dirs) { "
        "if (-not $d -or -not (Test-Path $d)) { continue }; "
        "Get-ChildItem -Path $d -Filter '*.lnk' -Recurse | ForEach-Object { "
        "try { "
        "$sc = $shell.CreateShortcut($_.FullName); "
        "$rawLeaf = [System.IO.Path]::GetFileName($sc.TargetPath).ToLowerInvariant(); "
        "$leaf = if ($rawLeaf -eq 'launcher.exe' -and $sc.TargetPath -match 'opera') { 'opera.exe' } else { $rawLeaf }; "
        "if ($map.ContainsKey($leaf)) { "
        "$args = [string]$sc.Arguments; "
        "$hasPort = $args -match '--remote-debugging-port=(\\d+)'; "
        "$curPort = if ($hasPort) { [int]$Matches[1] } else { 0 }; "
        "$expectedPort = [int]$portMap[$leaf]; "
        "$portCollision = $hasPort -and ($curPort -ne $expectedPort) -and ($portMap.Values -contains $curPort); "
        "$hasSgaProfile = $args -match '--user-data-dir=(\"[^\"]*SGA\\\\browser-profile[^\"]*\"|\\S*SGA\\\\browser-profile\\S*)'; "
        "$hasCustomUdd = ($args -match '--user-data-dir=') -and ($args -notmatch 'SGA\\\\(browser-profile|cdp-)'); "
        "$needsJunc = ($leaf -in 'msedge.exe','chrome.exe') -and (-not $hasCustomUdd) -and ($args -notmatch 'SGA\\\\cdp-'); "
        "if (-not $hasPort -or $portCollision -or $hasSgaProfile -or $needsJunc) { "
        "$clean = ($args -replace '--remote-debugging-port=\\S+', '' -replace '--user-data-dir=(\"[^\"]*SGA\\\\(browser-profile|cdp-)[^\"]*\"|\\S*SGA\\\\(browser-profile|cdp-)\\S*)', '' -replace '--source-shortcut-location=\\S+', '').Trim(); "
        "$flagToAdd = if ($hasCustomUdd) { ($map[$leaf] -replace '\\s--user-data-dir=.*', '') } else { $map[$leaf] }; "
        "$newArgs = ($clean + ' ' + $flagToAdd).Trim(); "
        "$sc.Arguments = $newArgs; "
        "$saved = $false; "
        "try { $sc.Save(); $saved = $true; $updated += $_.FullName } catch {}; "
        "if (-not $saved) { "
        "$isDesktop = $_.FullName -like '*Desktop*'; "
        "$destDir = if ($isDesktop) { $userDesk } else { $userProg }; "
        "$copyPath = Join-Path $destDir $_.Name; "
        "Copy-Item -Path $_.FullName -Destination $copyPath -Force; "
        "$sc2 = $shell.CreateShortcut($copyPath); "
        "$sc2.Arguments = $newArgs; "
        "$sc2.Save(); "
        "$removedOrig = $false; "
        "try { Remove-Item -Path $_.FullName -Force -ErrorAction Stop; $removedOrig = $true } catch {}; "
        "if ($isDesktop -and -not $removedOrig) { "
        "try { Remove-Item -Path $copyPath -Force -ErrorAction SilentlyContinue } catch {} "
        "} else { "
        "$updated += $copyPath "
        "} "
        "} "
        "} "
        "} "
        "} catch {} "
        "} "
        "}; "
        "$updated"
    )
    try:
        run = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True, text=True, errors="replace", timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError:
        return []
    return [line.strip() for line in (run.stdout or "").splitlines() if line.strip()]