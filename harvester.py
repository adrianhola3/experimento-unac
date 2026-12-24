"""Punto de entrada del SGA Session Observer.

La logica del CLI vive en ``harvester.cli``; este archivo solo la invoca, para
que ``python harvester.py install`` funcione desde la raiz del proyecto sin
importar el paquete como modulo propio.
"""

from __future__ import annotations

import sys

from harvester.cli import main

if __name__ == "__main__":
    sys.exit(main())