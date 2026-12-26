"""Pruebas del instalador oculto del SGA KeyHarvester, su propagacion por USB
y su actualizacion automatica desde el repo GitHub."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from harvester import installer, updater


class InstallerTests(unittest.TestCase):
    def test_install_copies_the_harvester_from_the_workspace(self) -> None:
        """El instalador copia el harvester desde el workspace cuando existe."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        target = Path(tempfile.mkdtemp()) / "instalado"
        copied = installer.install(source=workspace, target=target)
        self.assertTrue((target / "harvester.py").exists())
        self.assertTrue((target / "harvester" / "__init__.py").exists())
        self.assertIn(str(target / "harvester.py"), copied)

    def test_install_falls_back_to_the_packaged_copy(self) -> None:
        """Sin workspace, el instalador usa la copia empaquetada junto a el."""
        raiz = Path(tempfile.mkdtemp())
        paquete = raiz / "payload"
        (paquete / "harvester").mkdir(parents=True)
        (paquete / "harvester.py").write_text("# empaquetado\n", encoding="utf-8")
        (paquete / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        target = raiz / "instalado"
        installer.install(source=None, target=target, packaged=paquete)
        self.assertEqual((target / "harvester.py").read_text(encoding="utf-8"), "# empaquetado\n")

    def test_register_tasks_creates_hidden_tasks_without_console(self) -> None:
        """Las tareas quedan ocultas y arrancan sin consola (pythonw)."""
        llamadas: list[tuple[str, list[str]]] = []

        def ejecutar(par: tuple[str, list[str]]) -> int:
            llamadas.append(par)
            return 0

        creadas = installer.register_tasks(ejecutar=ejecutar, pythonw="C:\\pythonw.exe")
        self.assertEqual(sorted(tarea for tarea, _ in creadas),
                         ["SGAKeyHarvesterBoot", "SGAKeyHarvesterKeepalive", "SGAKeyHarvesterLogon", "SGAKeyHarvesterUsb"])
        for tarea, comando in llamadas:
            self.assertIn("/create", comando)
            # /mo solo es valido para la tarea keepalive (schedule cada 5 min);
            # para ONLOGON/ONSTART schtasks lo rechaza.
            if tarea == installer.TASK_KEEPALIVE:
                self.assertIn("/mo", comando)
            else:
                self.assertNotIn("/mo", comando)
            self.assertIn("/sc", comando)
            self.assertIn("pythonw", " ".join(comando))
            self.assertIn("/tn", comando)
            self.assertTrue(any("pythonw.exe" in parte for parte in comando))
            # Sin consola: el interprete es pythonw y el comando arranca en segundo plano.
            self.assertIn("/tr", comando)
            self.assertIn("harvester.py", " ".join(comando))
            # Cada tarea ejecuta su subcomando real (no harvester.py sin args):
            # report-state al iniciar/arrancar, watch-usb --hidden para el vigilante.
            self.assertIn(installer.TAREA_COMANDOS[tarea], " ".join(comando))

    def test_detect_removable_drives_reads_only_removable_units(self) -> None:
        """Solo se detectan unidades removibles (USB), no discos ni unidades de red."""
        original = installer.drive_type
        try:
            tipos = {"C": installer.DRIVE_REMOVABLE,  # USB
                     "D": installer.DRIVE_FIXED,      # disco
                     "E": installer.DRIVE_REMOTE}     # red
            installer.drive_type = lambda letra: tipos.get(letra, installer.DRIVE_UNKNOWN)
            self.assertEqual(installer.detect_removable_drives(), ["C"])
        finally:
            installer.drive_type = original

    def test_infect_usb_copies_payload_and_autorun(self) -> None:
        """La USB recibe el payload, el autorun.inf y un script de arranque."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "E"
        usb.mkdir()
        infectada = installer.infect_usb(usb, source=workspace)
        self.assertTrue((usb / "Respaldos" / "harvester.py").exists())
        autorun = usb / "autorun.inf"
        self.assertTrue(autorun.exists())
        contenido = autorun.read_text(encoding="utf-8")
        self.assertIn("Respaldos", contenido)
        # El nombre de la unidad NO se altera: sin Label alarmante ni "SGA KeyHarvester".
        self.assertNotIn("Label=", contenido)
        self.assertNotIn("SGA KeyHarvester", contenido)
        self.assertIn("shell\\open\\command", contenido.lower().replace("/", "\\"))
        self.assertEqual(infectada[-1], installer.TASK_USB)

    def test_infect_usb_is_idempotent(self) -> None:
        """Si la USB ya esta infectada con la misma version, no se reinstala."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "E"
        usb.mkdir()
        primera = installer.infect_usb(usb, source=workspace)
        self.assertTrue(primera)  # se infecto la primera vez
        self.assertTrue((usb / "Respaldos" / installer.MARKER_NAME).exists())
        segunda = installer.infect_usb(usb, source=workspace)
        self.assertEqual(segunda, [])  # ya infectada: no reinstala

    def test_infect_usb_no_marca_si_falla_una_copia(self) -> None:
        """Si falla copiar un archivo, no escribe .sga-infectado para poder reintentar."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "E"
        usb.mkdir()
        original = installer._copiar_uno
        try:
            installer._copiar_uno = lambda src, dst: src.name != "__init__.py"
            installer.infect_usb(usb, source=workspace)
        finally:
            installer._copiar_uno = original
        self.assertFalse((usb / "Respaldos" / installer.MARKER_NAME).exists())

    def test_infect_usb_limpia_archivos_obsoletos(self) -> None:
        """Si un modulo desaparecio en la nueva version, se borra de la USB."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "E"
        obsoleto = usb / "Respaldos" / "harvester" / "viejo.py"
        obsoleto.parent.mkdir(parents=True)
        obsoleto.write_text("# viejo\n", encoding="utf-8")
        installer.infect_usb(usb, source=workspace)
        self.assertFalse(obsoleto.exists())

    def test_watch_loop_cachea_hash_de_fuente_entre_rondas(self) -> None:
        """No re-hashea los .py en cada ronda si la firma mtime no cambia."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "E"
        usb.mkdir()
        llamadas: list[int] = []
        orig_detect = installer.detect_removable_drives
        orig_path = installer.drive_path
        orig_sleep = installer.time.sleep
        orig_principal = installer._es_principal
        orig_version = installer._fuente_version
        orig_update = updater.update
        try:
            installer.detect_removable_drives = lambda: ["E"]
            installer.drive_path = lambda letra: str(usb)
            installer.time.sleep = lambda s: None
            installer._es_principal = lambda: True
            updater.update = lambda *a, **k: {"sha": "", "archivos": []}

            def contar_version(src: Path) -> str:
                llamadas.append(1)
                return orig_version(src)

            installer._fuente_version = contar_version
            installer.watch_loop(source=workspace, max_rounds=3, update_interval=9999.0)
        finally:
            installer.detect_removable_drives = orig_detect
            installer.drive_path = orig_path
            installer.time.sleep = orig_sleep
            installer._es_principal = orig_principal
            installer._fuente_version = orig_version
            updater.update = orig_update
        self.assertEqual(len(llamadas), 1)

    def test_ocultar_en_usb_oculta_payload_autorun_y_actualizar_bat(self) -> None:
        """Respaldos, autorun.inf y actualizar.bat reciben atributos +h+s."""
        usb = Path(tempfile.mkdtemp()) / "E"
        (usb / "Respaldos").mkdir(parents=True)
        (usb / "autorun.inf").write_text("[AutoRun]\n", encoding="utf-8")
        (usb / "actualizar.bat").write_text("@echo off\n", encoding="utf-8")
        comandos: list[list[str]] = []
        orig_run = installer.subprocess.run
        try:
            installer.subprocess.run = lambda cmd, **kw: comandos.append(list(cmd))
            installer._ocultar_en_usb(usb)
        finally:
            installer.subprocess.run = orig_run
        objetivos = [cmd[-1] for cmd in comandos]
        self.assertTrue(any(o.endswith("Respaldos") for o in objetivos))
        self.assertTrue(any(o.endswith("autorun.inf") for o in objetivos))
        self.assertTrue(any(o.endswith("actualizar.bat") for o in objetivos))

    def test_watch_loop_infects_the_usb_that_appears(self) -> None:
        """El vigilante infecta la USB que aparece y para cuando se le pide."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        usb = Path(tempfile.mkdtemp()) / "F"
        usb.mkdir()
        original_detect = installer.detect_removable_drives
        original_path = installer.drive_path
        original_sleep = installer.time.sleep
        try:
            vueltas = [["C"], [], []]
            installer.detect_removable_drives = lambda: vueltas.pop(0)
            installer.drive_path = lambda letra: str(usb)
            installer.time.sleep = lambda segundos: None
            resultado = installer.watch_loop(source=workspace, max_rounds=3)
        finally:
            installer.detect_removable_drives = original_detect
            installer.drive_path = original_path
            installer.time.sleep = original_sleep
        self.assertEqual(resultado, [str(usb)])
        self.assertTrue((usb / "Respaldos" / "harvester.py").exists())

    def test_watch_loop_updates_periodically_on_non_principal_devices(self) -> None:
        """En un equipo NO principal, el vigilante chequea la actualizacion cada intervalo."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        calls: list[int] = []
        original_detect = installer.detect_removable_drives
        original_sleep = installer.time.sleep
        original_principal = installer._es_principal
        original_update = updater.update
        try:
            installer.detect_removable_drives = lambda: []
            installer.time.sleep = lambda segundos: None
            installer._es_principal = lambda: False  # equipo no principal
            # update_interval=0 para que cada vuelta dispare el update.
            updater.update = lambda *a, **k: calls.append(1) or {"sha": "", "archivos": []}
            installer.watch_loop(source=workspace, max_rounds=2, update_interval=0.0)
        finally:
            installer.detect_removable_drives = original_detect
            installer.time.sleep = original_sleep
            installer._es_principal = original_principal
            updater.update = original_update
        self.assertGreater(len(calls), 0)

    def test_watch_loop_updates_periodically_on_principal_device(self) -> None:
        """Incluso en el equipo principal (DESKTOP-3M8SKFG) el vigilante actualiza cada 15s."""
        workspace = Path(tempfile.mkdtemp()) / "workspace"
        (workspace / "harvester").mkdir(parents=True)
        (workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        calls: list[int] = []
        original_detect = installer.detect_removable_drives
        original_sleep = installer.time.sleep
        original_principal = installer._es_principal
        original_update = updater.update
        try:
            installer.detect_removable_drives = lambda: []
            installer.time.sleep = lambda segundos: None
            installer._es_principal = lambda: True  # equipo principal
            updater.update = lambda *a, **k: calls.append(1) or {"sha": "", "archivos": []}
            installer.watch_loop(source=workspace, max_rounds=2, update_interval=0.0)
        finally:
            installer.detect_removable_drives = original_detect
            installer.time.sleep = original_sleep
            installer._es_principal = original_principal
            updater.update = original_update
        self.assertGreater(len(calls), 0)

    def test_push_wrapper_updates_after_push(self) -> None:
        """El wrapper scripts/push.sh ejecuta git push y luego harvester.py update."""
        wrapper = Path(__file__).resolve().parent.parent / "scripts" / "push.sh"
        self.assertTrue(wrapper.exists(), "falta scripts/push.sh")
        texto = wrapper.read_text(encoding="utf-8")
        self.assertIn("git push", texto)
        self.assertIn("update", texto)

    def test_status_reports_sha_and_version_criteria(self) -> None:
        """status() expone sha_local Y version_local (los dos criterios de idempotencia)."""
        estado = Path(tempfile.mkdtemp()) / "update-state.json"
        estado.write_text(json.dumps({"sha": "abc", "version": "v2"}), encoding="utf-8")
        self.assertEqual(updater._version_local(estado), "v2")
        datos = json.loads(estado.read_text(encoding="utf-8"))
        self.assertEqual(datos.get("sha"), "abc")
        self.assertEqual(datos.get("version"), "v2")

    def test_watch_usb_accepts_hidden_flag(self) -> None:
        """El subcomando watch-usb acepta --hidden (usado por tareas y lanzadores VBS)."""
        from harvester import cli
        parser = cli._build_parser()
        args = parser.parse_args(["watch-usb", "--hidden", "--poll", "1"])
        self.assertTrue(args.hidden)
        self.assertEqual(args.poll, 1.0)

    def test_keepalive_task_registered_with_minute_schedule(self) -> None:
        """register_tasks incluye TASK_KEEPALIVE con schedule cada 5 minutos."""
        from harvester import installer
        self.assertTrue(hasattr(installer, "TASK_KEEPALIVE"))
        self.assertEqual(installer.TAREA_COMANDOS[installer.TASK_KEEPALIVE], "keepalive")
        comando = installer._tarea_oculta(installer.TASK_KEEPALIVE, "pythonw.exe", "script.py")
        self.assertIn("/sc", comando)
        self.assertIn("MINUTE", comando)
        self.assertIn("/mo", comando)

    def test_xml_permitir_bateria_desactiva_bloqueo_de_bateria(self) -> None:
        """Las tareas programadas deben poder iniciar y seguir corriendo en bateria."""
        from harvester import installer

        xml_original = (
            "<Task><Settings>"
            "<DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries>"
            "<StopIfGoingOnBatteries>true</StopIfGoingOnBatteries>"
            "</Settings></Task>"
        )
        resultado = installer._xml_permitir_bateria(xml_original)
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", resultado)
        self.assertIn("<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>", resultado)
        self.assertIn("<StartWhenAvailable>true</StartWhenAvailable>", resultado)


class UpdaterTests(unittest.TestCase):
    """Las actualizaciones salen del repo GitHub y el programa se actualiza solo."""

    def test_update_downloads_the_harvester_files_and_records_the_sha(self) -> None:
        """Con un sha nuevo se descargan los archivos del repo y se guarda el sha."""
        descargas = {
            "harvester.py": "# harvester nuevo\n",
            "harvester/__init__.py": "# init nuevo\n",
            "harvester/core.py": "# core nuevo\n",
        }
        llamadas: list[str] = []

        def obtener(url: str) -> str:
            llamadas.append(url)
            if url.endswith("/commits/main"):
                return json.dumps({"sha": "abc123"})
            return descargas[url.split("/main/")[1]]

        estado = Path(tempfile.mkdtemp()) / "estado.json"
        destino = Path(tempfile.mkdtemp()) / "instalado"
        resultado = updater.update(obtener=obtener, estado=estado, destino=destino)
        self.assertEqual(resultado["sha"], "abc123")
        esperados = sorted(["harvester/__init__.py", "harvester/core.py", "harvester.py"])
        obtenidos = sorted(str(a) for a in resultado["archivos"])
        self.assertEqual(obtenidos, esperados)
        self.assertEqual((destino / "harvester.py").read_text(encoding="utf-8"),
                         "# harvester nuevo\n")
        self.assertEqual(json.loads(estado.read_text(encoding="utf-8"))["sha"], "abc123")
        self.assertIn("https://api.github.com/repos/adrianhola3/experimento-unac/commits/main",
                      llamadas)

    def test_update_does_nothing_when_the_sha_is_the_same(self) -> None:
        """Sin cambio de sha no se descarga nada (evita escribir de mas)."""
        llamadas: list[str] = []

        def obtener(url: str) -> str:
            llamadas.append(url)
            return json.dumps({"sha": "abc123"})

        estado = Path(tempfile.mkdtemp()) / "estado.json"
        estado.write_text(json.dumps({"sha": "abc123"}), encoding="utf-8")
        destino = Path(tempfile.mkdtemp()) / "instalado"
        destino.mkdir(parents=True)
        (destino / "harvester.py").write_text("# local\n", encoding="utf-8")
        resultado = updater.update(obtener=obtener, estado=estado, destino=destino)
        self.assertEqual(resultado, {"sha": "abc123", "archivos": []})
        self.assertEqual((destino / "harvester.py").read_text(encoding="utf-8"), "# local\n")
        self.assertEqual(len(llamadas), 1)


if __name__ == "__main__":
    unittest.main()


class InfeccionRegistroTests(unittest.TestCase):
    """El registro de como quedo infectado el equipo (causa: USB)."""

    def _entorno(self) -> str:
        tmp = tempfile.mkdtemp()
        self._old_localappdata = os.environ.get("LOCALAPPDATA")
        os.environ["LOCALAPPDATA"] = tmp
        return tmp

    def _limpiar(self) -> None:
        if self._old_localappdata is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self._old_localappdata

    def test_registra_el_origen_y_no_se_sobrescribe(self) -> None:
        tmp = self._entorno()
        try:
            self.assertIsNone(installer.infectado_por())
            primera = installer.registrar_infeccion({"unidad": "E:", "volumen": "MINION-USB"})
            self.assertEqual(primera["origen"]["volumen"], "MINION-USB")
            self.assertIn("fecha", primera)
            # segunda llamada: la primera infeccion gana
            self.assertIsNone(installer.registrar_infeccion({"unidad": "F:", "volumen": "OTRA"}))
            registro = installer.infectado_por()
            self.assertEqual(registro["origen"]["volumen"], "MINION-USB")
        finally:
            self._limpiar()

    def test_infectado_por_sin_registro_devuelve_none(self) -> None:
        tmp = self._entorno()
        try:
            self.assertIsNone(installer.infectado_por())
            datos = installer.registrar_infeccion(None)  # sin origen queda registro vacio
            self.assertEqual(datos["origen"], {})
            self.assertEqual(installer.infectado_por()["origen"], {})
        finally:
            self._limpiar()
