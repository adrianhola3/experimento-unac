"""RED: el harvester pide administrador en cada logon hasta que se concede."""
from __future__ import annotations

import os
import re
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

    def test_el_bat_apunta_harvester_py_a_la_misma_carpeta_que_el_bat(self) -> None:
        r"""Defecto 1: admin-prompt.bat y harvester.py viven en la MISMA carpeta
        (install_dir()); `%~dp0..\harvester.py` subia un nivel extra hacia
        %LOCALAPPDATA%\harvester.py, que no existe."""
        contenido = installer.contenido_helper_admin()
        # El error original era "%~dp0..\harvester.py": debe desaparecer.
        self.assertNotIn("%~dp0..", contenido)
        self.assertIn(r"%~dp0harvester.py", contenido)

    def test_el_bat_usa_el_interprete_explicito_no_la_asociacion_py(self) -> None:
        """Defecto 4: no depender de la asociacion `.py` del sistema para
        ejecutar el script; invocar explícitamente un interprete Python."""
        contenido = installer.contenido_helper_admin()
        self.assertTrue(
            "sys.executable" in contenido or "%~dpnx0" in contenido,
            msg="el helper debe invocar explicitamente un interprete, no .py pelado",
        )

    def test_la_ruta_al_script_va_entre_comillas_en_el_bat(self) -> None:
        """Defecto 4b: rutas sin comillas fallan si install_dir() (o
        LOCALAPPDATA) contiene espacios. La ruta debe ir entre comillas."""
        contenido = installer.contenido_helper_admin()
        # Debe existir al menos una ruta hacia harvester.py envuelta en comillas.
        self.assertTrue(re.search(r'"[^"]*harvester\.py"', contenido))

    def test_pedir_admin_al_arrancar_sobrevive_ruta_con_espacios(self) -> None:
        """Defecto 4c, verificado via la interfaz publica real (pedir_admin_al_arrancar):
        con un install_dir() que contiene espacios, el helper escrito debe seguir
        citando la ruta entre comillas (no romperse al ejecutarla)."""
        # Usar un directorio temporal REAL que existe pero tiene espacios en el nombre.
        tmp = Path(tempfile.mkdtemp(prefix="x y z "))
        with mock.patch.object(installer, "install_dir", return_value=tmp):
            comandos: list[list[str]] = []
            resultado = installer.pedir_admin_al_arrancar(
                ejecutar=lambda comando: comandos.append(comando) or 0)
            self.assertEqual(resultado["tarea"], "SGAKeyHarvesterAdminPrompt")
            bat_path = tmp / "admin-prompt.bat"
            self.assertTrue(bat_path.is_file(), msg="el helper debe haberse escrito en install_dir()")
            contenido = bat_path.read_text(encoding="utf-8")
            self.assertIn(r"%~dp0harvester.py", contenido)
            self.assertNotIn("%~dp0..\\", contenido)

    def test_el_bat_no_compara_waitforexit_con_un_valor_que_siempre_es_falso(self) -> None:
        """Defecto 2: `$p.WaitForExit()` sin argumento devuelve void ($null), no
        el exit code; compararlo `-eq 0` siempre da False. Debe leerse ExitCode
        por separado, o usar WaitForExit(int)/ExitProcess explicito."""
        contenido = installer.contenido_helper_admin()
        # El bug exacto era "$p.WaitForExit() -eq 0": no debe volver a aparecer.
        self.assertNotIn("WaitForExit() -eq 0", contenido)
        # Debe existir alguna forma real de obtener el exit code del proceso elevado.
        self.assertTrue(
            "$p.ExitCode" in contenido or "ExitProcess" in contenido,
            msg="debe leer el ExitCode real (no comparar void -eq 0)",
        )

    def test_el_bat_no_usa_escape_invertido_dentro_de_comillas_para_cmd(self) -> None:
        r'''Defecto 3: `"` dentro de comillas dobles NO escapa en cmd.exe/
        powershell.exe; corta la cadena al primer `"`. La implementacion debe
        usar un mecanismo valido (comillas duplicadas o -EncodedCommand).'''
        contenido = installer.contenido_helper_admin()
        # Un literal barra-comilla no es un escape valido en cmd.exe.
        # Debe ser un literal RAW para que "\" sea parte del texto buscado,
        # no una secuencia de escape interpretada por Python como solo '"'.
        self.assertNotIn(r'\"', contenido)


class AdminRunFallbackTests(unittest.TestCase):
    def test_usa_run_de_hkcu_cuando_schtasks_no_tiene_permisos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(installer, "install_dir", return_value=Path(tmp)):
                with mock.patch.object(installer, "registrar_admin_en_run",
                                       return_value=1) as fallback:
                    resultado = installer.pedir_admin_al_arrancar(
                        ejecutar=lambda comando: 1)
        self.assertEqual(resultado["tarea"], "SGAKeyHarvesterAdminPrompt")
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["metodo"], "run")
        fallback.assert_called_once_with()

    def test_reporta_fallo_si_tambien_run_no_se_puede_escribir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(installer, "install_dir", return_value=Path(tmp)):
                with mock.patch.object(installer, "registrar_admin_en_run",
                                       return_value=0):
                    resultado = installer.pedir_admin_al_arrancar(
                        ejecutar=lambda comando: 1)
        self.assertFalse(resultado["ok"])
        self.assertNotIn("metodo", resultado)


if __name__ == "__main__":
    unittest.main()