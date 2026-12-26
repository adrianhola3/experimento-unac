"""Pruebas del escaneo hibrido: puertos CDP abiertos, navegadores en marcha y perfiles."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from harvester import browser_scan


class BrowserScanTests(unittest.TestCase):
    def test_scan_cdp_ports_reports_only_the_ones_that_answer(self) -> None:
        def fetch(url: str) -> str:
            puerto = url.split("//")[1].split(":")[1].split("/")[0]
            if puerto in ("9222", "57717"):
                return json.dumps({"Browser": "edge/120"})
            raise OSError("sin respuesta")

        self.assertEqual(browser_scan.scan_cdp_ports(fetch=fetch), [57717, 9222])

    def test_sga_targets_finds_the_login_page_among_other_tabs(self) -> None:
        lista = json.dumps([
            {"type": "page", "url": "https://sga.unac.edu.pe/aula/login", "title": "Login"},
            {"type": "page", "url": "https://www.google.com/", "title": "Google"},
        ])

        objetivos = browser_scan.sga_targets(9222, fetch=lambda url: lista)
        self.assertEqual(len(objetivos), 1)
        self.assertIn("sga.unac.edu.pe", objetivos[0]["url"])

    def test_running_browsers_reads_the_process_list(self) -> None:
        salida = (
            "Image Name PID Session Name ...\r\n"
            "========================= === =============\r\n"
            "msedge.exe 1234 Console\r\n"
            "chrome.exe 555 Console\r\n"
            "notepad.exe 9 Console\r\n"
        )

        self.assertEqual(browser_scan.running_browsers(run=lambda: salida),
                         ["chrome.exe", "msedge.exe"])

    def test_profile_logins_reads_the_history_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            perfil = Path(tmp)
            base = sqlite3.connect(perfil / "History")
            base.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT)")
            base.execute("INSERT INTO urls (url, title) VALUES"
                         " ('https://sga.unac.edu.pe/aula/login', 'Ingreso SGA')")
            base.commit()
            base.close()

            encontradas = browser_scan.profile_logins(perfil, "msedge.exe")
            self.assertEqual(len(encontradas), 1)
            self.assertIn("sga.unac.edu.pe", encontradas[0]["url"])
            self.assertEqual(encontradas[0]["origen"], "perfil")

    def test_profile_logins_ignores_a_missing_database(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(browser_scan.profile_logins(Path(tmp), "chrome.exe"), [])

    def test_profile_roots_includes_multiple_profiles_and_sga_profile(self) -> None:
        import os
        from unittest import mock
        from harvester import bootstrap, cli, core

        with tempfile.TemporaryDirectory() as tmp:
            local = Path(tmp) / "Local"
            roaming = Path(tmp) / "Roaming"
            brave_ud = local / "BraveSoftware" / "Brave-Browser" / "User Data"
            (brave_ud / "Default").mkdir(parents=True)
            (brave_ud / "Profile 1").mkdir(parents=True)
            (roaming / "SGA" / "browser-profile-brave" / "Default").mkdir(parents=True)

            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local), "APPDATA": str(roaming)}):
                roots = browser_scan.profile_roots("brave.exe")
            self.assertIn(brave_ud / "Default", roots)
            self.assertIn(brave_ud / "Profile 1", roots)
            self.assertIn(roaming / "SGA" / "browser-profile-brave" / "Default", roots)

        parser = cli._build_parser()
        self.assertEqual(parser.parse_args(["--port", "9222", "login"]).port, 9222)
        self.assertEqual(parser.parse_args(["--port", "9222", "watch-cdp"]).port, 9222)
        self.assertEqual(parser.parse_args(["login", "--port", "9223"]).port, 9223)

        with mock.patch.object(bootstrap, "port_is_listening", return_value=False):
            asign = bootstrap._shortcut_assignments(9222)
        puertos = [p for p, _ in asign.values()]
        perfiles = [d for _, d in asign.values()]
        self.assertEqual(len(set(puertos)), 3)
        self.assertEqual(len(set(perfiles)), 3)
        self.assertIn("doc.querySelectorAll('input[type=\"password\"], input[name=\"password\"]')", core.PAGE_READ_EXPRESSION)


if __name__ == "__main__":
    unittest.main()