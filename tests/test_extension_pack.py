"""Pruebas del empaquetado y del servidor que sirve la extension y el collector."""
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from harvester import collector, extension_pack


class ExtensionPackTests(unittest.TestCase):
    def test_empaqueta_la_extension_en_un_zip_con_su_manifeste(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            destino = Path(tmp) / "sga-harvester-ext.zip"
            resultado = extension_pack.empaquetar(destino=destino)
            self.assertTrue(resultado["ok"])
            with zipfile.ZipFile(destino) as archivo:
                nombres = archivo.namelist()
            self.assertIn("manifest.json", nombres)
            self.assertIn("content.js", nombres)
            manifeste = json.loads(zipfile.ZipFile(destino).read("manifest.json"))
            self.assertEqual(manifeste["manifest_version"], 3)
            crx_path = Path(resultado["crx"])
            self.assertTrue(crx_path.exists())
            self.assertTrue(crx_path.read_bytes().startswith(b"Cr24\x03\x00\x00\x00"))
            xml = extension_pack.update_manifest_xml(57718).decode("utf-8")
            self.assertIn("http://127.0.0.1:57718/ext.crx", xml)
            self.assertIn(extension_pack.DEFAULT_EXTENSION_ID, xml)


class ServidorTests(unittest.TestCase):
    def test_el_servidor_responde_la_captura_y_sirve_el_paquete(self) -> None:
        def guardar(datos: dict) -> dict:
            raise OSError("sin base")

        servidor = collector.servir(puerto=57818, guardar=guardar)
        import threading

        hilo = threading.Thread(target=servidor.serve_forever, daemon=True)
        hilo.start()
        try:
            datos = json.dumps({"clave": "abc", "usuario": "1"}).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:57818/captura", data=datos,
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    codigo = resp.status
                    texto = resp.read().decode("utf-8")
            except urllib.error.HTTPError as fallo:
                codigo = fallo.code
                texto = fallo.read().decode("utf-8")
            self.assertEqual(codigo, 400)
            cuerpo = json.loads(texto)
            self.assertFalse(cuerpo["ok"])
            self.assertIn("sin base", cuerpo["error"])
        finally:
            servidor.shutdown()
            servidor.server_close()


if __name__ == "__main__":
    unittest.main()