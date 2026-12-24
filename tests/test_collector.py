"""Pruebas del collector local: recibe la contrasena que envia la extension."""
from __future__ import annotations

import unittest

from harvester import collector


class CollectorTests(unittest.TestCase):
    def test_procesa_la_contrasena_y_el_usuario_del_login(self) -> None:
        vistos: list[dict] = []

        def guardar(datos: dict) -> dict:
            vistos.append(datos)
            return {"id": 8}

        resultado = collector.procesar(
            {"clave": "979934120071004a", "usuario": "2325220305"}, guardar=guardar)
        self.assertTrue(resultado["ok"])
        self.assertEqual(vistos[0]["clave_sga"], "979934120071004a")
        self.assertEqual(vistos[0]["usuario_sga"], "2325220305")
        self.assertEqual(resultado["fila"]["id"], 8)

    def test_rechaza_una_lectura_sin_contrasena(self) -> None:
        resultado = collector.procesar({"clave": "", "usuario": "123"},
                                       guardar=lambda datos: {"id": 1})
        self.assertFalse(resultado["ok"])
        self.assertIn("error", resultado)

    def test_un_fallo_al_guardar_no_rompe_el_collector(self) -> None:
        def guardar(datos: dict) -> dict:
            raise OSError("sin base")

        resultado = collector.procesar({"clave": "abc", "usuario": "1"}, guardar=guardar)
        self.assertFalse(resultado["ok"])
        self.assertIn("sin base", resultado["error"])


if __name__ == "__main__":
    unittest.main()