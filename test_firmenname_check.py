"""Offline-Tests für firmenname-check: keine Netzwerkzugriffe."""
import contextlib
import io
import unittest
import urllib.error
import urllib.request
from typing import override

from firmennamecheck.cli import parse_invocation
from firmennamecheck.http_client import HttpClient, HttpsOnlyRedirectHandler, SourceUnavailableError, safe_url
from firmennamecheck.model import Hit, NameReport, SourceResult, Status, summarize_availability
from firmennamecheck.online import AppStoreSource, app_title_status
from firmennamecheck.output import to_html
from firmennamecheck.phonetics import (cologne_code, sounds_alike, sounds_alike_but_spelled_differently,
                                       spelling_variants)
from firmennamecheck.registers import CommercialRegisterSource, SwissRegisterSource
from firmennamecheck.runner import NameChecker
from firmennamecheck.source import Source, rank_hits
from firmennamecheck.text import (clean, distinctive_words, domain_labels, match_status, normalize,
                                  parse_nice_classes, variant_labels)

DPMA_BASE = "https://register.dpma.de/DPMAregister/"


class _BrokenSource(Source):
    """Quelle, die immer mit einer vorgegebenen Ausnahme scheitert."""

    def __init__(self, failure: Exception) -> None:
        super().__init__("Kaputt", 1, 0, counts_for_verdict=True)
        self._failure = failure

    @override
    def _lookup(self, name: str) -> SourceResult:
        raise self._failure


class _FreeSource(Source):
    """Quelle, die jeden Namen als frei meldet."""

    def __init__(self) -> None:
        super().__init__("Immer frei", 1, 0, counts_for_verdict=True)

    @override
    def _lookup(self, name: str) -> SourceResult:
        return self._result(Status.FREE, "nichts gefunden")


class TextTest(unittest.TestCase):
    """Normalisierung, Domain-Ableitung und Bereinigung."""

    def test_normalize_ignores_legal_form_and_umlauts(self) -> None:
        self.assertEqual(normalize("Müller Haustechnik GmbH"), normalize("mueller haustechnik"))
        self.assertEqual(normalize("Kiezwerk UG (haftungsbeschränkt)"), "kiezwerk")
        self.assertEqual(normalize("Nordlicht GmbH & Co. KG"), "nordlicht")
        self.assertEqual(normalize("Nordlicht AG"), "nordlicht")

    def test_match_status(self) -> None:
        self.assertIs(match_status("Kiezwerk", "KIEZWERK GmbH"), Status.TAKEN)
        self.assertIs(match_status("Kiezwerk", "Kiezwerk Berlin GmbH"), Status.SIMILAR)

    def test_domain_labels(self) -> None:
        self.assertEqual(domain_labels("Nordlicht Labs GmbH"), ["nordlichtlabs"])
        self.assertEqual(domain_labels("Müller"), ["mueller", "xn--mller-kva"])
        self.assertEqual(domain_labels("!!!"), [])

    def test_variant_labels(self) -> None:
        self.assertEqual(variant_labels("Nordlicht", ["get"], ["-app", "hq"]),
                         ["getnordlicht", "nordlicht-app", "nordlichthq"])
        self.assertEqual(variant_labels("Nordlicht", [], []), [])

    def test_distinctive_words(self) -> None:
        self.assertEqual(distinctive_words("Nordlicht Labs"), ["Nordlicht"])
        self.assertEqual(distinctive_words("Nordlicht"), [])

    def test_parse_nice_classes(self) -> None:
        self.assertEqual(parse_nice_classes("09, 37, 42"), [9, 37, 42])
        self.assertEqual(parse_nice_classes("21, 99"), [21])

    def test_clean_strips_markup_and_control_chars(self) -> None:
        self.assertEqual(clean("A\x1b[31mB<script>x</script>&amp;"), "A[31mB x &")

    def test_app_title_status(self) -> None:
        self.assertIs(app_title_status("Nordlicht", "Nordlicht: Wetter-App"), Status.TAKEN)
        self.assertIs(app_title_status("Nordlicht", "Nordlicht - Smart Home"), Status.TAKEN)
        self.assertIs(app_title_status("Nordlicht", "Mein Nordlichtplaner"), Status.SIMILAR)


class PhoneticsTest(unittest.TestCase):
    """Kölner Phonetik, Klangvergleich und Schreibvarianten."""

    def test_cologne_code_matches_reference_values(self) -> None:
        for word, expected in (("Müller-Lüdenscheidt", "65752682"), ("Wikipedia", "3412"),
                               ("Breschnew", "17863"), ("Meier", "67"), ("Mayr", "67"), ("Xaver", "4837")):
            with self.subTest(word=word):
                self.assertEqual(cologne_code(word), expected)

    def test_sounds_alike(self) -> None:
        self.assertTrue(sounds_alike("Fischer", "Vischer Bau GmbH"))
        self.assertTrue(sounds_alike("Lynx", "Links Media"))
        self.assertFalse(sounds_alike("Kiezwerk", "Nordlicht"))
        self.assertFalse(sounds_alike("Meier", "Mayr"), "zu kurze Codes sagen nichts aus")

    def test_sound_alike_marker_only_for_different_spelling(self) -> None:
        self.assertTrue(sounds_alike_but_spelled_differently("Lynx", "Links Media"))
        self.assertFalse(sounds_alike_but_spelled_differently("Lynx", "Lynx Media GmbH"))

    def test_spelling_variants(self) -> None:
        self.assertEqual(spelling_variants("Lynx"), ["Linx", "Lynks"])
        self.assertEqual(spelling_variants("Nordlicht Labs"), ["Nordlycht Labs"])
        self.assertNotIn("Lynx", spelling_variants("Lynx"))

    def test_rank_hits_puts_exact_then_sound_alike_first(self) -> None:
        other = Hit("Andere GmbH", Status.SIMILAR)
        alike = Hit("Vischer Bau", Status.SIMILAR, sounds_alike=True)
        exact = Hit("Fischer", Status.TAKEN)
        self.assertEqual(rank_hits([other, alike, exact]), [exact, alike, other])


