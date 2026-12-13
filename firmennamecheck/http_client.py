"""Schlanker HTTPS-Client auf Basis der Standardbibliothek, mit Cookies, Wiederholung und sicheren Weiterleitungen."""
from __future__ import annotations

import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from email.message import Message
from typing import IO, Final, override

from firmennamecheck import __version__

REPO_URL: Final = "https://github.com/tobyheinrichs/firmenname-check"
USER_AGENT: Final = f"firmenname-check/{__version__} (+{REPO_URL})"
TIMEOUT_SECONDS: Final = 25
MAX_RESPONSE_BYTES: Final = 8_000_000
MAX_ATTEMPTS: Final = 2
RETRY_DELAY_SECONDS: Final = 3
HTTP_OK: Final = 200
HTTP_NOT_FOUND: Final = 404
HTTP_TOO_MANY_REQUESTS: Final = 429
FIRST_SERVER_ERROR: Final = 500
SECURE_SCHEME: Final = "https://"
# Wie viel einer verdächtigen Adresse in Fehlermeldungen erscheint.
URL_PREVIEW_LENGTH: Final = 80
_UNSAFE_URL_CHARACTERS: Final = re.compile(r"[\s\x00-\x1f\x7f-\x9f<>\"'`\\]")


@dataclass(frozen=True)
class Response:
    """Antwort eines Servers.

    Attributes:
        status_code: HTTP-Statuscode.
        body: Antworttext, höchstens MAX_RESPONSE_BYTES groß.
    """

    status_code: int
    body: str

    @property
    def ok(self) -> bool:
        """Ob der Server mit 200 geantwortet hat."""
        return self.status_code == HTTP_OK


class SourceUnavailableError(Exception):
    """Eine Quelle hat nicht so geantwortet wie erwartet; ihr Ergebnis ist damit unbekannt."""


def safe_url(url: str, allowed_prefix: str) -> str:
    """Lässt nur HTTPS-Adressen unter einem erwarteten Präfix und ohne gefährliche Zeichen durch.

    Schützt davor, dass eine manipulierte Antwort das Tool auf eine fremde Seite lenkt
    oder Steuerzeichen ins Terminal schreibt.

    Args:
        url: Adresse, meist aus der Antwort einer Quelle.
        allowed_prefix: Erwarteter Anfang, z. B. „https://register.dpma.de/DPMAregister/“.

    Returns:
        Die Adresse unverändert, oder einen leeren Text, wenn sie nicht passt.
    """
    if url.startswith(allowed_prefix) and not _UNSAFE_URL_CHARACTERS.search(url):
        return url
    return ""


def expect_ok(response: Response, what: str) -> Response:
    """Prüft, dass eine Antwort den Status 200 hat.

    Args:
        response: Die Antwort.
        what: Was abgefragt wurde, für die Fehlermeldung.

    Returns:
        Dieselbe Antwort, wenn sie 200 hat.

    Raises:
        SourceUnavailableError: Mit erwartetem und erhaltenem Status, wenn es nicht 200 ist.
    """
    if not response.ok:
        raise SourceUnavailableError(f"{what}: HTTP-Status {HTTP_OK} erwartet, {response.status_code} erhalten")
    return response


