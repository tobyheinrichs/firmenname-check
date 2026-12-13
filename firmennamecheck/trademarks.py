"""Markensuche im DPMA-Register: deutsche, EU- und internationale Marken mit Schutz in Deutschland."""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from typing import Final, override

from firmennamecheck.http_client import HttpClient, SourceUnavailableError, expect_ok, safe_url
from firmennamecheck.model import Hit, SourceResult, Status
from firmennamecheck.phonetics import sounds_alike, sounds_alike_but_spelled_differently
from firmennamecheck.source import SOURCE_FAILURES, Source, rank_hits
from firmennamecheck.text import clean, distinctive_words, normalize, parse_nice_classes

DPMA_BASE: Final = "https://register.dpma.de/DPMAregister/"
DPMA_SEARCH_PAGE: Final = DPMA_BASE + "marke/basis"
MAX_PARALLEL_SEARCHES: Final = 3
# Das DPMA erlaubt 5.000 Zugriffe pro Tag; die Pause hält Folgeabfragen zusätzlich ruhig.
FOLLOW_UP_DELAY_SECONDS: Final = 0.5
MAX_CLASS_LOOKUPS_PER_SEARCH: Final = 15
_INACTIVE_STATES: Final = ("gelöscht", "erloschen", "zurückgenommen", "zurückgewiesen", "kein schutz",
                           "nicht eingetragen", "abgelaufen", "vernichtet", "verzicht")
_RESULT_ROW: Final = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
_CELL: Final = re.compile(r'data-th="([^"]+)"[^>]*>(.*?)</td>', re.DOTALL)
# Bildmarken haben keinen Text in der Zelle; ihr Wortbestandteil steht im alt-Text des Bildes.
_IMAGE_MARK_TEXT: Final = re.compile(r'alt="Darstellung der Marke [^"(]*\((.*)\)"')
_DETAIL_LINK: Final = re.compile(r'href="((?:https://register\.dpma\.de/DPMAregister/marke/)?register[^"]+)"')
_CLASS_FIELD: Final = re.compile(r'data-th="Feld">KL</td>\s*<td data-th="Inhalt">(.*?)</td>', re.DOTALL)


@dataclass(frozen=True)
class Mark:
    """Eine Marke aus der DPMA-Trefferliste.

    Attributes:
        wording: Wortlaut der Marke, bei Bildmarken der Wortbestandteil.
        active: Ob die Marke noch gilt (nicht gelöscht, zurückgewiesen o. Ä.).
        info: Bestand, Registernummer und Aktenzustand als Text.
        detail_url: Adresse der Registerauskunft, leer wenn keine sichere Adresse vorliegt.
        nice_classes: Nizza-Klassen, None wenn sie nicht abgefragt wurden oder unbekannt sind.
    """

    wording: str
    active: bool
    info: str
    detail_url: str
    nice_classes: tuple[int, ...] | None = None


@dataclass(frozen=True)
class MarkSearch:
    """Ergebnis einer DPMA-Schnellsuche.

    Attributes:
        total: Trefferzahl laut DPMA, auch wenn nicht alle gelesen wurden.
        url: Adresse der Trefferliste zum Selbst-Nachschauen.
        marks: Die gelesenen Marken der ersten Trefferseite.
    """

    total: int
    url: str
    marks: tuple[Mark, ...]


@dataclass(frozen=True)
class _WordFinding:
    word: str
    marks: tuple[Mark, ...]
    failed: bool


