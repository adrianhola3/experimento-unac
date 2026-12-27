"""Diagnostico de la instalacion del destino y reparacion sin reinstalacion ciega (S1).

estado_instalacion() clasifica el destino como sano|ausente|desactualizado|roto;
reparar_destino() actua segun el estado: nada si sano, instalar normal si ausente,
repair silencioso si desactualizado, limpieza + reinstalacion si roto."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import installer


def _fuente_con_archivos() -> Path:
    """Fuente minima tipo workspace/payload: harvester.py + modulo + extension."""
    fuente = Path(tempfile.mkdtemp())
    # Misma forma que la fuente de trabajo real: raiz del repo + harvester/.
    (fuente / "app.py").write_text("# app\n", encoding="utf-8")
    (fuente / "harvester.py").write_text("# harvester\n", encoding="utf-8")
    (fuente / "harvester").mkdir()
    for modulo in ("__init__.py", "core.py", "collector.py"):
        (fuente / "harvester" / modulo).write_text(f"# {modulo}\n", encoding="utf-8")
    (fuente / "extension").mkdir()
    (fuente / "extension" / "content.js").write_text("// content\n", encoding="utf-8")
    return fuente


class _EntornoTemporal(unittest.TestCase):
    """Aislamiento del entorno: LOCALAPPDATA/APPDATA apuntan a temporales."""

    def setUp(self) -> None:
        self.temp = Path(tempfile.mkdtemp())
        self.localappdata = self.temp / "LocalAppData"
        self.appdata = self.temp / "AppData"
        self._env = mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self.localappdata), "APPDATA": str(self.appdata)},
        )
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()


class EstadoInstalacionTests(_EntornoTemporal):
    def test_ausente_sin_directorio_de_instalacion(self) -> None:
        """Sin %LOCALAPPDATA%\\Respaldos: no hay instalacion, estado ausente."""
        self.assertEqual(installer.estado_instalacion(), ("ausente", None))

    def test_roto_directorio_vacio_sin_harvester_py(self) -> None:
        """El directorio existe pero no hay harvester.py adentro: estado roto."""
        destino = installer.install_dir()
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "algo.log").write_text("basura\n", encoding="utf-8")
        self.assertEqual(installer.estado_instalacion(), ("roto", None))

    def test_desactualizado_marca_con_version_distinta(self) -> None:
        """Instalacion completa pero el marker no coincide con la fuente actual."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        installer.install(source=fuente, target=destino)
        # Instalacion completa (marker escrito a la version de la fuente)...
        destino.joinpath(installer.MARKER_NAME).write_text(
            "version-vieja-distinta", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            self.assertEqual(installer.estado_instalacion(),
                             ("desactualizado", installer._fuente_version(fuente)))

    def test_sano_marca_coincide_con_fuente_actual(self) -> None:
        """Instalacion completa y marker igual a la huella de la fuente: sano."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        esperado = installer._fuente_version(fuente)
        installer.install(source=fuente, target=destino)
        destino.joinpath(installer.MARKER_NAME).write_text(esperado, encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            self.assertEqual(installer.estado_instalacion(), ("sano", esperado))


class RepararDestinoTests(_EntornoTemporal):
    def test_sano_no_hace_nada(self) -> None:
        """Con instalacion sana no se copia ni reescribe nada."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        esperado = installer._fuente_version(fuente)
        installer.install(source=fuente, target=destino)
        destino.joinpath(installer.MARKER_NAME).write_text(esperado, encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "_copiar_uno") as copiar, \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "sano")
        copiar.assert_not_called()
        tareas.assert_not_called()

    def test_ausente_instala_normal(self) -> None:
        """Sin instalacion previa: repair Instala desde la fuente y marca el destino."""
        fuente = _fuente_con_archivos()
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            resultado = installer.reparar_destino()
        destino = installer.install_dir()
        self.assertEqual(resultado["estado"], "ausente")
        self.assertTrue((destino / "harvester.py").exists())
        self.assertTrue((destino / "extension" / "content.js").exists())
        self.assertEqual(destino.joinpath(installer.MARKER_NAME).read_text(encoding="utf-8"),
                         resultado["version"])

    def test_desactualizado_re_copya_y_escribe_marca_nueva(self) -> None:
        """Desactualizado: re-copia lo que cambio, revive la persistencia y actualiza el marker."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        viejo = destination_file = destino / "harvester.py"
        viejo.write_text("# viejísimo\n", encoding="utf-8")
        destino.joinpath(installer.MARKER_NAME).write_text("v-ieja", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "desactualizado")
        self.assertEqual(destination_file.read_text(encoding="utf-8"), "# harvester\n")
        self.assertEqual(destino.joinpath(installer.MARKER_NAME).read_text(encoding="utf-8"),
                         fuente_version := installer._fuente_version(fuente))
        tareas.assert_called_once()

    def test_roto_limpia_restos_y_reinstala(self) -> None:
        """Roto: borra el directorio y reinstala completo desde la fuente."""
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        (destino / "restos.log").write_text("basura\n", encoding="utf-8")
        sub = destino / "harvester"
        sub.mkdir()
        (sub / "muerto.py").write_text("#模块 muerto\n", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=_fuente_con_archivos()), \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "roto")
        self.assertFalse((destino / "restos.log").exists())
        self.assertTrue((destino / "harvester.py").exists())
        tareas.assert_called_once()

    def test_reparacion_revive_daemons_muertos(self) -> None:
        """Si .pid apuntan a procesos caidos, la reparacion ejecuta el keepalive que reviv""" + "e."
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        (destino / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (destino / "collector.pid").write_text("99999999", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "_pid_vivo", return_value=False), \
                mock.patch.object(installer.subprocess, "Popen") as popen:
            installer.reparar_destino()
        self.assertTrue(popen.called)


if __name__ == "__main__":
    unittest.main()