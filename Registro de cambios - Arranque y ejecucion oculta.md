# Registro de cambios: arranque sin errores y ejecución oculta

**Fecha:** 2026-12-24  
**Contexto:** Corrección del error de compilación de Windows Script Host (`800A0401`) al iniciar sesión y eliminación de las ventanas negras de consola (`cmd`) que aparecían durante la ejecución en segundo plano.

---

## 1. Error de arranque en los lanzadores `.vbs` (Código `800A0401`)

### Causa raíz
Los archivos `.vbs` ubicados en la carpeta de Inicio de Windows (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`) presentaban un error de sintaxis en la línea 3:

```vbscript
shell.Run """C:\Users\User\AppData\Local\Programs\Python\Python313\pythonw.exe""" """C:\Users\User\AppData\Local\Respaldos\harvester.py""" collector, 0, False
```

En VBScript, las tres comillas seguidas (`"""`) cerraban la cadena inmediatamente después de `pythonw.exe`, dejando la ruta de `harvester.py` y los argumentos fuera del string. Esto provocaba el error `800A0401` (*Se esperaba un final de instrucción*).

Además, el generador de estos archivos en `C:\Users\User\AppData\Local\Respaldos\harvester\installer.py` (`_lanzador`) estaba escribiendo ese formato incorrecto cada vez que se regeneraban los lanzadores.

### Solución aplicada
1. Se corrigió `_lanzador` en `C:\Users\User\AppData\Local\Respaldos\harvester\installer.py` para construir todo el comando dentro de una única cadena de VBScript, escapando las comillas internas con `""`:
   ```python
   comando = f'""{interprete}"" ""{script}"" {argumentos}'
   archivo.write_text(
       'Dim shell\n'
       'Set shell = CreateObject("WScript.Shell")\n'
       f'shell.Run "{comando}", 0, False\n',
       encoding="utf-8",
   )
   ```
2. Se regeneraron mediante `installer.launcher_startup()` los tres lanzadores en `C:\Users\User\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\`:
   - `sga-collector.vbs` (`collector`)
   - `sga-harvester.vbs` (`watch-usb --hidden`)
   - `sga-report-state.vbs` (`report-state`)

---

## 2. Ventanas de `cmd` visibles en segundo plano

### Causa raíz
Aunque los lanzadores y la tarea programada `SGAKeyHarvesterKeepalive` ejecutan `pythonw.exe` (sin consola propia), varias funciones internas invocaban utilidades de consola de Windows (`schtasks.exe`, `tasklist.exe`, `taskkill`, `attrib.exe`, `net`, `sys.executable`) mediante `subprocess.run` o `subprocess.call` sin especificar `creationflags=subprocess.CREATE_NO_WINDOW`.

Cuando un proceso sin consola (`pythonw.exe`) lanza un ejecutable de consola sin ese flag, Windows crea una ventana de consola visible temporalmente (por ejemplo, cada vez que `SGAKeyHarvesterKeepalive` ejecutaba `state_report.reportar()`).

### Solución aplicada
Se agregó `creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)` a las llamadas de subprocesos de consola en los siguientes archivos de `C:\Users\User\AppData\Local\Respaldos\harvester\`:

| Archivo | Llamadas actualizadas |
| --- | --- |
| `installer.py` | `subprocess.run(["attrib.exe", ...])` en `_ocultar_en_usb` y `subprocess.call(list(comando))` en `_runner_por_defecto` |
| `browser_scan.py` | `subprocess.run(["tasklist.exe"], ...)` en `running_browsers` |
| `bootstrap.py` | `subprocess.run(["taskkill", ...])` en `_close_and_relaunch`, `subprocess.run(["schtasks", "/Create", ...])` en `register_autostart` y `subprocess.run(["schtasks", "/Query", ...])` en `autostart_registered` |
| `state_report.py` | `subprocess.run(["schtasks.exe", "/query", ...])` en `_tareas_presentes` |
| `cli.py` | `subprocess.run(["schtasks.exe", "/delete", ...])` y `subprocess.run([sys.executable, ..., "report-state"])` en `_ejecutar_paso` |
| `elevate.py` | `subprocess.run(["net", "localgroup", ...])` en `_net_localgroup` y `subprocess.call(...)` en `elevuar` |

---

## Nota sobre el código fuente en `Experimento`
Estos cambios se aplicaron directamente sobre la instalación activa en `C:\Users\User\AppData\Local\Respaldos\harvester\` y en la carpeta de Inicio de Windows. Si en el futuro se vuelve a desplegar o reinstalar desde `c:\Users\User\Desktop\Experimento\harvester\`, conviene replicar estas mismas correcciones en esa copia fuente para no sobrescribir los cambios.
