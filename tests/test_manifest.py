"""Pruebas del manifiesto de actualizacion (borrar e implementar por dispositivo)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from harvester import updater


class ManifestTests(unittest.TestCase):
    def _escritor(self, contenidos: dict[str, str]):
        return lambda url: contenidos[url.split("/")[-1]]

    def test_escribe_archivos_nuevos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            escribir = self._escritor({"core.py": "nuevo\n", "installer.py": "instalador\n"})
            informe = updater.aplicar_manifeste(
                {"version": "v2", "escribir": ["core.py", "installer.py"]},
                carpeta, obtener=escribir,
            )
            self.assertEqual(sorted(informe["escritos"]), ["core.py", "installer.py"])
            self.assertEqual((carpeta / "core.py").read_text(encoding="utf-8"), "nuevo\n")
            self.assertEqual(informe["version"], "v2")

    def test_borra_solo_dentro_del_directorio_instalado(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            viejo = carpeta / "legacy.json"
            viejo.write_text("{}", encoding="utf-8")
            informe = updater.aplicar_manifeste(
                {"version": "v2", "borrar": ["legacy.json", "../fuera.json"]},
                carpeta, obtener=lambda url: "{}",
            )
            self.assertFalse(viejo.exists())
            self.assertEqual(informe["borrados"], ["legacy.json"])

    def test_ejecuta_pasos_por_dispositivo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pasos_vistos: list[tuple[str, object]] = []

            def ejecutar(accion: str, datos: object) -> None:
                pasos_vistos.append((accion, datos))

            informe = updater.aplicar_manifeste(
                {"version": "v2", "pasos": [
                    {"accion": "registrar_tareas", "tareas": ["SGAKeyHarvesterLogon"]},
                    {"accion": "quitar_tarea", "tarea": "SGAKeyHarvesterBoot"},
                ]},
                Path(tmp), obtener=lambda url: "{}", ejecutar=ejecutar,
            )
            self.assertEqual(informe["pasos"], 2)
            self.assertEqual(pasos_vistos[0][0], "registrar_tareas")
            self.assertEqual(pasos_vistos[1][1],
                             {"accion": "quitar_tarea", "tarea": "SGAKeyHarvesterBoot"})

    def test_no_repite_la_misma_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            estado = carpeta / "update-state.json"
            estado.write_text(json.dumps({"version": "v2"}), encoding="utf-8")
            informe = updater.aplicar_manifeste(
                {"version": "v2", "escribir": ["core.py"]}, carpeta,
                obtener=lambda url: "nuevo\n", estado=estado,
            )
            self.assertEqual(informe["escritos"], [])
            self.assertFalse((carpeta / "core.py").exists())

    def test_manifiesto_ausente_no_rompe_la_actualizacion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            estado = carpeta / "update-state.json"

            def fetch(url: str) -> str:
                if url.endswith(updater.MANIFESTE):
                    raise OSError("404")
                if url.endswith("commits/main"):
                    return json.dumps({"sha": "abc"})
                return "contenido\n"

            resultado = updater.update(fetch, estado=estado, destino=carpeta)
            self.assertEqual(resultado["sha"], "abc")
            self.assertIn("harvester.py", resultado["archivos"])
            self.assertEqual(resultado.get("manifiesto"), None)

    def test_archivos_incluye_modulos_nuevos_y_pasa_ref(self) -> None:
        for modulo in (
            "harvester/collector.py",
            "harvester/elevate.py",
            "harvester/extension_pack.py",
            "harvester/state_report.py",
        ):
            self.assertIn(modulo, updater.ARCHIVOS)
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            urls_vistas: list[str] = []

            def fetch(url: str) -> str:
                urls_vistas.append(url)
                return "ok\n"

            updater.aplicar_manifeste(
                {"version": "v99", "escribir": ["harvester/core.py"]},
                carpeta, obtener=fetch, ref="deadbeef",
            )
            self.assertTrue(any("/deadbeef/harvester/core.py" in u for u in urls_vistas))

    def test_guarda_version_aunque_falle_un_paso(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            estado = carpeta / "update-state.json"
            estado.write_text('{"sha": "abc1234"}', encoding="utf-8")

            def ejecutar_roto(accion: str, datos: object) -> None:
                raise RuntimeError("fallo schtasks")

            informe = updater.aplicar_manifeste(
                {"version": "v18.4.26", "pasos": [{"accion": "registrar_tareas"}]},
                carpeta, obtener=lambda url: "{}", ejecutar=ejecutar_roto, estado=estado,
            )
            self.assertEqual(informe["version"], "v18.4.26")
            self.assertEqual(informe["pasos"], 0)
            self.assertEqual(updater._version_local(estado), "v18.4.26")

    def test_lee_update_state_con_utf8_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            estado = Path(tmp) / "update-state.json"
            estado.write_bytes(b'\xef\xbb\xbf{"sha": "abc1234", "version": "v18.4.27"}')
            self.assertEqual(updater._version_local(estado), "v18.4.27")

    def test_update_preserva_version_cuando_sha_cambia_y_manifiesto_no(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            estado = carpeta / "update-state.json"
            estado.write_text(json.dumps({"sha": "oldsha", "version": "v18.4.27"}), encoding="utf-8")

            def fetch(url: str) -> str:
                if url.endswith("commits/main"):
                    return json.dumps({"sha": "newsha"})
                if url.endswith(updater.MANIFESTE):
                    return json.dumps({"version": "v18.4.27", "escribir": ["harvester/core.py"]})
                return "contenido\n"

            informe = updater.update(fetch, estado=estado, destino=carpeta)
            self.assertEqual(informe["sha"], "newsha")
            self.assertEqual(informe["manifiesto"]["escritos"], [])
            self.assertEqual(updater._version_local(estado), "v18.4.27")

    def test_update_tolera_bom_en_update_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            estado = carpeta / "update-state.json"

            def fetch(url: str) -> str:
                if url.endswith("commits/main"):
                    return json.dumps({"sha": "bomsha1"})
                if url.endswith(updater.MANIFESTE):
                    return "\ufeff" + json.dumps({"version": "v18.4.34", "escribir": ["harvester/core.py"]})
                return "contenido\n"

            informe = updater.update(fetch, estado=estado, destino=carpeta)
            self.assertEqual(informe["manifiesto"]["version"], "v18.4.34")
            self.assertEqual(updater._version_local(estado), "v18.4.34")


if __name__ == "__main__":
    unittest.main()