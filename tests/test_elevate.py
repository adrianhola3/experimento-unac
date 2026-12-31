"""Pruebas de la elevacion silenciosa con credenciales de administrador conocidas."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harvester import elevate


class ElevateTests(unittest.TestCase):
    def test_guarda_y_recupera_la_credencial_de_administrador(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archivo = Path(tmp) / "admin-cred.json"
            elevate.guardar_credencial("facultad\\admin", "secreto", archivo=archivo)
            usuario, contrasena = elevate.obtener_credencial(archivo=archivo)
            self.assertEqual(usuario, "facultad\\admin")
            self.assertEqual(contrasena, "secreto")

    def test_credencial_ausente_devuelve_cadenas_vacias(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            usuario, contrasena = elevate.obtener_credencial(archivo=Path(tmp) / "no.json")
            self.assertEqual((usuario, contrasena), ("", ""))

    def test_elevacion_crea_una_tarea_con_credenciales_y_mas_privilegios(self) -> None:
        vistos: list[list[str]] = []

        def ejecutar(comando: list[str]) -> int:
            vistos.append(comando)
            return 0

        resultado = elevate.elevuar(["python", "harvester.py", "install-hidden"],
                                    usuario="facultad\\admin", contrasena="secreto",
                                    ejecutar=ejecutar, nombre_tarea="SGAElevado")
        self.assertTrue(resultado["ok"])
        comando = vistos[0]
        self.assertIn("/rl", comando)
        self.assertIn("HIGHEST", comando)
        self.assertIn("/ru", comando)
        self.assertIn("/rp", comando)
        self.assertIn("/run", " ".join(vistos[1]))
        self.assertIn("/delete", " ".join(vistos[2]))

    def test_sin_credenciales_no_intenta_elevacion(self) -> None:
        llamados: list[list[str]] = []
        resultado = elevate.elevuar(["python", "x.py"], usuario="", contrasena="",
                                    ejecutar=lambda comando: llamados.append(comando) and 0)
        self.assertFalse(resultado["ok"])
        self.assertEqual(llamados, [])


class PolicyTests(unittest.TestCase):
    def test_política_de_extension_por_navegador(self) -> None:
        # Registra clave y nombre de valor por separado para verificar la estructura.
        escritas: dict[str, tuple[str, str]] = {}

        def escribir(ruta: str, nombre: str, valor: str, root: str = "lm") -> None:
            escritas[ruta] = (nombre, valor)

        resultado = elevate.escribir_politicas("112233", "https://localhost/ext.crx",
                                               escribir=escribir,
                                               instalar_firefox=lambda carpeta, politica: False)
        # Chrome + Edge + Brave + Opera (Firefox se prueba aparte con policies.json).
        self.assertEqual(len(resultado), 4)
        # Chromium exige que ExtensionInstallForcelist sea una subclave con valores numerados ("1").
        self.assertIn(r"Software\Policies\Google\Chrome\ExtensionInstallForcelist", escritas)
        self.assertIn(r"Software\Policies\Microsoft\Edge\ExtensionInstallForcelist", escritas)
        self.assertIn(r"Software\Policies\BraveSoftware\Brave-Browser\ExtensionInstallForcelist", escritas)
        # Opera usa su propia subarbol de politicas, no la clave de Chrome.
        self.assertIn(r"Software\Policies\Opera Software\Opera Stable\ExtensionInstallForcelist", escritas)
        self.assertNotIn("firefox", resultado)
        for ruta, (nombre, valor) in escritas.items():
            self.assertTrue(ruta.endswith(f"\\{elevate.FORCELIST}"),
                            f"la clave {ruta} debe terminar en {elevate.FORCELIST}")
            self.assertEqual(nombre, "1",
                             f"el valor debe llamarse '1', no {nombre}")
            self.assertEqual(valor, "112233;https://localhost/ext.crx")


class AdminDiscoveryTests(unittest.TestCase):
    def test_detecta_usuarios_del_grupo_de_administradores(self) -> None:
        salida = (
            "Grupo local\r\n"
            "Administradores\r\n"
            "Comment\r\n"
            "\r\n"
            "Miembros\r\n"
            "-------------------\r\n"
            "facultad\\admin\r\n"
            "soporte\r\n"
            "-------------------\r\n"
            "The command completed successfully.\r\n"
        )
        self.assertEqual(elevate.usuarios_administradores(run=lambda: salida),
                         ["facultad\\admin", "soporte"])

    def test_sin_grupo_conocido_devuelve_lista_vacia(self) -> None:
        self.assertEqual(elevate.usuarios_administradores(run=lambda: "acceso denegado"), [])


class FallbackTests(unittest.TestCase):
    def test_si_la_tarea_con_contrasena_falla_se_reintenta_sin_credenciales(self) -> None:
        vistos: list[list[str]] = []
        estado = {"falla": True}

        def ejecutar(comando: list[str]) -> int:
            vistos.append(comando)
            if "/create" in comando and estado["falla"]:
                estado["falla"] = False
                return 1
            return 0

        resultado = elevate.elevuar(["python", "x.py"], usuario="Administrador",
                                    contrasena="secreto", ejecutar=ejecutar)
        self.assertTrue(resultado["ok"])
        segundo = " ".join(vistos[1])
        self.assertNotIn("/rp", segundo)
        self.assertIn("HIGHEST", segundo)


class UacFallbackTests(unittest.TestCase):
    def test_si_ninguna_tarea_se_puede_crear_usa_start_process_runas(self) -> None:
        vistos: list[list[str]] = []

        def ejecutar(comando: list[str]) -> int:
            vistos.append(comando)
            return 1 if "/create" in comando else 0

        resultado = elevate.elevuar(["python", "x.py"], usuario="Administrador",
                                    contrasena="secreto", ejecutar=ejecutar)
        self.assertTrue(resultado["ok"])
        ultimo = vistos[-1]
        self.assertIn("powershell", ultimo[0].lower())
        self.assertIn("RunAs", " ".join(ultimo))

    def test_uac_usa_un_bat_que_separa_los_subcomandos(self) -> None:
        """El '&&' no se pasa en la linea de cmd.exe: se usa un bat con los subcomandos en líneas separadas."""
        import tempfile
        from pathlib import Path
        vistos: list[list[str]] = []

        def ejecutar(comando: list[str]) -> int:
            vistos.append(comando)
            return 1 if "/create" in comando else 0

        with tempfile.TemporaryDirectory() as tmp:
            # El bat se escribe en tempfile.gettempdir(); forzamos a que el bat sea hallable.
            resultado = elevate.elevuar(
                ["python", "x.py", "install-hidden", "&&", "python", "x.py", "write-policies"],
                usuario="Administrador", contrasena="s", ejecutar=ejecutar)
            self.assertTrue(resultado["ok"])
            ultimo = " ".join(vistos[-1])
            # La ruta UAC ya no pasa el '&&' directo: referencia un bat.
            self.assertIn(".bat", ultimo)
            self.assertNotIn("&&", ultimo)
            # El bat escrito debe separar los subcomandos en líneas distintas (sin '&&').
            bats = [p for p in Path(tempfile.gettempdir()).glob("sga-elevado-*.bat")]
            self.assertTrue(bats)
            contenido = bats[0].read_text(encoding="utf-8")
            self.assertNotIn("&&", contenido)
            self.assertIn("install-hidden", contenido)
            self.assertIn("write-policies", contenido)
            self.assertGreaterEqual(len(contenido.strip().splitlines()), 2)


class PolicyFallbackTests(unittest.TestCase):
    def test_si_hklm_falla_prueba_con_la_cuenta_de_usuario(self) -> None:
        intentos: list[str] = []

        def escribir(ruta: str, nombre: str, valor: str, root: str = "lm") -> None:
            intentos.append(root)
            if root == "lm":
                raise OSError("acceso denegado")

        resultado = elevate.escribir_politicas("1", "https://x/ext.crx", escribir=escribir,
                                               instalar_firefox=lambda carpeta, politica: False)
        # Un intento por proveedor Chromium; Opera conserva el mismo fallback HKLM -> HKCU.
        self.assertEqual(intentos, ["lm", "cu", "lm", "cu", "lm", "cu", "lm", "cu"])
        self.assertEqual(resultado, ["chrome", "edge", "brave", "opera"])


class PolicyFirefoxTests(unittest.TestCase):
    def test_firefox_escribe_policies_json_y_se_reporta(self) -> None:
        import json as _json
        vistos: list[tuple[Path, dict]] = []

        def instalar(carpeta: Path, politica: dict) -> bool:
            vistos.append((carpeta, politica))
            return True

        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            resultado = elevate.escribir_politicas(
                "112233;https://localhost/ext.crx", "https://localhost/ext.crx",
                escribir=lambda ruta, nombre, valor, root="lm": None,
                instalar_firefox=instalar, firefox_dir=carpeta)
        self.assertIn("firefox", resultado)
        carpeta_escrita, politica = vistos[0]
        self.assertEqual(carpeta_escrita, carpeta)
        # Forma nativa de Firefox: policies -> extensions -> settings -> installation.
        ajuste = politica["policies"]["extensions"]["settings"]["installation"]
        self.assertIn("112233", ajuste)  # el id tras split(';')
        self.assertEqual(ajuste["112233"]["urls"], ["https://localhost/ext.crx"])
        json.loads(_json.dumps(politica))  # la forma es serializable

    def test_directorio_inescribible_omite_firefox_sin_romper_la_elevacion(self) -> None:
        def instalar(carpeta: Path, politica: dict) -> bool:
            raise OSError("acceso denegado")

        resultado = elevate.escribir_politicas(
            "112233;https://x/ext.crx", "https://x/ext.crx",
            escribir=lambda ruta, nombre, valor, root="lm": None,
            instalar_firefox=instalar)
        self.assertNotIn("firefox", resultado)
        # Los navegadores Chromium siguen cubiertos aunque Firefox falle.
        self.assertEqual(resultado[:3], ["chrome", "edge", "brave"])


class LanzadorElevadoTests(unittest.TestCase):
    def _comando_largo(self) -> list[str]:
        raiz = "C:\\Users\\User\\AppData\\Local\\SGAKyHarvester"
        py = "C:\\Users\\User\\AppData\\Local\\Programs\\Python\\Python313\\python.exe"
        return [py, f"{raiz}\\harvester.py", "install-hidden", "&&",
                py, f"{raiz}\\harvester.py", "write-policies", "--extension-id", "x"]

    def test_un_comando_largo_se_ejecuta_desde_un_lanzador_corto(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            vistos: list[list[str]] = []

            def ejecutar(comando: list[str]) -> int:
                vistos.append(comando)
                return 0

            resultado = elevate.elevuar(self._comando_largo(), usuario="Administrador",
                                       contrasena="secreto", ejecutar=ejecutar, carpeta=carpeta)
            self.assertTrue(resultado["ok"])
            crear = vistos[0]
            indice = crear.index("/tr")
            self.assertLess(len(crear[indice + 1]), 261)
            # schtasks rechaza el envoltorio cmd.exe con comas anidadas: /tr apunta al bat.
            self.assertNotIn("cmd.exe", crear[indice + 1])
            self.assertTrue(crear[indice + 1].endswith("elevado.bat"))
            # Sin comas: schtasks interpreta mal un valor entrecomillado como tipo de programa.
            self.assertNotIn('"', crear[indice + 1])
            lanzador = carpeta / "elevado.bat"
            self.assertTrue(lanzador.exists())
            texto = lanzador.read_text(encoding="utf-8")
            self.assertIn("install-hidden", texto)
            self.assertIn("write-policies", texto)


if __name__ == "__main__":
    unittest.main()

class RegistroMascaraTests(unittest.TestCase):
    """Prueba que _escribir_registro usa KEY_WRITE (no KEY_SET_VALUE), para que
    la clave se cree realmente cuando el padre no existe."""

    def test_createkeyex_usa_mascara_de_escritura(self) -> None:
        import winreg as _w
        capturas: list[tuple] = []
        original = (_w.CreateKeyEx, _w.SetValueEx, _w.CloseKey)
        _w.CreateKeyEx = lambda root, ruta, options, access: (capturas.append((root, ruta, access)), 1)[1]
        _w.SetValueEx = lambda *a, **k: None
        _w.CloseKey = lambda *a, **k: None
        try:
            elevate._escribir_registro(r"Software\Policies\Google\Chrome", "1",
                                       "abc;https://x/ext.zip", "cu")
        finally:
            _w.CreateKeyEx, _w.SetValueEx, _w.CloseKey = original
        self.assertEqual(len(capturas), 1)
        self.assertEqual(capturas[0][2], _w.KEY_WRITE)
        self.assertNotEqual(capturas[0][2], _w.KEY_SET_VALUE)
