"""Tests del SGA Session Observer con ``unittest`` de la biblioteca estandar.

No requieren dependencias externas ni red: el WebSocket se prueba contra un
servidor minimo en ``threading`` que atiende el handshake y un frame, y el
archivo local se prueba en una carpeta temporal.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import threading
import unittest
import urllib.request
from pathlib import Path

from harvester import bootstrap, cdp, core, hook, supabase_bridge, vault


class _MiniWebSocketServer:
    """Servidor WebSocket minimo para probar el cliente sin tocar la red."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.received: list[str] = []
        self.thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def close(self) -> None:
        self.thread.join(timeout=1.0)
        self.listener.close()

    def _serve(self) -> None:
        conn, _ = self.listener.accept()
        with conn:
            data = bytearray()
            while b"\r\n\r\n" not in data:
                chunk = conn.recv(1)
                if not chunk:
                    return
                data += chunk
            header = bytes(data).decode("ascii", errors="replace")
            key = ""
            for line in header.split("\r\n"):
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1((key + cdp.GUID).encode("ascii")).digest()).decode("ascii")
            conn.sendall(
                f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode("ascii")
            )
            frame = self._encode(self.reply)
            conn.sendall(frame)
            payload = self._read_frame(conn)
            if payload is not None:
                self.received.append(payload)

    @staticmethod
    def _encode(text: str) -> bytes:
        body = text.encode("utf-8")
        if len(body) < 126:
            return bytes([0x81, len(body)]) + body
        if len(body) < 65536:
            return bytes([0x81, 126]) + struct.pack(">H", len(body)) + body
        return bytes([0x81, 127]) + struct.pack(">Q", len(body)) + body

    @staticmethod
    def _read_frame(conn: socket.socket) -> str | None:
        head = conn.recv(2)
        if len(head) < 2:
            return None
        length = head[1] & 0x7F
        masked = bool(head[1] & 0x80)
        offset = 2
        if length == 126:
            offset += 2
        elif length == 127:
            offset += 8
        mask = b""
        if masked:
            mask = conn.recv(4)
            offset += 0
        body = b""
        while len(body) < length:
            body += conn.recv(length - len(body))
        if masked:
            body = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
        return body.decode("utf-8", errors="replace")


