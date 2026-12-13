"""Online-Präsenz: Domains, GitHub-Handle, App Store und Links zum Selbst-Nachschauen."""
from __future__ import annotations

import json
import re
import urllib.parse
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from types import MappingProxyType
from typing import Final, override

from firmennamecheck.http_client import HTTP_NOT_FOUND, HttpClient, expect_ok
from firmennamecheck.model import Hit, SourceResult, Status, summarize_availability
from firmennamecheck.phonetics import sounds_alike
from firmennamecheck.source import SOURCE_FAILURES, Source, describe_failure, named_hit, rank_hits
from firmennamecheck.text import clean, domain_labels, normalize

DEFAULT_TLDS: Final = ("de", "com", "eu", "at", "ch", "io", "energy")
# RDAP-Server je Endung: 404 heißt frei. Endungen ohne bekannten Server laufen über DNS.
RDAP_SERVERS: Final = MappingProxyType({
    "de": "https://rdap.denic.de/domain/",
    "ch": "https://rdap.nic.ch/domain/",
    "li": "https://rdap.nic.ch/domain/",
    "com": "https://rdap.verisign.com/com/v1/domain/",
    "net": "https://rdap.verisign.com/net/v1/domain/",
    "org": "https://rdap.publicinterestregistry.org/rdap/domain/",
    "app": "https://pubapi.registry.google/rdap/domain/",
    "dev": "https://pubapi.registry.google/rdap/domain/",
    "ai": "https://rdap.identitydigital.services/rdap/domain/",
    "energy": "https://rdap.identitydigital.services/rdap/domain/",
    "shop": "https://rdap.gmoregistry.net/rdap/domain/",
})
DNS_OVER_HTTPS: Final = "https://cloudflare-dns.com/dns-query"
DNS_NAME_ERROR: Final = 3
DNS_NO_ERROR: Final = 0
PARALLEL_DOMAIN_LOOKUPS: Final = 4
MAX_PARALLEL_NAMES: Final = 2
MAX_GITHUB_LOGIN_LENGTH: Final = 39
# Apple erlaubt etwa 20 Suchen pro Minute.
APP_STORE_DELAY_SECONDS: Final = 3.0
APP_STORE_RESULT_LIMIT: Final = 25
_APP_TITLE_SEPARATOR: Final = re.compile(r"\s*[:|–—]\s*|\s+-\s+")


class DomainSource(Source):
    """Prüft, ob die zu einem Namen passenden Domains noch frei sind."""

    def __init__(self, display_name: str, tlds: Sequence[str], labels_for: Callable[[str], Sequence[str]]) -> None:
        """Legt die Quelle an.

        Args:
            display_name: Anzeigename, z. B. „Domains“ oder „Domain-Varianten“.
            tlds: Domain-Endungen ohne Punkt.
            labels_for: Bildet aus einem Namen die zu prüfenden Domain-Namen ohne Endung.
        """
        super().__init__(display_name, MAX_PARALLEL_NAMES, 0, counts_for_verdict=False)
        self._tlds: Final = tuple(tlds)
        self._labels_for: Final = labels_for

    @override
    def _lookup(self, name: str) -> SourceResult:
        domains = [f"{label}.{tld}" for label in self._labels_for(name) for tld in self._tlds]
        if not domains:
            return self._result(Status.UNKNOWN, "kein gültiger Domain-Name ableitbar")
        with ThreadPoolExecutor(max_workers=PARALLEL_DOMAIN_LOOKUPS) as pool:
            hits = list(pool.map(_check_domain, domains))
        availability = summarize_availability(hits)
        return self._result(availability.status, availability.summary, hits=hits, lists_hits=False)


class GitHubSource(Source):
    """Prüft, ob der Name als GitHub-Konto frei ist (ohne Login 60 Abfragen pro Stunde)."""

    def __init__(self) -> None:
        """Legt die Quelle an."""
        super().__init__("GitHub", MAX_PARALLEL_NAMES, 0, counts_for_verdict=False)

    @override
    def link_for(self, name: str) -> str:
        """Liefert die GitHub-Seite des passenden Kontos.

        Args:
            name: Der geprüfte Name.

        Returns:
            Die Adresse github.com/<name>, oder einen leeren Text, wenn sich kein Kontoname bilden lässt.
        """
        login = _github_login(name)
        return f"https://github.com/{login}" if login else ""

    @override
    def _lookup(self, name: str) -> SourceResult:
        login = _github_login(name)
        if not login:
            return self._result(Status.UNKNOWN, "kein gültiger Kontoname ableitbar")
        response = HttpClient().get(f"https://api.github.com/users/{login}", {"Accept": "application/vnd.github+json"})
        if response.status_code == HTTP_NOT_FOUND:
            return self._result(Status.FREE, f"github.com/{login} frei", self.link_for(name), lists_hits=False)
        expect_ok(response, "GitHub-Konto (bei 403 oder 429 ist das Limit von 60 Abfragen pro Stunde erreicht)")
        return self._result(Status.TAKEN, f"github.com/{login} vergeben", self.link_for(name), lists_hits=False)


