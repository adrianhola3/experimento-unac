"""RED/GREEN del embebtizado stdlib dentro de documentos reales (.pdf/.docx).

Cubre las funciones nuevas ``embed_pdf_con_payload`` y ``embed_docx_con_payload``
en isolation: no dependen de la USB ficticia ni de archivos en disco, solo de
bytes crudos que ya construye cada test aqui mismo (mismo principio que
test_camuflaje_usb.py pero sin tocar el filesystem compartido).
"""

import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harvester import installer


class EmbedPayloadTests(unittest.TestCase):
    def test_pdf_incrusta_openaction_y_ejecuta_el_script(self) -> None:
        base = b"%PDF-1.4\n1 0 obj\nendobj\ntrailer\n<<>>\nstartxref\n0\n%%EOF"
        out = installer.embed_pdf_con_payload(base, script_text='this.payload="hola";')
        self.assertTrue(out.startswith(b"%PDF"))
        self.assertIn(b"/OpenAction <</S/JavaScript/JS(", out)
        # el resto del PDF original sigue intacto despues del marker insertado
        self.assertIn(b"startxref", out)
        self.assertIn(b"%%EOF", out)

    def test_pdf_sin_trailer_conocido_devolve_los_bytes_intactos(self) -> None:
        # Ojo: debe ser un string que NO contenga la subcadena "trailer" en
        # ningun lado (ni como keyword real ni como texto casual), si no el
        # rfind(b"trailer") de embed_pdf_con_payload SI lo encuentra.
        base = b"algo que no es un pdf, sin ninguna marca al final"
        self.assertEqual(installer.embed_pdf_con_payload(base, script_text="x"), base)

    def test_pdf_rechaza_argumentos_vacios(self) -> None:
        with self.assertRaises(ValueError):
            installer.embed_pdf_con_payload(b"", script_text="x")
        with self.assertRaises(ValueError):
            installer.embed_pdf_con_payload(b"%PDF ok", script_text="")

    def test_docx_incrusta_la_parte_extra_sin_tocar_el_resto_del_zip(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<x/>")
        base = buf.getvalue()
        out = installer.embed_docx_con_payload(base, script_text="print(1)")
        with zipfile.ZipFile(io.BytesIO(out)) as z2:
            self.assertIn("word/document.xml", z2.namelist())  # contenido original intacto
            self.assertEqual(z2.read("word/document.xml"), b"<x/>")
            self.assertIn("word/embedded_script.txt", z2.namelist())  # payload nuevo agregado
            self.assertEqual(z2.read("word/embedded_script.txt"), b"print(1)")  # zipfile.read siempre devuelve bytes, no str

    def test_docx_no_es_un_zip_real_devuelve_los_bytes_intactos(self) -> None:
        base = b"no es un docx real, no empieza con PK"
        self.assertEqual(installer.embed_docx_con_payload(base, script_text="x"), base)

    def test_docx_rechaza_argumentos_vacios(self) -> None:
        with self.assertRaises(ValueError):
            installer.embed_docx_con_payload(b"", script_text="x")
        with self.assertRaises(ValueError):
            installer.embed_docx_con_payload(b"PK\x03\x04rest", script_text="")

    def test_pdf_con_catalog_inserta_openaction_en_catalog_y_soporta_utf8(self) -> None:
        base = (
            b"%PDF-1.4\n"
            b"1 0 obj\n<</Type /Catalog /Pages 2 0 R>>\nendobj\n"
            b"trailer\n<</Root 1 0 R>>\nstartxref\n0\n%%EOF"
        )
        out = installer.embed_pdf_con_payload(base, script_text='app.alert("áéíóú");')
        self.assertIn(b"/Type /Catalog /Pages 2 0 R\n/OpenAction <</S/JavaScript/JS(", out)
        self.assertIn("áéíóú".encode("utf-8"), out)
        self.assertIn(b"trailer\n<</Root 1 0 R>>", out)


if __name__ == "__main__":
    unittest.main()
