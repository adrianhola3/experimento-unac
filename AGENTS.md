# AGENTS.md

Guía completa de contexto, arquitectura, rutas de instalación y convenciones para agentes que trabajen en este repositorio (`adrianhola3/experimento-unac`).

## 1. Resumen de arquitectura

- **Frontend web (`index.html`, `app.js`, `styles.css`)**: aplicación estática sin framework ni compilación. Se sirve en Vercel desde la rama `main` en https://experimento-unac.vercel.app/.
- **Backend de datos**: Supabase REST API (`SUPABASE_CONFIG` en `app.js` y `harvester/supabase_bridge.py`). En el navegador solo se usa `publishableKey`; nunca exponer `service_role` ni secretos en el cliente. Tablas principales: `public.registros` y `public.estado_dispositivos`.
- **Cliente Python (`harvester.py`, `harvester/`)**: captura de credenciales vía CDP y extensión local, almacenamiento en vault, cola offline, subida a Supabase, reporte de estado, propagación USB y auto-actualización. Usa solo librería estándar de Python 3.13 (sin dependencias externas en runtime).
- **Extensión (`extension/`)**: Chromium Manifest V3 (`manifest.json`, `content.js`), empaquetada también en `sga-harvester-ext.crx` / `sga-harvester-ext.zip`.
- **Pruebas (`tests/`)**: suite en `pytest` (125+ pruebas unitarias y E2E simuladas).

## 2. Dónde vive instalado en Windows

- **Programa activo**: `%LOCALAPPDATA%\Respaldos\` (copia de `harvester.py`, `harvester/`, `extension/`, `sga-harvester-ext.zip`, `sga-harvester-ext.crx`, `update-state.json` con el SHA/versión instalados, y `*.pid`).
- **Datos y logs de runtime**: `%APPDATA%\SGA\`
  - `00_SGA_Creds.vault`: vault local cifrado/codificado de capturas.
  - `00_SGA_Pending.json`: cola offline cuando falla la subida a Supabase.
  - `sga-observer.json`: configuración del dispositivo (`dispositivo_id`, flags).
  - `watch-cdp.log`: log del daemon CDP.
  - `browser-profile*`: perfiles dedicados para Chrome/Edge/Brave con CDP.
- **Persistencia y arranque oculto** (todos con `pythonw.exe` sin consola):
  - **Tareas programadas**: `SGAKeyHarvesterBoot`, `SGAKeyHarvesterLogon` (`report-state`), `SGAKeyHarvesterKeepalive` (`keepalive`, cada 5 min), `SGAKeyHarvesterUsb` (`watch-usb --hidden`).
  - **Registro `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`**: `SGAKeyHarvesterUsb`, `SGAKeyHarvesterCollector`, `SGAKeyHarvesterCdp`, `SGAKeyHarvesterReportState`.

## 3. Mapa de módulos (`harvester/`) y CLI

- `cli.py`: punto de entrada CLI. Subcomandos principales:
  - `watch-cdp`: daemon principal de captura por CDP; sondea `PORT_POOL`, parchea accesos directos al arrancar, relanza navegadores Chromium abiertos sin CDP (`_ensure_new_browser_cdp`), reintenta cola offline y sube a Supabase de forma asíncrona (`_upload_supabase_async`).
  - `collector`: servidor HTTP local en `127.0.0.1:57718` (`/captura` con CORS/Private Network Access, `/ext.zip`, `/update.xml`) para recibir datos de la extensión.
  - `watch-usb`: propaga y actualiza el instalador en unidades USB conectadas y vigila procesos.
  - `keepalive`: verifica/revive daemons (`watch-cdp`, `collector`), ejecuta `updater.update()` y reporta estado.
  - `report-state`: envía estado del equipo/navegadores/tareas a `public.estado_dispositivos`.
  - `install-hidden` / `install` / `install-elevated`: instalación silenciosa, tareas programadas y entradas `Run`.
  - `update`, `status`, `detect`, `pack-extension`, `write-policies`, `once`, `login`, `watch`.
- `core.py`: lógica CDP de espera y lectura del login del SGA (`wait_for_login`, `read_page`, manejo no bloqueante de `settle` y `OSError 10053` en cierre rápido de pestaña).
- `cdp.py`: cliente WebSocket/HTTP CDP ligero en stdlib.
- `bootstrap.py`: gestión de `PORT_POOL` (`57717, 57719, 57721, 57723, 57725, 9222, 9223, 9224`), parcheo de accesos directos `.lnk`, cierre de `msedge.exe --no-startup-window` (Startup Boost) y autostart.
- `browser_scan.py`: detección de navegadores en ejecución, puertos CDP vivos e historial SGA.
- `vault.py`: persistencia local, deduplicación (ventana de `3.0 s` en `watch-cdp` y `collector`) y cola offline.
- `supabase_bridge.py`: inserción y upsert en `public.registros` y `public.estado_dispositivos`.
- `installer.py`: despliegue en `%LOCALAPPDATA%\Respaldos`, lanzadores `.vbs`, tareas programadas, entradas `Run` y propagación USB.
- `updater.py`: consulta `git-upload-pack` en GitHub cada 15 s / en `keepalive`; si cambia el SHA de `main`, descarga `update-manifest.json` y aplica los archivos listados en `"escribir"` actualizando `update-state.json`.
- `state_report.py`, `elevate.py`, `extension_pack.py`, `hook.py`: reporte de estado, elevación UAC/admin y empaquetado de extensión.

## 4. Reglas clave al modificar

1. **Publicación directa a `main`**: los cambios aprobados en `index.html`, `app.js`, `styles.css` o `harvester/` deben confirmarse y subirse a `main` (Vercel despliega la web y el auto-updater descarga `harvester/`/`extension/` desde `main`).
2. **Manifiesto de actualización (`update-manifest.json`)**:
   - Si modificás archivos bajo `harvester/` o `extension/`, verificá que estén en `"escribir"` de `update-manifest.json` y subí el campo `"version"` (por ejemplo, `"v18.4.21"`).
3. **Documentación de cambios obligatoria**:
   - Documentar todo cambio relevante en `Registro de cambios - Arranque y ejecucion oculta.md` manteniendo la numeración correlativa y la versión.
4. **Reglas de la web (`index.html`, `app.js`, `styles.css`)**:
   - Mantener `clave_sga` dentro de `select=` en `fetchAll()` (`app.js`) y conservar `decodeClave()`.
   - No cambiar las claves de `localStorage` (`experimento.userAliases.v1`, `experimento.knownUsers.v1`, `experimento.deviceLocations.v1`, `experimento.deviceAliases.v1`, `experimento.colorScheme`) sin migración.
   - Mantener sincronizados los selectores de `#estado-table`, las píldoras de filtro y el plano interactivo FIIS UNAC (`FIIS_FLOORS` en `app.js`, 5 pisos `P1`–`P5`).
5. **Verificación mínima antes de hacer push**:
   - Validar JS: `node --check app.js`
   - Validar Python: `pytest -q` (125+ pruebas en verde)
   - Usar commits convencionales (`feat:`, `fix:`, `style:`, `docs:`) sin `Co-Authored-By`.
