# AGENTS.md

Guía rápida de contexto y convenciones para agentes que trabajen en este repositorio.

## Resumen de arquitectura

- **Frontend web (`index.html`, `app.js`, `styles.css`)**: aplicación estática sin framework ni paso de compilación. Se sirve directamente en Vercel desde la rama `main`.
- **Backend de datos**: Supabase REST API (`SUPABASE_CONFIG` en `app.js`). Solo se debe usar la `publishableKey` en el navegador; nunca exponer `service_role` ni secretos en el cliente.
- **Cliente Python (`harvester.py`, `harvester/`)**: lógica de recolección, reporte de estado (`state_report.py`), puente con Supabase (`supabase_bridge.py`), instalación y actualización.
- **Extensión (`extension/`)**: `manifest.json` y `content.js`.
- **Pruebas (`tests/`)**: suite en `pytest` para los módulos Python.

## Reglas clave al modificar la web

1. **Publicación directa a `main`**: los cambios aprobados en `index.html`, `app.js` o `styles.css` deben confirmarse y subirse a `main` para reflejarse en https://experimento-unac.vercel.app/.
2. **Columnas obligatorias en `public.registros`**: mantener `clave_sga` dentro del parámetro `select=` en `fetchAll()` (`app.js`) y conservar `decodeClave()` para mostrar las claves decodificadas.
3. **Identificadores y almacenamiento local**:
   - No cambiar las claves de `localStorage` (`experimento.userAliases.v1`, `experimento.knownUsers.v1`, `experimento.deviceLocations.v1`, `experimento.colorScheme`) sin migración.
   - Mantener sincronizados los selectores de la tabla `#estado-table`, las píldoras de filtro y el plano interactivo FIIS UNAC (`FIIS_FLOORS` en `app.js`, 5 pisos `P1`–`P5`).
4. **Verificación mínima antes de hacer push**:
   - Validar sintaxis JS con `node --check app.js`.
   - Si se modifican módulos Python, ejecutar `pytest`.
   - Usar commits convencionales (`feat:`, `fix:`, `style:`, `docs:`) sin `Co-Authored-By`.
