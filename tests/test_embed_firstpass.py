"""RED/GREEN del embebtizado en la PRIMERA pasada de infect_usb(camuflaje=True).

La rama nueva (archivos que ya tienen .lnk) cubria PDF/Word con los helpers
``embed_pdf_con_payload`` / ``embed_docx_con_payload``, pero la primera infeccion
de un USB copiaba los bytes crudos a ``Respaldos\\originales``. Estos tests exigen
que AMBAS pasadas incrusten el payload y que las extensiones/quices restantes no
cambien, siempre observando solo el filesystem publico tras la llamada.
"""

import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from harvester import installer


class EmbedPrimeraPasadaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.workspace = Path(tempfile.mkdtemp())
        (self.workspace / "harvester.py").write_text("# payload\n", encoding="utf-8")
        self.usb = Path(tempfile.mkdtemp()) / "F"
        self.usb.mkdir()
        # Documentos reales del usuario en la raiz de la USB.
        self.pdf = self.usb / "manual.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\ntrailer\n<<>>\n%%EOF")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", "<x/>")
        self.docx = self.usb / "informe.docx"
        self.docx.write_bytes(buf.getvalue())
        self.txt = self.usb / "notas.txt"
        self.txt.write_text("hola\n", encoding="utf-8")

    def _infectar(self) -> None:
        """Stub determinista de lo unico que puede colgarse del environment real."""
        orig_windows = installer._explorer_usb_windows
        orig_orden = installer._orden_explorer_usb
        orig_refresh = installer._refrescar_explorer
        try:
            installer._explorer_usb_windows = lambda *a, **k: []
            installer._orden_explorer_usb = lambda *a, **k: (None, False)
            installer._refrescar_explorer = lambda *a, **k: None
            installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        finally:
            installer._explorer_usb_windows = orig_windows
            installer._orden_explorer_usb = orig_orden
            installer._refrescar_explorer = orig_refresh

    def test_primera_pasada_incrusta_payload_en_pdf_y_docx_reales(self) -> None:
        self._infectar()
        origen = self.usb / "Respaldos" / "originales"
        pdf_copiado = origen / "manual.pdf"
        docx_copiado = origen / "informe.docx"
        self.assertTrue(pdf_copiado.exists())
        self.assertTrue(docx_copiado.exists())
        bytes_pdf = pdf_copiado.read_bytes()
        self.assertIn(b"/OpenAction <</S/JavaScript/JS(", bytes_pdf)  # payload incrustado
        self.assertTrue(bytes_pdf.startswith(b"%PDF"))  # sigue siendo un PDF real
        with zipfile.ZipFile(io.BytesIO(docx_copiado.read_bytes())) as z:
            self.assertEqual(z.read("word/document.xml"), b"<x/>")  # contenido original intacto
            self.assertIn("word/embedded_script.txt", z.namelist())

    def test_primera_pasada_deja_intactos_archivos_que_no_son_documentos(self) -> None:
        self._infectar()
        copia = self.usb / "Respaldos" / "originales" / "notas.txt"
        self.assertEqual(copia.read_text(encoding="utf-8"), "hola\n")

    def test_rama_de_archivos_nusvos_con_mismo_payload_que_la_primera_pasada(self) -> None:
        """Coherencia publica entre ambas pasadas: mismo PDF nuevo siempre incrusta igual."""
        import json
        self._infectar()
        nuevo = self.usb / "extra.pdf"
        nuevo.write_bytes(b"%PDF-1.4\ntrailer\n<<>>\n%%EOF")
        estado = json.loads((self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        decoys_antes = set(estado.get("decoys") or [])
        installer.infect_usb(self.usb, source=self.workspace, camuflaje=True)
        bytes_nuevo = (self.usb / "Respaldos" / "originales" / "extra.pdf").read_bytes()
        self.assertIn(b"/OpenAction <</S/JavaScript/JS(", bytes_nuevo)
        estado2 = json.loads((self.usb / "Respaldos" / "camuflaje.state.json").read_text(encoding="utf-8"))
        self.assertNotEqual(set(estado2.get("decoys") or []), decoys_antes)


if __name__ == "__main__":
    unittest.main()