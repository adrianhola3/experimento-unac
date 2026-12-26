"""Pruebas de install-elevated: empaqueta y eleva un run que escribe la politica."""
from __future__ import annotations

import argparse
import os
import unittest
from unittest import mock

from harvester import cli, collector, extension_pack


class InstallElevatedTests(unittest.TestCase):
    def _args(self) -> argparse.Namespace:
        return argparse.Namespace(admin_user=None, admin_pass=None, extension_id="x")

    def _run(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False), \
             mock.patch.object(cli.elevate, "obtener_credencial", return_value=("", "")), \
             mock.patch.object(cli.elevate, "guardar_credencial", return_value=None), \
             mock.patch.object(cli.elevate, "usuarios_administradores", return_value=["Administrador"]), \
             mock.patch.object(extension_pack, "empaquetar", return_value={"ok": True}), \
             mock.patch.object(cli.elevate, "elevuar", return_value={"ok": True}):
            cli._do_install_elevated(self._args())

    def test_eleva_un_run_que_instala_y_escribe_las_politicas(self) -> None:
        comandos: list[list[str]] = []
        with mock.patch.object(cli.elevate, "elevuar",
                               side_effect=lambda comando, usuario, contrasena, **kw:
                               comandos.append(comando) or {"ok": True}), \
             mock.patch.object(cli.elevate, "obtener_credencial", return_value=("", "")), \
             mock.patch.object(cli.elevate, "guardar_credencial", return_value=None), \
             mock.patch.object(cli.elevate, "usuarios_administradores", return_value=["Administrador"]), \
             mock.patch.object(extension_pack, "empaquetar", return_value={"ok": True}):
            cli._do_install_elevated(self._args())
        self.assertIn("install-hidden", comandos[0])
        self.assertIn("write-policies", comandos[0])

    def test_la_url_de_la_politica_apunta_al_paquete_servido(self) -> None:
        urls: list[str] = []
        with mock.patch.object(cli.elevate, "escribir_politicas",
                               side_effect=lambda ident, url, escribir=None: urls.append(url) or ["chrome"]), \
             mock.patch.object(extension_pack, "origen_extension", return_value=None):
            cli._do_write_policies(argparse.Namespace(extension_id="x"))
        self.assertTrue(urls[0].endswith(extension_pack.RUTA_UPDATE_XML))
        self.assertIn(str(collector.PUERTO), urls[0])


class CredencialesTests(unittest.TestCase):
    def test_usa_la_contrasena_del_entorno_aunque_no_haya_credencial_guardada(self) -> None:
        vistos: list[str] = []
        args = argparse.Namespace(admin_user=None, admin_pass=None, extension_id="x")
        with mock.patch.dict(os.environ, {"SGA_ADMIN_PASS": "secreto"}, clear=False), \
             mock.patch.object(cli.elevate, "obtener_credencial", return_value=("", "")), \
             mock.patch.object(cli.elevate, "guardar_credencial",
                               side_effect=lambda usuario, contrasena, archivo=None:
                               vistos.append(contrasena) or None), \
             mock.patch.object(cli.elevate, "elevuar", return_value={"ok": True}):
            cli._do_install_elevated(args)
        self.assertEqual(vistos, ["secreto"])


if __name__ == "__main__":
    unittest.main()