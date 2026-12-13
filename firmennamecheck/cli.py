"""Kommandozeile: Argumente lesen, prüfen und den Prüflauf mit Ausgabe starten."""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from firmennamecheck import __version__
from firmennamecheck.online import DEFAULT_TLDS
from firmennamecheck.output import TerminalPrinter, to_html, to_json
from firmennamecheck.runner import CheckSettings, NameChecker
from firmennamecheck.text import HIGHEST_NICE_CLASS, LOWEST_NICE_CLASS, clean

# Das Handelsregister erlaubt 60 Suchen pro Stunde; 50 Namen lassen Luft für einen zweiten Versuch.
MAX_NAMES: Final = 50
MAX_NAME_LENGTH: Final = 100
DEFAULT_SHOWN_HITS: Final = 5
NAME_PREVIEW_LENGTH: Final = 40
EXIT_SUCCESS: Final = 0
_TLD_PATTERN: Final = re.compile(r"[a-z]{2,24}")
_AFFIX_PATTERN: Final = re.compile(r"[a-z0-9-]{1,20}")
_COMMENT_MARKER: Final = "#"


@dataclass(frozen=True)
class Invocation:
    """Geprüfte Eingaben eines Aufrufs.

    Attributes:
        names: Die zu prüfenden Namen, bereinigt und ohne Doppelte.
        settings: Einstellungen für den Prüflauf.
        json_output: Ob statt Text JSON ausgegeben wird.
        html_path: Ziel für den HTML-Bericht oder None.
        shown_hits: Einzelfunde je Quelle in der Textausgabe.
    """

    names: tuple[str, ...]
    settings: CheckSettings
    json_output: bool
    html_path: Path | None
    shown_hits: int


class Application:
    """Führt einen Aufruf aus: prüfen, Fortschritt melden, Ergebnisse ausgeben."""

    def __init__(self, invocation: Invocation) -> None:
        """Legt die Anwendung für einen Aufruf an.

        Args:
            invocation: Die geprüften Eingaben.
        """
        self._invocation: Final = invocation

    def run(self) -> int:
        """Prüft alle Namen und schreibt die Ergebnisse.

        Schickt Anfragen ins Netz, schreibt Fortschritt auf die Standardfehlerausgabe und
        gegebenenfalls eine HTML-Datei.

        Returns:
            Den Exit-Code des Programms.

        Raises:
            OSError: Wenn die HTML-Datei nicht geschrieben werden kann.
        """
        checker = NameChecker.with_default_sources(self._invocation.settings)
        reports = checker.check_all(self._invocation.names, self._report_progress)
        self._report_progress(0, 0)
        if self._invocation.html_path:
            self._invocation.html_path.write_text(to_html(reports), encoding="utf-8")
        if self._invocation.json_output:
            print(to_json(reports))
        else:
            use_color = sys.stdout.isatty() and "NO_COLOR" not in os.environ
            TerminalPrinter(sys.stdout, use_color, self._invocation.shown_hits).print_reports(reports)
            if self._invocation.html_path:
                print(f"HTML-Bericht: {self._invocation.html_path}")
        return EXIT_SUCCESS

    def _report_progress(self, finished: int, total: int) -> None:
        # Fortschritt nur im interaktiven Terminal; \r überschreibt die Zeile, total 0 räumt sie weg.
        if not sys.stderr.isatty():
            return
        line = f"{finished}/{total} Prüfungen fertig" if total else ""
        print(f"\r\033[K{line}", end="", file=sys.stderr, flush=True)


def parse_invocation(arguments: Sequence[str] | None = None) -> Invocation:
    """Liest und prüft die Kommandozeilenargumente.

    Args:
        arguments: Argumente ohne Programmnamen; None nimmt die echten Argumente.

    Returns:
        Die geprüften Eingaben.

    Raises:
        SystemExit: Über argparse mit Hilfetext, wenn eine Eingabe ungültig ist.
    """
    parser = _build_parser()
    parsed = parser.parse_args(arguments)
    try:
        names = _collect_names(parsed.names, parsed.file)
        settings = CheckSettings(_parse_tlds(parsed.tlds), _parse_affixes(parsed.prefix, "--prefix"),
                                 _parse_affixes(parsed.suffix, "--suffix"), _parse_nice_classes(parsed.nice_classes),
                                 parsed.spelling_variants)
    except (ValueError, OSError) as problem:
        parser.error(str(problem))
    return Invocation(names, settings, parsed.json, Path(parsed.html) if parsed.html else None, parsed.hits)


