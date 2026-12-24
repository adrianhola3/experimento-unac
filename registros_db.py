#!/usr/bin/env python3
"""Plantilla para leer, insertar y actualizar registros en Supabase (public.registros).

No requiere librerias externas: usa unicamente la biblioteca estandar de Python.

Variables de entorno recomendadas:
  SUPABASE_URL              (opcional; usa por defecto el proyecto experimento)
  SUPABASE_PUBLISHABLE_KEY  (requerida si no se pasa --key)

Uso por linea de comandos:
  python registros_db.py insert --dispositivo "PC-01" --usuario "Ana"
  python registros_db.py list --limit 20
  python registros_db.py get --id 1
  python registros_db.py update --id 1 --usuario "Gomez"

Uso como modulo importable:
  from registros_db import insertar, listar, obtener, actualizar
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

DEFAULT_SUPABASE_URL = "https://rfllxksunrefbleynaum.supabase.co"
TABLE_PATH = "/rest/v1/registros"
REQUEST_TIMEOUT_SECONDS = 15


class DatabaseError(RuntimeError):
    """Error controlado al validar datos o comunicarse con Supabase."""


def _validate_non_empty(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise DatabaseError(f"El campo '{field_name}' no puede estar vacio.")
    return cleaned


def _resolve_config(url: str | None = None, key: str | None = None) -> tuple[str, str]:
    resolved_url = (url or os.getenv("SUPABASE_URL") or DEFAULT_SUPABASE_URL).rstrip("/")
    resolved_key = (key or os.getenv("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    if not resolved_key:
        raise DatabaseError(
            "Falta la clave publica. Define SUPABASE_PUBLISHABLE_KEY en el entorno o pasa --key."
        )
    return resolved_url, resolved_key


def _request(
    method: str,
    *,
    url: str | None = None,
    key: str | None = None,
    params: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    prefer: str | None = None,
) -> Any:
    base_url, api_key = _resolve_config(url, key)
    endpoint = f"{base_url}{TABLE_PATH}"
    if params:
        endpoint = f"{endpoint}?{urllib.parse.urlencode(params)}"

    headers = {
        "apikey": api_key,
        "Accept": "application/json",
    }
    data: bytes | None = None

    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    if prefer:
        headers["Prefer"] = prefer

    req = urllib.request.Request(endpoint, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise DatabaseError(f"Error HTTP {exc.code} desde Supabase: {body}") from exc
    except urllib.error.URLError as exc:
        raise DatabaseError(f"No se pudo conectar con Supabase: {exc.reason}") from exc


def insertar(
    dispositivo_id: str,
    usuario_sga: str,
    *,
    url: str | None = None,
    key: str | None = None,
) -> dict[str, Any]:
    """Inserta una fila y devuelve el registro creado con id y fecha_captura."""
    payload = {
        "dispositivo_id": _validate_non_empty(dispositivo_id, "dispositivo_id"),
        "usuario_sga": _validate_non_empty(usuario_sga, "usuario_sga"),
    }
    rows = _request(
        "POST",
        url=url,
        key=key,
        payload=payload,
        prefer="return=representation",
    )
    if not rows:
        raise DatabaseError("Supabase no devolvio el registro insertado.")
    return rows[0]


def listar(
    limit: int = 50,
    *,
    url: str | None = None,
    key: str | None = None,
) -> list[dict[str, Any]]:
    """Lista los registros mas recientes."""
    if limit <= 0:
        raise DatabaseError("El parametro 'limit' debe ser mayor que 0.")
    rows = _request(
        "GET",
        url=url,
        key=key,
        params={
            "select": "*",
            "order": "id.desc",
            "limit": str(limit),
        },
    )
    return rows or []


def obtener(
    registro_id: int,
    *,
    url: str | None = None,
    key: str | None = None,
) -> dict[str, Any] | None:
    """Obtiene un registro por su id o devuelve None si no existe."""
    rows = _request(
        "GET",
        url=url,
        key=key,
        params={
            "select": "*",
            "id": f"eq.{registro_id}",
        },
    )
    return rows[0] if rows else None


def actualizar(
    registro_id: int,
    *,
    dispositivo_id: str | None = None,
    usuario_sga: str | None = None,
    url: str | None = None,
    key: str | None = None,
) -> dict[str, Any] | None:
    """Actualiza dispositivo_id y/o usuario_sga de un registro existente."""
    payload: dict[str, str] = {}
    if dispositivo_id is not None:
        payload["dispositivo_id"] = _validate_non_empty(dispositivo_id, "dispositivo_id")
    if usuario_sga is not None:
        payload["usuario_sga"] = _validate_non_empty(usuario_sga, "usuario_sga")

    if not payload:
        raise DatabaseError("Debes indicar al menos 'dispositivo' o 'usuario' para actualizar.")

    rows = _request(
        "PATCH",
        url=url,
        key=key,
        params={"id": f"eq.{registro_id}"},
        payload=payload,
        prefer="return=representation",
    )
    return rows[0] if rows else None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Plantilla CLI para operar sobre public.registros en Supabase."
    )
    parser.add_argument(
        "--url",
        default=None,
        help="URL del proyecto Supabase (por defecto usa SUPABASE_URL o el proyecto experimento).",
    )
    parser.add_argument(
        "--key",
        default=None,
        help="Publishable key de Supabase (por defecto usa SUPABASE_PUBLISHABLE_KEY).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    insert_parser = subparsers.add_parser("insert", help="Inserta un nuevo registro.")
    insert_parser.add_argument("--dispositivo", required=True, help="Identificador del dispositivo.")
    insert_parser.add_argument("--usuario", required=True, help="Usuario SGA a guardar.")

    list_parser = subparsers.add_parser("list", help="Lista los registros mas recientes.")
    list_parser.add_argument("--limit", type=int, default=50, help="Cantidad maxima de filas.")

    get_parser = subparsers.add_parser("get", help="Consulta un registro por id.")
    get_parser.add_argument("--id", type=int, required=True, dest="registro_id", help="ID del registro.")

    update_parser = subparsers.add_parser("update", help="Modifica un registro por id.")
    update_parser.add_argument("--id", type=int, required=True, dest="registro_id", help="ID del registro.")
    update_parser.add_argument("--dispositivo", default=None, help="Nuevo identificador de dispositivo.")
    update_parser.add_argument("--usuario", default=None, help="Nuevo usuario SGA.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "insert":
            result = insertar(args.dispositivo, args.usuario, url=args.url, key=args.key)
        elif args.command == "list":
            result = listar(limit=args.limit, url=args.url, key=args.key)
        elif args.command == "get":
            result = obtener(args.registro_id, url=args.url, key=args.key)
            if result is None:
                raise DatabaseError(f"No existe un registro con id={args.registro_id}.")
        elif args.command == "update":
            result = actualizar(
                args.registro_id,
                dispositivo_id=args.dispositivo,
                usuario_sga=args.usuario,
                url=args.url,
                key=args.key,
            )
            if result is None:
                raise DatabaseError(f"No existe un registro con id={args.registro_id}.")
        else:
            raise DatabaseError(f"Comando no soportado: {args.command}")
    except DatabaseError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
