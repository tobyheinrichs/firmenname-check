"""Firmenregister: das deutsche Handelsregister und das Schweizer Zefix."""
from __future__ import annotations

import html
import json
import re
import urllib.parse
from typing import Final, override

from firmennamecheck.http_client import (HTTP_NOT_FOUND, HttpClient, SourceUnavailableError, expect_ok,
                                         safe_url)
from firmennamecheck.model import Hit, SourceResult, Status
from firmennamecheck.source import Source, named_hit

HANDELSREGISTER_BASE: Final = "https://www.handelsregister.de"
HANDELSREGISTER_FORM: Final = HANDELSREGISTER_BASE + "/rp_web/erweitertesuche/welcome.xhtml"
# Die Nutzungsordnung erlaubt höchstens 60 Suchen pro Stunde, daher strikt nacheinander mit Pause.
HANDELSREGISTER_DELAY_SECONDS: Final = 2.0
HANDELSREGISTER_PAGE_SIZE: Final = 100
_ALL_KEYWORDS_OPTION: Final = "1"
_FORM_ACTION: Final = re.compile(r'<form id="form"[^>]*action="([^"]+)"')
_VIEW_STATE: Final = re.compile(r'name="javax\.faces\.ViewState"[^>]*value="([^"]+)"')
_ROW_COUNT: Final = re.compile(r"rowCount:(\d+)")
_ROW_START: Final = re.compile(r'<tr data-ri="')
_FIRM_NAME: Final = re.compile(r'class="marginLeft20">(.*?)</span>', re.DOTALL)
_COURT: Final = re.compile(r'class="fontWeightBold">(.*?)</span>', re.DOTALL)
_SEAT: Final = re.compile(r'class="verticalText ?">(.*?)</span>', re.DOTALL)
_STATE: Final = re.compile(r'class="verticalText">(.*?)</span>', re.DOTALL)

ZEFIX_API: Final = "https://www.zefix.admin.ch/ZefixREST/api/v1/firm/search.json"
ZEFIX_SEARCH_PAGE: Final = "https://www.zefix.ch/de/search/entity/list?name="
ZEFIX_DELAY_SECONDS: Final = 0.5
ZEFIX_MAX_ENTRIES: Final = 100
_ZEFIX_ACTIVE: Final = "EXISTIEREND"
_ZEFIX_NO_RESULT: Final = "NORESULT"


