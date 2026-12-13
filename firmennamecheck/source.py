"""Gemeinsame Grundlage aller Quellen: Prüfung eines Namens mit Drosselung und sicherer Fehlerbehandlung."""
from __future__ import annotations

import http.client
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Final

from firmennamecheck.http_client import SourceUnavailableError
from firmennamecheck.model import Hit, SourceResult, Status
from firmennamecheck.phonetics import sounds_alike_but_spelled_differently
from firmennamecheck.text import clean, match_status

MAX_ERROR_LENGTH: Final = 80

# Fehler, die eine fremde Quelle auslösen kann: Netzwerk (OSError), kaputte oder unerwartet geformte
# Antworten (ValueError inkl. JSON-Fehler, KeyError, TypeError, AttributeError), abgebrochene
# HTTP-Verbindungen und die eigenen Plausibilitätsprüfungen (SourceUnavailableError).
SOURCE_FAILURES: Final = (OSError, ValueError, KeyError, TypeError, AttributeError,
                           http.client.HTTPException, SourceUnavailableError)


class Source(ABC):
    """Eine Quelle, in der ein Name nachgeschlagen wird, etwa ein Register oder ein Domain-Dienst.

    Jede Quelle legt selbst fest, wie viele Namen gleichzeitig geprüft werden dürfen und wie lange
    vor jeder Prüfung gewartet wird. So hält das Tool die Regeln der jeweiligen Anbieter ein.
    """

    def __init__(self, display_name: str, max_parallel: int, delay_seconds: float, counts_for_verdict: bool) -> None:
        """Legt die Eckdaten der Quelle fest.

        Args:
            display_name: Anzeigename im Bericht.
            max_parallel: Wie viele Namen höchstens gleichzeitig geprüft werden.
            delay_seconds: Wartezeit vor jeder Prüfung eines Namens.
            counts_for_verdict: Ob die Quelle ins Gesamturteil eingeht (Marken- und Firmenregister).
        """
        self.display_name: Final = display_name
        self.max_parallel: Final = max_parallel
        self.delay_seconds: Final = delay_seconds
        self._counts_for_verdict: Final = counts_for_verdict

    def check(self, name: str) -> SourceResult:
        """Prüft einen Namen in dieser Quelle.

        Wartet vorher die festgelegte Zeit und schickt dann Anfragen an die Quelle.
        Jede Störung führt zum Status UNBEKANNT und nie zu FREI.

        Args:
            name: Der zu prüfende Name.

        Returns:
            Das Ergebnis der Quelle; bei Störungen mit Status UNKNOWN und dem Grund.
        """
        time.sleep(self.delay_seconds)
        try:
            return self._lookup(name)
        except SOURCE_FAILURES as failure:
            return self._result(Status.UNKNOWN, f"nicht prüfbar ({describe_failure(failure)})", self.link_for(name))

    def link_for(self, name: str) -> str:
        """Liefert einen Link, unter dem man den Namen in dieser Quelle selbst nachschlagen kann.

        Args:
            name: Der geprüfte Name.

        Returns:
            Eine HTTPS-Adresse oder einen leeren Text, wenn es keine passende Seite gibt.
        """
        return ""

    @abstractmethod
    def _lookup(self, name: str) -> SourceResult:
        """Schlägt den Namen nach; Fehler dürfen als Ausnahme nach oben gereicht werden."""

    def _result(self, status: Status, summary: str, url: str = "", hits: Sequence[Hit] = (),
                lists_hits: bool = True) -> SourceResult:
        return SourceResult(self.display_name, status, summary, url, tuple(hits), self._counts_for_verdict, lists_hits)

    def _ranked_result(self, hits: Sequence[Hit], total: str, url: str) -> SourceResult:
        """Baut das Ergebnis für Register mit Namenstreffern: exakte Treffer zuerst, dann ähnliche.

        Args:
            hits: Alle Funde, bereits gegen den gesuchten Namen bewertet.
            total: Anzahl der Funde als Text, z. B. „100+“.
            url: Link zum Selbst-Nachschauen.

        Returns:
            TAKEN bei mindestens einem exakten Treffer, FREE ohne Funde, sonst SIMILAR.
            Exakte Treffer stehen vorn, danach ähnlich klingende.
        """
        ranked = rank_hits(hits)
        exact_count = sum(1 for hit in ranked if hit.status is Status.TAKEN)
        if not ranked:
            return self._result(Status.FREE, "nichts gefunden", url)
        if exact_count:
            return self._result(Status.TAKEN, f"{exact_count}× genau dieser Name · {total} Treffer", url, ranked)
        return self._result(Status.SIMILAR, f"kein exakter Treffer · {total} ähnliche Treffer", url, ranked)


def describe_failure(failure: BaseException) -> str:
    """Formuliert einen kurzen, terminalsicheren Grund für eine gescheiterte Prüfung.

    Args:
        failure: Die aufgetretene Ausnahme.

    Returns:
        Typ und Grund, z. B. „URLError: timed out“, höchstens MAX_ERROR_LENGTH Zeichen.
    """
    reason = getattr(failure, "reason", failure)
    return clean(f"{type(failure).__name__}: {reason}")[:MAX_ERROR_LENGTH]


def rank_hits(hits: Sequence[Hit]) -> list[Hit]:
    """Sortiert Funde nach Wichtigkeit: exakte Treffer, dann ähnlich klingende, dann der Rest.

    Args:
        hits: Die Funde in beliebiger Reihenfolge.

    Returns:
        Eine neue, sortierte Liste; bei gleicher Wichtigkeit bleibt die ursprüngliche Reihenfolge.
    """
    return sorted(hits, key=lambda hit: (hit.status is not Status.TAKEN, not hit.sounds_alike))


def named_hit(query: str, title: str, detail: str, active: bool = True) -> Hit:
    """Baut einen Treffer und bewertet ihn gegen den gesuchten Namen.

    Args:
        query: Der gesuchte Name.
        title: Gefundener Name (wird bereinigt).
        detail: Zusatzangaben (werden bereinigt).
        active: Ob der Eintrag noch gilt; gelöschte Einträge zählen höchstens als ähnlich.

    Returns:
        Einen Treffer mit Status TAKEN bei exakter, aktiver Übereinstimmung, sonst SIMILAR,
        und markiert, ob er ähnlich klingt.
    """
    cleaned_title = clean(title)
    status = match_status(query, cleaned_title) if active else Status.SIMILAR
    is_sound_alike = status is not Status.TAKEN and sounds_alike_but_spelled_differently(query, cleaned_title)
    return Hit(cleaned_title, status, clean(detail), is_sound_alike)
