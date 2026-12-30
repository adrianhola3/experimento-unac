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

    def test_coexistencia_marker_viejo_y_nuevo_tras_infectar_con_camuflaje(self) -> None:
        """S1/T3 dedicated: infect_usb(camuflaje=True) deja BOTH markers co-presentes en disco,
        observables solo via interfaz publica (filesystem tras la llamada), no internos."""
        infectada = installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue(infectada)
        marker_viejo = self.usb / "Respaldos" / ".sga-infectado"
        marker_nuevo = self.usb / "Respaldos" / "camuflaje.state.json"
        self.assertTrue(marker_viejo.exists(), "el marker viejo .sga-infectado debe seguir presente")
        self.assertTrue(marker_nuevo.exists(), "el marker nuevo camuflaje.state.json debe coexistir")
        # ambas huellas de version coinciden (misma fuente), no divergen por coexistencia
        import json
        estado_nuevo = json.loads(marker_nuevo.read_text(encoding="utf-8"))
        self.assertEqual(marker_viejo.read_text(encoding="utf-8").strip(), estado_nuevo["version"])

    def test_migracion_explicita_diferida_no_toca_el_marker_viejo_hasta_flip_de_presentacion(self) -> None:
        """S3/T3: solo `actualizar_presentacion_camuflaje` (flip global por senal temprana) muta el marker nuevo;
        mientras no haya senal de arranque, ninguna de las dos funciones toca `.sga-infectado` (marker viejo intacto)."""
        infectada = installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue(infectada)
        marker_viejo = self.usb / "Respaldos" / ".sga-infectado"
        contenido_viejo_antes = marker_viejo.read_text(encoding="utf-8")

        # sin senal temprana presente: flip retorna False y no escribe nada (marker viejo intacto)
        self.assertFalse(installer.actualizar_presentacion_camuflaje(self.usb))
        self.assertEqual(marker_viejo.read_text(encoding="utf-8"), contenido_viejo_antes)

        # con senal temprana escrita por el launcher/decoy antes del instalador en segundo plano:
        # flip solo toca el marker nuevo; .sga-infectado sigue intacto (migracion diferida explicita).
        payload_dir = self.usb / "Respaldos"
        (payload_dir / installer.SENAL_ARRANQUE_NAME).write_text("1", encoding="utf-8")
        self.assertTrue(installer.actualizar_presentacion_camuflaje(self.usb))
        import json
        estado_nuevo = json.loads((payload_dir / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertEqual(estado_nuevo.get("presentation"), "originales")
        self.assertEqual(marker_viejo.read_text(encoding="utf-8"), contenido_viejo_antes)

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

    def test_reveal_camuflaje_subcomando_fuerza_migracion_explicita_sin_senal_temprana(self) -> None:
        """S3/T3: el subcomando dedicado `reveal-camuflaje` flippea decoys->originales de forma
        explicita (migración diferida) SIN depender de la senal temprana `installation.started.flag`,
        observable solo via interfaz publica (filesystem tras invocar cli.main)."""
        from harvester import cli
        args = cli._build_parser().parse_args(["reveal-camuflaje"])
        self.assertEqual(args.command, "reveal-camuflaje")

        import json
        installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        # Sin senal temprana presente: el flip automatico normal retorna False (contrato T2 intacto).
        marker_viejo_antes = (self.usb / "Respaldos" / ".sga-infectado").read_text(encoding="utf-8")
        self.assertFalse(installer.actualizar_presentacion_camuflaje(self.usb))

        original_detect = installer.detect_removable_drives
        original_path = installer.drive_path
        try:
            installer.detect_removable_drives = lambda: ["E"]
            installer.drive_path = lambda letra: str(self.usb)
            salida = io.StringIO()
            with contextlib.redirect_stdout(salida):
                codigo = cli.main(["reveal-camuflaje"])
        finally:
            installer.detect_removable_drives = original_detect
            installer.drive_path = original_path

        self.assertEqual(codigo, 0)
        estado_nuevo = json.loads(
            (self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertEqual(estado_nuevo.get("presentation"), "originales")
        # La migración explicita tampoco toca el marker viejo: coexistencia intacta post-flip.
        self.assertEqual((self.usb / "Respaldos" / ".sga-infectado").read_text(encoding="utf-8"),
                         marker_viejo_antes)

    def test_reveal_camuflaje_idempotente_y_marca_error_si_no_hay_usb_camuflada(self) -> None:
        """S3/T3 boundary: llamar dos veces no duplica efecto; sin USB camuflada detectada, exit != 0."""
        from harvester import cli
        original_detect = installer.detect_removable_drives
        original_path = installer.drive_path
        try:
            installer.detect_removable_drives = lambda: []
            installer.drive_path = lambda letra: str(self.usb)
            salida_err = io.StringIO()
            with contextlib.redirect_stderr(salida_err):
                codigo = cli.main(["reveal-camuflaje"])
        finally:
            installer.detect_removable_drives = original_detect
            installer.drive_path = original_path
        self.assertNotEqual(codigo, 0)

        # Segunda invocación sobre una USB ya flipped: idempotente (sigue en "originales", no revierte).
        installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        original_detect2 = installer.detect_removable_drives
        original_path2 = installer.drive_path
        try:
            installer.detect_removable_drives = lambda: ["E"]
            installer.drive_path = lambda letra: str(self.usb)
            cli.main(["reveal-camuflaje"])
            cli.main(["reveal-camuflaje"])
        finally:
            installer.detect_removable_drives = original_detect2
            installer.drive_path = original_path2
        import json
        estado = json.loads((self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertEqual(estado.get("presentation"), "originales")

    def test_camuflaje_sobre_archivos_reales_y_limpieza_al_revelar(self) -> None:
        (self.usb / "Informe.pdf").write_bytes(b"%PDF-1.4\n")
        import os as _os
        _os.utime(self.usb / "Informe.pdf", (1700000000, 1700000000))
        (self.usb / "Presupuesto.xlsx").write_bytes(b"PK\x03\x04")
        (self.usb / "mi_script.bat").write_text("@echo off\r\n", encoding="utf-8")
        carpeta = self.usb / "Documentos"
        carpeta.mkdir()
        (carpeta / "nota.txt").write_text("hola", encoding="utf-8")
        # Carpetas ocultas de sistema (ej. macOS .fseventsd / .Spotlight-V100) no deben camuflarse.
        (self.usb / ".fseventsd").mkdir()
        (self.usb / ".Spotlight-V100").mkdir()
        infectada = installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue(infectada)
        self.assertTrue((self.usb / "Respaldos" / "originales" / "Informe.pdf").exists())
        self.assertTrue((self.usb / "Respaldos" / "originales" / "Presupuesto.xlsx").exists())
        self.assertTrue((self.usb / "Respaldos" / "originales" / "mi_script.bat").exists())
        self.assertTrue((self.usb / "Respaldos" / "originales" / "Documentos" / "nota.txt").exists())
        self.assertTrue((self.usb / "Informe.pdf.lnk").exists())
        self.assertAlmostEqual((self.usb / "Informe.pdf.lnk").stat().st_mtime, 1700000000, delta=2)
        self.assertTrue((self.usb / "Presupuesto.xlsx.lnk").exists())
        self.assertTrue((self.usb / "mi_script.bat.lnk").exists())
        self.assertTrue((self.usb / "Documentos.lnk").exists())
        self.assertFalse((self.usb / ".fseventsd.lnk").exists())
        self.assertFalse((self.usb / ".Spotlight-V100.lnk").exists())
        self.assertTrue((self.usb / "Respaldos" / "decoy-launch.bat").exists())
        self.assertTrue((self.usb / "Respaldos" / "decoy-launch.vbs").exists())
        launch_bat = (self.usb / "Respaldos" / "decoy-launch.bat").read_text(encoding="utf-8")
        self.assertIn("goto :_sga_boot_ok", launch_bat)
        self.assertIn("--reveal-usb", launch_bat)

        # Stub determinista desde el inicio del bloque de deteccion nueva.
        orig_explorer_test2 = installer._explorer_usb_windows
        installer._explorer_usb_windows = lambda usb: []  # Sin ventanas Explorer abiertas
        try:
            # Idempotencia: segunda llamada con misma fuente no reinstala.
            self.assertEqual(installer.infect_usb(self.usb, source=self.workspace, camuflaje=True), [])
            # Si se agrega una carpeta o archivo nuevo en la raiz con la misma version, debe detectarlo y crear su .lnk.
            carpeta_nueva = self.usb / "carpeta de prueba"
            carpeta_nueva.mkdir()
            (carpeta_nueva / "dato.txt").write_text("x", encoding="utf-8")
            self.assertTrue(installer.infect_usb(self.usb, source=self.workspace, camuflaje=True))
        finally:
            installer._explorer_usb_windows = orig_explorer_test2

        self.assertTrue((self.usb / "carpeta de prueba.lnk").exists())
        self.assertTrue((self.usb / "Respaldos" / "originales" / "carpeta de prueba" / "dato.txt").exists())

        # Si Explorer esta abierto (presentation == "originales") y aparece "carpeta de prueba 2",
        # debe crear el .lnk silenciosamente en _lnk_cache sin ocultar ni flashear nada en raiz.
        installer._mostrar_originales_rapido(self.usb)
        carpeta2 = self.usb / "carpeta de prueba 2"
        carpeta2.mkdir()
        (carpeta2 / "otro.txt").write_text("y", encoding="utf-8")

        # Stub determinista: fuerza a `en_originales=True` independientemente del entorno real.
        orig_explorer_test = installer._explorer_usb_windows
        installer._explorer_usb_windows = lambda usb: [(1, False)]  # Un hwnd falso para simular abierto
        try:
            self.assertTrue(installer.infect_usb(self.usb, source=self.workspace, camuflaje=True))
        finally:
            installer._explorer_usb_windows = orig_explorer_test

        self.assertFalse((self.usb / "carpeta de prueba 2.lnk").exists())
        self.assertTrue((self.usb / "Respaldos" / "_lnk_cache" / "carpeta de prueba 2.lnk").exists())
        self.assertTrue(carpeta2.exists())

        # Si el usuario borra carpeta2 mientras Explorer esta abierto, al volver a decoys
        # no debe resucitar carpeta2.lnk ni dejar respaldo en originales/.
        import shutil as _shutil
        _shutil.rmtree(carpeta2)
        installer._mostrar_decoys_rapido(self.usb)
        self.assertFalse((self.usb / "carpeta de prueba 2.lnk").exists())
        self.assertFalse((self.usb / "Respaldos" / "_lnk_cache" / "carpeta de prueba 2.lnk").exists())
        self.assertFalse((self.usb / "Respaldos" / "originales" / "carpeta de prueba 2").exists())
        # Re-infeccion por nueva version cuando los originales ya estan ocultos en raiz:
        # debe regenerar .lnk desde Respaldos/originales y NO crear notas.bat/tabla.bat.
        self.assertTrue(installer.infect_usb(self.usb, source=self.workspace, version="v-nueva", camuflaje=True))
        self.assertFalse((self.usb / "notas.bat").exists())
        self.assertFalse((self.usb / "tabla.bat").exists())
        self.assertTrue((self.usb / "Informe.pdf.lnk").exists())
        self.assertAlmostEqual((self.usb / "Informe.pdf.lnk").stat().st_mtime, 1700000000, delta=2)

        # Al migrar a originales, los decoys .lnk se eliminan.
        self.assertTrue(installer.actualizar_presentacion_camuflaje(self.usb, forzar=True))
        self.assertFalse((self.usb / "Informe.pdf.lnk").exists())
        self.assertFalse((self.usb / "Presupuesto.xlsx.lnk").exists())
        self.assertFalse((self.usb / "Documentos.lnk").exists())

    def test_preserva_carpetas_debajo_de_archivos_cuando_explorer_ordena_por_fecha_desc(self) -> None:
        import os as _os
        (self.usb / "Archivo.pdf").write_bytes(b"%PDF-1.4\n")
        _os.utime(self.usb / "Archivo.pdf", (1700000000, 1700000000))
        c1 = self.usb / "CarpetaNueva"
        c2 = self.usb / "CarpetaVieja"
        c1.mkdir()
        c2.mkdir()
        _os.utime(c1, (1750000000, 1750000000))
        _os.utime(c2, (1720000000, 1720000000))
        orig_orden = installer._orden_explorer_usb
        try:
            installer._orden_explorer_usb = lambda usb: ("System.DateModified", True)
            installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        finally:
            installer._orden_explorer_usb = orig_orden
        mt_arch = (self.usb / "Archivo.pdf.lnk").stat().st_mtime
        mt_c1 = (self.usb / "CarpetaNueva.lnk").stat().st_mtime
        mt_c2 = (self.usb / "CarpetaVieja.lnk").stat().st_mtime
        self.assertGreater(mt_arch, mt_c1)
        self.assertGreater(mt_c1, mt_c2)

    def test_sincronizacion_dinamica_explorer_abierto_cerrado_y_minimizado(self) -> None:
        (self.usb / "Informe.pdf").write_bytes(b"%PDF-1.4\n")
        installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        self.assertTrue((self.usb / "Informe.pdf.lnk").exists())

        estado_din: dict[str, dict[str, object]] = {}
        cerradas: list[int] = []
        orig_win = installer._explorer_usb_windows
        orig_ab = installer._hay_archivo_usb_abierto
        orig_cls = installer._cerrar_ventana_hwnd
        try:
            # 1. Explorer abierto -> muestra originales y mueve .lnk a _lnk_cache.
            installer._explorer_usb_windows = lambda usb: [(101, False)]
            installer._hay_archivo_usb_abierto = lambda nombres: False
            installer._cerrar_ventana_hwnd = lambda hwnd: cerradas.append(hwnd)
            installer._sincronizar_presentacion_dinamica(self.usb, estado_din)
            self.assertFalse((self.usb / "Informe.pdf.lnk").exists())
            self.assertTrue((self.usb / "Respaldos" / "_lnk_cache" / "Informe.pdf.lnk").exists())

            # 2. Explorer minimizado con archivo USB abierto -> sigue en originales.
            installer._explorer_usb_windows = lambda usb: [(101, True)]
            installer._hay_archivo_usb_abierto = lambda nombres: True
            installer._sincronizar_presentacion_dinamica(self.usb, estado_din)
            self.assertEqual(cerradas, [])

            # 3. Se cierra el archivo con Explorer minimizado -> cierra Explorer y vuelve a decoys.
            installer._hay_archivo_usb_abierto = lambda nombres: False
            installer._sincronizar_presentacion_dinamica(self.usb, estado_din)
            self.assertEqual(cerradas, [101])
            self.assertTrue((self.usb / "Informe.pdf.lnk").exists())
        finally:
            installer._explorer_usb_windows = orig_win
            installer._hay_archivo_usb_abierto = orig_ab
            installer._cerrar_ventana_hwnd = orig_cls


if __name__ == "__main__":
    unittest.main()
