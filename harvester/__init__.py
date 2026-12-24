"""SGA Session Observer: observador de la sesion del navegador del propio usuario.

Lee el estado que la pagina del trabajo SGA le muestra a su propio navegador en
su propia PC, y lo anota en un archivo local y en la tabla ``public.registros``
del proyecto Supabase del mismo usuario.

Sin dependencias externas: el cliente WebSocket del puerto local de diagnostico
esta implementado en ``harvester.cdp`` con la biblioteca estandar.
"""

from . import bootstrap, cdp, core, hook, supabase_bridge, vault

__all__ = ["bootstrap", "cdp", "core", "hook", "supabase_bridge", "vault"]
__version__ = "1.0.0"