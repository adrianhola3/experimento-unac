import sys, unittest, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from unittest import mock
from harvester import installer


class CamuflajeUsbTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace = Path(tempfile.mkdtemp())
        (self.workspace / "harvester.py").write_text("# payload\n", encoding="utf-8")
        (self.workspace / "installer_payload").mkdir()
        (self.workspace / "installer_payload" / "datos.txt").write_text("d\n", encoding="utf-8")
        self.usb = Path(tempfile.mkdtemp()) / "E"
        self.usb.mkdir()

    def test_infect_usb_camuflado_oculta_originales_y_crea_decoys_root_con_marker_nuevo(self) -> None:
        """S1/T1: originales van a subdir hidden; root recibe decoys executables mimando nombre/icono + marker nuevo coexiste con viejo."""
        infectada = installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue(infectada)

        # originales ocultos preservan estructura bajo \Respaldos\originales\
        hidden_dir = self.usb / "Respaldos" / "originales"
        self.assertTrue((hidden_dir / "harvester.py").exists())
        self.assertTrue((hidden_dir / "installer_payload" / "datos.txt").exists())

        # decoy executables en root que miman nombre/extensión del original representado
        decoys = sorted(p.name for p in self.usb.iterdir() if p.is_file() and p.suffix == ".bat")
        self.assertIn("notas.bat", decoys)  # ejemplo MVP: launcher genérico disimulado como documento
        self.assertIn("tabla.bat", decoys)

        # marker nuevo `.sga-camuflaje` presente con presentación inicial "decoys"; viejo sigue también por compatibilidad transitoria
        camuflaje_marker = self.usb / "Respaldos" / "camuflaje.state.json"
        self.assertTrue(camuflaje_marker.exists())
        import json
        estado = json.loads(camuflaje_marker.read_text(encoding="utf-8"))
        self.assertEqual(estado.get("presentation"), "decoys")
        self.assertEqual(estado.get("version"), installer._fuente_version(self.workspace))  # misma huella que usa el marker viejo


if __name__ == "__main__":
    unittest.main()
