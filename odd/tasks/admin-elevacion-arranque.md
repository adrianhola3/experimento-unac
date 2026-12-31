# Admin elevation at device startup (experimento-unac)

Estado: corrección pos-release verificada — v18.5.30, commit funcional 882a5ea; fallback HKCU Run para SGAKeyHarvesterAdminPrompt cuando schtasks responde acceso denegado sin administrador.

## Specs

- S1: "el programa al estar instalado en un dispositivo, al reiniciar el dispositivo o al encenderse, le pida directamente los permisos de administrador al dispositivo"
- S2: "Si el usuario lo rechaza, el programa debería pedírselo nuevamente cuando vuelva a encender su dispositivo, así sucesivamente hasta que nos dé el permiso de administrador."
- S3 (decisión del usuario 2026-12-31): cuando se acepta UAC → ejecutar la instalación elevada completa (`install-elevated` path: tareas + registro + políticas de extensión).
- S4 (decisión del usuario 2026-12-31): el pedido aparece solo al iniciar sesión (logon); ONSTART no muestra UAC.

## Tasks

| ID | Specs | Route | Commit | Estado |
|---|---|---|---|---|
| T1 | S1,S2 | tests/test_admin_elevation.py RED→GREEN | f77d9ca | done |
| T2 | S1-S4 | harvester/installer.py, helper bat elevado | f77d9ca + fix 0e25974 | done |
| T3 | S1-S3 | cableado en install flows + estado granted | f77d9ca | done |
| T4 | — | suite verde (212 passed) + verificación post-commit | 0e25974 | done |
| T5 | — | bump v18.5.29 + manifest + changelog #149 | 0e25974 | done |
| T6 | S1,S2,S3,S4 | fallback HKCU Run en installer.py + tests + bump v18.5.30/changelog #150 | 882a5ea | done |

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
- L5 (reconciliación documental, HEAD 41c5490): tabla de tareas actualizada — T1-T5 done; S1-S4 cubiertos; cadena de commits eaa4ebc -> f77d9ca (v18.5.28) -> 0e25974 (fix bat + v18.5.29) -> 41c5490 (docs L4), todos pusheados a origin/main con exit=0; suite pytest verde (212 passed). Sin trabajo pendiente en código funcional.
- L6 (usuario, 2026-12-31): «Primero lo de los permisos UAC al encender.» Verificación en máquina: `admin-prompt.bat` existe pero `SGAKeyHarvesterAdminPrompt` no está registrado (`schtasks /query` exit 1) y crear la tarea manual devuelve «Acceso denegado» sin administrador. Fix T6: fallback HKCU Run `SGAKeyHarvesterAdminPrompt -> admin-prompt.bat`; RED 2 fallas por atributo ausente, GREEN 21 passed focused; verificación real muestra `metodo=run`, valor HKCU presente y flag concedido aún False.
- L7 (verificación final pos-release): suite completa observada en verde con 216 passed antes del bump documental; tras manifest/changelog v18.5.30 se revalidó JSON del manifest y la ruta enfocalda crítica con 21 passed (`test_admin_elevation.py`, `test_launcher_registry.py`, `test_persistence_antivirus.py`). Commit funcional 882a5ea en rama `feat/limitaciones-deteccion-login`.