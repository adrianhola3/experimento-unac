"""Event Hook: duerme hasta que la pagina del trabajo SGA cambia de estado.

Cumple S3. El observador no sondea a alta frecuencia: bloque en un descanso
largo y solo despierta cuando el titulo compuesto de la pagina pasa a la
variant ``"UNAC | SGA - Espacio de trabajo"`` (con el separador ``|``).

La detccion usa el titulo que el propio puerto local de diagnostico reporta en
``/json/list``, que ya incluye el titulo de cada tab; por eso no hace falta
abrir una sesion WebSocket mientras el observador esta dormido.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from . import cdp

BASE_TITLE = "UNAC | SGA"
WORKSPACE_TITLE = "UNAC | SGA - Espacio de trabajo"
DEFAULT_SLEEP = 2.0
MAX_SLEEP = 30.0


class HookError(RuntimeError):
    """El hook no pudo leer la lista de targets del puerto local."""


def is_workspace_title(title: str) -> bool:
    """True si el titulo compuesto indica que la pagina ya esta dentro del SGA."""
    return WORKSPACE_TITLE in title


def is_sga_title(title: str) -> bool:
    """True si el titulo pertenece a la pagina del trabajo SGA."""
    return BASE_TITLE in title


def find_workspace_target(targets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Devuelve el target de pagina cuyo titulo ya paso a la variant de trabajo."""
    for target in targets:
        if target.get("type") == "page" and is_workspace_title(str(target.get("title", ""))):
            return target
    return None


def wait_for_event(
    port: int = cdp.DEFAULT_PORT,
    *,
    sleep_seconds: float = DEFAULT_SLEEP,
    max_sleep: float = MAX_SLEEP,
    timeout: float | None = None,
    on_state: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Bloquea hasta que la pagina pase a la variant de trabajo, y devuelve el target.

    Escala el descanso mientras nada ocurre (de ``sleep_seconds`` hasta
    ``max_sleep``), para no gastar CPU mientras el observador esta dormido.
    Levanta ``HookError`` si ``timeout`` vence sin que ocurra el evento.
    """
    current_sleep = sleep_seconds
    started = time.monotonic()
    while True:
        targets = cdp.list_targets(port)
        target = find_workspace_target(targets)
        if target is not None:
            return target
        if on_state is not None:
            on_state("dormido")
        if timeout is not None and time.monotonic() - started >= timeout:
            raise HookError(f"La pagina del SGA no paso a la variant de trabajo en {timeout}s.")
        time.sleep(current_sleep)
        current_sleep = min(max_sleep, current_sleep * 1.5)


def snapshot(port: int = cdp.DEFAULT_PORT) -> dict[str, Any]:
    """Estado actual del hook, para el subcomando ``status``."""
    try:
        targets = cdp.list_targets(port)
    except cdp.CdpError as exc:
        return {"port_listening": False, "error": str(exc), "sga_open": False, "workspace_open": False}
    sga_open = any(t.get("type") == "page" and is_sga_title(str(t.get("title", ""))) for t in targets)
    workspace_open = find_workspace_target(targets) is not None
    return {"port_listening": True, "sga_open": sga_open, "workspace_open": workspace_open}