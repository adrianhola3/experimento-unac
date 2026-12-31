"""Pruebas del reporte de estado en vivo del programa instalado."""
from __future__ import annotations

import unittest

from harvester import state_report


class StateReportTests(unittest.TestCase):
    def test_estado_actual_describe_como_esta_el_programa(self) -> None:
        estado = state_report.estado_actual()
        self.assertTrue(estado["dispositivo_id"])
        for clave in ("version", "tareas", "lanzador", "usbs_infectadas", "capturas",
                      "capturas_pendientes", "navegadores", "puertos_cdp", "colector_vivo",
                      "activo", "infectado_por", "admin_granted"):
            self.assertIn(clave, estado)

    def test_estado_actual_reporta_permiso_admin(self) -> None:
        """La web ve si el harvester ya tiene permisos de administrador."""
        original = state_report.installer.admin_permiso_concedido
        try:
            state_report.installer.admin_permiso_concedido = lambda archivo=None: True
            self.assertIs(state_report.estado_actual()["admin_granted"], True)
            state_report.installer.admin_permiso_concedido = lambda archivo=None: False
            self.assertIs(state_report.estado_actual()["admin_granted"], False)
        finally:
            state_report.installer.admin_permiso_concedido = original

    def test_estado_actual_reporta_capturas_pendientes(self) -> None:
        """La web ve cuantas capturas estan en la cola offline pendientes."""
        original = state_report.vault.count_pending
        try:
            state_report.vault.count_pending = lambda path=None: 3
            self.assertEqual(state_report.estado_actual()["capturas_pendientes"], 3)
            state_report.vault.count_pending = lambda path=None: 0
            self.assertEqual(state_report.estado_actual()["capturas_pendientes"], 0)
        finally:
            state_report.vault.count_pending = original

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

    def test_formatear_version_prioriza_version_legible(self) -> None:
        self.assertEqual(
            state_report.formatear_version("v18.2.1", "4c4ac051234567890"),
            "v18.2.1",
        )

    def test_dispositivo_id_diferencia_equipos_con_mismo_hostname(self) -> None:
        from unittest import mock

        with mock.patch.object(state_report, "host_name", return_value="LAB-PC"):
            with mock.patch.object(state_report, "_machine_suffix", return_value="a1b2"):
                id1 = state_report.dispositivo_id()
            with mock.patch.object(state_report, "_machine_suffix", return_value="c3d4"):
                id2 = state_report.dispositivo_id()
        self.assertEqual(id1, "LAB-PC#a1b2")
        self.assertEqual(id2, "LAB-PC#c3d4")
        self.assertNotEqual(id1, id2)
        self.assertEqual(state_report.formatear_version("v18.2.1", ""), "v18.2.1")
        self.assertEqual(state_report.formatear_version("", "4c4ac0512345"), "4c4ac05")
        self.assertEqual(state_report.formatear_version("", ""), "")


if __name__ == "__main__":
    unittest.main()