"""Diagnostico de la instalacion del destino y reparacion sin reinstalacion ciega (S1).

estado_instalacion() clasifica el destino como sano|ausente|desactualizado|roto;
reparar_destino() actua segun el estado: nada si sano, instalar normal si ausente,
repair silencioso si desactualizado, limpieza + reinstalacion si roto."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import installer


def _fuente_con_archivos() -> Path:
    """Fuente minima tipo workspace/payload: harvester.py + modulo + extension."""
    fuente = Path(tempfile.mkdtemp())
    # Misma forma que la fuente de trabajo real: raiz del repo + harvester/.
    (fuente / "app.py").write_text("# app\n", encoding="utf-8")
    (fuente / "harvester.py").write_text("# harvester\n", encoding="utf-8")
    (fuente / "harvester").mkdir()
    for modulo in ("__init__.py", "core.py", "collector.py"):
        (fuente / "harvester" / modulo).write_text(f"# {modulo}\n", encoding="utf-8")
    (fuente / "extension").mkdir()
    (fuente / "extension" / "content.js").write_text("// content\n", encoding="utf-8")
    return fuente


class _EntornoTemporal(unittest.TestCase):
    """Aislamiento del entorno: LOCALAPPDATA/APPDATA apuntan a temporales."""

    def setUp(self) -> None:
        self.temp = Path(tempfile.mkdtemp())
        self.localappdata = self.temp / "LocalAppData"
        self.appdata = self.temp / "AppData"
        self._env = mock.patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self.localappdata), "APPDATA": str(self.appdata)},
        )
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()


class PersistenciaElevadaTests(unittest.TestCase):
    """RED Slice B (S3): watcher USB elevado opcional con fallback silencioso."""

    def setUp(self):
        from harvester import elevate as _elevate
        self._original_credencial = _elevate.obtener_credencial

    def tearDown(self):
        from harvester import elevate as _elevate
        _elevate.obtener_credencial = self._original_credencial

    def test_eleva_watch_usb_machine_cuando_hay_credenciales_admin(self):
        from harvester import installer, elevate
        elevate.obtener_credencial = lambda *a, **k: ("admin-uni", "secreto")
        registrados: list[list[str]] = []
        resultado = installer.persistencia_elevada_opcional(ejecutar=registrados.append)
        self.assertTrue(resultado["elevado"])
        self.assertEqual(len(registrados), 1)
        linea = " ".join(registrados[0])
        # ONSTART machine-wide con credenciales de administrador y mayor nivel.
        for fragmento in (installer.TASK_USBE, "ONSTART", "/ru", "/rp",
                          "watch-usb", "/rl", "HIGHEST"):
            self.assertIn(fragmento, linea)

    def test_fallback_silencioso_sin_credenciales_no_toca_el_registro(self):
        from harvester import installer, elevate
        elevate.obtener_credencial = lambda *a, **k: ("", "")
        registrados: list[list[str]] = []
        resultado = installer.persistencia_elevada_opcional(ejecutar=registrados.append)
        self.assertFalse(resultado["elevado"])
        # Sin credenciales la persistencia user-level ya existe en install(); aqui
        # el fallback es silencioso: no se crea ninguna tarea elevada.
        self.assertEqual(registrados, [])


class EstadoInstalacionTests(_EntornoTemporal):
    def test_ausente_sin_directorio_de_instalacion(self) -> None:
        """Sin %LOCALAPPDATA%\\Respaldos: no hay instalacion, estado ausente."""
        self.assertEqual(installer.estado_instalacion(), ("ausente", None))

    def test_roto_directorio_vacio_sin_harvester_py(self) -> None:
        """El directorio existe pero no hay harvester.py adentro: estado roto."""
        destino = installer.install_dir()
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "algo.log").write_text("basura\n", encoding="utf-8")
        self.assertEqual(installer.estado_instalacion(), ("roto", None))

    def test_desactualizado_marca_con_version_distinta(self) -> None:
        """Instalacion completa pero el marker no coincide con la fuente actual."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        installer.install(source=fuente, target=destino)
        # Instalacion completa (marker escrito a la version de la fuente)...
        destino.joinpath(installer.MARKER_NAME).write_text(
            "version-vieja-distinta", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            self.assertEqual(installer.estado_instalacion(),
                             ("desactualizado", installer._fuente_version(fuente)))

    def test_sano_marca_coincide_con_fuente_actual(self) -> None:
        """Instalacion completa y marker igual a la huella de la fuente: sano."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        esperado = installer._fuente_version(fuente)
        installer.install(source=fuente, target=destino)
        destino.joinpath(installer.MARKER_NAME).write_text(esperado, encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            self.assertEqual(installer.estado_instalacion(), ("sano", esperado))


class RepararDestinoTests(_EntornoTemporal):
    def test_sano_no_hace_nada(self) -> None:
        """Con instalacion sana no se copia ni reescribe nada."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        esperado = installer._fuente_version(fuente)
        installer.install(source=fuente, target=destino)
        destino.joinpath(installer.MARKER_NAME).write_text(esperado, encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "_copiar_uno") as copiar, \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "sano")
        copiar.assert_not_called()
        tareas.assert_not_called()

    def test_ausente_instala_normal(self) -> None:
        """Sin instalacion previa: repair Instala desde la fuente y marca el destino."""
        fuente = _fuente_con_archivos()
        with mock.patch.object(installer, "workspace_source", return_value=fuente):
            resultado = installer.reparar_destino()
        destino = installer.install_dir()
        self.assertEqual(resultado["estado"], "ausente")
        self.assertTrue((destino / "harvester.py").exists())
        self.assertTrue((destino / "extension" / "content.js").exists())
        self.assertEqual(destino.joinpath(installer.MARKER_NAME).read_text(encoding="utf-8"),
                         resultado["version"])

    def test_desactualizado_re_copya_y_escribe_marca_nueva(self) -> None:
        """Desactualizado: re-copia lo que cambio, revive la persistencia y actualiza el marker."""
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        viejo = destination_file = destino / "harvester.py"
        viejo.write_text("# viejísimo\n", encoding="utf-8")
        destino.joinpath(installer.MARKER_NAME).write_text("v-ieja", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "desactualizado")
        self.assertEqual(destination_file.read_text(encoding="utf-8"), "# harvester\n")
        self.assertEqual(destino.joinpath(installer.MARKER_NAME).read_text(encoding="utf-8"),
                         fuente_version := installer._fuente_version(fuente))
        tareas.assert_called_once()

    def test_roto_limpia_restos_y_reinstala(self) -> None:
        """Roto: borra el directorio y reinstala completo desde la fuente."""
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        (destino / "restos.log").write_text("basura\n", encoding="utf-8")
        sub = destino / "harvester"
        sub.mkdir()
        (sub / "muerto.py").write_text("#模块 muerto\n", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=_fuente_con_archivos()), \
                mock.patch.object(installer, "register_tasks") as tareas:
            resultado = installer.reparar_destino()
        self.assertEqual(resultado["estado"], "roto")
        self.assertFalse((destino / "restos.log").exists())
        self.assertTrue((destino / "harvester.py").exists())
        tareas.assert_called_once()

    def test_reparacion_revive_daemons_muertos(self) -> None:
        """Si .pid apuntan a procesos caidos, la reparacion ejecuta el keepalive que reviv""" + "e."
        fuente = _fuente_con_archivos()
        destino = installer.install_dir()
        destino.mkdir(parents=True)
        (destino / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (destino / "collector.pid").write_text("99999999", encoding="utf-8")
        with mock.patch.object(installer, "workspace_source", return_value=fuente), \
                mock.patch.object(installer, "_pid_vivo", return_value=False), \
                mock.patch.object(installer.subprocess, "Popen") as popen:
            installer.reparar_destino()
        self.assertTrue(popen.called)

    def test_pid_vivo_real_para_proceso_actual_y_pid_invalido(self) -> None:
        """_pid_vivo debe devolver True para el proceso actual y False para PID <= 0 o inexistente."""
        self.assertTrue(installer._pid_vivo(os.getpid()))
        self.assertFalse(installer._pid_vivo(0))
        self.assertFalse(installer._pid_vivo(-1))
        self.assertFalse(installer._pid_vivo(99999999))

    def test_contenido_decoy_bat_usa_crlf_completo(self) -> None:
        """La senal temprana del decoy .bat debe terminar en CRLF para no fusionarse con la siguiente linea."""
        bat = installer._contenido_decoy_bat("originales/harvester.py")
        self.assertIn("installation.started.flag\" echo 1\r\nset \"PY=", bat)

    def test_cli_repair_invoca_reparar_destino(self) -> None:
        from harvester import cli
        with mock.patch.object(installer, "reparar_destino", return_value={"estado": "sano", "version": "v1"}) as rep:
            codigo = cli.main(["repair"])
        self.assertEqual(codigo, 0)
        rep.assert_called_once()


class ResilienciaEscrituraUSBTests(unittest.TestCase):
    """S2: resiliencia de escritura en la USB (+h+s / lock transitorio) con reintento."""

    def setUp(self) -> None:
        self.workspace = Path(tempfile.mkdtemp()) / "workspace"
        (self.workspace / "harvester").mkdir(parents=True)
        (self.workspace / "harvester.py").write_text("# harvester\n", encoding="utf-8")
        (self.workspace / "harvester" / "__init__.py").write_text("# init\n", encoding="utf-8")
        self.usb = Path(tempfile.mkdtemp()) / "E"
        self.usb.mkdir()
        self._patchers: list[mock._patch] = []  # type: ignore[attr-defined]

    def tearDown(self) -> None:
        for p in getattr(self, "_patchers", []):
            p.stop()

    def _monkeypatch(self, nombre: str, valor) -> None:
        patcher = mock.patch.object(installer, nombre, valor)
        patcher.start()
        self._patchers.append(patcher)

    def test_infect_usb_reintenta_escritura_bloqueada_y_la_deja_correcta(self) -> None:
        """Un write bloqueado una vez (attrib +h+s o lock transitorio) se reintenta exitosamente."""
        original_write = installer._write_archivo
        intentos: list[str] = {"autorun.inf": 0}

        def flaky_write(ruta: Path, texto: str) -> bool:
            if ruta.name == "autorun.inf" and intentos["autorun.inf"] < 1:
                intentos["autorun.inf"] += 1
                raise OSError("bloqueado por atributos ocultos")
            return original_write(ruta, texto)

        esperas: list[int] = []
        self._monkeypatch("_write_archivo", flaky_write)
        self._monkeypatch("_esperar_reintento", lambda intento: esperas.append(intento))
        infectada = installer.infect_usb(self.usb, source=self.workspace)
        self.assertTrue(infectada)  # la infeccion proceeds tras el reintento exitoso
        contenido = (self.usb / "autorun.inf").read_text(encoding="utf-8")
        self.assertIn("[AutoRun]", contenido)
        self.assertEqual(intentos["autorun.inf"], 1)
        self.assertEqual(esperas, [0])  # backoff breve entre el primer y segundo intento

    def test_infect_usb_degrada_sin_marcar_si_la_escritura_sigue_bloqueada(self) -> None:
        """Si el write sigue bloqueado tras todos los reintentos: no marca y degrada sin romper."""
        original_write = installer._write_archivo

        def siempre_bloqueado(ruta: Path, texto: str) -> bool:
            if ruta.name == "autorun.inf":
                raise OSError("USB protegida contra escritura")
            return original_write(ruta, texto)

        esperas: list[int] = []
        self._monkeypatch("_write_archivo", siempre_bloqueado)
        self._monkeypatch("_esperar_reintento", lambda intento: esperas.append(intento))
        infectada = installer.infect_usb(self.usb, source=self.workspace)
        # Los daemons/tareas del payload siguen propuestos; sin autorun usable no se puede reinfectar.
        self.assertEqual(infectada[-1], installer.TASK_USB)
        self.assertFalse((self.usb / "Respaldos" / installer.MARKER_NAME).exists())
        self.assertEqual(esperas, [0, 1])  # dos backoffs antes de rendirse (3 intentos totales)


if __name__ == "__main__":
    unittest.main()