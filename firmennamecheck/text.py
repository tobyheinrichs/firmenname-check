"""Textaufbereitung: fremde Texte entschärfen, Namen vergleichbar machen, Domains und Wörter ableiten."""
from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Sequence
from typing import Final

from firmennamecheck.model import Status

MAX_CLEAN_LENGTH: Final = 300
MAX_DNS_LABEL_LENGTH: Final = 63
MIN_DISTINCTIVE_WORD_LENGTH: Final = 4
MAX_DISTINCTIVE_WORDS: Final = 4
LOWEST_NICE_CLASS: Final = 1
HIGHEST_NICE_CLASS: Final = 45

_LEGAL_FORMS: Final = (
    r"gmbh\s*&\s*co\.?\s*kg(aa)?", r"ug\s*\(haftungsbeschränkt\)", r"haftungsbeschränkt",
    r"gmbh", r"ggmbh", r"ug", r"ag", r"kgaa", r"kg", r"ohg", r"e\.?\s?k\.?", r"e\.?\s?kfm\.?",
    r"e\.?\s?v\.?", r"e\.?\s?g\.?", r"eg", r"se", r"partg(mbb)?", r"mbh", r"ltd\.?", r"inc\.?",
    r"sa", r"sàrl", r"sarl", r"co\.?", r"&", r"und",
)
_LEGAL_FORM_PATTERN: Final = re.compile(r"(?<!\w)(" + "|".join(_LEGAL_FORMS) + r")(?!\w)", re.IGNORECASE)
# Steuerzeichen und Bidi-Umschalter könnten das Terminal manipulieren oder Text optisch umdrehen.
_CONTROL_CHARACTERS: Final = re.compile("[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")
_HTML_TAG: Final = re.compile(r"<[^>]+>")
_UMLAUT_SPELLINGS: Final = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"))
_WORD_SEPARATORS: Final = re.compile(r"[\s\-_/.,&+]+")

# Wörter, die in vielen Firmennamen vorkommen und allein keine Marke prägen.
GENERIC_WORDS: Final = frozenset({
    "labs", "lab", "studio", "studios", "solutions", "solution", "digital", "media", "tech", "technik",
    "technologies", "technology", "group", "gruppe", "consulting", "beratung", "service", "services",
    "haus", "house", "home", "systems", "system", "software", "agentur", "agency", "design", "werk",
    "company", "partner", "partners", "holding", "ventures", "capital", "management", "online",
    "shop", "store", "berlin", "hamburg", "muenchen", "koeln", "deutschland", "germany", "global",
    "international", "team", "works", "factory", "manufaktur", "projekt", "projects", "the", "der",
    "die", "das", "und", "and", "von", "for", "fuer", "energie", "energy", "plus", "nord",
    "sued", "west", "ost", "smart", "pro", "consult", "gmbh",
})


def clean(raw_text: str) -> str:
    """Macht Text aus fremden Quellen sicher für Terminal und Bericht.

    Entfernt HTML-Tags, löst Entities auf, streicht Steuerzeichen und fasst Leerraum zusammen.

    Args:
        raw_text: Beliebiger Text, etwa ein Ausschnitt einer Webseite.

    Returns:
        Den bereinigten Text, gekürzt auf höchstens MAX_CLEAN_LENGTH Zeichen.
    """
    without_tags = html.unescape(_HTML_TAG.sub(" ", raw_text))
    printable = _CONTROL_CHARACTERS.sub("", without_tags)
    return re.sub(r"\s+", " ", printable).strip()[:MAX_CLEAN_LENGTH]


def fold(text: str) -> str:
    """Schreibt Text klein und ersetzt Umlaute und Akzente durch ASCII (ä → ae, é → e).

    Args:
        text: Beliebiger Text.

    Returns:
        Den Text in Kleinbuchstaben ohne Umlaute und diakritische Zeichen.
    """
    lowered = text.casefold()
    for umlaut, spelling in _UMLAUT_SPELLINGS:
        lowered = lowered.replace(umlaut, spelling)
    decomposed = unicodedata.normalize("NFKD", lowered)
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def normalize(name: str) -> str:
    """Bringt einen Namen in eine Vergleichsform ohne Rechtsform, Umlaute und Sonderzeichen.

    „Müller Haustechnik GmbH“ und „mueller-haustechnik“ ergeben dieselbe Form.

    Args:
        name: Firmen-, Marken- oder App-Name.

    Returns:
        Nur Kleinbuchstaben a-z und Ziffern; leer, wenn nichts davon übrig bleibt.
    """
    return re.sub(r"[^a-z0-9]", "", fold(_LEGAL_FORM_PATTERN.sub(" ", name)))


