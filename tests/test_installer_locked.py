"""Pruebas de la instalacion cuando un archivo destino esta en uso."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import installer


class LockedFileTests(unittest.TestCase):
    def test_un_archivo_en_uso_no_rompe_la_instalacion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp) / "fuente"
            destino = Path(tmp) / "instalado"
            (raiz / "harvester").mkdir(parents=True)
            (raiz / "harvester.py").write_text("print(1)\n", encoding="utf-8")
            (raiz / "harvester" / "core.py").write_text("x = 1\n", encoding="utf-8")

            original = shutil.copy2

            def copiar(src, dst, **kw):
                if Path(src).name == "harvester.py":
                    raise PermissionError(13, "en uso")
                return original(src, dst, **kw)

            with mock.patch.object(shutil, "copy2", copiar):
                copiados = installer._copiar_archivos(raiz, destino)

            self.assertFalse(any(p.endswith("harvester.py") for p in copiados))
            self.assertTrue(any(p.endswith("core.py") for p in copiados))
            self.assertTrue((destino / "harvester" / "core.py").exists())


if __name__ == "__main__":
    unittest.main()