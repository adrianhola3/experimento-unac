"""RED: el harvester pide administrador en cada logon hasta que se concede."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import installer


class AdminElevationTests(unittest.TestCase):
    def test_registra_tarea_onlogon_que_pide_admin(self) -> None:
        comandos: list[list[str]] = []
        resultado = installer.pedir_admin_al_arrancar(
            ejecutar=lambda comando: comandos.append(comando) or 0)
        self.assertEqual(resultado["tarea"], "SGAKeyHarvesterAdminPrompt")
        self.assertTrue(any("/sc" in c and "ONLOGON" in c for c in comandos))
        # El comando apunta al helper que dispara UAC (no a pythonw directo).
        self.assertTrue(any(".bat" in " ".join(c).lower() for c in comandos))

    def test_el_helper_escribe_estado_cuando_se_concede(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "admin-granted.flag"
            self.assertFalse(installer.admin_permiso_concedido(archivo=flag))
            installer.marcar_admin_concedido(archivo=flag)
            self.assertTrue(flag.is_file())
            self.assertTrue(installer.admin_permiso_concedido(archivo=flag))

    def test_no_vuelve_a_pedir_si_ya_fue_concedido(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archivo_estado = Path(tmp) / "estado.json"
            comandos: list[list[str]] = []
            # Simula lo que hace el helper tras ganar UAC (S3): marca concedido.
            installer.marcar_admin_concedido(archivo=archivo_estado)
            with mock.patch.object(installer, "_ARCHIVO_ESTADO_ADMIN", archivo_estado):
                resultado = installer.pedir_admin_al_arrancar(
                    ejecutar=lambda comando: comandos.append(comando) or 0)
            self.assertFalse(resultado["pedi"])
            self.assertEqual(comandos, [])

    def test_el_bat_helper_rechaza_salta_y_acepta_instala(self) -> None:
        contenido = installer.contenido_helper_admin().lower()
        # Sin concesion previa: lanza UAC explicito y escribe el estado al ganar.
        self.assertIn("start-process", contenido)
        self.assertIn("-verb runas", contenido)
        # Instala todo con privilegios (S3): install-hidden + write-policies.
        self.assertIn("install-hidden", contenido)
        self.assertIn("write-policies", contenido)
        # La marca de concedido se escribe solo tras exito real del comando elevado.
        self.assertIn("admin-granted.flag", contenido)


if __name__ == "__main__":
    unittest.main()