def match_status(query: str, found: str) -> Status:
    """Bewertet, wie genau ein Fund dem gesuchten Namen entspricht.

    Args:
        query: Der gesuchte Name.
        found: Der Name aus einer Quelle.

    Returns:
        TAKEN bei gleicher Vergleichsform, sonst SIMILAR.
    """
    query_form = normalize(query)
    return Status.TAKEN if query_form and query_form == normalize(found) else Status.SIMILAR


def domain_labels(name: str) -> list[str]:
    """Leitet Domain-Namen (ohne Endung) aus einem Firmennamen ab.

    Args:
        name: Firmenname, etwa „Müller Haustechnik GmbH“.

    Returns:
        Zuerst die ASCII-Form („muellerhaustechnik“), bei Umlauten zusätzlich die
        Umlaut-Domain in Punycode. Leer, wenn sich kein gültiger Domain-Name bilden lässt.
    """
    base = _LEGAL_FORM_PATTERN.sub(" ", name).strip().casefold()
    labels = []
    ascii_label = re.sub(r"[^a-z0-9]", "", fold(base))
    if ascii_label:
        labels.append(ascii_label)
    unicode_label = re.sub(r"[^\w]", "", base).replace("_", "")
    if unicode_label and unicode_label != ascii_label and not unicode_label.isascii():
        labels.extend(_punycode(unicode_label))
    return [label for label in labels if len(label) <= MAX_DNS_LABEL_LENGTH]


def variant_labels(name: str, prefixes: Sequence[str], suffixes: Sequence[str]) -> list[str]:
    """Bildet Domain-Varianten wie „get<name>“ oder „<name>-app“ aus der ASCII-Form des Namens.

    Args:
        name: Firmenname.
        prefixes: Vorsilben, z. B. ["get"].
        suffixes: Nachsilben, z. B. ["-app"].

    Returns:
        Gültige, doppelfreie Varianten; leer, wenn keine Vor- oder Nachsilben angegeben sind.
    """
    labels = domain_labels(name)
    if not labels:
        return []
    base = labels[0]
    variants = [prefix + base for prefix in prefixes] + [base + suffix for suffix in suffixes]
    return [variant for variant in dict.fromkeys(variants)
            if len(variant) <= MAX_DNS_LABEL_LENGTH and not variant.startswith("-") and not variant.endswith("-")]


def distinctive_words(name: str) -> list[str]:
    """Liefert die prägenden Einzelwörter eines mehrteiligen Namens.

    Bei „Nordlicht Labs“ ist das „Nordlicht“, denn eine Marke „NORDLICHT“ kann dem ganzen Namen im Weg stehen.

    Args:
        name: Firmenname.

    Returns:
        Bis zu MAX_DISTINCTIVE_WORDS Wörter; leer bei einteiligen Namen.
    """
    words = [word for word in _WORD_SEPARATORS.split(_LEGAL_FORM_PATTERN.sub(" ", name)) if word]
    if len(words) < 2:
        return []
    distinctive = [word for word in words
                   if len(normalize(word)) >= MIN_DISTINCTIVE_WORD_LENGTH and normalize(word) not in GENERIC_WORDS]
    return list(dict.fromkeys(distinctive))[:MAX_DISTINCTIVE_WORDS]


def parse_nice_classes(text: str) -> list[int]:
    """Liest Nizza-Klassen aus einem Registereintrag wie „09, 37, 42“.

    Args:
        text: Inhalt des Klassenfelds.

    Returns:
        Die Klassennummern aufsteigend und ohne Doppelte; Zahlen außerhalb 1 bis 45 werden ignoriert.
    """
    numbers = {int(number) for number in re.findall(r"\b(\d{1,2})\b", text)}
    return sorted(number for number in numbers if LOWEST_NICE_CLASS <= number <= HIGHEST_NICE_CLASS)


def _punycode(unicode_label: str) -> list[str]:
    try:
        return [unicode_label.encode("idna").decode("ascii")]
    except UnicodeError:
        # Manche Zeichen sind in Domains nicht erlaubt; dann gibt es eben keine Umlaut-Variante.
        return []
