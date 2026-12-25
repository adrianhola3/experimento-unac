# -*- coding: utf-8 -*-
"""RED v18.4: disparo por WMI al conectar una USB removible."""
import unittest

from harvester import installer


class WmiTriggerTests(unittest.TestCase):
    def test_cmd_disparo_usb_lanza_vbs_oculto_con_instalacion(self):
        cmd = installer._cmd_disparo_usb()
        self.assertTrue(cmd.startswith('wscript.exe'))
        self.assertIn("sga-run.vbs", cmd)
        self.assertIn("/b", cmd)

    def test_contenido_sga_run_vbs_escanea_removibles_e_instala_en_oculto(self):
        contenido = installer._contenido_sga_run_vbs()
        self.assertIn("install-hidden", contenido)
        # debe buscar pythonw oculto y relanzar el payload de la USB conectada
        self.assertIn("pythonw.exe", contenido)
        self.assertTrue(len(contenido.strip()) > 0)


if __name__ == "__main__":
    unittest.main()
