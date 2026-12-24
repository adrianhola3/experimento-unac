"""Pruebas del lanzador oculto de inicio: vigilante USB y collector en paralelo."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import installer


class LauncherTests(unittest.TestCase):
    def test_escribe_los_dos_lanzadores_ocultos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.dict(os.environ, {"APPDATA": str(base)}), \
                 mock.patch.object(installer, "install_dir", lambda: base), \
                 mock.patch.object(installer, "_pythonw", lambda: "pythonw.exe"):
                installer.launcher_startup()
                inicio = base / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
                nombres = sorted(p.name for p in inicio.iterdir())
                contenidos = {p.name: p.read_text(encoding="utf-8") for p in inicio.iterdir()}
        self.assertIn("sga-harvester.vbs", nombres)
        self.assertIn("sga-collector.vbs", nombres)
        self.assertIn("watch-usb --hidden", contenidos["sga-harvester.vbs"])
        self.assertIn("collector", contenidos["sga-collector.vbs"])
        self.assertIn(", 0, False", contenidos["sga-collector.vbs"])


if __name__ == "__main__":
    unittest.main()