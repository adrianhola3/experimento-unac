import unittest
from pathlib import Path

FUENTE = Path(__file__).resolve().parent.parent / "extension" / "content.js"


class TestBufferLocalExtension(unittest.TestCase):
    """Verifica (estructuralmente) el buffer en chrome.storage.local + reintentos (T5/S3).

    El repositorio no ejecuta JS en la suite de tests (solo ``node --check``); por eso
    estas pruebas son de estructura/fuente, igual que ``tests/test_e2e_logins.py`` usa
    ``assertIn`` sobre ``core.PAGE_READ_EXPRESSION`` para el listener ``__sgaSubmit``.
    """

    def setUp(self) -> None:
        self.texto = FUENTE.read_text(encoding="utf-8")

    def test_declara_clave_de_almacenamiento_local(self) -> None:
        self.assertIn("chrome.storage.local", self.texto)
        self.assertIn('"sgaCapturasPendientes"', self.texto)

    def test_guarda_la_captura_en_storage_local_antes_de_confirmed_exitoso(self) -> None:
        # leerCola/guardarCola deben existir como funciones reutilizables.
        self.assertIn("function guardarCola(", self.texto)
        self.assertIn("function leerCola(", self.texto)
        # enviar() debe persistir la captura en la cola antes de depender del fetch.
        indice_enviar = self.texto.index("function enviar(formulario)")
        segmento = self.texto[indice_enviar:]
        self.assertIn("guardarCola(nueva)", segmento)

    def test_reintenta_periodicamente_hasta_exito_del_collector(self) -> None:
        self.assertIn("function reintentarPendientes(", self.texto)
        self.assertIn("setInterval(reintentarPendientes", self.texto)
        # Solo se quita de la cola cuando el collector responde ok; un catch no elimina.
        self.assertIn(".then((respuesta) => {\n            if (respuesta.ok) {", self.texto)
        self.assertIn(".catch(() => {});", self.texto)

    def test_no_rompe_cuando_chrome_storage_local_no_esta_disponible(self) -> None:
        # Guardas defensivas para navegadores sin chrome.storage.local (fallback).
        self.assertIn('typeof chrome === "undefined"', self.texto)
        self.assertIn("callback([])", self.texto)


if __name__ == "__main__":
    unittest.main()