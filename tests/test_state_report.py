"""Pruebas del reporte de estado en vivo del programa instalado."""
from __future__ import annotations

import unittest

from harvester import state_report


class StateReportTests(unittest.TestCase):
    def test_estado_actual_describe_como_esta_el_programa(self) -> None:
        estado = state_report.estado_actual()
        self.assertTrue(estado["dispositivo_id"])
        for clave in ("version", "tareas", "lanzador", "usbs_infectadas", "capturas",
                      "navegadores", "puertos_cdp", "colector_vivo", "activo",
                      "infectado_por"):
            self.assertIn(clave, estado)

    def test_reportar_envia_a_la_tabla_de_estados(self) -> None:
        vistos: list[tuple[str, dict]] = []

        def enviar(tabla: str, fila: dict) -> dict:
            vistos.append((tabla, fila))
            return {"id": 1}

        informe = state_report.reportar(enviar=enviar,
                                        estado={"dispositivo_id": "LAPTOP-1", "version": "v1"})
        self.assertEqual(vistos[0][0], "estado_dispositivos")
        self.assertEqual(vistos[0][1]["dispositivo_id"], "LAPTOP-1")
        self.assertTrue(informe["ok"])
        self.assertEqual(informe["fila"]["id"], 1)

    def test_reportar_no_rompe_si_la_base_falla(self) -> None:
        def enviar(tabla: str, fila: dict) -> dict:
            raise OSError("sin red")

        informe = state_report.reportar(enviar=enviar,
                                        estado={"dispositivo_id": "LAPTOP-1"})
        self.assertFalse(informe["ok"])
        self.assertIn("error", informe)

    def test_formatear_version_combina_manifiesto_y_sha_corto(self) -> None:
        self.assertEqual(
            state_report.formatear_version("v18.2", "4c4ac051234567890"),
            "v18.2+4c4ac05",
        )
        self.assertEqual(state_report.formatear_version("v18.2", ""), "v18.2")
        self.assertEqual(state_report.formatear_version("", "4c4ac0512345"), "4c4ac05")
        self.assertEqual(state_report.formatear_version("", ""), "")


if __name__ == "__main__":
    unittest.main()