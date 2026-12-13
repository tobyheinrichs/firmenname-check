"""Markensuche für ähnlich geschriebene Varianten eines Namens, etwa „Linx“ und „Lynks“ zu „Lynx“."""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import override

from firmennamecheck.http_client import HttpClient
from firmennamecheck.model import Hit, SourceResult, Status
from firmennamecheck.phonetics import spelling_variants
from firmennamecheck.source import SOURCE_FAILURES, Source
from firmennamecheck.trademarks import DPMA_SEARCH_PAGE, FOLLOW_UP_DELAY_SECONDS, is_same_wording, search_marks


@dataclass(frozen=True)
class _VariantFinding:
    variant: str
    hits: tuple[Hit, ...]
    failed: bool


class SpellingVariantSource(Source):
    """Sucht aktive Marken, deren Wortlaut einer anders geschriebenen Variante des Namens entspricht.

    Das Handelsregister wird dabei bewusst nicht befragt, weil jede Variante eine der 60 erlaubten
    Suchen pro Stunde kosten würde. Funde zählen höchstens als „prüfen“, weil die Schreibweise abweicht.
    """

    def __init__(self) -> None:
        """Legt die Quelle an: ein Name gleichzeitig, damit die Varianten das DPMA nicht überlasten."""
        super().__init__("Marken für Schreibvarianten", 1, 0, counts_for_verdict=True)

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
        variants = spelling_variants(name)
        if not variants:
            return self._result(Status.FREE, "keine sinnvollen Schreibvarianten", self.link_for(name))
        client = HttpClient()
        findings = [self._find(client, variant) for variant in variants]
        hits = [hit for finding in findings for hit in finding.hits]
        failed = [finding.variant for finding in findings if finding.failed]
        summary = _summary(variants, findings, failed)
        if len(failed) == len(variants):
            return self._result(Status.UNKNOWN, summary, self.link_for(name))
        return self._result(Status.SIMILAR if hits else Status.FREE, summary, self.link_for(name), hits)

    def _find(self, client: HttpClient, variant: str) -> _VariantFinding:
        time.sleep(FOLLOW_UP_DELAY_SECONDS)
        try:
            marks = search_marks(client, variant).marks
        except SOURCE_FAILURES:
            return _VariantFinding(variant, (), failed=True)
        hits = tuple(Hit(mark.wording, Status.SIMILAR, f"Variante „{variant}“ · {mark.info}", sounds_alike=True)
                     for mark in marks if mark.active and is_same_wording(mark.wording, variant))
        return _VariantFinding(variant, hits, failed=False)


def _summary(variants: Sequence[str], findings: Sequence[_VariantFinding], failed: Sequence[str]) -> str:
    parts = [f"geprüft: {', '.join(variants)}"]
    found = [f"„{finding.variant}“ ({len(finding.hits)}×)" for finding in findings if finding.hits]
    parts.append("aktive Marke(n) für " + ", ".join(found) if found else "keine aktive Marke für eine Variante")
    if failed:
        parts.append("nicht prüfbar: " + ", ".join(failed))
    return " · ".join(parts)
