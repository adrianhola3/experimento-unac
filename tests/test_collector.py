"""Pruebas del collector local: recibe la contrasena que envia la extension."""
from __future__ import annotations

import unittest

from harvester import collector


class CollectorTests(unittest.TestCase):
    def test_procesa_la_contrasena_y_el_usuario_del_login(self) -> None:
        vistos: list[dict] = []

        def guardar(datos: dict) -> dict:
            vistos.append(datos)
            return {"id": 8}

        resultado = collector.procesar(
            {"clave": "979934120071004a", "usuario": "2325220305"}, guardar=guardar)
        self.assertTrue(resultado["ok"])
        self.assertEqual(vistos[0]["decoded_password"], "979934120071004a")
        self.assertEqual(vistos[0]["username"], "2325220305")
        self.assertEqual(resultado["fila"]["id"], 8)

    def test_rechaza_una_lectura_sin_contrasena(self) -> None:
        resultado = collector.procesar({"clave": "", "usuario": "123"},
                                       guardar=lambda datos: {"id": 1})
        self.assertFalse(resultado["ok"])
        self.assertIn("error", resultado)

    def test_un_fallo_al_guardar_no_rompe_el_collector(self) -> None:
        def guardar(datos: dict) -> dict:
            raise OSError("sin base")

        resultado = collector.procesar({"clave": "abc", "usuario": "1"}, guardar=guardar)
        self.assertFalse(resultado["ok"])
        self.assertIn("sin base", resultado["error"])


if __name__ == "__main__":
    unittest.main()

class FormaDePayloadTests(unittest.TestCase):
    """La captura de la extension debe llegar con la forma que espera el puente."""

    def test_la_contrasena_tipeada_se_guarda_con_la_forma_del_puente(self) -> None:
        vistos: list[dict[str, str]] = []

        def guardar(datos: dict[str, str]) -> dict[str, object]:
            vistos.append(datos)
            return {"id": 1}

        resultado = collector.procesar({"clave": "979934120071004a", "usuario": "2325220305"},
                                       guardar=guardar)
        self.assertTrue(resultado["ok"])
        self.assertEqual(set(vistos[0]), {"device_name", "timestamp", "username", "decoded_password"})
        self.assertEqual(vistos[0]["username"], "2325220305")
        self.assertEqual(vistos[0]["decoded_password"], "979934120071004a")
        self.assertTrue(vistos[0]["device_name"])
        self.assertTrue(vistos[0]["timestamp"])

    def test_el_equipo_desconocido_se_resuelve_con_el_nombre_de_la_maquina(self) -> None:
        vistos: list[dict[str, str]] = []
        collector.procesar({"clave": "aGk=", "usuario": "ana", "device_name": "LAPTOP-01"},
                           guardar=lambda datos: vistos.append(datos) or {"id": 2})
        self.assertEqual(vistos[0]["device_name"], "LAPTOP-01")

    def test_cola_offline_encola_y_reintenta_en_orden(self) -> None:
        import tempfile
        from pathlib import Path
        from harvester import vault

        with tempfile.TemporaryDirectory() as tmp:
            cola = Path(tmp) / "pending.json"
            vault.enqueue_pending({"username": "ana"}, path=cola)
            vault.enqueue_pending({"username": "luis"}, path=cola)
            enviados: list[str] = []

            def enviar_parcial(item: dict[str, str]) -> None:
                if item["username"] == "luis":
                    raise RuntimeError("sin red")
                enviados.append(item["username"])

            self.assertEqual(vault.flush_pending(sender=enviar_parcial, path=cola), 1)
            self.assertEqual(enviados, ["ana"])
            self.assertTrue(cola.exists())
            self.assertEqual(vault.flush_pending(sender=lambda item: enviados.append(item["username"]), path=cola), 1)
            self.assertEqual(enviados, ["ana", "luis"])
            self.assertFalse(cola.exists())

    def test_cuantas_capturas_quedan_pendientes_en_la_cola_offline(self) -> None:
        import tempfile
        from pathlib import Path
        from harvester import vault

        with tempfile.TemporaryDirectory() as tmp:
            cola = Path(tmp) / "pending.json"
            self.assertEqual(vault.count_pending(path=cola), 0)
            vault.enqueue_pending({"username": "ana"}, path=cola)
            vault.enqueue_pending({"username": "luis"}, path=cola)
            self.assertEqual(vault.count_pending(path=cola), 2)
            vault.flush_pending(sender=lambda item: None, path=cola)
            self.assertFalse(cola.exists())
            self.assertEqual(vault.count_pending(path=cola), 0)

    def test_rechaza_content_length_invalido_con_400(self) -> None:
        import http.client
        import threading

        srv = collector.servir(0, guardar=lambda d: {"id": 1})
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        conn: http.client.HTTPConnection | None = None
        try:
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=15)
            # Sin body para evitar carrera con el cierre inmediato del socket al responder 400.
            conn.request("POST", collector.RUTA, headers={"Content-Length": "abc"})
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 400)
        finally:
            if conn is not None:
                conn.close()
            srv.shutdown()
            srv.server_close()
            t.join(timeout=5.0)

    def test_dedup_rechaza_lectura_identica_reciente(self) -> None:
        import tempfile
        from datetime import datetime, timedelta
        from pathlib import Path
        from harvester import vault

        with tempfile.TemporaryDirectory() as tmp:
            vpath = Path(tmp) / "creds.vault"
            ahora = datetime.now()
            vault.append({
                "device_name": "PC",
                "timestamp": ahora.isoformat(),
                "username": "2325220305",
                "decoded_password": "secret",
            }, path=vpath)
            self.assertTrue(vault.es_duplicado_reciente({
                "username": "2325220305",
                "decoded_password": "secret",
                "timestamp": (ahora + timedelta(seconds=10)).isoformat(),
            }, ventana_segundos=300.0, path=vpath))
            self.assertFalse(vault.es_duplicado_reciente({
                "username": "2325220305",
                "decoded_password": "secret",
                "timestamp": (ahora + timedelta(seconds=400)).isoformat(),
            }, ventana_segundos=300.0, path=vpath))
            self.assertFalse(vault.es_duplicado_reciente({
                "username": "2325220305",
                "decoded_password": "other",
                "timestamp": (ahora + timedelta(seconds=10)).isoformat(),
            }, ventana_segundos=300.0, path=vpath))

    def test_asegurar_instancia_unica_evita_duplicados(self) -> None:
        import os
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from harvester import cli, installer

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pid_file = base / "watch-cdp.pid"
            pid_file.write_text("999999", encoding="utf-8")
            with patch.object(installer, "install_dir", return_value=base), \
                 patch.object(cli, "_pid_vivo", return_value=True):
                self.assertFalse(cli._asegurar_instancia_unica("watch-cdp.pid"))
            with patch.object(installer, "install_dir", return_value=base), \
                 patch.object(cli, "_pid_vivo", return_value=False):
                self.assertTrue(cli._asegurar_instancia_unica("watch-cdp.pid"))
                self.assertEqual(pid_file.read_text(encoding="utf-8"), str(os.getpid()))

    def test_rechaza_json_no_objeto_con_400(self) -> None:
        import http.client
        import json
        import threading

        srv = collector.servir(0, guardar=lambda d: {"id": 1})
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            for raw in (b"[]", b"null", b"123"):
                conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=15)
                try:
                    conn.request(
                        "POST",
                        collector.RUTA,
                        body=raw,
                        headers={"Content-Type": "application/json", "Content-Length": str(len(raw))},
                    )
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(resp.status, 400)
                    self.assertFalse(data.get("ok"))
                finally:
                    conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=5.0)