class CommercialRegisterSource(Source):
    """Sucht im gemeinsamen Registerportal der Länder (Handels-, Genossenschafts-, Partnerschafts- und Vereinsregister).

    Das Portal hat keine Schnittstelle; die Quelle füllt das Suchformular wie ein Browser aus.
    """

    def __init__(self) -> None:
        """Legt die Quelle an: eine Suche gleichzeitig, mit Pause davor."""
        super().__init__("Handelsregister (DE)", 1, HANDELSREGISTER_DELAY_SECONDS, counts_for_verdict=True)

    @override
    def link_for(self, name: str) -> str:
        """Liefert die erweiterte Suche des Registerportals.

        Args:
            name: Der geprüfte Name (das Formular lässt sich nicht vorbelegen).

        Returns:
            Die Adresse des Suchformulars.
        """
        return HANDELSREGISTER_FORM

    @override
    def _lookup(self, name: str) -> SourceResult:
        client = HttpClient()
        page = self._submit_search(client, name)
        row_count = _ROW_COUNT.search(page)
        if not row_count:
            raise SourceUnavailableError("Trefferliste mit Trefferzahl erwartet, Seite ohne Trefferzahl erhalten")
        total = int(row_count.group(1))
        if total == 0:
            return self._result(Status.FREE, "kein eingetragenes Unternehmen gefunden", HANDELSREGISTER_FORM)
        hits = [hit for hit in (_parse_firm(name, row) for row in _ROW_START.split(page)[1:]) if hit]
        shown_total = f"{HANDELSREGISTER_PAGE_SIZE}+" if total >= HANDELSREGISTER_PAGE_SIZE else str(total)
        return self._ranked_result(hits, shown_total, HANDELSREGISTER_FORM)

    def _submit_search(self, client: HttpClient, name: str) -> str:
        form_page = expect_ok(client.get(HANDELSREGISTER_FORM), "Suchformular des Handelsregisters").body
        action = _FORM_ACTION.search(form_page)
        view_state = _VIEW_STATE.search(form_page)
        # Das Formularziel stammt aus der Seite; es muss auf handelsregister.de bleiben.
        target = safe_url(urllib.parse.urljoin(HANDELSREGISTER_BASE, html.unescape(action.group(1))),
                          HANDELSREGISTER_BASE + "/") if action else ""
        if not target or not view_state:
            raise SourceUnavailableError("Suchformular mit Ziel und ViewState erwartet, unvollständiges Formular erhalten")
        form = {
            "form": "form",
            "suchTyp": "e",
            "form:schlagwoerter": name,
            "form:schlagwortOptionen": _ALL_KEYWORDS_OPTION,
            "form:ergebnisseProSeite_input": str(HANDELSREGISTER_PAGE_SIZE),
            "form:btnSuche": "",
            "javax.faces.ViewState": html.unescape(view_state.group(1)),
        }
        response = client.post_form(target, form, {"Referer": HANDELSREGISTER_FORM})
        return expect_ok(response, "Trefferliste des Handelsregisters").body


class SwissRegisterSource(Source):
    """Sucht im Schweizer Handelsregister Zefix, das auch ähnlich klingende Firmennamen findet."""

    def __init__(self) -> None:
        """Legt die Quelle an: eine Suche gleichzeitig, mit kurzer Pause davor."""
        super().__init__("Zefix (CH)", 1, ZEFIX_DELAY_SECONDS, counts_for_verdict=True)

    @override
    def link_for(self, name: str) -> str:
        """Liefert die Zefix-Trefferliste für den Namen.

        Args:
            name: Der geprüfte Name.

        Returns:
            Die Adresse der Zefix-Suche mit dem Namen als Suchbegriff.
        """
        return ZEFIX_SEARCH_PAGE + urllib.parse.quote(name, safe="")

    @override
    def _lookup(self, name: str) -> SourceResult:
        response = HttpClient().post_json(ZEFIX_API, {"name": name, "languageKey": "de", "maxEntries": ZEFIX_MAX_ENTRIES})
        # Zefix meldet „keine Treffer“ als 404 mit eigenem Fehlercode statt als leere Liste.
        if response.status_code == HTTP_NOT_FOUND and _ZEFIX_NO_RESULT in response.body:
            return self._result(Status.FREE, "keine Schweizer Firma gefunden", self.link_for(name))
        firms = json.loads(expect_ok(response, "Zefix-Suche").body).get("list") or []
        hits = [_zefix_hit(name, firm) for firm in firms]
        return self._ranked_result(hits, str(len(hits)), self.link_for(name))


def _parse_firm(name: str, row: str) -> Hit | None:
    firm = _FIRM_NAME.search(row)
    if not firm:
        return None
    court = _COURT.search(row)
    seat = _SEAT.search(row)
    states = _STATE.findall(row)
    details = [seat.group(1) if seat else "", court.group(1) if court else "", states[-1] if states else ""]
    return named_hit(name, firm.group(1), " · ".join(detail for detail in details if detail.strip()))


def _zefix_hit(name: str, firm: dict[str, object]) -> Hit:
    state = str(firm.get("status", ""))
    details = [str(firm.get("legalSeat", "")), str(firm.get("uidFormatted", "")), state.lower()]
    return named_hit(name, str(firm.get("name", "")), " · ".join(detail for detail in details if detail),
                     active=state == _ZEFIX_ACTIVE)