class CdpWebSocketTests(unittest.TestCase):
    def test_handshake_and_one_roundtrip(self) -> None:
        """S7: el cliente hace el handshake y recibe el frame que el servidor envia."""
        server = _MiniWebSocketServer('{"id":1,"result":{"result":{"value":{"username":"ana"}}}}')
        server.start()
        try:
            ws = cdp.WebSocketClient.connect("127.0.0.1", server.port, path="/devtools/page/", timeout=5.0)
            try:
                ws.send_text(json.dumps({"id": 1, "method": "Runtime.evaluate"}))
                self.assertEqual(
                    json.loads(ws.recv_text())["result"]["result"]["value"]["username"], "ana"
                )
            finally:
                ws.close()
        finally:
            server.close()
        self.assertEqual(len(server.received), 1)
        self.assertIn("Runtime.evaluate", server.received[0])

    def test_bad_handshake_raises(self) -> None:
        """S7: una respuesta que no es 101 se reporta como error, no como exito."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]

            def reject() -> None:
                conn, _ = listener.accept()
                with conn:
                    conn.recv(4096)
                    conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")

            threading.Thread(target=reject, daemon=True).start()
            with self.assertRaises(cdp.CdpError):
                cdp.WebSocketClient.connect("127.0.0.1", port, timeout=5.0)


class HookTests(unittest.TestCase):
    def test_detects_workspace_title_with_pipe(self) -> None:
        """S3: la variant de trabajo se detecta con el separador ``|``."""
        self.assertTrue(hook.is_workspace_title("UNAC | SGA - Espacio de trabajo"))
        self.assertFalse(hook.is_workspace_title("SGA UNAC"))
        self.assertFalse(hook.is_workspace_title("Inicio"))

    def test_pick_sga_target_ignores_other_pages(self) -> None:
        """S3: solo se elige un target de pagina cuyo titulo pertenece al SGA."""
        targets = [
            {"type": "page", "title": "Gmail"},
            {"type": "page", "title": "UNAC | SGA - Espacio de trabajo"},
            {"type": "other", "title": "UNAC | SGA"},
        ]
        self.assertEqual(hook.find_workspace_target(targets)["title"], "UNAC | SGA - Espacio de trabajo")
        self.assertIsNone(hook.find_workspace_target([{"type": "page", "title": "Gmail"}]))

    def test_pick_sga_target_prefers_the_login_page(self) -> None:
        """La contrasena real solo se lee en el login: ese target debe ganarle."""
        targets = [
            {"type": "page", "title": "UNAC | SGA - Espacio de trabajo",
             "url": "https://sga.unac.edu.pe/#workspace"},
            {"type": "page", "title": "UNAC | SGA",
             "url": "https://sga.unac.edu.pe/security/Login_FS.html"},
        ]
        self.assertIn("Login_FS", str(cdp.pick_sga_target(targets)["url"]))

    def test_wait_for_login_reads_the_typed_password(self) -> None:
        """La contrasena real solo se lee en el login: se espera a que este tipeada."""
        llamadas = [{"decoded_password": "", "username": "", "password_visible": True},
                    {"decoded_password": "miClave123", "username": "2325220305",
                     "password_visible": True},
                    {"decoded_password": "miClave123", "username": "2325220305",
                     "password_visible": True},
                    {"decoded_password": "miClave123", "username": "2325220305",
                     "password_visible": True}]
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/X"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type('WS', (), {'close': lambda self: None})()
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0, settle=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "miClave123")
        self.assertEqual(payload["username"], "2325220305")
        self.assertEqual(payload["device_name"], core.device_name())

    def test_wait_for_login_keeps_the_username_seen_while_typing(self) -> None:
        """El usuario se lee antes del envio: no debe perderse al navegar la pagina."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/L"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type("WS", (), {"close": lambda self: None})()
            llamadas = [{"decoded_password": "97993", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "", "username": "", "password_visible": False},
                        {"decoded_password": "", "username": "", "password_visible": False},
                        {"decoded_password": "", "username": "", "password_visible": False}]
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0, settle=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "97993")
        self.assertEqual(payload["username"], "2325220305")

    def test_wait_for_login_keeps_the_longest_typed_value(self) -> None:
        """El tipeo rapido crece en cada lectura: se guarda el valor mas largo visto."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/L"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type("WS", (), {"close": lambda self: None})()
            llamadas = [{"decoded_password": "9", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "97", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "979939", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "", "username": "2325220305", "password_visible": False},
                        {"decoded_password": "", "username": "2325220305", "password_visible": False},
                        {"decoded_password": "", "username": "2325220305", "password_visible": False}]
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0, settle=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "979939")

    def test_wait_for_login_captures_fast_typers_on_form_submit(self) -> None:
        """Un tipeo rapido termina con el envio del formulario: se lee en ese instante."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/L"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type("WS", (), {"close": lambda self: None})()
            # El valor crece en cada lectura (tipeo rapido) y la ultima lectura
            # coincide con el valor que el formulario envia al hacer submit.
            llamadas = [{"decoded_password": "9", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "97", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "979", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "979939", "username": "2325220305", "password_visible": True,
                         "submitted_value": "979939"},
                        {"decoded_password": "979939", "username": "2325220305", "password_visible": True,
                         "submitted_value": "979939"}]
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "979939")

    def test_wait_for_login_waits_until_the_typed_value_is_stable(self) -> None:
        """El valor leido mientras se tipea es un prefijo: solo se acepta cuando estabiliza."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/L"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type("WS", (), {"close": lambda self: None})()
            llamadas = [{"decoded_password": "97993", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "97993", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "9799399123", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "9799399123", "username": "2325220305", "password_visible": True},
                        {"decoded_password": "9799399123", "username": "2325220305", "password_visible": True}]
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0,
                                          stable_reads=2, settle=0.01)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "9799399123")

    def test_wait_for_login_ignores_the_hidden_widget_token(self) -> None:
        """El token del widget esta en un campo oculto: no cuenta como contrasena tipeada."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [
                {"type": "page", "title": "UNAC | SGA - Espacio de trabajo",
                 "url": "https://sga.unac.edu.pe/#workspace",
                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/W"},
                {"type": "page", "title": "UNAC | SGA",
                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/L"},
            ]
            cdp.WebSocketClient.connect = lambda *a, **k: type("WS", (), {"close": lambda self: None})()
            llamadas = [{"decoded_password": "1362MzA1MDAyMzI1MzI=&z#axydhwydu%(", "username": "2325220305",
                         "password_visible": False},
                        {"decoded_password": "miClave123", "username": "2325220305",
                         "password_visible": True},
                        {"decoded_password": "miClave123", "username": "2325220305",
                         "password_visible": True},
                        {"decoded_password": "miClave123", "username": "2325220305",
                         "password_visible": True}]
            cdp.evaluate = lambda ws, expression: json.dumps(llamadas.pop(0))
            payload = core.wait_for_login(port=57717, timeout=5, poll=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval
        self.assertEqual(payload["decoded_password"], "miClave123")

    def test_wait_for_login_times_out_without_typed_password(self) -> None:
        """Sin contrasena tipeada la espera falla en vez de colgarse para siempre."""
        original_list = cdp.list_targets
        original_connect = cdp.WebSocketClient.connect
        original_eval = cdp.evaluate
        try:
            cdp.list_targets = lambda *a, **k: [{"type": "page", "title": "UNAC | SGA",
                                                 "url": "https://sga.unac.edu.pe/security/Login_FS.html",
                                                 "webSocketDebuggerUrl": "ws://127.0.0.1:57717/devtools/page/X"}]
            cdp.WebSocketClient.connect = lambda *a, **k: type('WS', (), {'close': lambda self: None})()
            cdp.evaluate = lambda ws, expression: json.dumps({"decoded_password": "", "username": "",
                                                             "password_visible": True})
            with self.assertRaises(core.CoreError):
                core.wait_for_login(port=57717, timeout=0, poll=0.0)
        finally:
            cdp.list_targets = original_list
            cdp.WebSocketClient.connect = original_connect
            cdp.evaluate = original_eval

    def test_wait_for_event_times_out_without_event(self) -> None:
        """S3: si la pagina nunca cambia, ``wait_for_event`` falla en vez de colgarse."""
        original = cdp.list_targets
        cdp.list_targets = lambda port, timeout=5.0: [{"type": "page", "title": "Gmail"}]
        self.addCleanup(setattr, cdp, "list_targets", original)
        with self.assertRaises(hook.HookError):
            hook.wait_for_event(1, sleep_seconds=0.01, max_sleep=0.02, timeout=0.15)

    def test_wait_for_event_returns_target_when_state_changes(self) -> None:
        """S3: cuando la pagina pasa a la variant de trabajo, devuelve ese target."""
        original = cdp.list_targets
        cdp.list_targets = lambda port, timeout=5.0: [
            {"type": "page", "title": "UNAC | SGA - Espacio de trabajo", "id": "ABC"}
        ]
        self.addCleanup(setattr, cdp, "list_targets", original)
        target = hook.wait_for_event(1, sleep_seconds=0.01, timeout=0.5)
        self.assertEqual(target["id"], "ABC")


class CoreTests(unittest.TestCase):
    def test_payload_has_the_four_fields(self) -> None:
        """S4: la lectura produce exactamente los cuatro campos pedidos."""
        payload = core.capture_from_page({"username": "ana", "decoded_password": "secreto"})
        self.assertEqual(set(payload), {"device_name", "timestamp", "username", "decoded_password"})
        self.assertEqual(payload["username"], "ana")
        self.assertEqual(payload["decoded_password"], "secreto")
        self.assertTrue(payload["device_name"])
        self.assertTrue(payload["timestamp"])

    def test_evaluate_reads_page_through_websocket(self) -> None:
        """S4: ``core.evaluate`` devuelve el valor que el servidor responde."""
        server = _MiniWebSocketServer('{"id":1,"result":{"result":{"value":{"username":"ana"}}}}')
        server.start()
        try:
            ws = cdp.WebSocketClient.connect("127.0.0.1", server.port, timeout=5.0)
            try:
                self.assertEqual(cdp.evaluate(ws, "1+1"), {"username": "ana"})
            finally:
                ws.close()
        finally:
            server.close()


class VaultTests(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile

        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "00_SGA_Creds.vault"
        self.addCleanup(self.tmp.cleanup)

    def test_append_accumulates_entries(self) -> None:
        """S6: cada lectura se agrega al archivo y el total crece."""
        first = vault.append({"username": "ana"}, self.path)
        self.assertEqual(len(first[vault.VAULT_KEY]), 1)
        second = vault.append({"username": "luis"}, self.path)
        self.assertEqual(len(second[vault.VAULT_KEY]), 2)
        self.assertEqual(vault.count(self.path), 2)
        self.assertEqual([e["username"] for e in second[vault.VAULT_KEY]], ["ana", "luis"])

    def test_read_missing_file_returns_empty(self) -> None:
        """S6: sin archivo previo, la lectura devuelve una estructura vacia valida."""
        self.assertEqual(vault.read(self.path), {vault.VAULT_KEY: []})

    def test_recent_returns_newest_first(self) -> None:
        """S6: ``recent`` entrega las mas nuevas primero."""
        for name in ("ana", "luis", "ela"):
            vault.append({"username": name}, self.path)
        self.assertEqual([e["username"] for e in vault.recent(2, self.path)], ["ela", "luis"])


class BridgeTests(unittest.TestCase):
    def test_to_row_uses_the_renamed_schema(self) -> None:
        """S5: el payload se traduce a ``dispositivo_id`` y ``usuario_sga``."""
        row = supabase_bridge.to_row({"device_name": "PC-01", "username": "ana", "timestamp": "x"})
        self.assertEqual(row, {"dispositivo_id": "PC-01", "usuario_sga": "ana", "clave_sga": ""})
        self.assertNotIn("nombre", row)
        self.assertNotIn("apellido", row)

    def test_to_row_carries_the_encoded_password(self):
        """S4/decision del usuario: la clave real se guarda CODIFICADA en la base."""
        row = supabase_bridge.to_row({
            "device_name": "PC",
            "username": "2325220305",
            "decoded_password": "miClave123",
        })
        self.assertEqual(row["clave_sga"], "bWlDbGF2ZTEyMw==")

    def test_to_row_encodes_the_password_without_line_breaks(self):
        """La codificacion debe ser una sola linea: la base guarda base64 limpio."""
        largo = "a" * 200
        row = supabase_bridge.to_row({"device_name": "PC", "username": "u", "decoded_password": largo})
        codificado = row["clave_sga"]
        self.assertNotIn("\n", codificado)
        import base64
        self.assertEqual(base64.b64decode(codificado).decode("utf-8"), largo)

    def test_to_row_tolerates_a_missing_password(self):
        """Sin clave disponible la columna queda vacia, no falla la fila."""
        row = supabase_bridge.to_row({"device_name": "PC", "username": "u"})
        self.assertEqual(row["clave_sga"], "")

    def test_to_row_rejects_empty_values(self) -> None:
        """S5: un payload sin equipo o sin usuario falla en vez de enviar basura."""
        with self.assertRaises(supabase_bridge.BridgeError):
            supabase_bridge.to_row({"device_name": "", "username": "ana"})
        with self.assertRaises(supabase_bridge.BridgeError):
            supabase_bridge.to_row({"device_name": "PC-01", "username": "  "})


class BootstrapTests(unittest.TestCase):
    def test_default_config_has_no_external_dependency(self) -> None:
        """S1: la configuracion por defecto apunta al puerto local y al archivo local."""
        config = bootstrap.default_config()
        self.assertEqual(config["port"], 57717)
        self.assertEqual(config["debug_flag"], "--remote-debugging-port=57717")
        self.assertTrue(config["vault"].endswith("00_SGA_Creds.vault"))
        self.assertEqual(config["table"], "registros")

    def test_install_reports_pending_when_no_browser(self) -> None:
        """S1: sin navegador detectado, ``install`` reporta lo pendiente sin fallar.

        Usa una carpeta temporal como APPDATA para no tocar el perfil real.
        """
        import tempfile

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        original_appdata = bootstrap.appdata_root
        original_browser = bootstrap.find_browser
        bootstrap.appdata_root = lambda: Path(tmp.name)
        bootstrap.find_browser = lambda: None
        self.addCleanup(setattr, bootstrap, "appdata_root", original_appdata)
        self.addCleanup(setattr, bootstrap, "find_browser", original_browser)

        report = bootstrap.install()
        self.assertTrue(report["ok"])
        self.assertTrue(report["config"]["vault"].startswith(tmp.name))
        self.assertTrue(any("no se encontro" in item for item in report["pending"]))
        self.assertTrue(Path(tmp.name, "SGA", "sga-observer.json").exists())


def _patch_env(values: dict[str, str]):
    """Reemplaza variables del entorno solo durante el bloque."""
    from unittest import mock

    return mock.patch.dict(os.environ, values, clear=False)


def _patch_registry(mapping: dict):
    """Anula el registro y el ``PATH`` para probar las rutas habituales."""
    from unittest import mock

    return mock.patch.multiple(bootstrap, _registry_path=lambda key: None,
                               shutil=mock.Mock(which=lambda name: None))


def _patch_popen(fn):
    from unittest import mock

    return mock.patch.object(bootstrap.subprocess, "Popen", fn)


def _patch_listening(listening: bool):
    from unittest import mock

    return mock.patch.object(bootstrap, "port_is_listening", lambda *a, **k: listening)


def _patch_run(code: int, stderr: str = ""):
    from unittest import mock

    result = mock.Mock(returncode=code, stderr=stderr, stdout="")
    return mock.patch.object(bootstrap.subprocess, "run", lambda *a, **k: result)


class AutostartTests(unittest.TestCase):
    """S8: cualquier navegador, lanzarlo con el flag y arrancar con la PC."""

    def test_detects_browser_from_common_install_paths(self) -> None:
        """S8: sin entrada en el registro, usa las rutas habituales de instalacion."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            programs = Path(tmp) / "Program Files"
            chrome = programs / "Google" / "Chrome" / "Application" / "chrome.exe"
            chrome.parent.mkdir(parents=True, exist_ok=True)
            chrome.write_text("", encoding="utf-8")
            with _patch_env({"ProgramFiles": str(programs)}):
                with _patch_registry({}):
                    found = bootstrap.find_browser()
        self.assertIsNotNone(found)
        self.assertEqual(found[0], "chrome")
        self.assertEqual(found[1].name, "chrome.exe")

    def test_launches_browser_with_debug_flag(self) -> None:
        """S8: si el puerto no escucha, lanza el navegador con el flag en vez de pedirlo a mano."""
        launched: list[list[str]] = []

        def fake_popen(command, **kwargs):
            launched.append(command)
            return object()

        killed: list[list[str]] = []

        def fake_run(command, **kwargs):
            killed.append(command)
            return mock.Mock(returncode=0, stderr="", stdout="")

        from unittest import mock

        with _patch_env({}), _patch_registry({}), _patch_popen(fake_popen):
            with _patch_listening(False):
                with mock.patch.object(bootstrap.subprocess, "run", fake_run):
                    with mock.patch.object(bootstrap.time, "sleep", lambda _s: None):
                        result = bootstrap.launch_browser(port=57799, wait=0.0,
                                                          browser=("chrome", Path(r"C:\Chrome\chrome.exe")))
        self.assertTrue(result["launched"])
        self.assertIn(bootstrap.DEBUG_FLAG.replace("57717", "57799"), launched[0])
        self.assertEqual(launched[0][0], r"C:\Chrome\chrome.exe")
        # Con el navegador ya abierto, el flag no surte efecto: se cierra y se
        # vuelve a lanzar para que el puerto escuche.
        self.assertTrue(any("taskkill" == part[0] for part in killed))
        self.assertEqual(len(launched), 2)

    def test_ensure_listening_reuses_open_port(self) -> None:
        """S8: cuando el puerto ya escucha, no lanza un navegador nuevo."""
        launched: list[list[str]] = []

        def fake_popen(command, **kwargs):
            launched.append(command)
            return object()

        with _patch_env({}), _patch_registry({}), _patch_popen(fake_popen):
            with _patch_listening(True):
                result = bootstrap.ensure_listening()
        self.assertEqual(result, {"launched": False, "listening": True})
        self.assertEqual(launched, [])

    def test_autostart_command_uses_watch(self) -> None:
        """S8: la tarea que arranca con la PC ejecuta ``watch``."""
        command = bootstrap.autostart_command(port=57799)
        self.assertIn("watch", command)
        self.assertIn("57799", command)

    def test_register_autostart_falls_back_to_startup_folder(self) -> None:
        """S8: si ``schtasks`` niega, el plan B (carpeta de inicio) si funciona."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            with _patch_env({"APPDATA": tmp}), _patch_run(1, stderr="acceso denegado"):
                result = bootstrap.register_autostart()
            self.assertTrue(result["registered"])
            self.assertEqual(result["via"], "carpeta de inicio")
            self.assertIn("acceso denegado", result["reason"])
            written = list(Path(tmp).rglob("*.vbs"))
            self.assertEqual(len(written), 1)
            self.assertIn("watch", written[0].read_text(encoding="utf-8"))

    def test_register_autostart_success(self) -> None:
        """S8: cuando ``schtasks`` acepta, la tarea queda registrada."""
        with _patch_run(0):
            result = bootstrap.register_autostart()
        self.assertTrue(result["registered"])
        self.assertEqual(result["task"], bootstrap.AUTOSTART_NAME)


class KeepalivePidTests(unittest.TestCase):
    def test_pid_vivo_detecta_proceso_actual_y_descarta_invalido(self) -> None:
        import os
        from harvester import cli

        self.assertTrue(cli._pid_vivo(os.getpid()))
        self.assertFalse(cli._pid_vivo(0))
        self.assertFalse(cli._pid_vivo(-1))
        self.assertFalse(cli._pid_vivo(99999999))


if __name__ == "__main__":
    unittest.main()