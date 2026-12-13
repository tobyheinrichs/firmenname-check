"""Ablaufsteuerung: prüft mehrere Namen in allen Quellen, jede Quelle in ihrem eigenen Tempo."""
from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Final

from firmennamecheck.model import NameReport, SourceResult
from firmennamecheck.online import AppStoreSource, DomainSource, GitHubSource, manual_links
from firmennamecheck.registers import CommercialRegisterSource, SwissRegisterSource
from firmennamecheck.source import Source
from firmennamecheck.text import domain_labels, variant_labels
from firmennamecheck.trademarks import TrademarkSource
from firmennamecheck.variants import SpellingVariantSource


@dataclass(frozen=True)
class CheckSettings:
    """Einstellungen für einen Prüflauf.

    Attributes:
        tlds: Domain-Endungen ohne Punkt.
        prefixes: Vorsilben für Domain-Varianten.
        suffixes: Nachsilben für Domain-Varianten.
        nice_classes: Eigene Nizza-Klassen; leer, wenn sie keine Rolle spielen.
        check_spelling_variants: Ob ähnlich geschriebene Varianten im Markenregister gesucht werden.
    """

    tlds: tuple[str, ...]
    prefixes: tuple[str, ...] = ()
    suffixes: tuple[str, ...] = ()
    nice_classes: frozenset[int] = field(default_factory=frozenset)
    check_spelling_variants: bool = False


class NameChecker:
    """Prüft Namen in einer festen Reihe von Quellen und sammelt die Ergebnisse je Name."""

    def __init__(self, sources: Sequence[Source]) -> None:
        """Legt den Prüfer an.

        Args:
            sources: Die Quellen in der Reihenfolge, in der sie im Bericht erscheinen sollen.
        """
        self._sources: Final = tuple(sources)

    @classmethod
    def with_default_sources(cls, settings: CheckSettings) -> NameChecker:
        """Legt einen Prüfer mit allen eingebauten Quellen an.

        Args:
            settings: Domain-Endungen, Varianten und Nizza-Klassen.

        Returns:
            Einen Prüfer für Marken (auf Wunsch mit Schreibvarianten), Handelsregister, Zefix,
            Domains, GitHub und App Store.
        """
        sources: list[Source] = [TrademarkSource(settings.nice_classes)]
        if settings.check_spelling_variants:
            sources.append(SpellingVariantSource())
        sources += [
            CommercialRegisterSource(),
            SwissRegisterSource(),
            DomainSource("Domains", settings.tlds, domain_labels),
        ]
        if settings.prefixes or settings.suffixes:
            sources.append(DomainSource("Domain-Varianten", settings.tlds,
                                        lambda name: variant_labels(name, settings.prefixes, settings.suffixes)))
        sources += [GitHubSource(), AppStoreSource()]
        return cls(sources)

    def check_all(self, names: Collection[str], report_progress: Callable[[int, int], None]) -> list[NameReport]:
        """Prüft alle Namen in allen Quellen.

        Jede Quelle bekommt einen eigenen Arbeitsbereich mit ihrer erlaubten Parallelität, damit
        etwa das Handelsregister strikt nacheinander abgefragt wird, während Domains parallel laufen.
        Schickt Anfragen ins Netz und wartet die von den Quellen verlangten Pausen ab.

        Args:
            names: Die zu prüfenden Namen.
            report_progress: Wird nach jeder fertigen Einzelprüfung mit (fertig, gesamt) aufgerufen.

        Returns:
            Einen Bericht je Name, in der Reihenfolge der Eingabe.
        """
        with ExitStack() as stack:
            pending: dict[Future[SourceResult], tuple[str, int]] = {}
            for position, source in enumerate(self._sources):
                pool = stack.enter_context(ThreadPoolExecutor(max_workers=source.max_parallel))
                for name in names:
                    pending[pool.submit(source.check, name)] = (name, position)
            results: dict[tuple[str, int], SourceResult] = {}
            for finished, future in enumerate(as_completed(pending), start=1):
                results[pending[future]] = future.result()
                report_progress(finished, len(pending))
        return [NameReport(name, tuple(results[name, position] for position in range(len(self._sources))),
                           manual_links(name)) for name in names]