class AppStoreSource(Source):
    """Sucht im deutschen App Store nach Apps, die den Namen im Titel tragen."""

    def __init__(self) -> None:
        """Legt die Quelle an: eine Suche gleichzeitig, mit Pause davor."""
        super().__init__("App Store (DE)", 1, APP_STORE_DELAY_SECONDS, counts_for_verdict=False)

    @override
    def link_for(self, name: str) -> str:
        """Liefert die Apple-Suche für den Namen.

        Args:
            name: Der geprüfte Name.

        Returns:
            Die Adresse der Suche auf apple.com.
        """
        return f"https://www.apple.com/de/search/{urllib.parse.quote(name, safe='')}?src=globalnav"

    @override
    def _lookup(self, name: str) -> SourceResult:
        query = urllib.parse.quote(name, safe="")
        url = f"https://itunes.apple.com/search?term={query}&entity=software&country=de&limit={APP_STORE_RESULT_LIMIT}"
        apps = json.loads(expect_ok(HttpClient().get(url), "App-Store-Suche").body).get("results") or []
        # Apple liefert auch thematisch verwandte Apps; nur Titel, die den Namen enthalten oder so klingen, zählen.
        titled = [app for app in apps if _mentions_name(name, clean(str(app.get("trackName", ""))))]
        hits = rank_hits([_app_hit(name, app) for app in titled])
        exact_count = sum(1 for hit in hits if hit.status is Status.TAKEN)
        if not hits:
            return self._result(Status.FREE, "keine App mit diesem Namen", self.link_for(name))
        if exact_count:
            return self._result(Status.TAKEN, f"{exact_count} App(s) mit genau diesem Namen", self.link_for(name), hits)
        return self._result(Status.SIMILAR, f"{len(hits)} App(s) mit dem Namen im Titel", self.link_for(name), hits)


def manual_links(name: str) -> Mapping[str, str]:
    """Liefert Links zu Quellen, die absichtlich nicht automatisch abgefragt werden.

    Args:
        name: Der geprüfte Name.

    Returns:
        Anzeigename → HTTPS-Adresse, unveränderlich.
    """
    query = urllib.parse.quote(name, safe="")
    labels = domain_labels(name)
    handle = labels[0] if labels else ""
    return MappingProxyType({
        "North Data": f"https://www.northdata.de/search?q={query}",
        "TMview": "https://www.tmdn.org/tmview/",
        "WIPO Brand DB": "https://branddb.wipo.int/en/similarname",
        "Google (exakt)": f"https://www.google.com/search?q=%22{query}%22",
        "Google Play": f"https://play.google.com/store/search?q={query}&c=apps",
        "Instagram": f"https://www.instagram.com/{handle}/",
        "TikTok": f"https://www.tiktok.com/@{handle}",
        "LinkedIn": f"https://www.linkedin.com/company/{handle}/",
    })


def app_title_status(query: str, app_title: str) -> Status:
    """Bewertet einen App-Titel: exakt, wenn der Teil vor „:“, „ - “, „–“ oder „|“ dem Namen entspricht.

    Args:
        query: Der gesuchte Name.
        app_title: Titel der App, z. B. „Nordlicht: Wetter-App“.

    Returns:
        TAKEN bei exakter Übereinstimmung des Haupttitels, sonst SIMILAR.
    """
    main_title = _APP_TITLE_SEPARATOR.split(app_title, maxsplit=1)[0]
    return Status.TAKEN if normalize(main_title) == normalize(query) else Status.SIMILAR


def _check_domain(domain: str) -> Hit:
    try:
        tld = domain.rsplit(".", 1)[1]
        if tld in RDAP_SERVERS:
            return _check_by_rdap(domain, RDAP_SERVERS[tld])
        return _check_by_dns(domain)
    except SOURCE_FAILURES as failure:
        return Hit(domain, Status.UNKNOWN, describe_failure(failure))


def _check_by_rdap(domain: str, server: str) -> Hit:
    response = HttpClient().get(server + domain, {"Accept": "application/rdap+json"})
    if response.status_code == HTTP_NOT_FOUND:
        return Hit(domain, Status.FREE, "frei")
    expect_ok(response, f"RDAP-Abfrage für {domain}")
    return Hit(domain, Status.TAKEN, "registriert")


def _check_by_dns(domain: str) -> Hit:
    url = f"{DNS_OVER_HTTPS}?name={urllib.parse.quote(domain, safe='')}&type=NS"
    answer = json.loads(expect_ok(HttpClient().get(url, {"Accept": "application/dns-json"}), "DNS-Abfrage").body)
    if answer.get("Status") == DNS_NAME_ERROR:
        return Hit(domain, Status.FREE, "wahrscheinlich frei (kein DNS-Eintrag)")
    if answer.get("Status") == DNS_NO_ERROR and answer.get("Answer"):
        return Hit(domain, Status.TAKEN, "registriert")
    return Hit(domain, Status.UNKNOWN, "unklar: weder registriert noch eindeutig frei")


def _github_login(name: str) -> str:
    labels = domain_labels(name)
    return labels[0][:MAX_GITHUB_LOGIN_LENGTH] if labels else ""


def _mentions_name(name: str, app_title: str) -> bool:
    return normalize(name) in normalize(app_title) or sounds_alike(name, app_title)


def _app_hit(name: str, app: Mapping[str, object]) -> Hit:
    hit = named_hit(name, str(app.get("trackName", "")), str(app.get("sellerName", "")))
    status = app_title_status(name, hit.title)
    return replace(hit, status=status, sounds_alike=hit.sounds_alike and status is not Status.TAKEN)
