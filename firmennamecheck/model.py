"""Ergebnistypen: Ampelstatus, Einzeltreffer, Ergebnis einer Quelle und Bericht zu einem Namen."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Final


class Status(Enum):
    """Ampelstatus eines Treffers, einer Quelle oder eines ganzen Namens.

    Jeder Wert trägt seine Darstellung selbst: Kurztext, Symbol, Terminal- und HTML-Farbe
    sowie den Satz für das Gesamturteil. So muss keine andere Stelle nach dem Status verzweigen.
    """

    TAKEN = ("belegt", "✗", "31", "#c62828", "BELEGT – exakter Treffer in einem Marken- oder Firmenregister")
    SIMILAR = ("ähnlich", "~", "33", "#b7791f", "PRÜFEN – ähnliche Einträge vorhanden")
    FREE = ("frei", "✓", "32", "#2e7d32", "FREI in Marken- und Firmenregistern (Domains & Co. siehe unten)")
    UNKNOWN = ("unbekannt", "?", "90", "#666666", "UNVOLLSTÄNDIG – mindestens ein Register nicht prüfbar")

    def __init__(self, label: str, icon: str, ansi_color: str, css_color: str, verdict_text: str) -> None:
        """Übernimmt die Darstellung aus dem Tupel des jeweiligen Werts.

        Args:
            label: Kurztext, z. B. „belegt“.
            icon: Symbol für Terminal und Bericht.
            ansi_color: ANSI-Farbcode für das Terminal.
            css_color: Farbe für den HTML-Bericht.
            verdict_text: Satz für das Gesamturteil eines Namens.
        """
        self.label = label
        self.icon = icon
        self.ansi_color = ansi_color
        self.css_color = css_color
        self.verdict_text = verdict_text


@dataclass(frozen=True)
class Hit:
    """Ein einzelner Fund in einer Quelle, etwa eine Marke, eine Firma oder eine Domain.

    Attributes:
        title: Gefundener Name, bereits von Steuerzeichen bereinigt.
        status: Wie stark der Fund dem gesuchten Namen im Weg steht.
        detail: Zusatzangaben wie Registernummer, Sitz oder Markenklassen.
        sounds_alike: Ob der Fund laut Kölner Phonetik ähnlich klingt wie der gesuchte Name.
    """

    title: str
    status: Status
    detail: str = ""
    sounds_alike: bool = False


@dataclass(frozen=True)
class SourceResult:
    """Ergebnis einer Quelle für einen Namen.

    Attributes:
        source_name: Anzeigename der Quelle.
        status: Zusammengefasster Status der Quelle.
        summary: Ein Satz, der das Ergebnis beschreibt.
        url: Link zum Selbst-Nachschauen, leer wenn es keinen gibt.
        hits: Einzelfunde, die wichtigsten zuerst.
        counts_for_verdict: Ob die Quelle ein Marken- oder Firmenregister ist und ins Gesamturteil eingeht.
        lists_hits: Ob die Einzelfunde unter der Zusammenfassung aufgelistet werden sollen.
    """

    source_name: str
    status: Status
    summary: str
    url: str = ""
    hits: tuple[Hit, ...] = ()
    counts_for_verdict: bool = False
    lists_hits: bool = True


@dataclass(frozen=True)
class NameReport:
    """Alle Ergebnisse zu einem geprüften Namen.

    Attributes:
        name: Der geprüfte Name.
        results: Ergebnisse aller Quellen in fester Reihenfolge.
        manual_links: Links zu Quellen, die nicht automatisch abgefragt werden, nach Anzeigename.
    """

    name: str
    results: tuple[SourceResult, ...]
    manual_links: Mapping[str, str]

    @property
    def verdict(self) -> Status:
        """Gesamturteil aus den Marken- und Firmenregistern.

        Domains, GitHub und App Store fließen nicht ein. Ein nicht prüfbares Register
        ergibt nie „frei“, sondern „unbekannt“, damit keine Lücke als grünes Licht erscheint.

        Returns:
            BELEGT vor UNBEKANNT vor ÄHNLICH vor FREI, je nachdem was in den Registern vorkommt.
        """
        register_statuses = {result.status for result in self.results if result.counts_for_verdict}
        for status in (Status.TAKEN, Status.UNKNOWN, Status.SIMILAR):
            if status in register_statuses:
                return status
        return Status.FREE


# Beschriftung der Gruppen in Verfügbarkeitslisten („unklar“ statt „unbekannt“, weil es um Einzelprüfungen geht).
_GROUP_LABELS: Final = MappingProxyType({Status.FREE: "frei", Status.TAKEN: "belegt", Status.UNKNOWN: "unklar"})


@dataclass(frozen=True)
class Availability:
    """Zusammenfassung mehrerer frei/belegt-Prüfungen, etwa aller Domains eines Namens.

    Attributes:
        status: Gesamtstatus der Prüfungen.
        summary: Text wie „frei: a.de · belegt: a.com“.
    """

    status: Status
    summary: str


def summarize_availability(hits: Sequence[Hit]) -> Availability:
    """Fasst frei/belegt/unklar-Funde, etwa von Domains, zu Status und Kurztext zusammen.

    Args:
        hits: Einzelfunde mit Status FREE, TAKEN oder UNKNOWN.

    Returns:
        Gesamtstatus (UNKNOWN nur, wenn gar nichts prüfbar war, SIMILAR bei gemischtem Ergebnis) und Kurztext.
    """
    groups = [(status, [hit.title for hit in hits if hit.status is status])
              for status in (Status.FREE, Status.TAKEN, Status.UNKNOWN)]
    summary = " · ".join(f"{_GROUP_LABELS[status]}: {', '.join(titles)}" for status, titles in groups if titles)
    present = {status for status, titles in groups if titles}
    if present == {Status.UNKNOWN}:
        return Availability(Status.UNKNOWN, summary)
    if present == {Status.FREE}:
        return Availability(Status.FREE, summary)
    if Status.FREE not in present:
        return Availability(Status.TAKEN, summary)
    return Availability(Status.SIMILAR, summary)

