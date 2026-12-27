import sys, unittest, tempfile, io, json, contextlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from unittest import mock
from harvester import cli, installer, updater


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

    def test_decoys_escriben_senal_temprana_antes_de_lanzar_el_instalador(self) -> None:
        """S2/T2: el .bat visible marca installation.started.flag ANTES de invocar python.

        Asi el vigilante de otro equipo puede flippear la presentacion global aunque la
        instalacion aun este corriendo en segundo plano.
        """
        infectada = installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue(infectada)
        for nombre in ("notas.bat", "tabla.bat"):
            contenido = (self.usb / nombre).read_text(encoding="utf-8")
            indice_senal = contenido.find("installation.started.flag")
            indice_pythonw = contenido.find("pythonw")
            indice_py = contenido.find("py -c")
            self.assertGreaterEqual(indice_senal, 0)
            # La senal debe aparecer antes que cualquiera de las rutas del interprete.
            self.assertLess(indice_senal, indice_pythonw if indice_pythonw >= 0 else len(contenido))
            self.assertLess(indice_senal, indice_py if indice_py >= 0 else len(contenido))

    def test_watch_loop_flippea_la_presentacion_global_de_cada_usb_camuflada(self) -> None:
        """S4/T2: el vigilante respeta watch-usb y voltea decoys -> originales por volumen."""
        import json
        installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        # El doble clic en el decoy escribe la senal temprana desde otra PC victim.
        (self.usb / "Respaldos" / "installation.started.flag").write_text("1\n", encoding="utf-8")

        original_detect = installer.detect_removable_drives
        original_path = installer.drive_path
        original_sleep = installer.time.sleep
        original_update = updater.update
        try:
            installer.detect_removable_drives = lambda: ["E"]
            installer.drive_path = lambda letra: str(self.usb)
            installer.time.sleep = lambda segundos: None
            updater.update = lambda *a, **k: {"sha": "", "archivos": []}
            resultado = installer.watch_loop(source=self.workspace, max_rounds=1,
                                             update_interval=9999.0)
        finally:
            installer.detect_removable_drives = original_detect
            installer.drive_path = original_path
            installer.time.sleep = original_sleep
            updater.update = original_update

        # Preserva el contrato publico anterior del vigilante.
        self.assertEqual(resultado, [str(self.usb)])
        estado = json.loads((self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertEqual(estado.get("presentation"), "originales")
        # Idempotente: una segunda vuelta no duplica senales ni cambia la presentacion.
        (self.usb / "Respaldos" / "installation.started.flag").write_text("1\n", encoding="utf-8")
        installer.actualizar_presentacion_camuflaje(self.usb)
        estado2 = json.loads((self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertEqual(estado2, estado)

    def test_install_hidden_acepta_open_after_y_abre_el_original_representado(self) -> None:
        """S3/T2: install-hidden --open-after delega el visor a Windows con fallback silencioso."""
        from harvester import cli
        original_path = Path(tempfile.mkdtemp()) / "notas.txt"
        args = cli._build_parser().parse_args([
            "install-hidden", "--usb", "--open-after", str(original_path)])
        self.assertEqual(args.open_after, str(original_path))

        original_instalar = installer.install
        original_tareas = installer.register_tasks
        original_lanzador = installer.launcher_startup
        original_registry = installer.launcher_registry
        original_elevada = installer.persistencia_elevada_opcional
        original_pythonw = installer._pythonw
        original_dir = installer.install_dir
        original_detect = installer.detect_removable_drives
        original_drive = installer.drive_path
        original_infect = installer.infect_usb
        original_spawn = cli._spawn_detached
        original_update = updater.update
        original_abrir = getattr(installer, "abrir_archivo_original", None)
        abiertos: list[Path] = []
        try:
            installer.install = lambda *a, **k: ["harvester.py"]
            installer.register_tasks = lambda *a, **k: [("tarea", None)]
            installer.launcher_startup = lambda *a, **k: "lanzador"
            installer.launcher_registry = lambda *a, **k: None
            installer.persistencia_elevada_opcional = lambda *a, **k: None
            installer._pythonw = lambda *a, **k: "pythonw.exe"
            installer.install_dir = lambda *a, **k: Path(tempfile.mkdtemp())
            installer.detect_removable_drives = lambda: ["E"]
            installer.drive_path = lambda letra: str(self.usb)
            infectadas: list[bool] = []
            installer.infect_usb = lambda ruta, **kw: (
                infectadas.append(bool(kw.get("camuflaje", False))) or ["ok"])
            cli._spawn_detached = lambda cmd: None
            updater.update = lambda *a, **k: {"sha": "", "archivos": []}
            installer.abrir_archivo_original = lambda ruta: abiertos.append(Path(ruta)) or True
            salida = io.StringIO()
            with contextlib.redirect_stdout(salida):
                codigo = cli.main(["install-hidden", "--usb",
                                   "--open-after", str(original_path)])
        finally:
            for nombre, original in (
                ("install", original_instalar), ("register_tasks", original_tareas),
                ("launcher_startup", original_lanzador), ("launcher_registry", original_registry),
                ("persistencia_elevada_opcional", original_elevada), ("_pythonw", original_pythonw),
                ("install_dir", original_dir), ("detect_removable_drives", original_detect),
                ("drive_path", original_drive), ("infect_usb", original_infect),
                ("abrir_archivo_original", original_abrir)):
                if original is not None:
                    setattr(installer, nombre, original)
            cli._spawn_detached = original_spawn
            updater.update = original_update

        self.assertEqual(codigo, 0)
        datos = json.loads(salida.getvalue())
        self.assertEqual(datos.get("usbs_infectadas"), [str(self.usb)])
        self.assertTrue(infectadas and all(infectadas))
        self.assertEqual(abiertos, [original_path])


if __name__ == "__main__":
    unittest.main()