class TrademarkSource(Source):
    """Sucht Marken über die öffentliche Schnellsuche des DPMA.

    Bei mehrteiligen Namen werden zusätzlich die prägenden Einzelwörter gesucht. Mit eigenen
    Nizza-Klassen lädt die Quelle für gleichnamige Marken die Klassen nach: Eine gleichnamige Marke
    in fremden Klassen gilt dann nur als „prüfen“.
    """

    def __init__(self, nice_classes: Collection[int]) -> None:
        """Legt die Quelle an.

        Args:
            nice_classes: Eigene Nizza-Klassen; leer, wenn Klassen keine Rolle spielen sollen.
        """
        super().__init__("Marken (DPMA: DE/EU/IR)", MAX_PARALLEL_SEARCHES, 0, counts_for_verdict=True)
        self._nice_classes: Final = frozenset(nice_classes)

    @override
    def link_for(self, name: str) -> str:
        """Liefert die Markensuche des DPMA.

        Args:
            name: Der geprüfte Name (die Suchseite lässt sich nicht vorbelegen).

        Returns:
            Die Adresse der DPMA-Basisrecherche.
        """
        return DPMA_SEARCH_PAGE

    @override
    def _lookup(self, name: str) -> SourceResult:
        client = HttpClient()
        search = self._search(client, name)
        exact = [mark for mark in search.marks if mark.active and is_same_wording(mark.wording, name)]
        if exact:
            return self._exact_result(name, search, exact)
        return self._partial_result(name, search, self._word_findings(client, name))

    def _search(self, client: HttpClient, query: str) -> MarkSearch:
        search = search_marks(client, query)
        return replace(search, marks=tuple(self._with_classes(client, search.marks, query)))

    def _with_classes(self, client: HttpClient, marks: Sequence[Mark], query: str) -> list[Mark]:
        if not self._nice_classes:
            return list(marks)
        lookups_left = MAX_CLASS_LOOKUPS_PER_SEARCH
        completed = []
        for mark in marks:
            if lookups_left and mark.active and mark.detail_url and is_same_wording(mark.wording, query):
                lookups_left -= 1
                time.sleep(FOLLOW_UP_DELAY_SECONDS)
                completed.append(replace(mark, nice_classes=_fetch_nice_classes(client, mark.detail_url)))
            else:
                completed.append(mark)
        return completed

    def _word_findings(self, client: HttpClient, name: str) -> list[_WordFinding]:
        findings = []
        for word in distinctive_words(name):
            time.sleep(FOLLOW_UP_DELAY_SECONDS)
            try:
                marks = self._search(client, word).marks
            except SOURCE_FAILURES:
                findings.append(_WordFinding(word, (), failed=True))
                continue
            same_word = tuple(mark for mark in marks if mark.active and is_same_wording(mark.wording, word))
            findings.append(_WordFinding(word, same_word, failed=False))
        return findings

    def _exact_result(self, name: str, search: MarkSearch, exact: Sequence[Mark]) -> SourceResult:
        related = rank_hits([_related_hit(name, mark) for mark in search.marks
                             if mark not in exact and _relates(mark.wording, name)])
        count_note = _count_note(search, len(search.marks))
        blocking = [mark for mark in exact if self._may_conflict(mark)]
        exact_hits = [Hit(mark.wording, Status.TAKEN if mark in blocking else Status.SIMILAR,
                          mark.info + self._class_note(mark)) for mark in exact]
        hits = sorted(exact_hits, key=lambda hit: hit.status is not Status.TAKEN) + related
        if not self._nice_classes:
            return self._result(Status.TAKEN, f"{len(exact)} aktive Marke(n) mit genau diesem Namen · {count_note}",
                                search.url, hits)
        classes = "/".join(map(str, sorted(self._nice_classes)))
        if blocking:
            return self._result(Status.TAKEN, f"{len(blocking)} aktive Marke(n) mit genau diesem Namen in Klasse "
                                f"{classes} (oder Klasse unbekannt) · {count_note}", search.url, hits)
        return self._result(Status.SIMILAR, f"{len(exact)} aktive Marke(n) mit genau diesem Namen, aber nicht in "
                            f"Klasse {classes} · {count_note}", search.url, hits)

    def _partial_result(self, name: str, search: MarkSearch, findings: Sequence[_WordFinding]) -> SourceResult:
        relevant = [mark for mark in search.marks if _relates(mark.wording, name)]
        word_hits = [Hit(mark.wording, Status.SIMILAR, f"Wortbestandteil „{finding.word}“ · {mark.info}"
                         + self._class_note(mark)) for finding in findings for mark in finding.marks]
        hits = word_hits + rank_hits([_related_hit(name, mark) for mark in relevant])
        unchecked = search.total - len(search.marks)
        if unchecked > 0:
            hits.append(Hit(f"{unchecked} Treffer nicht automatisch geprüft – bitte Liste öffnen", Status.SIMILAR))
        summary = " · ".join(self._partial_summary(search, relevant, findings))
        if not hits and any(finding.failed for finding in findings):
            return self._result(Status.UNKNOWN, summary, search.url)
        return self._result(Status.SIMILAR if hits else Status.FREE, summary, search.url, hits)

    def _partial_summary(self, search: MarkSearch, relevant: Sequence[Mark],
                         findings: Sequence[_WordFinding]) -> list[str]:
        parts = [_whole_name_note(search, len(relevant))]
        found_words = [finding for finding in findings if finding.marks]
        if found_words:
            parts.append("aktive Marke(n) für Wortbestandteil "
                         + ", ".join(f"„{finding.word}“ ({self._word_count_note(finding)})" for finding in found_words))
        failed_words = [finding.word for finding in findings if finding.failed]
        if failed_words:
            parts.append("Einzelwort-Suche fehlgeschlagen: " + ", ".join(failed_words))
        return parts

    def _word_count_note(self, finding: _WordFinding) -> str:
        if not self._nice_classes:
            return f"{len(finding.marks)}×"
        in_own_classes = sum(1 for mark in finding.marks if mark.nice_classes and self._shares_class(mark))
        return f"{len(finding.marks)}×, {in_own_classes} in euren Klassen"

    def _may_conflict(self, mark: Mark) -> bool:
        # Unbekannte Klassen zählen vorsichtshalber als Konflikt, damit nichts fälschlich grün wird.
        return mark.nice_classes is None or self._shares_class(mark)

    def _shares_class(self, mark: Mark) -> bool:
        return bool(set(mark.nice_classes or ()) & self._nice_classes)

    def _class_note(self, mark: Mark) -> str:
        if not self._nice_classes or mark.nice_classes is None:
            return ""
        shared = sorted(set(mark.nice_classes) & self._nice_classes)
        listed = ", ".join(map(str, mark.nice_classes)) or "–"
        warning = f" ⚠ eure Klasse {', '.join(map(str, shared))}" if shared else ""
        return f" · Kl. {listed}{warning}"


