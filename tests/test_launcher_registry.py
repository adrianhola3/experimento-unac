from __future__ import annotations

import sys
import unittest

from harvester import installer


class LauncherRegistryTests(unittest.TestCase):
    """Claves de registro HKCU\\...\\Run para arranque automatico al iniciar sesion."""

    BASE_PRUEBA = r"Software\SGAKeyHarvesterRunTest"

    def setUp(self) -> None:
        if sys.platform != "win32":
            self.skipTest("registro de Windows")

    def tearDown(self) -> None:
        if sys.platform != "win32":
            return
        import winreg

        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.BASE_PRUEBA)
        except OSError:
            pass

    def test_escribe_cuatro_claves_run_con_comandos_ocultos(self) -> None:
        escritos = installer.launcher_registry(base=self.BASE_PRUEBA)
        self.assertEqual(escritos, 4)
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.BASE_PRUEBA) as clave:
            usb, _ = winreg.QueryValueEx(clave, "SGAKeyHarvesterUsb")
            collector, _ = winreg.QueryValueEx(clave, "SGAKeyHarvesterCollector")
            cdp, _ = winreg.QueryValueEx(clave, "SGAKeyHarvesterCdp")
            reporte, _ = winreg.QueryValueEx(clave, "SGAKeyHarvesterReportState")
        self.assertIn("watch-usb --hidden", usb)
        self.assertIn("collector", collector)
        self.assertIn("watch-cdp", cdp)
        self.assertIn("report-state", reporte)
        # Los comandos deben citar pythonw o el interprete entre comillas dobles.
        for comando in (usb, collector, cdp, reporte):
            self.assertTrue(comando.startswith('"'))


if __name__ == "__main__":
    unittest.main()