class HttpClient:
    """HTTPS-Client mit eigenem Cookie-Speicher, damit Sitzungen einzelner Quellen getrennt bleiben."""

    def __init__(self) -> None:
        """Legt einen Client mit leerem Cookie-Speicher an, der nur HTTPS-Weiterleitungen folgt."""
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            HttpsOnlyRedirectHandler(),
        )

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> Response:
        """Ruft eine Adresse per GET ab.

        Args:
            url: HTTPS-Adresse.
            headers: Zusätzliche Kopfzeilen.

        Returns:
            Die Antwort, auch bei Fehlerstatus wie 404.

        Raises:
            ValueError: Wenn die Adresse nicht mit https:// beginnt.
            OSError: Bei Netzwerkfehlern, die auch nach einer Wiederholung bestehen.
        """
        return self._send(url, None, headers or {})

    def post_form(self, url: str, form: Mapping[str, str], headers: Mapping[str, str] | None = None) -> Response:
        """Schickt ein Formular per POST.

        Args:
            url: HTTPS-Adresse.
            form: Formularfelder.
            headers: Zusätzliche Kopfzeilen.

        Returns:
            Die Antwort, auch bei Fehlerstatus.

        Raises:
            ValueError: Wenn die Adresse nicht mit https:// beginnt.
            OSError: Bei Netzwerkfehlern, die auch nach einer Wiederholung bestehen.
        """
        return self._send(url, urllib.parse.urlencode(form).encode(), headers or {})

    def post_json(self, url: str, payload: Mapping[str, object]) -> Response:
        """Schickt JSON per POST.

        Args:
            url: HTTPS-Adresse.
            payload: Daten, die als JSON gesendet werden.

        Returns:
            Die Antwort, auch bei Fehlerstatus.

        Raises:
            ValueError: Wenn die Adresse nicht mit https:// beginnt.
            OSError: Bei Netzwerkfehlern, die auch nach einer Wiederholung bestehen.
        """
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        return self._send(url, json.dumps(payload).encode(), headers)

    def _send(self, url: str, body: bytes | None, headers: Mapping[str, str]) -> Response:
        if not url.startswith(SECURE_SCHEME):
            raise ValueError(f"Adresse muss mit {SECURE_SCHEME} beginnen, erhalten: {url[:URL_PREVIEW_LENGTH]}")
        request = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT, **headers})
        for attempt in range(1, MAX_ATTEMPTS + 1):
            is_last_attempt = attempt == MAX_ATTEMPTS
            try:
                with self._opener.open(request, timeout=TIMEOUT_SECONDS) as reply:
                    return Response(reply.status, reply.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace"))
            except urllib.error.HTTPError as error:
                if is_last_attempt or not _is_temporary(error.code):
                    return Response(error.code, _read_error_body(error))
            except (TimeoutError, urllib.error.URLError):
                if is_last_attempt:
                    raise
            time.sleep(RETRY_DELAY_SECONDS)
        raise SourceUnavailableError(f"keine Antwort nach {MAX_ATTEMPTS} Versuchen")


class HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Folgt Weiterleitungen nur auf HTTPS, damit nichts unverschlüsselt weitergeht."""

    @override
    def redirect_request(self, req: urllib.request.Request, response_file: IO[bytes], code: int, msg: str,
                         headers: Message, newurl: str) -> urllib.request.Request | None:
        """Lehnt Weiterleitungen auf andere Schemata als HTTPS ab.

        Args:
            req: Die ursprüngliche Anfrage.
            response_file: Antwortinhalt der Weiterleitung.
            code: HTTP-Statuscode der Weiterleitung.
            msg: Statustext.
            headers: Kopfzeilen der Weiterleitung.
            newurl: Ziel der Weiterleitung.

        Returns:
            Die neue Anfrage an das HTTPS-Ziel.

        Raises:
            urllib.error.URLError: Wenn das Ziel nicht mit https:// beginnt.
        """
        if not newurl.lower().startswith(SECURE_SCHEME):
            raise urllib.error.URLError(f"Weiterleitung auf HTTPS erwartet, erhalten: {newurl[:URL_PREVIEW_LENGTH]}")
        return super().redirect_request(req, response_file, code, msg, headers, newurl)


def _is_temporary(status_code: int) -> bool:
    return status_code == HTTP_TOO_MANY_REQUESTS or status_code >= FIRST_SERVER_ERROR


def _read_error_body(error: urllib.error.HTTPError) -> str:
    try:
        return error.read(MAX_RESPONSE_BYTES).decode("utf-8", "replace")
    except OSError:
        # Manche Fehlerantworten haben keinen lesbaren Inhalt; der Statuscode allein reicht dann.
        return ""
