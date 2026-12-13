"""Ausgabe der Berichte: Terminal, HTML-Seite und JSON."""
from __future__ import annotations

import html
import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Final, TextIO

from firmennamecheck.model import NameReport, SourceResult, Status
from firmennamecheck.text import clean

DISCLAIMER: Final = "Keine Rechtsberatung. „Frei“ heißt nur: in diesen Quellen nichts gefunden."
MAX_HTML_HITS: Final = 25
_ANSI_RESET: Final = "\033[0m"
SOUND_ALIKE_MARK: Final = "klingt ähnlich"
_SECURE_SCHEME: Final = "https://"
_HTML_HEAD: Final = (
    "<!doctype html><meta charset=utf-8><meta name=referrer content=no-referrer><title>firmenname-check</title>"
    "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; "
    "base-uri 'none'; form-action 'none'\">"
    "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:2em auto;padding:0 1em}"
    "h2{margin-top:2em}li{margin:.2em 0}small{color:#666}a{word-break:break-all}</style>"
    f"<h1>firmenname-check</h1><p><small>{html.escape(DISCLAIMER)}</small></p>"
)


class TerminalPrinter:
    """Schreibt Berichte lesbar ins Terminal, auf Wunsch farbig."""

    def __init__(self, stream: TextIO, use_color: bool, max_hits: int) -> None:
        """Legt den Drucker an.

        Args:
            stream: Ziel der Ausgabe, meist die Standardausgabe.
            use_color: Ob ANSI-Farben verwendet werden.
            max_hits: Wie viele Einzelfunde je Quelle höchstens gezeigt werden.
        """
        self._stream: Final = stream
        self._use_color: Final = use_color
        self._max_hits: Final = max_hits

    def print_reports(self, reports: Sequence[NameReport]) -> None:
        """Schreibt alle Berichte und den Hinweis zur Rechtsberatung.

        Args:
            reports: Die Berichte in Anzeigereihenfolge.
        """
        for report in reports:
            self._print_report(report)
        self._write(f"\n{DISCLAIMER}")

    def _print_report(self, report: NameReport) -> None:
        verdict = report.verdict
        self._write("")
        self._write(self._colored(verdict, f"■ {report.name}  →  {verdict.verdict_text}"))
        for result in report.results:
            self._print_result(result)
        self._write("  Selbst nachschauen:")
        for label, url in report.manual_links.items():
            self._write(f"      {label}: {clean(url)}")

    def _print_result(self, result: SourceResult) -> None:
        self._write(f"  {self._colored(result.status, result.status.icon)} {result.source_name}: {result.summary}")
        if not result.lists_hits:
            return
        for hit in result.hits[:self._max_hits]:
            detail = f"  ({hit.detail})" if hit.detail else ""
            sound = f"  [{SOUND_ALIKE_MARK}]" if hit.sounds_alike else ""
            self._write(f"      {self._colored(hit.status, '•')} {hit.title}{sound}{detail}")
        hidden = len(result.hits) - self._max_hits
        if hidden > 0:
            self._write(f"      … {hidden} weitere")
        if result.url and result.status is not Status.FREE:
            self._write(f"      {clean(result.url)}")

    def _colored(self, status: Status, text: str) -> str:
        return f"\033[{status.ansi_color}m{text}{_ANSI_RESET}" if self._use_color else text

    def _write(self, line: str) -> None:
        print(line, file=self._stream)


def to_json(reports: Sequence[NameReport]) -> str:
    """Wandelt Berichte in JSON um.

    Statuswerte erscheinen als deutscher Kurztext („belegt“, „ähnlich“, „frei“, „unbekannt“).

    Args:
        reports: Die Berichte.

    Returns:
        Eingerücktes JSON mit Name, Gesamturteil, Ergebnissen und Links je Name.
    """
    documents = [{
        "name": report.name,
        "verdict": report.verdict.label,
        "results": [_result_document(result) for result in report.results],
        "links": dict(report.manual_links),
    } for report in reports]
    return json.dumps(documents, ensure_ascii=False, indent=2)


def to_html(reports: Sequence[NameReport]) -> str:
    """Erzeugt eine eigenständige HTML-Seite ohne Skripte und ohne externe Ressourcen.

    Alle Texte aus fremden Quellen werden maskiert; Links erscheinen nur, wenn sie mit https:// beginnen.

    Args:
        reports: Die Berichte.

    Returns:
        Das vollständige HTML-Dokument.
    """
    sections = [_HTML_HEAD]
    for report in reports:
        verdict = report.verdict
        sections.append(f"<h2 style='color:{verdict.css_color}'>{html.escape(report.name)} – "
                        f"{html.escape(verdict.verdict_text)}</h2><ul>")
        sections.extend(_html_result(result) for result in report.results)
        links = " · ".join(_html_link(url, label) for label, url in report.manual_links.items())
        sections.append(f"<li>Selbst nachschauen: {links}</li></ul>")
    return "\n".join(sections)


def _result_document(result: SourceResult) -> dict[str, object]:
    document = asdict(result)
    document["status"] = result.status.label
    document["hits"] = [{**asdict(hit), "status": hit.status.label} for hit in result.hits]
    return document


def _html_result(result: SourceResult) -> str:
    link = f" {_html_link(result.url, 'öffnen')}" if result.url else ""
    item = (f"<li><b style='color:{result.status.css_color}'>{result.status.icon} {html.escape(result.source_name)}"
            f"</b>: {html.escape(result.summary)}{link}")
    if result.lists_hits and result.hits:
        hits = "".join(f"<li style='color:{hit.status.css_color}'>{html.escape(hit.title)} "
                       f"{_html_sound_mark(hit.sounds_alike)}<small>{html.escape(hit.detail)}</small></li>"
                       for hit in result.hits[:MAX_HTML_HITS])
        item += f"<ul>{hits}</ul>"
    return item + "</li>"


def _html_sound_mark(sounds_alike: bool) -> str:
    return f"<em>[{SOUND_ALIKE_MARK}]</em> " if sounds_alike else ""


def _html_link(url: str, label: str) -> str:
    if not url.startswith(_SECURE_SCHEME):
        return html.escape(label)
    return f"<a href='{html.escape(url)}' rel=noreferrer>{html.escape(label)}</a>"
