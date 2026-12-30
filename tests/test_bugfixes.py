"""Regresion para correcciones de vault, updater, core y elevate."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import core, elevate, supabase_bridge, updater, vault


class VaultFlushTests(unittest.TestCase):
    def test_flush_pending_descarta_permanent_bridge_error_sin_bloquear_cola(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pending = Path(tmp) / "pending.json"
            vault.enqueue_pending({"device_name": "PC1", "username": ""}, path=pending)
            vault.enqueue_pending({"device_name": "PC1", "username": "2020001"}, path=pending)

            enviados: list[dict[str, str]] = []

            def sender(entry: dict[str, str]) -> dict[str, int]:
                if not entry.get("username"):
                    raise supabase_bridge.PermanentBridgeError("sin username")
                enviados.append(entry)
                return {"id": 1}

            sent = vault.flush_pending(sender=sender, path=pending)
            self.assertEqual(sent, 1)
            self.assertEqual(len(enviados), 1)
            self.assertEqual(enviados[0]["username"], "2020001")
            self.assertFalse(pending.exists())


class UpdaterAtomicWriteTests(unittest.TestCase):
    def test_escribir_atomico_tolera_oserror_sin_romper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            objetivo = Path(tmp) / "bloqueado.py"
            objetivo.write_text("viejo", encoding="utf-8")
            with mock.patch("os.replace", side_effect=PermissionError("locked")):
                ok = updater._escribir_atomico(objetivo, "nuevo")
            self.assertFalse(ok)
            self.assertEqual(objetivo.read_text(encoding="utf-8"), "viejo")


class CoreSettleErrorTests(unittest.TestCase):
    def test_wait_for_login_no_revienta_si_relectura_lanza_core_error(self) -> None:
        llamadas = {"n": 0}

        def fake_read(_ws: object) -> dict[str, object]:
            llamadas["n"] += 1
            if llamadas["n"] == 1:
                return {"username": "u1", "decoded_password": "secret", "password_visible": True}
            raise core.CoreError("json invalido")

        tabs = [{"id": "t1", "type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/1",
                 "url": "https://sga.unac.edu.pe/security/Login", "title": "UNAC | SGA"}]
        with (
            mock.patch.object(core.cdp, "list_targets", return_value=tabs),
            mock.patch.object(core.cdp.WebSocketClient, "connect", return_value=mock.MagicMock()),
            mock.patch.object(core, "read_page", side_effect=fake_read),
            mock.patch.object(core.time, "sleep"),
        ):
            # Si CoreError se captura en la relectura, debe continuar y terminar por timeout
            # sin propagar CoreError.
            with self.assertRaises(core.CoreError) as ctx:
                core.wait_for_login(
                    port=9222,
                    stable_reads=1,
                    settle=0.1,
                    timeout=0.05,
                )
            self.assertNotIn("json invalido", str(ctx.exception))
            self.assertIn("timeout", str(ctx.exception))


class ElevateQuotingTests(unittest.TestCase):
    def test_comando_elevado_entrecomilla_bat_con_espacios(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp) / "Carpeta Con Espacios"
            cmd_largo = ["python", "harvester.py", "install-hidden"] + ["--flag=" + "x" * 60] * 5
            res = elevate._comando_elevado(cmd_largo, "admin", "pass", "SGA", carpeta=carpeta)
            tr_idx = res.index("/tr") + 1
            self.assertTrue(res[tr_idx].startswith('"') and res[tr_idx].endswith('"'))
            self.assertIn("Carpeta Con Espacios", res[tr_idx])
