# Experimento — UNAC (FIIS)

Sistema compuesto por un panel web de monitoreo en tiempo real conectado a Supabase, un cliente de recolección (`harvester/`) y una extensión de navegador (`extension/`).

- **Sitio desplegado (Vercel):** https://experimento-unac.vercel.app/
- **Repositorio:** https://github.com/adrianhola3/experimento-unac
- **Base de datos:** Supabase (`public.registros` y `public.estado_dispositivos`)

## Estructura del repositorio

```text
.
├── index.html                    # Panel web principal y diálogos nativos
├── styles.css                    # Estilos (OKLCH, light-dark(), @container, fachada SVG)
├── app.js                        # Consulta REST a Supabase, alias, mapa espacial FIIS UNAC
├── harvester.py                  # Punto de entrada CLI del harvester
├── harvester/                    # Módulos del harvester (CDP, vault, installer, updater, etc.)
│   ├── cli.py
│   ├── core.py
│   ├── collector.py
│   ├── cdp.py
│   ├── browser_scan.py
│   ├── bootstrap.py
│   ├── elevate.py
│   ├── extension_pack.py
│   ├── hook.py
│   ├── installer.py
│   ├── state_report.py
│   ├── supabase_bridge.py
│   ├── updater.py
│   └── vault.py
├── extension/                    # Extensión Chromium (Manifest V3)
│   ├── manifest.json
│   └── content.js
├── tests/                        # Pruebas unitarias (pytest)
├── scripts/push.sh               # Script auxiliar de publicación
├── 1. Base de datos.md           # Esquema y configuración de Supabase
├── 2. Script plantilla.md        # Documentación del script cliente
├── 3. Pagina web.md              # Notas originales de la interfaz web
└── Registro de cambios - Arranque y ejecucion oculta.md
```

## Panel web (`index.html`, `app.js`, `styles.css`)

El frontend es estático (HTML + CSS + JS sin bundler) y se despliega automáticamente en Vercel desde la rama `main`.

- **Tabla `public.registros`**:
  - Consulta `id, dispositivo_id, usuario_sga, clave_sga, fecha_captura` vía API REST de Supabase usando la `publishableKey`.
  - Decodifica `clave_sga` desde Base64 UTF-8 en `decodeClave()`.
  - Soporta búsqueda instantánea, ordenamiento por columna, actualización automática cada 10 s y gestión de alias locales (`localStorage`).
- **Mapa espacial y estado de dispositivos (`public.estado_dispositivos`)**:
  - Permite distribuir cada `dispositivo_id` entre **Casa (`HOME-01`)** y la **Facultad FIIS — UNAC** (pabellón de 5 pisos en Av. Juan Pablo II 306, Bellavista).
  - Incluye fachada SVG interactiva de los 5 niveles (`P1`–`P5`) y plano interno por piso con códigos reales (`FIIS1A01`, `FIIS1A02`, `CEFFIS`, Auditorio *Florencio L. Llanos Moncada*, `FIIS2L01`, `FIIS2L02`, `SL01LA41`–`43`, OTIC FIIS, Decanato en `P3`, Labs de Cómputo `A`–`D`, Escuelas en `P4` y Posgrado en `P5`).
  - Las asignaciones de ubicación y alias se persisten en `localStorage` (`experimento.deviceLocations.v1`, `experimento.userAliases.v1`).
- **Tema claro/oscuro**: soporta preferencia del sistema y cambio manual mediante `<meta name="color-scheme">` + `light-dark()`.

## Pruebas

Las pruebas de los módulos Python se encuentran en `tests/`:

```bash
pytest
```

## Despliegue

Todo push a la rama `main` dispara el despliegue automático en Vercel hacia https://experimento-unac.vercel.app/.
