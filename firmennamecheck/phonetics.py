"""Klangvergleich nach der Kölner Phonetik und Erzeugung ähnlich geschriebener Namensvarianten."""
from __future__ import annotations

import re
from types import MappingProxyType
from typing import Final

from firmennamecheck.text import fold, normalize

# Kürzester Lautcode, ab dem ein Vergleich etwas aussagt; kürzere Codes passen auf zu viele Namen.
MIN_COMPARABLE_CODE_LENGTH: Final = 3
MAX_SPELLING_VARIANTS: Final = 6

# Buchstaben, deren Code nicht von den Nachbarn abhängt. Ein leerer Code bedeutet: wird übersprungen.
_FIXED_CODES: Final = MappingProxyType({
    **dict.fromkeys("aeijouy", "0"), "b": "1", **dict.fromkeys("fvw", "3"), **dict.fromkeys("gkq", "4"),
    "l": "5", **dict.fromkeys("mn", "6"), "r": "7", **dict.fromkeys("sz", "8"), "h": "",
})
_C_HARD_AT_START: Final = frozenset("ahkloqrux")
_C_HARD_INSIDE: Final = frozenset("ahkoqux")
_C_SOFTENING_PREDECESSORS: Final = frozenset("sz")
_DT_SOFTENING_SUCCESSORS: Final = frozenset("csz")
_X_SOFTENING_PREDECESSORS: Final = frozenset("ckq")

# Schreibweisen, die gleich oder fast gleich klingen, als (Muster, Ersatz). Jede Regel ergibt höchstens
# eine Variante. Die Muster lassen Buchstabengruppen wie „ch“, „ck“, „ie“ und „ei“ unangetastet.
_SPELLING_SWAPS: Final = tuple((re.compile(pattern), replacement) for pattern, replacement in (
    (r"y", "i"), (r"(?<![aeu])i(?!e)", "y"), (r"z", "c"), (r"c(?![hk])", "z"), (r"c(?![hk])", "k"),
    (r"(?<!c)k", "c"), (r"ph", "f"), (r"f", "ph"), (r"ei", "ai"), (r"ai", "ei"), (r"v", "w"), (r"w", "v"),
    (r"x", "ks"), (r"ks", "x"), (r"tz", "z"), (r"ie", "i"), (r"ck", "k"),
    (r"ll", "l"), (r"ss", "s"), (r"tt", "t"), (r"nn", "n"), (r"mm", "m"),
))


def cologne_code(text: str) -> str:
    """Berechnet den Lautcode eines Namens nach der Kölner Phonetik.

    Gleich klingende deutsche Wörter bekommen denselben Code, etwa „Meier“ und „Mayr“ den Code „67“.

    Args:
        text: Ein Name; Umlaute, Groß- und Kleinschreibung und Sonderzeichen sind egal.

    Returns:
        Eine Ziffernfolge; leer, wenn der Text keine Buchstaben enthält.
    """
    letters = re.sub(r"[^a-z]", "", fold(text))
    raw_code = "".join(_letter_code(letters, position) for position in range(len(letters)))
    collapsed = re.sub(r"(\d)\1+", r"\1", raw_code)
    return collapsed[:1] + collapsed[1:].replace("0", "")


def sounds_alike(query: str, found: str) -> bool:
    """Prüft, ob ein gefundener Name ähnlich klingt wie der gesuchte.

    Gleich gilt, wenn die Lautcodes übereinstimmen oder einer mit dem anderen beginnt
    („Fischer“ 387 und „Vischer Bau“ 3871). Rechtsformen wie GmbH zählen nicht mit.

    Args:
        query: Der gesuchte Name.
        found: Ein Name aus einer Quelle.

    Returns:
        True, wenn beide Codes lang genug sind und zusammenpassen.
    """
    query_code = cologne_code(normalize(query))
    found_code = cologne_code(normalize(found))
    if min(len(query_code), len(found_code)) < MIN_COMPARABLE_CODE_LENGTH:
        return False
    return found_code.startswith(query_code) or query_code.startswith(found_code)


def sounds_alike_but_spelled_differently(query: str, found: str) -> bool:
    """Prüft, ob ein Name ähnlich klingt, ohne den gesuchten Namen im Text zu enthalten.

    Solche Funde übersieht man beim Lesen leicht („Links Media“ zu „Lynx“). Funde, die den Namen
    ohnehin enthalten („Lynx Media“), brauchen diesen Hinweis nicht.

    Args:
        query: Der gesuchte Name.
        found: Ein Name aus einer Quelle.

    Returns:
        True, wenn der Fund ähnlich klingt und den gesuchten Namen nicht wörtlich enthält.
    """
    return normalize(query) not in normalize(found) and sounds_alike(query, found)


def spelling_variants(name: str) -> list[str]:
    """Erzeugt anders geschriebene, aber ähnlich klingende Varianten eines Namens.

    Aus „Lynx“ werden etwa „Linx“ und „Lynks“. Gleich klingende Varianten kommen zuerst.

    Args:
        name: Der Ausgangsname.

    Returns:
        Bis zu MAX_SPELLING_VARIANTS Varianten, jedes Wort mit großem Anfangsbuchstaben, ohne den Ausgangsnamen.
    """
    base = fold(name).strip()
    candidates = [pattern.sub(replacement, base) for pattern, replacement in _SPELLING_SWAPS]
    distinct = [candidate for candidate in dict.fromkeys(candidates) if normalize(candidate) != normalize(base)]
    ranked = sorted(distinct, key=lambda candidate: cologne_code(candidate) != cologne_code(base))
    return [" ".join(word[:1].upper() + word[1:] for word in candidate.split())
            for candidate in ranked[:MAX_SPELLING_VARIANTS]]


def _letter_code(letters: str, position: int) -> str:
    letter = letters[position]
    previous = letters[position - 1] if position else ""
    following = letters[position + 1] if position + 1 < len(letters) else ""
    if letter in _FIXED_CODES:
        return _FIXED_CODES[letter]
    if letter == "p":
        return "3" if following == "h" else "1"
    if letter in "dt":
        return "8" if following in _DT_SOFTENING_SUCCESSORS else "2"
    if letter == "x":
        return "8" if previous in _X_SOFTENING_PREDECESSORS else "48"
    return _c_code(previous, following, is_first=position == 0)


def _c_code(previous: str, following: str, is_first: bool) -> str:
    # Das C klingt je nach Umgebung wie K („Café“) oder wie Z („Celle“).
    if is_first:
        return "4" if following in _C_HARD_AT_START else "8"
    sounds_hard = following in _C_HARD_INSIDE and previous not in _C_SOFTENING_PREDECESSORS
    return "4" if sounds_hard else "8"
