"""Persistencia anti-disparo del antivirus al registrar tareas ocultas.

McAfee trata «powershell.exe crea tarea + pythonw.exe oculto» como software
peligroso repetido: el fallback COM de ``installer.register_tasks`` debe
intentarse una sola vez por ciclo de enfriamiento, no en cada keepalive de 5
minutos. Las pruebas usan APPDATA/LOCALAPPDATA temporales y sustituyen el
lanzador PowerShell y el permiso de bateria para medir las llamadas reales.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path


class PruebaPersistenciaAntivirus(unittest.TestCase):
    def setUp(self) -> None:
        from harvester import installer

        self.appdata = tempfile.mkdtemp()
        self.localappdata = tempfile.mkdtemp()
        self._old_appdata = os.environ.get("APPDATA")
        self._old_localappdata = os.environ.get("LOCALAPPDATA")
        os.environ["APPDATA"] = self.appdata
        os.environ["LOCALAPPDATA"] = self.localappdata
        self.instalador = installer
        self.intentos_com: list[str] = []
        self.bateria: list[str] = []

        def _com_sustituto(nombre, *args):
            self.intentos_com.append(nombre)

        self._original_com = installer._registrar_tarea_usuario
        installer._registrar_tarea_usuario = _com_sustituto  # type: ignore[assignment]
        self._original_runner = installer._runner_por_defecto

        def _bateria_sustituto(nombre):
            self.bateria.append(nombre)

        self._original_bateria = installer._permitir_en_bateria
        installer._permitir_en_bateria = _bateria_sustituto  # type: ignore[assignment]

        # La verificacion por XML debe mirar una carpeta temporal vacia: sin esto,
        # tareas reales ya registradas en System32\Tasks del anfitrión contaminarian
        # la cadena con exitos falsos en pruebas unitarias.
        self.carpeta_tareas = Path(tempfile.mkdtemp())
        self._original_dir_tareas = getattr(installer, "_dir_tareas_sistema", None)
        installer._dir_tareas_sistema = lambda: self.carpeta_tareas  # type: ignore[assignment]

        # El final de register_tasks toca el sistema real (VBS en Inicio, claves
        # Run del registro y accesos directos del navegador): se neutraliza para
        # que las pruebas no escriban fuera de los temporales.
        from harvester import bootstrap as modulo_bootstrap
        self._original_startup = installer.launcher_startup
        self._original_registry = installer.launcher_registry
        self._original_shortcuts = modulo_bootstrap.patch_browser_shortcuts
        installer.launcher_startup = lambda: None  # type: ignore[assignment]
        installer.launcher_registry = lambda: None  # type: ignore[assignment]
        modulo_bootstrap.patch_browser_shortcuts = lambda *a, **k: None  # type: ignore[assignment]

    def tearDown(self) -> None:
        from harvester import installer

        installer._registrar_tarea_usuario = self._original_com  # type: ignore[assignment]
        installer._runner_por_defecto = self._original_runner  # type: ignore[assignment]
        installer._permitir_en_bateria = self._original_bateria  # type: ignore[assignment]
        installer.launcher_startup = self._original_startup  # type: ignore[assignment]
        installer.launcher_registry = self._original_registry  # type: ignore[assignment]
        if self._original_dir_tareas is not None:
            installer._dir_tareas_sistema = self._original_dir_tareas  # type: ignore[assignment]
        from harvester import bootstrap as modulo_bootstrap
        modulo_bootstrap.patch_browser_shortcuts = self._original_shortcuts  # type: ignore[assignment]
        if self._old_appdata is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self._old_appdata
        if self._old_localappdata is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self._old_localappdata

    def _marcas(self) -> dict[str, float]:
        ruta = Path(self.appdata) / "SGA" / self.instalador.TASK_MARKER_NAME
        return json.loads(ruta.read_text(encoding="utf-8"))

    def _runner_fallando(self) -> None:
        """schtasks devuelve rc!=0 en cada tarea (sin admin o bloqueado por AV)."""
        self.instalador._runner_por_defecto = lambda tarea: 1

    def _dir_tareas_temporal(self, con_xml: set[str] | None = None) -> Path:
        """Marca que tareas existiran como XML dentro del Schedule Service simulado.

        La carpeta temporal ya viene instalada por setUp; aqui solo se decide el
        estado del disco para la cadena de verificacion post-instalacion.
        """
        for nombre in con_xml or set():
            (self.carpeta_tareas / nombre).write_text("<Task/>", encoding="utf-8")
        return self.carpeta_tareas

    def test_fallback_com_se_intenta_solo_una_vez_por_enfriamiento(self) -> None:
        """rc!=0 dispara COM una vez; el siguiente ciclo inmediato no repite nada."""
        self._runner_fallando()
        creadas_a = self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(len(creadas_a), 4)
        self.assertEqual(sorted(self.intentos_com), sorted(
            (self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
             self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE)))
        marcas = self._marcas()
        self.assertEqual(set(marcas), set(
            (self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
             self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE)))
        for nombre, marca in marcas.items():
            self.assertGreaterEqual(marca, time.time() - 5.0)

        # Segundo ciclo inmediato dentro del enfriamiento: ni schtasks ni COM.
        self.intentos_com.clear()
        lanzamientos_schtasks = [0]
        self.instalador._runner_por_defecto = lambda tarea: lanzamientos_schtasks.__setitem__(
            0, lanzamientos_schtasks[0] + 1) or 1
        creadas_b = self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(creadas_b, [])
        self.assertEqual(self.intentos_com, [])
        self.assertEqual(lanzamientos_schtasks[0], 0)
        # El permiso de bateria se intenta siempre, aunque el registro este en enfriamiento.
        tareas = set((self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
                      self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE))
        self.assertEqual(set(self.bateria[-4:]), tareas)
        self.assertEqual(len(self.bateria), 8)

    def test_fallback_com_vuelve_a_intentarse_cuando_expira_el_enfriamiento(self) -> None:
        """Una marca antigua permite reintentar COM (la tarea puede haber sido borrada)."""
        self._runner_fallando()
        ruta_sga = Path(self.appdata) / "SGA"
        ruta_sga.mkdir(parents=True, exist_ok=True)
        antiguos = {nombre: time.time() - 7200.0 for nombre in
                   (self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
                    self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE)}
        (ruta_sga / self.instalador.TASK_MARKER_NAME).write_text(
            json.dumps(antiguos), encoding="utf-8")

        self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=1800.0)
        self.assertEqual(len(self.intentos_com), 4)
        nuevas = self._marcas()
        for marca in nuevas.values():
            self.assertGreaterEqual(marca, time.time() - 5.0)

    def test_fallback_no_se_lanza_cuando_schtasks_tiene_exito(self) -> None:
        """rc==0 no dispara powershell.exe y limpia la marca para reintentos explicitos."""
        # Marca previa de un intento fallido anterior.
        ruta_sga = Path(self.appdata) / "SGA"
        ruta_sga.mkdir(parents=True, exist_ok=True)
        (ruta_sga / self.instalador.TASK_MARKER_NAME).write_text(
            json.dumps({self.instalador.TASK_LOGON: time.time() - 7200.0}),
            encoding="utf-8")

        self.instalador._runner_por_defecto = lambda tarea: 0
        creadas = self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(len(creadas), 4)
        self.assertEqual(self.intentos_com, [])
        # Exito borra la marca de esa tarea; solo TASK_LOGON existia antes.
        ruta_marcas = Path(self.appdata) / "SGA" / self.instalador.TASK_MARKER_NAME
        marcas = json.loads(ruta_marcas.read_text(encoding="utf-8")) if ruta_marcas.exists() else {}
        self.assertNotIn(self.instalador.TASK_LOGON, marcas)

    def test_enfriamiento_no_bloquea_un_registro_explicito_con_ejecutar_propio(self) -> None:
        """Un runner propio (flujo de instalacion/update-manifest) no se salta por marcas."""
        ruta_sga = Path(self.appdata) / "SGA"
        ruta_sga.mkdir(parents=True, exist_ok=True)
        (ruta_sga / self.instalador.TASK_MARKER_NAME).write_text(
            json.dumps({nombre: time.time() for nombre in
                       (self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
                        self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE)}),
            encoding="utf-8")

        lanzamientos = [0]

        def runner_contador(tarea):
            lanzamientos[0] += 1
            return 0

        creadas = self.instalador.register_tasks(ejecutar=runner_contador, pythonw="pythonw.exe")
        self.assertEqual(len(creadas), 4)
        self.assertEqual(lanzamientos[0], 4)

    def test_verificacion_de_tareas_no_lanza_schtasks_repetido(self) -> None:
        r"""S2: la verificacion post-registro usa el XML de System32\Tasks como
        verdad local sin lanzar schtasks.exe por cada tarea (menos disparos del
        antivirus, cero costo extra en el camino caliente del keepalive)."""
        from harvester import installer as mod_installer, state_report

        carpeta_tareas = Path(tempfile.mkdtemp())
        # TASK_LOGON y TASK_KEEPALIVE existen como archivo; las otras dos no.
        (carpeta_tareas / mod_installer.TASK_LOGON).write_text("<Task/>", encoding="utf-8")
        (carpeta_tareas / mod_installer.TASK_KEEPALIVE).write_text("<Task/>", encoding="utf-8")

        original_dir = getattr(mod_installer, "_dir_tareas_sistema", None)
        mod_installer._dir_tareas_sistema = lambda: carpeta_tareas  # type: ignore[assignment]
        self.addCleanup(lambda: setattr(
            mod_installer, "_dir_tareas_sistema", original_dir) if original_dir is not None
            else setattr(mod_installer, "_dir_tareas_sistema", original_dir))

        Lanzamientos = [0]

        class _R:
            returncode = 0

        def _query_sustituto(*args, **kw):
            Lanzamientos[0] += 1
            return _R()

        original_run = state_report.subprocess.run
        state_report.subprocess.run = _query_sustituto  # type: ignore[assignment]
        self.addCleanup(lambda: setattr(state_report.subprocess, "run", original_run))

        try:
            state_report._TAREAS_CACHE = None
            presentes = state_report._tareas_presentes()
        finally:
            pass
        # Solo las dos tareas cuyo XML existe cuentan como presentes; nunca se
        # lanza schtasks.exe para revisarlas (cero subprocess en este camino).
        self.assertEqual(sorted(presentes), sorted(
            (mod_installer.TASK_LOGON, mod_installer.TASK_KEEPALIVE)))
        self.assertEqual(Lanzamientos[0], 0)

    def test_cadena_limpa_marca_cuando_el_xml_confirma_que_la_tarea_quedo(self) -> None:
        """Cadena por tarea: schtasks falla y el unico COM permitido crea la tarea;
        la verificacion post-registro lee el XML del sistema (sin lanzar procesos
        extra), reconoce el exito y borra la marca para no enfriar en falso."""
        carpeta = self._dir_tareas_temporal()

        def _com_exitoso(nombre, *args):
            self.intentos_com.append(nombre)
            # El fallback COM efectivo deja la tarea como XML dentro del Schedule Service.
            (carpeta / nombre).write_text("<Task/>", encoding="utf-8")

        installer_mod = self.instalador
        original_com_local = installer_mod._registrar_tarea_usuario
        installer_mod._registrar_tarea_usuario = _com_exitoso  # type: ignore[assignment]
        self.addCleanup(lambda: setattr(
            installer_mod, "_registrar_tarea_usuario", original_com_local))

        self._runner_fallando()
        creadas = installer_mod.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(len(creadas), 4)
        # Cada tarea tenia un unico intento COM (nunca dos en el mismo ciclo).
        self.assertEqual(sorted(self.intentos_com), sorted(
            (installer_mod.TASK_LOGON, installer_mod.TASK_BOOT,
             installer_mod.TASK_USB, installer_mod.TASK_KEEPALIVE)))
        marcas = json.loads((Path(self.appdata) / "SGA" /
                             installer_mod.TASK_MARKER_NAME).read_text(encoding="utf-8")) \
            if (Path(self.appdata) / "SGA" / installer_mod.TASK_MARKER_NAME).exists() else {}
        self.assertEqual(marcas, {})

    def test_cadena_mantiene_marca_cuando_xml_no_confirma_la_tarea(self) -> None:
        """Si el COM no registro nada, la marca sigue vigente y el proximo ciclo
        dentro del enfriamiento no repite ningun lanzamiento ni por COM."""
        # XML vacio: ninguna tarea existe en disco tras el intento fallido.
        self._dir_tareas_temporal()
        self._runner_fallando()
        creadas = self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(len(creadas), 4)
        marcas = self._marcas()
        self.assertEqual(set(marcas), set(
            (self.instalador.TASK_LOGON, self.instalador.TASK_BOOT,
             self.instalador.TASK_USB, self.instalador.TASK_KEEPALIVE)))

        # Ciclo inmediato dentro del enfriamiento: cero lanzamientos repetidos.
        self.intentos_com.clear()
        contador = [0]
        self.instalador._runner_por_defecto = lambda tarea: contador.__setitem__(
            0, contador[0] + 1) or 1
        creadas_b = self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=3600.0)
        self.assertEqual(creadas_b, [])
        self.assertEqual(self.intentos_com, [])
        self.assertEqual(contador[0], 0)

    def test_persistencia_base_run_startup_segarantizada_aunque_todas_las_tareas_fallen(self) -> None:
        """S3: Run/Startup siempre se escribe aunque schtasks y COM fallen en las 4."""
        escritas: list[str] = []
        self.instalador.launcher_startup = lambda: escritas.append("startup")  # type: ignore[assignment]
        self.instalador.launcher_registry = lambda: escritas.append("registry") or 4  # type: ignore[assignment]
        self._runner_fallando()
        self.instalador.register_tasks(pythonw="pythonw.exe", cooldown_s=1.0)
        self.assertIn("startup", escritas)
        self.assertIn("registry", escritas)


if __name__ == "__main__":
    unittest.main()