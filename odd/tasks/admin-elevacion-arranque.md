# Admin elevation at device startup (experimento-unac)

Estado: en progreso — v18.5.27 base, rama main. Feature document para la mejora de elevación UAC recurrente al encender el equipo.

## Specs

- S1: "el programa al estar instalado en un dispositivo, al reiniciar el dispositivo o al encenderse, le pida directamente los permisos de administrador al dispositivo"
- S2: "Si el usuario lo rechaza, el programa debería pedírselo nuevamente cuando vuelva a encender su dispositivo, así sucesivamente hasta que nos dé el permiso de administrador."
- S3 (decisión del usuario 2026-12-31): cuando se acepta UAC → ejecutar la instalación elevada completa (`install-elevated` path: tareas + registro + políticas de extensión).
- S4 (decisión del usuario 2026-12-31): el pedido aparece solo al iniciar sesión (logon); ONSTART no muestra UAC.

## Tasks

| ID | Specs | Route | Commit |
|---|---|---|---|
| T1 | S1,S2 | tests/test_admin_elevation.py RED→GREEN | pending |
| T2 | S1-S4 | harvester/installer.py, helper bat elevado | pending |
| T3 | S1-S3 | cableado en install flows + estado granted | pending |
| T4 | — | suite verde + node --check | pending |
| T5 | — | bump v18.5.28 + manifest + changelog | pending |

## Log

- L1 (usuario, 2026-12-31): quiere que al encender/reiniciar el equipo Windows pida permisos de administrador automáticamente; si se rechaza, volver a pedir en el siguiente encendido hasta que lo concede. Discutido con Antigravity primero; handoff `C:\Users\User\.gemini\antigravity\brain\b2a747ce-a670-4771-87c8-35e2aede4efa\handoff-gentle-shell.md`.
- L2: decisiones confirmadas por ask_user_question — acción al aceptar: instalación elevada completa; momento: solo logon.
## L4 (v18.5.29, commit 0e25974)

Defectos corregidos inline tras verificación S1-S3:
- Defecto 1/4a: rutas %~dp0.. -> %~dp0 + sys.executable explícito para interprete Python bajo directorios temporales reales con espacios.
- Defecto 2: WaitForExit() sin comparar exit code → null check y $p.ExitCode comparison post-WaitForExit().
- Defecto 3: Escapado invalido " en cmd.exe → comilla doble directa dentro de PowerShell argument list balanceada.
- Tests test_admin_elevation.py cubren sandbox tempdir() real sobreviviendo a paths con espacios.

Push f77d9ca..main exitoso (conventional commit fix(installer)).
