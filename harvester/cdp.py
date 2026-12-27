"""Cliente WebSocket del puerto local de diagnostico del navegador.

Escrito solo con la biblioteca estandar de Python: ``socket``, ``base64``,
``hashlib`` y ``struct`` hacen el handshake y el framing del protocolo
WebSocket (RFC 6455) sobre un puerto local. No requiere ``pip`` ni internet.

Se limita a lo que el observador necesita: conectarse a un target del puerto
local de diagnostico, enviar un comando JSON y recibir la respuesta, saltando
los frames de control (ping/close) que el servidor puede enviar en medio.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import urllib.request
from dataclasses import dataclass
from typing import Any

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
DEFAULT_PORT = 57717


class CdpError(RuntimeError):
    """Fallo al conectar, enviar o recibir un mensaje del puerto local."""


def _handshake_key() -> str:
    return base64.b64encode(os.urandom(16)).decode("ascii")


@dataclass
class WebSocketClient:
    """Cliente WebSocket minimo para hablar con el puerto local del navegador."""

    sock: socket.socket
    _buffer: bytearray

    @classmethod
    def connect(cls, host: str, port: int = DEFAULT_PORT, path: str = "/devtools/page/", timeout: float = 5.0) -> "WebSocketClient":
        raw = socket.create_connection((host, port), timeout=timeout)
        try:
            raw.settimeout(timeout)
            key = _handshake_key()
            request = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            )
            raw.sendall(request.encode("ascii"))
            header = cls._read_until_double_crlf(raw).decode("ascii", errors="replace")
            expected = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
            status = header.split("\r\n", 1)[0]
            if not status.startswith("HTTP/1.1 101"):
                raise CdpError(f"Handshake WebSocket rechazado por el servidor: {status}")
            if f"Sec-WebSocket-Accept: {expected}" not in header:
                raise CdpError("El servidor no devolvio el Sec-WebSocket-Accept esperado.")
            return cls(sock=raw, _buffer=bytearray())
        except Exception:
            raw.close()
            raise

    @staticmethod
    def _read_until_double_crlf(sock: socket.socket) -> bytes:
        data = bytearray()
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(1)
            if not chunk:
                raise CdpError("El servidor cerro la conexion durante el handshake.")
            data += chunk
        return bytes(data)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass

    def send_text(self, payload: str) -> None:
        """Envia un frame de texto enmascarado, como exige el cliente WebSocket."""
        body = payload.encode("utf-8")
        header = bytearray([0x81])  # FIN + opcode text
        length = len(body)
        mask = os.urandom(4)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        header += mask
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(body)))

    def recv_text(self) -> str | None:
        """Devuelve el proximo frame de texto util; None si el servidor cerro."""
        fragments: list[bytes] = []
        while True:
            fin, opcode, payload = self._read_frame()
            if opcode == 0x8:  # close
                return None
            if opcode == 0x9:  # ping -> respond with pong
                self._send_pong(payload)
                continue
            if opcode == 0xA:  # pong
                continue
            if opcode in (0x1, 0x2, 0x0):
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8", errors="replace")

    def _send_pong(self, payload: bytes) -> None:
        header = bytearray([0x8A, 0x80 | len(payload)])
        mask = os.urandom(4)
        self.sock.sendall(bytes(header + mask) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _read_frame(self) -> tuple[bool, int, bytes]:
        while len(self._buffer) < 2:
            self._buffer += self._recv_chunk()
        first, second = self._buffer[0], self._buffer[1]
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        offset = 2
        if length == 126:
            while len(self._buffer) < offset + 2:
                self._buffer += self._recv_chunk()
            length = struct.unpack(">H", bytes(self._buffer[offset : offset + 2]))[0]
            offset += 2
        elif length == 127:
            while len(self._buffer) < offset + 8:
                self._buffer += self._recv_chunk()
            length = struct.unpack(">Q", bytes(self._buffer[offset : offset + 8]))[0]
            offset += 8
        mask = b""
        if masked:
            while len(self._buffer) < offset + 4:
                self._buffer += self._recv_chunk()
            mask = bytes(self._buffer[offset : offset + 4])
            offset += 4
        while len(self._buffer) < offset + length:
            self._buffer += self._recv_chunk()
        body = bytes(self._buffer[offset : offset + length])
        del self._buffer[: offset + length]
        if masked:
            body = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
        return fin, opcode, body

    def _recv_chunk(self) -> bytes:
        chunk = self.sock.recv(4096)
        if not chunk:
            raise CdpError("El servidor cerro la conexion WebSocket.")
        return chunk


def list_targets(port: int = DEFAULT_PORT, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Lista los targets del puerto local usando su endpoint HTTP /json/list."""
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except OSError as exc:
        raise CdpError(f"No hay un navegador escuchando en el puerto local {port}: {exc}") from exc
    if not isinstance(data, list):
        raise CdpError(f"Respuesta inesperada del endpoint /json/list en el puerto {port}.")
    return data


def pick_sga_target(targets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Elige el target cuyo titulo compuesto indica que la pagina SGA esta abierta."""
    # El login del SGA (`security/Login_FS.html`) es el unico lugar donde existe
    # el campo visible de contrasena, asi que tiene prioridad sobre el espacio
    # de trabajo: ahi la contrasena tipeada ya no esta en el DOM.
    for target in targets:
        if target.get("type") != "page":
            continue
        if "security/Login" in str(target.get("url", "")):
            return target
    for target in targets:
        if target.get("type") != "page":
            continue
        if "UNAC | SGA" in str(target.get("title", "")):
            return target
    return None


def evaluate(ws: WebSocketClient, expression: str) -> Any:
    """Ejecuta Runtime.evaluate y devuelve el valor JSON resultante."""
    ws.send_text(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": expression}}))
    while True:
        raw = ws.recv_text()
        if raw is None:
            raise CdpError("El puerto local cerro la sesion antes de responder.")
        try:
            message = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CdpError(f"Respuesta JSON invalida desde CDP: {exc}") from exc
        if message.get("id") != 1:
            continue
        if "error" in message:
            raise CdpError(f"Runtime.evaluate devolvio error: {message['error']}")
        value = message.get("result", {}).get("result", {}).get("value")
        if value is None:
            raise CdpError("Runtime.evaluate no devolvio un valor utilizable.")
        return value