def search_marks(client: HttpClient, query: str) -> MarkSearch:
    """Fragt die DPMA-Schnellsuche ab und liest die erste Trefferseite.

    Schickt zwei Anfragen ans DPMA: die Suche und die Trefferliste.

    Args:
        client: Client mit eigener Sitzung; die Trefferliste hängt an dessen Cookies.
        query: Suchbegriff.

    Returns:
        Trefferzahl, Link und die gelesenen Marken; ohne Treffer eine leere Liste.

    Raises:
        SourceUnavailableError: Wenn das DPMA einen Fehler meldet oder die Trefferliste nicht lesbar ist.
        OSError: Bei Netzwerkfehlern.
        ValueError: Bei einer Antwort, die kein gültiges JSON ist.
    """
    response = expect_ok(client.get(DPMA_BASE + "smartsearch?queryString=" + urllib.parse.quote(query, safe="")),
                         "DPMA-Schnellsuche")
    data = json.loads(response.body)
    if data.get("marErrors"):
        raise SourceUnavailableError(f"DPMA meldet einen Fehler: {clean(str(data['marErrors']))}")
    total = int(data["marHits"])
    url = safe_url(urllib.parse.urljoin(DPMA_BASE, str(data.get("marLink") or "")), DPMA_BASE) or DPMA_SEARCH_PAGE
    if total == 0:
        return MarkSearch(0, url, ())
    page = expect_ok(client.get(url), "DPMA-Trefferliste").body
    marks = [mark for mark in map(_parse_row, _RESULT_ROW.findall(page)) if mark]
    if 'id="trefferliste"' not in page or not marks:
        raise SourceUnavailableError(f"DPMA-Trefferliste mit {total} Treffern erwartet, Liste aber nicht lesbar")
    return MarkSearch(total, url, tuple(marks))


def is_same_wording(wording: str, name: str) -> bool:
    """Prüft, ob der Wortlaut einer Marke dem Namen entspricht (ohne Rechtsform, Umlaute, Sonderzeichen).

    Args:
        wording: Wortlaut der Marke.
        name: Gesuchter Name.

    Returns:
        True bei gleicher Vergleichsform.
    """
    return normalize(wording) == normalize(name)


def _parse_row(row: str) -> Mark | None:
    raw_cells = dict(_CELL.findall(row))
    cells = {column: clean(content) for column, content in raw_cells.items()}
    wording = cells.get("Markendarstellung", "")
    if not wording:
        image_text = _IMAGE_MARK_TEXT.search(raw_cells.get("Markendarstellung", ""))
        wording = clean(image_text.group(1)) if image_text else ""
    if not wording:
        return None
    state = cells.get("Aktenzustand", "")
    link = _DETAIL_LINK.search(row)
    detail_url = safe_url(urllib.parse.urljoin(DPMA_BASE + "marke/", html.unescape(link.group(1))), DPMA_BASE) \
        if link else ""
    info = f"{cells.get('Datenbestand', '')} {cells.get('Aktenzeichen/Registernummer', '')} – {state}"
    return Mark(wording, not any(word in state.casefold() for word in _INACTIVE_STATES), info, detail_url)


def _fetch_nice_classes(client: HttpClient, detail_url: str) -> tuple[int, ...] | None:
    try:
        response = client.get(detail_url)
    except SOURCE_FAILURES:
        # Ohne Detailseite bleiben die Klassen unbekannt; die Marke zählt dann vorsichtshalber als Konflikt.
        return None
    class_field = _CLASS_FIELD.search(response.body) if response.ok else None
    return tuple(parse_nice_classes(clean(class_field.group(1)))) if class_field else None


def _relates(wording: str, name: str) -> bool:
    name_form = normalize(name)
    return (bool(name_form) and name_form in normalize(wording)) or sounds_alike(name, wording)


def _related_hit(name: str, mark: Mark) -> Hit:
    return Hit(mark.wording, Status.SIMILAR, mark.info, sounds_alike_but_spelled_differently(name, mark.wording))


def _count_note(search: MarkSearch, checked: int) -> str:
    return f"{search.total} Treffer" + (f" (erste {checked} geprüft)" if search.total > checked else "")


def _whole_name_note(search: MarkSearch, relevant_count: int) -> str:
    if not search.total:
        return "keine Marke für den ganzen Namen"
    note = (f"keine exakte aktive Marke · {relevant_count} Marke(n) enthalten den Namen oder klingen ähnlich"
            if relevant_count else "keine Marke enthält den Namen oder klingt ähnlich")
    other = search.total - relevant_count
    if other > 0:
        note += f" · {other} weitere Treffer nur in anderen Feldern (z. B. Inhaber, Waren)"
    return note
