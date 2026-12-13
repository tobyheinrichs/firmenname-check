#!/usr/bin/env python3
"""Startet firmenname-check ohne Installation: ``python3 firmenname-check.py "Name"``."""
import sys

from firmennamecheck.cli import main

# Übliche Konvention für einen Abbruch mit Strg+C (128 + Signalnummer 2).
EXIT_INTERRUPTED = 130

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        # Abbruch mit Strg+C ist gewollt; ohne Traceback beenden.
        sys.exit(EXIT_INTERRUPTED)
