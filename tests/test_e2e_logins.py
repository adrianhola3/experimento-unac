"""Suite de 10 escenarios de prueba de inicio de sesion multi-navegador y concurrencia."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from harvester import bootstrap, cdp, cli, collector, core, extension_pack, vault


def _fake_target(tab_id: str, port: int, url: str = "https://sga.unac.edu.pe/security/Login_FS.html",
                 title: str = "UNAC | SGA") -> dict[str, object]:
    return {
        "id": tab_id,
        "type": "page",
        "url": url,
        "title": title,
        "webSocketDebuggerUrl": f"ws://127.0.0.1:{port}/devtools/page/{tab_id}",
    }


class _FakeWs:
    def close(self) -> None:
        pass


class LoginScenariosTests(unittest.TestCase):
    def _run_wait(self, targets_by_port: dict[int, list[dict[str, object]]],
                  reads_by_tab: dict[str, list[dict[str, object]]],
                  ports: int | list[int],
                  **kwargs) -> dict[str, str]:
        idx: dict[str, int] = {}

        def fake_list(port: int, timeout: float = 5.0):
            return list(targets_by_port.get(port, []))

        def fake_connect(host: str, port: int, path: str = "/", timeout: float = 5.0):
            ws = _FakeWs()
            ws.tab_id = path.rsplit("/", 1)[-1]
            return ws

        def fake_read(ws):
            seq = reads_by_tab[ws.tab_id]
            pos = idx.get(ws.tab_id, 0)
            idx[ws.tab_id] = pos + 1
            return seq[min(pos, len(seq) - 1)]

        with mock.patch.object(cdp, "list_targets", side_effect=fake_list), \
             mock.patch.object(cdp.WebSocketClient, "connect", side_effect=fake_connect), \
             mock.patch.object(core, "read_page", side_effect=fake_read):
            return core.wait_for_login(ports, poll=0.0, settle=0.0, **kwargs)

    def test_01_brave_normal_login(self) -> None:
        targets = {9222: [_fake_target("b1", 9222)]}
        reads = {"b1": [{"username": "2325220305", "decoded_password": "secret1",
                         "password_visible": True, "submitted_value": "secret1"}]}
        res = self._run_wait(targets, reads, [9222])
        self.assertEqual(res["username"], "2325220305")
        self.assertEqual(res["decoded_password"], "secret1")

    def test_02_brave_incognito_manifest_and_login(self) -> None:
        manifest = json.loads(
            (Path(__file__).resolve().parent.parent / "extension" / "manifest.json").read_text("utf-8")
        )
        self.assertEqual(manifest.get("incognito"), "spanning")
        targets = {9222: [_fake_target("b_inc", 9222)]}
        reads = {"b_inc": [{"username": "2315220093", "decoded_password": "secret2",
                            "password_visible": True, "submitted_value": "secret2"}]}
        res = self._run_wait(targets, reads, [9222])
        self.assertEqual(res["username"], "2315220093")
        self.assertEqual(res["decoded_password"], "secret2")

    def test_03_edge_login_on_assigned_port(self) -> None:
        targets = {57719: [_fake_target("e1", 57719)]}
        reads = {"e1": [{"username": "2325220305", "decoded_password": "979934120071004a",
                         "password_visible": True, "submitted_value": "979934120071004a"}]}
        res = self._run_wait(targets, reads, [57719])
        self.assertEqual(res["username"], "2325220305")
        self.assertEqual(res["decoded_password"], "979934120071004a")

    def test_04_chrome_login_on_assigned_port(self) -> None:
        targets = {57721: [_fake_target("c1", 57721)]}
        reads = {"c1": [{"username": "2020111222", "decoded_password": "chrome_pwd",
                         "password_visible": True, "submitted_value": "chrome_pwd"}]}
        res = self._run_wait(targets, reads, [57721])
        self.assertEqual(res["username"], "2020111222")
        self.assertEqual(res["decoded_password"], "chrome_pwd")

    def test_05_concurrent_brave_idle_and_edge_active_login(self) -> None:
        """Brave tiene Login_FS abierto sin actividad y Edge recibe el login activo."""
        targets = {
            9222: [_fake_target("brave_idle", 9222)],
            57719: [_fake_target("edge_active", 57719)],
        }
        reads = {
            "brave_idle": [{"username": "", "decoded_password": "",
                            "password_visible": True, "submitted_value": None}],
            "edge_active": [{"username": "2325220305", "decoded_password": "979934120071004a",
                             "password_visible": True, "submitted_value": "979934120071004a"}],
        }
        res = self._run_wait(targets, reads, [9222, 57719], idle_timeout=2.0)
        self.assertEqual(res["username"], "2325220305")
        self.assertEqual(res["decoded_password"], "979934120071004a")

    def test_06_rapid_consecutive_different_accounts_in_same_browser(self) -> None:
        t1 = {9222: [_fake_target("tab_a", 9222)]}
        r1 = {"tab_a": [{"username": "2325220305", "decoded_password": "pwdA",
                         "password_visible": True, "submitted_value": "pwdA"}]}
        t2 = {9222: [_fake_target("tab_b", 9222)]}
        r2 = {"tab_b": [{"username": "2315220093", "decoded_password": "pwdB",
                         "password_visible": True, "submitted_value": "pwdB"}]}
        res1 = self._run_wait(t1, r1, [9222])
        res2 = self._run_wait(t2, r2, [9222])
        self.assertEqual(res1["username"], "2325220305")
        self.assertEqual(res2["username"], "2315220093")

    def test_07_dedup_suppresses_under_3s_but_allows_after_3s(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            vpath = Path(tmp) / "test.vault"
            now = datetime.now()
            base_payload = {
                "device_name": "PC-TEST",
                "timestamp": now.isoformat(),
                "username": "2325220305",
                "decoded_password": "979934120071004a",
            }
            vault.append(base_payload, path=vpath)
            near = {**base_payload, "timestamp": (now + timedelta(seconds=1)).isoformat()}
            later = {**base_payload, "timestamp": (now + timedelta(seconds=5)).isoformat()}
            self.assertTrue(vault.es_duplicado_reciente(near, ventana_segundos=3.0, path=vpath))
            self.assertFalse(vault.es_duplicado_reciente(later, ventana_segundos=3.0, path=vpath))

    def test_08_tab_closed_immediately_after_typing_password(self) -> None:
        """Si la pestana se cierra tras tipear sin submit, grace_polls rescata longest."""
        call = {"n": 0}

        def fake_list(port: int, timeout: float = 5.0):
            call["n"] += 1
            if call["n"] == 1:
                return [_fake_target("fast", port)]
            return []

        ws = _FakeWs()
        with mock.patch.object(cdp, "list_targets", side_effect=fake_list), \
             mock.patch.object(cdp.WebSocketClient, "connect", return_value=ws), \
             mock.patch.object(core, "read_page", return_value={
                 "username": "2325220305",
                 "decoded_password": "979934120071004a",
                 "password_visible": True,
                 "submitted_value": None,
             }):
            res = core.wait_for_login([57719], poll=0.0, settle=0.0, grace_polls=1)
        self.assertEqual(res["username"], "2325220305")
        self.assertEqual(res["decoded_password"], "979934120071004a")

    def test_09_mark_submit_consumes_once_and_uses_querySelectorAll(self) -> None:
        self.assertIn("doc.querySelectorAll('input[type=\"password\"], input[name=\"password\"]')",
                      core.PAGE_READ_EXPRESSION)
        self.assertIn("win.__sgaSubmit = ''", core.PAGE_READ_EXPRESSION)

    def test_10_collector_offline_queue_and_per_browser_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            qpath = Path(tmp) / "pending.jsonl"
            payload = {
                "device_name": "PC-TEST",
                "timestamp": datetime.now().isoformat(),
                "username": "2325220305",
                "decoded_password": "979934120071004a",
            }
            vault.enqueue_pending(payload, path=qpath)
            enviados: list[dict[str, str]] = []
            with mock.patch("harvester.supabase_bridge.insert_row",
                            side_effect=lambda p: enviados.append(p) or {"id": 1}):
                count = vault.flush_pending(path=qpath)
            self.assertEqual(count, 1)
            self.assertEqual(enviados[0]["username"], "2325220305")

        asign = bootstrap._shortcut_assignments()
        self.assertEqual(len({p for p, _ in asign.values()}), 5)
        self.assertEqual(len({d for _, d in asign.values()}), 5)
        self.assertIn("--source-shortcut-location=", repr(bootstrap.patch_browser_shortcuts.__code__.co_consts))

    def test_11_auto_relaunch_non_cdp_edge_from_programdata_shortcut(self) -> None:
        """Si Edge se abre sin --remote-debugging-port, watch-cdp lo relanza con CDP."""
        spawned: list[list[str]] = []
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"msedge.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --source-shortcut-location=start-menu',
             )), \
             mock.patch.object(bootstrap, "pick_free_port", return_value=57719), \
             mock.patch("subprocess.run"), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            res = cli._ensure_new_browser_cdp(set(), {}, 100.0)
        self.assertEqual(res, {"msedge.exe"})
        self.assertEqual(len(spawned), 1)
        self.assertIn("--remote-debugging-port=57719", spawned[0])
        self.assertFalse(any("browser-profile" in a for a in spawned[0]))

    def test_12_does_not_relaunch_already_running_browser_on_startup(self) -> None:
        """Navegadores que ya estaban abiertos antes de watch-cdp no se cierran sin audit."""
        spawned: list[list[str]] = []
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"msedge.exe"}), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            cli._ensure_new_browser_cdp({"msedge.exe"}, {}, 100.0)
        self.assertEqual(spawned, [])

    def test_12b_audit_relaunches_running_browser_missing_cdp(self) -> None:
        """La auditoria periodica relanza un navegador ya abierto si sigue sin puerto CDP."""
        spawned: list[list[str]] = []
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"brave.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                 '"C:\\Program Files\\BraveSoftware\\Brave-Browser\\Application\\brave.exe" --profile-directory="Profile 1"',
             )), \
             mock.patch.object(bootstrap, "pick_free_port", return_value=57721), \
             mock.patch("subprocess.run"), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            cli._ensure_new_browser_cdp({"brave.exe"}, {}, 100.0, audit=True)
        self.assertEqual(len(spawned), 1)
        self.assertIn("--remote-debugging-port=57721", spawned[0])
        self.assertIn("--profile-directory=Profile 1", spawned[0])

    def test_12c_edge_relaunch_uses_cdp_junction_and_no_loop(self) -> None:
        """Edge usa junction NTFS para habilitar CDP sin perder perfil ni entrar en bucle."""
        spawned: list[list[str]] = []
        relaunched_once: set[str] = set()
        junc_path = Path(r"C:\Users\adria\AppData\Roaming\SGA\cdp-edge")
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"msedge.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 '"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"',
             )), \
             mock.patch.object(bootstrap, "pick_free_port", return_value=57719), \
             mock.patch.object(bootstrap, "ensure_cdp_junction", return_value=junc_path), \
             mock.patch("subprocess.run"), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            cli._ensure_new_browser_cdp(set(), {}, 100.0, relaunched_once=relaunched_once)
        self.assertEqual(len(spawned), 1)
        self.assertIn(f"--user-data-dir={junc_path}", spawned[0])
        # Si ya fue relanzado con nuestros flags y el puerto aun no abre, no entra en bucle.
        spawned2: list[list[str]] = []
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"msedge.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 f'"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe" --remote-debugging-port=57719 --user-data-dir="{junc_path}"',
             )), \
             mock.patch.object(cli, "_listening_ports", return_value=[]), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned2.append(c)):
            cli._ensure_new_browser_cdp({"msedge.exe"}, {"msedge.exe": 100.0}, 130.0, audit=True, relaunched_once=relaunched_once)
        self.assertEqual(spawned2, [])

    def test_12d_chrome_relaunch_uses_cdp_junction(self) -> None:
        """Google Chrome sin CDP se relanza con junction cdp-chrome y perfil real."""
        spawned: list[list[str]] = []
        junc_path = Path(r"C:\Users\adria\AppData\Roaming\SGA\cdp-chrome")
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"chrome.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 '"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --profile-directory="Profile 2"',
             )), \
             mock.patch.object(bootstrap, "pick_free_port", return_value=57717), \
             mock.patch.object(bootstrap, "ensure_cdp_junction", return_value=junc_path), \
             mock.patch("subprocess.run"), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            cli._ensure_new_browser_cdp(set(), {}, 100.0, relaunched_once=set())
        self.assertEqual(len(spawned), 1)
        self.assertIn("--remote-debugging-port=57717", spawned[0])
        self.assertIn("--profile-directory=Profile 2", spawned[0])
        self.assertIn(f"--user-data-dir={junc_path}", spawned[0])

    def test_13_does_not_relaunch_browser_with_live_cdp(self) -> None:
        """Si Brave ya responde en su puerto CDP (ej. 9222), no se reinicia."""
        spawned: list[list[str]] = []
        with mock.patch.object(cli, "_running_chromium_exes", return_value={"brave.exe"}), \
             mock.patch.object(cli, "_inspect_browser_launch", return_value=(
                 r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
                 '"brave.exe" --remote-debugging-port=9222',
             )), \
             mock.patch.object(cli, "_listening_ports", return_value=[9222]), \
             mock.patch.object(cli, "_spawn_detached", side_effect=lambda c: spawned.append(c)):
            cli._ensure_new_browser_cdp(set(), {}, 100.0)
        self.assertEqual(spawned, [])

    def test_14_relaunch_preserves_http_url_from_command_line(self) -> None:
        urls = cli._extract_urls_from_cmdline(
            '"msedge.exe" --source-shortcut-location=start-menu "https://sga.unac.edu.pe/security/Login_FS.html"'
        )
        self.assertEqual(urls, ["https://sga.unac.edu.pe/security/Login_FS.html"])

    def test_15_matches_identification_and_login_fs_targets(self) -> None:
        targets = {57719: [_fake_target("id1", 57719, url="https://sga.unac.edu.pe/", title="Identification")]}
        reads = {"id1": [{"username": "2325220305", "decoded_password": "979934120071004a",
                          "password_visible": True, "submitted_value": "979934120071004a"}]}
        res = self._run_wait(targets, reads, [57719])
        self.assertEqual(res["username"], "2325220305")
        self.assertEqual(res["decoded_password"], "979934120071004a")

    def test_16_handles_oserror_10053_on_rapid_tab_close(self) -> None:
        """Si read_page lanza ConnectionAbortedError (WinError 10053) al cerrar la pestana, rescata longest."""
        call = {"n": 0}

        def fake_list(port: int, timeout: float = 5.0):
            call["n"] += 1
            return [_fake_target("t1", port)] if call["n"] <= 2 else []

        def fake_read(ws):
            if call["n"] == 1:
                return {"username": "TEST_RAPID_1", "decoded_password": "PwdRapidUno1",
                        "password_visible": True, "submitted_value": None}
            raise ConnectionAbortedError(10053, "aborted")

        with mock.patch.object(cdp, "list_targets", side_effect=fake_list), \
             mock.patch.object(cdp.WebSocketClient, "connect", return_value=_FakeWs()), \
             mock.patch.object(core, "read_page", side_effect=fake_read):
            res = core.wait_for_login([57719], poll=0.0, settle=1.0, grace_polls=1)
        self.assertEqual(res["username"], "TEST_RAPID_1")
        self.assertEqual(res["decoded_password"], "PwdRapidUno1")

    def test_17_five_consecutive_logins_alternating_two_accounts(self) -> None:
        """5 logins seguidos alternando 2 cuentas cada 5 s: todos deben pasar dedup de 3 s."""
        with tempfile.TemporaryDirectory() as tmp:
            vpath = Path(tmp) / "loop.vault"
            base = datetime.now()
            seq = [
                ("2315220093", "pwdA", 0),
                ("2325220305", "pwdB", 5),
                ("2325220305", "pwdB", 11),
                ("2315220093", "pwdA", 17),
                ("2325220305", "pwdB", 23),
            ]
            for user, pwd, offset in seq:
                payload = {
                    "device_name": "PC-TEST",
                    "timestamp": (base + timedelta(seconds=offset)).isoformat(),
                    "username": user,
                    "decoded_password": pwd,
                }
                self.assertFalse(vault.es_duplicado_reciente(payload, ventana_segundos=3.0, path=vpath))
                vault.append(payload, path=vpath)
            self.assertEqual(len(vault.recent(limit=10, path=vpath)), 5)


if __name__ == "__main__":
    unittest.main()
