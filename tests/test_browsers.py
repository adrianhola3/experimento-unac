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


if __name__ == "__main__":
    unittest.main()