def main(arguments: Sequence[str] | None = None) -> int:
    """Startet das Programm.

    Args:
        arguments: Argumente ohne Programmnamen; None nimmt die echten Argumente.

    Returns:
        Den Exit-Code.
    """
    return Application(parse_invocation(arguments)).run()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="firmenname-check",
        description="Ist der Name für dein Unternehmen noch frei? Prüft Markenregister (DPMA: DE/EU/IR), "
                    "Handelsregister, Zefix (CH), Domains, GitHub und App Store.")
    parser.add_argument("names", nargs="*", help="Namen (in Anführungszeichen, wenn mit Leerzeichen)")
    parser.add_argument("-f", "--file", help="Datei mit einem Namen pro Zeile, # leitet Kommentare ein")
    parser.add_argument("--tlds", default=",".join(DEFAULT_TLDS), help=f"Domain-Endungen (Standard: {','.join(DEFAULT_TLDS)})")
    parser.add_argument("--prefix", default="", help="Domain-Varianten mit Vorsilbe, z. B. get,try")
    parser.add_argument("--suffix", default="", help="Domain-Varianten mit Nachsilbe, z. B. --suffix=-app,hq "
                                                     "(mit =, wenn es mit - beginnt)")
    parser.add_argument("--klassen", dest="nice_classes", default="",
                        help="Eure Nizza-Klassen, z. B. 9,37,42: gleichnamige Marken in anderen Klassen "
                             "zählen dann nur als ‚prüfen‘")
    parser.add_argument("--varianten", dest="spelling_variants", action="store_true",
                        help="Ähnlich geschriebene Varianten (z. B. y↔i, z↔c) zusätzlich im Markenregister suchen")
    parser.add_argument("--json", action="store_true", help="JSON auf die Standardausgabe schreiben")
    parser.add_argument("--html", metavar="DATEI", help="HTML-Bericht in diese Datei schreiben")
    parser.add_argument("--hits", type=int, default=DEFAULT_SHOWN_HITS,
                        help=f"Einzelfunde je Quelle in der Textausgabe (Standard: {DEFAULT_SHOWN_HITS})")
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def _collect_names(arguments: Sequence[str], file_name: str | None) -> tuple[str, ...]:
    raw_names = list(arguments)
    if file_name:
        lines = Path(file_name).read_text(encoding="utf-8").splitlines()
        raw_names += [line for line in lines if not line.strip().startswith(_COMMENT_MARKER)]
    names = tuple(dict.fromkeys(cleaned for cleaned in map(clean, raw_names) if cleaned))
    if not names:
        raise ValueError("mindestens ein Name erwartet, keiner angegeben")
    if len(names) > MAX_NAMES:
        raise ValueError(f"höchstens {MAX_NAMES} Namen pro Lauf erwartet (Handelsregister: 60 Suchen pro Stunde), "
                         f"{len(names)} erhalten")
    too_long = [name for name in names if len(name) > MAX_NAME_LENGTH]
    if too_long:
        raise ValueError(f"Namen mit höchstens {MAX_NAME_LENGTH} Zeichen erwartet, "
                         f"„{too_long[0][:NAME_PREVIEW_LENGTH]}…“ hat {len(too_long[0])}")
    return names


def _parse_tlds(text: str) -> tuple[str, ...]:
    tlds = tuple(item.lstrip(".") for item in _split_list(text))
    invalid = [tld for tld in tlds if not _TLD_PATTERN.fullmatch(tld)]
    if not tlds or invalid:
        raise ValueError(f"--tlds: Endungen aus 2 bis 24 Buchstaben a–z erwartet, erhalten: {text!r}")
    return tlds


def _parse_affixes(text: str, option: str) -> tuple[str, ...]:
    affixes = tuple(_split_list(text))
    invalid = [affix for affix in affixes if not _AFFIX_PATTERN.fullmatch(affix)]
    if invalid:
        raise ValueError(f"{option}: 1 bis 20 Zeichen aus a–z, 0–9 und Bindestrich erwartet, erhalten: {invalid[0]!r}")
    return affixes


def _parse_nice_classes(text: str) -> frozenset[int]:
    items = _split_list(text)
    invalid = [item for item in items
               if not item.isdigit() or not LOWEST_NICE_CLASS <= int(item) <= HIGHEST_NICE_CLASS]
    if invalid:
        raise ValueError(f"--klassen: Zahlen von {LOWEST_NICE_CLASS} bis {HIGHEST_NICE_CLASS} erwartet, "
                         f"erhalten: {invalid[0]!r}")
    return frozenset(int(item) for item in items)


def _split_list(text: str) -> list[str]:
    return [item.strip().lower() for item in text.split(",") if item.strip()]
