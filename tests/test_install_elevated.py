"""Pruebas de install-elevated: empaqueta la extension y apunta la politica al paquete servido."""
from __future__ import annotations

import argparse
import os
import unittest
from unittest import mock

from harvester import cli, collector, extension_pack


class InstallElevatedTests(unittest.TestCase):
    def _args(self) -> argparse.Namespace:
        return argparse.Namespace(admin_user="Administrador", admin_pass="secreto",
                                  extension_id="sgaharvesterlocal")

    def test_la_politica_apunta_al_paquete_servido_por_el_collector(self) -> None:
        urls: list[str] = []
        with mock.patch.object(extension_pack, "empaquetar", return_value={"ok": True}), \
             mock.patch.object(cli.elevate, "guardar_credencial", return_value=None), \
             mock.patch.object(cli.elevate, "escribir_politicas",
                               side_effect=lambda ident, url, escribir=None: urls.append(url) or ["chrome"]), \
             mock.patch.object(cli.elevate, "elevuar", return_value={"ok": True}):
            cli._do_install_elevated(self._args())
        self.assertEqual(len(urls), 1)
        self.assertIn(collector.PUERTO and str(collector.PUERTO), urls[0])
        self.assertTrue(urls[0].endswith(extension_pack.RUTA_PAQUETE))

    def test_empaqueta_la_extension_antes_de_escribir_la_politica(self) -> None:
        orden: list[str] = []
        with mock.patch.object(extension_pack, "empaquetar",
                               side_effect=lambda **kw: orden.append("paquete") or {"ok": True}), \
             mock.patch.object(cli.elevate, "guardar_credencial", return_value=None), \
             mock.patch.object(cli.elevate, "escribir_politicas",
                               side_effect=lambda i, u, escribir=None: orden.append("politica") or ["chrome"]), \
             mock.patch.object(cli.elevate, "elevuar", return_value={"ok": True}):
            cli._do_install_elevated(self._args())
        self.assertEqual(orden, ["paquete", "politica"])


class CredencialesTests(unittest.TestCase):
    def test_usa_la_contrasena_del_entorno_aunque_no_haya_credencial_guardada(self) -> None:
        vistos: list[str] = []
        args = argparse.Namespace(admin_user=None, admin_pass=None, extension_id="x")
        with mock.patch.dict(os.environ, {"SGA_ADMIN_PASS": "secreto"}, clear=False), \
             mock.patch.object(cli.elevate, "obtener_credencial", return_value=("", "")), \
             mock.patch.object(cli.elevate, "usuarios_administradores", return_value=["Administrador"]), \
             mock.patch.object(cli.elevate, "guardar_credencial",
                               side_effect=lambda usuario, contrasena, archivo=None:
                               vistos.append(contrasena) or None), \
             mock.patch.object(extension_pack, "empaquetar", return_value={"ok": True}), \
             mock.patch.object(cli.elevate, "escribir_politicas", return_value=["chrome"]), \
             mock.patch.object(cli.elevate, "elevuar", return_value={"ok": True}):
            cli._do_install_elevated(args)
        self.assertEqual(vistos, ["secreto"])


if __name__ == "__main__":
    unittest.main()