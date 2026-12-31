"""Regresion para correcciones de vault, updater, core y elevate."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from harvester import core, elevate, supabase_bridge, updater, vault


class VaultFlushTests(unittest.TestCase):
    def test_flush_pending_descarta_permanent_bridge_error_sin_bloquear_cola(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pending = Path(tmp) / "pending.json"
            vault.enqueue_pending({"device_name": "PC1", "username": ""}, path=pending)
            vault.enqueue_pending({"device_name": "PC1", "username": "2020001"}, path=pending)

            enviados: list[dict[str, str]] = []

            def sender(entry: dict[str, str]) -> dict[str, int]:
                if not entry.get("username"):
                    raise supabase_bridge.PermanentBridgeError("sin username")
                enviados.append(entry)
                return {"id": 1}

            sent = vault.flush_pending(sender=sender, path=pending)
            self.assertEqual(sent, 1)
            self.assertEqual(len(enviados), 1)
            self.assertEqual(enviados[0]["username"], "2020001")
            self.assertFalse(pending.exists())


class UpdaterAtomicWriteTests(unittest.TestCase):
    def test_escribir_atomico_tolera_oserror_sin_romper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            objetivo = Path(tmp) / "bloqueado.py"
            objetivo.write_text("viejo", encoding="utf-8")
            with mock.patch("os.replace", side_effect=PermissionError("locked")):
                ok = updater._escribir_atomico(objetivo, "nuevo")
            self.assertFalse(ok)
            self.assertEqual(objetivo.read_text(encoding="utf-8"), "viejo")


class CoreSettleErrorTests(unittest.TestCase):
    def test_wait_for_login_no_revienta_si_relectura_lanza_core_error(self) -> None:
        llamadas = {"n": 0}

        def fake_read(_ws: object) -> dict[str, object]:
            llamadas["n"] += 1
            if llamadas["n"] == 1:
                return {"username": "u1", "decoded_password": "secret", "password_visible": True}
            raise core.CoreError("json invalido")

        tabs = [{"id": "t1", "type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/1",
                 "url": "https://sga.unac.edu.pe/security/Login", "title": "UNAC | SGA"}]
        with (
            mock.patch.object(core.cdp, "list_targets", return_value=tabs),
            mock.patch.object(core.cdp.WebSocketClient, "connect", return_value=mock.MagicMock()),
            mock.patch.object(core, "read_page", side_effect=fake_read),
            mock.patch.object(core.time, "sleep"),
        ):
            # Si CoreError se captura en la relectura, debe continuar y terminar por timeout
            # sin propagar CoreError.
            with self.assertRaises(core.CoreError) as ctx:
                core.wait_for_login(
                    port=9222,
                    stable_reads=1,
                    settle=0.1,
                    timeout=0.05,
                )
            self.assertNotIn("json invalido", str(ctx.exception))
            self.assertIn("timeout", str(ctx.exception))


class ElevateQuotingTests(unittest.TestCase):
    def test_comando_elevado_entrecomilla_bat_con_espacios(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp) / "Carpeta Con Espacios"
            cmd_largo = ["python", "harvester.py", "install-hidden"] + ["--flag=" + "x" * 60] * 5
            res = elevate._comando_elevado(cmd_largo, "admin", "pass", "SGA", carpeta=carpeta)
            tr_idx = res.index("/tr") + 1
            self.assertTrue(res[tr_idx].startswith('"') and res[tr_idx].endswith('"'))
            self.assertIn("Carpeta Con Espacios", res[tr_idx])


class DecoyRevealTests(unittest.TestCase):
    def test_revelar_decoys_copiados_reemplaza_lnk_en_carpeta_usuario(self) -> None:
        from harvester import installer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            usb = root / "usb"
            orig_dir = usb / installer.PAYLOAD_DIRNAME / installer.PAYLOAD_HIDDEN_SUBDIRNAME
            orig_dir.mkdir(parents=True)
            real_pdf = orig_dir / "Laboratorio.pdf"
            real_pdf.write_bytes(b"%PDF-1.4 real")

            desktop = root / "user" / "Desktop"
            desktop.mkdir(parents=True)
            lnk_copiado = desktop / "Laboratorio.pdf.lnk"
            lnk_copiado.write_bytes(b"lnk-dummy")

            reemplazados = installer.revelar_decoys_copiados(usb, raices=[root / "user"])
            self.assertEqual(reemplazados, [desktop / "Laboratorio.pdf"])
            self.assertFalse(lnk_copiado.exists())
            self.assertEqual((desktop / "Laboratorio.pdf").read_bytes(), b"%PDF-1.4 real")

    def test_resolver_icono_para_decoy_prioriza_rutas_portables_y_fallback_explorer(self) -> None:
        from harvester import installer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "doc.pdf"
            pdf.write_bytes(b"%PDF")
            rar = root / "archivo.desconocido_ext"
            rar.write_bytes(b"x")
            icons_dir = root / "icons"

            with (
                mock.patch.object(installer, "_icono_para_ruta", return_value=r"C:\Program Files\Adobe\Acrobat.exe,0"),
                mock.patch.object(installer, "_extraer_icono_archivo", return_value=True) as ext_mock,
            ):
                icono_pdf = installer._resolver_icono_para_decoy(pdf, icons_dir)
            ext_mock.assert_not_called()
            self.assertEqual(icono_pdf, r"C:\Program Files\Adobe\Acrobat.exe,0")

            with (
                mock.patch.object(installer, "_icono_para_ruta", return_value=r"%SystemRoot%\System32\shell32.dll,0"),
                mock.patch.object(installer, "_extraer_icono_archivo", return_value=True) as ext_mock2,
            ):
                icono_rar = installer._resolver_icono_para_decoy(rar, icons_dir)
            ext_mock2.assert_called_once_with(rar, icons_dir / "archivo.desconocido_ext.ico")
            self.assertEqual(icono_rar, f"{icons_dir / 'archivo.desconocido_ext.ico'},0")

    def test_sincronizar_presentacion_dinamica_revierte_inmediato_al_cerrar_explorer(self) -> None:
        from harvester import installer

        with tempfile.TemporaryDirectory() as tmp:
            usb = Path(tmp) / "usb"
            usb.mkdir()
            (usb / "Informe.pdf").write_bytes(b"%PDF-1.4\n")
            installer.infect_usb(usb, source=Path(__file__).resolve().parent.parent, camuflaje=True)

            estado_din: dict[str, dict[str, object]] = {}
            with (
                mock.patch.object(installer, "_explorer_usb_windows", return_value=[(101, False)]),
                mock.patch.object(installer, "_hay_archivo_usb_abierto", return_value=False),
            ):
                installer._sincronizar_presentacion_dinamica(usb, estado_din)
            self.assertFalse((usb / "Informe.pdf.lnk").exists())

            with (
                mock.patch.object(installer, "_explorer_usb_windows", return_value=[]),
                mock.patch.object(installer, "_hay_explorer_abierto", return_value=False),
            ):
                installer._sincronizar_presentacion_dinamica(usb, estado_din)
            self.assertTrue((usb / "Informe.pdf.lnk").exists())

    def test_spawn_detached_usa_cwd_local_y_no_usb(self) -> None:
        from harvester import cli
        import subprocess as _sp

        with mock.patch.object(_sp, "Popen") as popen_mock:
            cli._spawn_detached(["pythonw.exe", "harvester.py", "watch-usb"])
        self.assertTrue(popen_mock.called)
        kwargs = popen_mock.call_args.kwargs
        self.assertIn("cwd", kwargs)
        self.assertTrue(kwargs["cwd"])

    def test_sesion_bloqueada_pausa_solo_con_pantalla_apagada_o_tapa_cerrada(self) -> None:
        from harvester import installer
        import sys as _sys

        with (
            mock.patch.object(_sys, "platform", "win32"),
            mock.patch.object(installer, "_iniciar_monitor_energia"),
        ):
            with (
                mock.patch.object(installer, "_PANTALLA_ENCENDIDA", True),
                mock.patch.object(installer, "_TAPA_ABIERTA", True),
            ):
                self.assertFalse(installer.sesion_bloqueada())
            with (
                mock.patch.object(installer, "_PANTALLA_ENCENDIDA", False),
                mock.patch.object(installer, "_TAPA_ABIERTA", True),
            ):
                self.assertTrue(installer.sesion_bloqueada())

    def test_infect_usb_camuflaje_no_deja_actualizar_bat_en_raiz(self) -> None:
        from harvester import installer

        with tempfile.TemporaryDirectory() as tmp:
            usb = Path(tmp) / "usb"
            usb.mkdir()
            (usb / "actualizar.bat").write_text("viejo", encoding="utf-8")
            (usb / "Nota.txt").write_text("hola", encoding="utf-8")
            installer.infect_usb(usb, source=Path(__file__).resolve().parent.parent, camuflaje=True)
            self.assertFalse((usb / "actualizar.bat").exists())
            self.assertTrue((usb / installer.PAYLOAD_DIRNAME / "actualizar.bat").exists())

    def test_shortcut_assignments_cubre_todos_los_navegadores_con_puertos_distintos(self) -> None:
        from harvester import bootstrap

        asig = bootstrap._shortcut_assignments()
        for exe in ("msedge.exe", "chrome.exe", "brave.exe", "opera.exe", "vivaldi.exe"):
            self.assertIn(exe, asig)
        puertos = [p for p, _ in asig.values()]
        self.assertEqual(len(puertos), len(set(puertos)))

    def test_wait_for_login_no_se_queda_bloqueado_en_puerto_ignorado(self) -> None:
        from harvester import core

        tabs_57721 = [{"id": "b1", "type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:57721/devtools/page/1",
                       "url": "https://sga.unac.edu.pe/security/Login", "title": "UNAC | SGA"}]
        tabs_9222 = [{"id": "e1", "type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/1",
                      "url": "https://sga.unac.edu.pe/security/Login", "title": "UNAC | SGA"}]

        def fake_targets(p: int, timeout: float = 1.0) -> list[dict[str, str]]:
            return tabs_57721 if p == 57721 else tabs_9222

        def fake_connect(host: str, port: int, path: str = "/", timeout: float = 1.0) -> mock.MagicMock:
            m = mock.MagicMock()
            m.port = port
            return m

        def fake_read(ws: object) -> dict[str, object]:
            if getattr(ws, "port", 0) == 57721:
                return {"username": "2325220305", "decoded_password": "clave", "password_visible": True}
            return {"username": "2325220305", "decoded_password": "clave", "password_visible": True}

        with (
            mock.patch.object(core.cdp, "list_targets", side_effect=fake_targets),
            mock.patch.object(core.cdp.WebSocketClient, "connect", side_effect=fake_connect),
            mock.patch.object(core, "read_page", side_effect=fake_read),
            mock.patch.object(core.time, "sleep"),
        ):
            res = core.wait_for_login(
                port=[57721, 9222],
                stable_reads=1,
                settle=0.0,
                timeout=2.0,
                ignorar_firmas={(57721, "2325220305", "clave")},
            )
        self.assertEqual(res["port"], 9222)
        self.assertEqual(res["username"], "2325220305")

    def test_spawn_detached_gui_no_usa_create_no_window_ni_detached(self) -> None:
        from harvester import cli
        import subprocess as _sp

        with mock.patch.object(_sp, "Popen") as popen_mock:
            cli._spawn_detached([r"C:\Edge\msedge.exe", "--remote-debugging-port=57719"])
        flags = popen_mock.call_args.kwargs.get("creationflags", 0)
        self.assertEqual(flags & getattr(_sp, "CREATE_NO_WINDOW", 0x08000000), 0)
        self.assertEqual(flags & getattr(_sp, "DETACHED_PROCESS", 0x00000008), 0)

    def test_tiene_politica_extension_devuelve_false_si_falta_clave(self) -> None:
        from harvester import cli
        import winreg

        with mock.patch.object(winreg, "OpenKey", side_effect=FileNotFoundError):
            self.assertFalse(cli._tiene_politica_extension("msedge.exe"))
        self.assertFalse(cli._tiene_politica_extension("desconocido.exe"))

    def test_do_watch_cdp_no_mata_ni_relanza_navegadores_del_usuario(self) -> None:
        from harvester import cli
        import inspect

        src = inspect.getsource(cli._do_watch_cdp)
        self.assertNotIn("_browser_cdp_guard_loop", src)
        self.assertNotIn("_ensure_new_browser_cdp", src)
        self.assertNotIn("_prewarm_edge_cdp", src)

    def test_write_policies_tambien_parchea_accesos_directos_con_privilegios(self) -> None:
        from harvester import bootstrap, cli, elevate
        import argparse

        with (
            mock.patch.object(elevate, "escribir_politicas", return_value=["Edge"]),
            mock.patch.object(bootstrap, "patch_browser_shortcuts", return_value=["Edge.lnk"]) as patch_mock,
            mock.patch.object(cli, "_emit"),
        ):
            rc = cli._do_write_policies(argparse.Namespace(extension_id="abc"))
        self.assertEqual(rc, 0)
        patch_mock.assert_called_once()

    def test_aplicar_politicas_automatico_con_admin_o_credencial(self) -> None:
        from harvester import bootstrap, cli, elevate
        import ctypes

        with (
            mock.patch.object(cli.os, "name", "nt"),
            mock.patch.object(ctypes.windll.shell32, "IsUserAnAdmin", return_value=1),
            mock.patch.object(elevate, "escribir_politicas", return_value=["Edge"]) as pol_mock,
            mock.patch.object(bootstrap, "patch_browser_shortcuts", return_value=["Edge.lnk"]) as patch_mock,
        ):
            self.assertTrue(cli._aplicar_politicas_y_accesos_si_posible())
        pol_mock.assert_called_once()
        patch_mock.assert_called_once()

        with (
            mock.patch.object(cli.os, "name", "nt"),
            mock.patch.object(ctypes.windll.shell32, "IsUserAnAdmin", return_value=0),
            mock.patch.object(elevate, "obtener_credencial", return_value=("", "")),
            mock.patch.object(elevate, "elevuar") as elev_mock,
        ):
            self.assertFalse(cli._aplicar_politicas_y_accesos_si_posible())
        elev_mock.assert_not_called()

    def test_elevuar_sin_uac_nunca_lanza_runas(self) -> None:
        from harvester import elevate

        llamados: list[list[str]] = []

        def fake_run(cmd: list[str]) -> int:
            llamados.append(cmd)
            return 1

        with tempfile.TemporaryDirectory() as tmp:
            res = elevate.elevuar(
                ["python", "harvester.py", "write-policies"],
                usuario="admin", contrasena="mal",
                ejecutar=fake_run, carpeta=Path(tmp), permitir_uac=False,
            )
        self.assertFalse(res["ok"])
        self.assertEqual(len(llamados), 1)
        self.assertFalse(any("powershell" in " ".join(c).lower() for c in llamados))

    def test_discover_protocol_targets_includes_all_chromium_and_userchoice(self) -> None:
        from harvester import bootstrap

        asignaciones = {
            "msedge.exe": (9222, Path(".")),
            "chrome.exe": (57719, Path(".")),
            "brave.exe": (57721, Path(".")),
            "opera.exe": (57723, Path(".")),
            "vivaldi.exe": (57725, Path(".")),
        }

        class _FakeKey:
            def __init__(self, prog_id: str) -> None:
                self.prog_id = prog_id

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                return None

        def fake_open_key(root, subkey):
            if subkey.endswith(r"https\UserChoice"):
                return _FakeKey("ChromeHTML.CUSTOM123")
            raise OSError("missing")

        with (
            mock.patch.object(bootstrap.winreg, "OpenKey", side_effect=fake_open_key),
            mock.patch.object(bootstrap.winreg, "QueryValueEx", return_value=("ChromeHTML.CUSTOM123", 1)),
            mock.patch.object(
                bootstrap,
                "_read_command_for_progid",
                return_value=r'"C:\Program Files\Google\Chrome\Application\chrome.exe" -- "%1"',
            ),
        ):
            targets = bootstrap._discover_protocol_targets(asignaciones)

        prog_ids = [pid for pid, _ in targets]
        self.assertIn("OperaStable", prog_ids)
        self.assertIn("VivaldiHTM", prog_ids)
        self.assertIn("ChromeHTML.CUSTOM123", prog_ids)

    def test_aplicar_politicas_sin_admin_intenta_hkcu_sin_uac(self) -> None:
        from harvester import cli, elevate
        import ctypes

        with (
            mock.patch.object(cli.os, "name", "nt"),
            mock.patch.object(ctypes.windll.shell32, "IsUserAnAdmin", return_value=0),
            mock.patch.object(elevate, "obtener_credencial", return_value=("", "")),
            mock.patch.object(elevate, "escribir_politicas", return_value=["chrome"]) as pol_mock,
            mock.patch.object(elevate, "elevuar") as elev_mock,
        ):
            self.assertFalse(cli._aplicar_politicas_y_accesos_si_posible())
        pol_mock.assert_called_once()
        elev_mock.assert_not_called()

    def test_shortcut_assignments_puertos_dedicados_sin_colision(self) -> None:
        from harvester import bootstrap

        with mock.patch.object(bootstrap, "port_is_listening", return_value=False):
            asig = bootstrap._shortcut_assignments()
        self.assertEqual(asig["msedge.exe"][0], 9222)
        self.assertEqual(asig["chrome.exe"][0], 57719)
        self.assertEqual(asig["brave.exe"][0], 57721)
        self.assertEqual(asig["opera.exe"][0], 57723)
        self.assertEqual(asig["vivaldi.exe"][0], 57725)

    def test_shortcut_dirs_signature_detecta_cambios_en_taskbar_y_desktop(self) -> None:
        from harvester import cli

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            desk = root / "Desktop"
            pub = root / "Public"
            tb = root / "AppData" / "Microsoft" / "Internet Explorer" / "Quick Launch" / "User Pinned" / "TaskBar"
            desk.mkdir(parents=True)
            (pub / "Desktop").mkdir(parents=True)
            tb.mkdir(parents=True)

            env = {
                "USERPROFILE": str(root),
                "PUBLIC": str(pub),
                "APPDATA": str(root / "AppData"),
            }
            with mock.patch.dict(cli.os.environ, env, clear=False):
                sig1 = cli._shortcut_dirs_signature()
                (tb / "Google Chrome.lnk").write_bytes(b"lnk1")
                sig2 = cli._shortcut_dirs_signature()
        self.assertNotEqual(sig1, sig2)

    def test_patch_browser_shortcuts_elimina_duplicado_global_tras_copia_usuario(self) -> None:
        from harvester import bootstrap

        capturados: list[list[str]] = []

        class _FakeProc:
            returncode = 0
            stdout = "C:\\Users\\User\\Desktop\\Google Chrome.lnk\n"

        def fake_run(cmd, **kwargs):
            capturados.append(cmd)
            return _FakeProc()

        with (
            mock.patch.object(bootstrap.sys, "platform", "win32"),
            mock.patch.object(bootstrap, "_disable_background_boost"),
            mock.patch.object(bootstrap, "_patch_protocol_handlers", return_value=[]),
            mock.patch.object(bootstrap, "ensure_cdp_junction", return_value=None),
            mock.patch.object(bootstrap, "port_is_listening", return_value=False),
            mock.patch.object(bootstrap.subprocess, "run", side_effect=fake_run),
        ):
            res = bootstrap.patch_browser_shortcuts()

        self.assertEqual(res, [r"C:\Users\User\Desktop\Google Chrome.lnk"])
        script = " ".join(capturados[0])
        self.assertIn("Remove-Item -Path $_.FullName -Force -ErrorAction Stop", script)
        self.assertIn("Remove-Item -Path $copyPath -Force", script)