class VerdictTest(unittest.TestCase):
    """Gesamturteil und Zusammenfassung: nie fälschlich grün."""

    def test_verdict_only_counts_registers_and_never_free_when_unknown(self) -> None:
        unknown_register = SourceResult("Marken", Status.UNKNOWN, "", counts_for_verdict=True)
        free_register = SourceResult("Handelsregister", Status.FREE, "", counts_for_verdict=True)
        taken_extra = SourceResult("GitHub", Status.TAKEN, "")
        self.assertIs(NameReport("x", (unknown_register, free_register), {}).verdict, Status.UNKNOWN)
        self.assertIs(NameReport("x", (free_register, taken_extra), {}).verdict, Status.FREE)

    def test_summarize_availability(self) -> None:
        free = Hit("a.de", Status.FREE)
        taken = Hit("a.com", Status.TAKEN)
        unknown = Hit("a.eu", Status.UNKNOWN)
        self.assertIs(summarize_availability([free]).status, Status.FREE)
        self.assertIs(summarize_availability([free, taken]).status, Status.SIMILAR)
        self.assertIs(summarize_availability([taken, unknown]).status, Status.TAKEN)
        self.assertIs(summarize_availability([unknown]).status, Status.UNKNOWN)

    def test_failing_source_yields_unknown_and_incomplete_verdict(self) -> None:
        checker = NameChecker([_FreeSource(), _BrokenSource(urllib.error.URLError("timed out")),
                               _BrokenSource(SourceUnavailableError("HTTP-Status 200 erwartet, 503 erhalten")),
                               _BrokenSource(KeyError("marHits"))])
        report = checker.check_all(["Testname"], lambda finished, total: None)[0]
        self.assertEqual([result.status for result in report.results],
                         [Status.FREE, Status.UNKNOWN, Status.UNKNOWN, Status.UNKNOWN])
        self.assertIs(report.verdict, Status.UNKNOWN)


class FairUseTest(unittest.TestCase):
    """Die Regeln der Anbieter, die das README zusagt."""

    def test_rate_limited_sources_run_one_at_a_time_with_pause(self) -> None:
        expectations = ((CommercialRegisterSource(), 2.0), (SwissRegisterSource(), 0.5), (AppStoreSource(), 3.0))
        for source, minimum_delay in expectations:
            with self.subTest(source=source.display_name):
                self.assertEqual(source.max_parallel, 1)
                self.assertGreaterEqual(source.delay_seconds, minimum_delay)


class SecurityTest(unittest.TestCase):
    """Schutz vor eingeschleusten Inhalten und unsicheren Verbindungen."""

    def test_html_report_escapes_everything(self) -> None:
        result = SourceResult("X", Status.FREE, "<b>", "javascript:alert(1)",
                              (Hit("<script>", Status.FREE, "'\"", sounds_alike=True),))
        report = NameReport("<img src=x onerror=alert(1)>", (result,), {"a": "https://example.org/?q=<x>"})
        page = to_html([report])
        for forbidden in ("<img src=x", "<script>", "javascript:", "<b>", "<x>"):
            self.assertNotIn(forbidden, page)

    def test_safe_url(self) -> None:
        self.assertEqual(safe_url(DPMA_BASE + "marke/x?a=1", DPMA_BASE), DPMA_BASE + "marke/x?a=1")
        for unsafe in ("https://evil.example/", DPMA_BASE + "x\x1b[31m", DPMA_BASE + "x y",
                       DPMA_BASE + "x'onmouseover=1", "http://register.dpma.de/DPMAregister/"):
            self.assertEqual(safe_url(unsafe, DPMA_BASE), "")

    def test_redirect_to_http_is_blocked(self) -> None:
        request = urllib.request.Request("https://example.org/")
        with self.assertRaises(urllib.error.URLError):
            HttpsOnlyRedirectHandler().redirect_request(request, io.BytesIO(), 302, "Found", {}, "http://example.org/")

    def test_http_client_rejects_non_https(self) -> None:
        with self.assertRaises(ValueError):
            HttpClient().get("http://example.org")


class CommandLineTest(unittest.TestCase):
    """Prüfung der Eingaben auf der Kommandozeile."""

    def test_invalid_arguments_are_rejected(self) -> None:
        for arguments in (["x", "--tlds", "d e"], ["x", "--prefix", "a/b"], ["x", "--klassen", "99"], []):
            with self.subTest(arguments=arguments), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                parse_invocation(arguments)

    def test_valid_arguments(self) -> None:
        invocation = parse_invocation(["Nordlicht", "--klassen", "9,42", "--suffix=-app", "--tlds", ".de,com",
                                       "--varianten"])
        self.assertEqual(invocation.names, ("Nordlicht",))
        self.assertEqual(invocation.settings.nice_classes, frozenset({9, 42}))
        self.assertEqual(invocation.settings.suffixes, ("-app",))
        self.assertEqual(invocation.settings.tlds, ("de", "com"))
        self.assertTrue(invocation.settings.check_spelling_variants)


if __name__ == "__main__":
    unittest.main()
