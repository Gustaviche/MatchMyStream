"""Critères stricts lus dans la phrase de recherche : « film français drôle des années 80 ».

Le sens d'une phrase se calcule bien avec des vecteurs, mais pas « français » ni « années 80 » : le modèle les
voit comme du texte parmi d'autres. On repère donc ces critères avec des règles simples (langue / pays, genre,
époque) et la base les applique AVANT le classement par le sens : on classe parmi les titres qui les respectent.

Prudence : un mot n'est un critère que lorsqu'il est clair. « un détective français à Londres » décrit un
personnage, pas la nationalité du film ; « français » n'est donc retenu qu'à côté d'un mot comme « film » ou
« série », ou dans une phrase très courte. Un critère ambigu reste du texte que le modèle interprète.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

MAX_GENRES = 3
RECENT_YEARS = 3  # « récent » = sorti dans les 3 dernières années

# Mots qui introduisent la nature de l'œuvre : une nationalité juste à côté qualifie le film / la série.
_TYPE_WORDS = {
    "film", "films", "serie", "series", "comedie", "comedies", "drame", "drames", "thriller", "thrillers",
    "polar", "polars", "animation", "documentaire", "documentaires", "dessin", "dessins", "mini", "telefilm",
    "production", "cinema", "long", "metrage", "sitcom", "feuilleton", "western", "horreur", "romance",
}

# (motif sur le texte normalisé, langue d'origine du film, pays de la série, libellé du film, libellé de la série)
# Le catalogue des films ne contient que la langue d'origine (pas le pays) : « américain » se limite donc à « anglais ».
_NATIONALITIES = [
    (r"francais(?:e|es)?", "fr", "France", "en français", "production française"),
    (r"americain(?:e|es)?", "en", "États-Unis", "en anglais", "production américaine"),
    (r"anglophone(?:s)?", "en", None, "en anglais", None),
    (r"britanniques?", None, "Royaume-Uni", None, "production britannique"),
    (r"anglais(?:e|es)?", "en", "Royaume-Uni", "en anglais", "production britannique"),
    (r"canadien(?:ne|nes|s)?", None, "Canada", None, "production canadienne"),
    (r"australien(?:ne|nes|s)?", None, "Australie", None, "production australienne"),
    (r"belges?", None, "Belgique", None, "production belge"),
    (r"irlandais(?:e|es)?", None, "Irlande", None, "production irlandaise"),
    (r"espagnol(?:e|es)?", "es", "Espagne", "en espagnol", "production espagnole"),
    (r"italien(?:ne|nes|s)?", "it", "Italie", "en italien", "production italienne"),
    (r"allemand(?:e|es)?", "de", "Allemagne", "en allemand", "production allemande"),
    (r"japonais(?:e|es)?", "ja", "Japon", "en japonais", "production japonaise"),
    (r"coreen(?:ne|nes|s)?", "ko", "Corée du Sud", "en coréen", "production coréenne"),
    (r"turc(?:que|ques|s)?", "tr", "Turquie", "en turc", "production turque"),
    (r"mexicain(?:e|es)?", "es", "Mexique", "en espagnol", "production mexicaine"),
    (r"nigerian(?:e|es)?|nollywood", None, "Nigéria", None, "production nigériane"),
]

# (motif, genre des films (anglais), genre des séries (français), libellé affiché)
# None = ce genre n'existe pas dans ce catalogue : le critère est ignoré pour ce type plutôt que de tout vider.
_GENRES = [
    (r"comedies?|droles?|humour|humoristiques?|comiques?|rigolos?|rigolotes?|marrants?|marrantes?|hilarants?|hilarantes?"
     r"|(?:fait|font|faire|faisant) rire", "Comedy", "Comédie", "Comédie"),
    (r"horreur|epouvante|horrifiques?|gore", "Horror", None, "Horreur"),
    (r"policiers?|policieres?|polars?|gangsters?|mafia|film noir", "Crime", "Crime", "Policier"),
    (r"romantiques?|romances?", "Romance", None, "Romance"),
    (r"science fiction|sci fi|scifi|space opera|cyberpunk", "Science Fiction", "Science-Fiction & Fantastique", "Science-fiction"),
    (r"fantastiques?|fantasy|heroic fantasy", "Fantasy", "Science-Fiction & Fantastique", "Fantastique"),
    (r"animations?|dessins? animes?", "Animation", "Animation", "Animation"),
    (r"(?:film|films|serie|series|drame|drames) de guerre", "War", "War & Politics", "Guerre"),
    (r"westerns?", "Western", "Western", "Western"),
    (r"thrillers?|suspense", "Thriller", None, "Thriller"),
    (r"drames?|dramatiques?", "Drama", "Drame", "Drame"),
    (r"documentaires?", "Documentary", "Documentaire", "Documentaire"),
    (r"familiaux|familiale?s?|en famille", "Family", "Familial", "Familial"),
    (r"aventures?", "Adventure", "Action & Adventure", "Aventure"),
    (r"d action|(?:film|films|serie|series) action", "Action", "Action & Adventure", "Action"),
    (r"historiques?|en costumes?", "History", None, "Historique"),
    (r"mysteres?", "Mystery", "Mystère", "Mystère"),
    (r"musicaux|musicale?s?", "Music", None, "Musical"),
    (r"telerealite|reality", None, "Reality", "Téléréalité"),
]

_NEGATIONS = {"pas", "sans", "ni", "non", "aucun", "aucune", "jamais"}


def _normalize(text: str) -> str:
    """Minuscules, sans accents, ponctuation et apostrophes remplacées par des espaces."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return f" {text.strip()} "


@dataclass(frozen=True)
class Filters:
    """Critères d'une recherche, déjà exprimés pour le type demandé (films : langue ; séries : pays)."""
    language: str | None = None          # films : langue d'origine ('fr')
    country: str | None = None           # séries : pays de production ('France')
    genres: tuple[str, ...] = ()         # tous requis, dans le vocabulaire du catalogue
    min_year: int | None = None
    max_year: int | None = None
    labels: tuple[str, ...] = ()         # ce qu'on affiche à la personne

    def __bool__(self) -> bool:
        return bool(self.language or self.country or self.genres or self.min_year or self.max_year)

    def payload(self, kind: str) -> dict:
        """Paramètres facultatifs des fonctions SQL match_movies / match_series (rien si pas de critère)."""
        params: dict = {}
        if kind == "movie" and self.language:
            params["filter_language"] = self.language
        if kind == "series" and self.country:
            params["filter_country"] = self.country
        if self.genres:
            params["filter_genres"] = list(self.genres)
        if self.min_year is not None:
            params["min_year"] = self.min_year
        if self.max_year is not None:
            params["max_year"] = self.max_year
        return params

    def describe(self) -> str:
        return " · ".join(self.labels)


def _negated(text: str, start: int) -> bool:
    """Vrai si le mot qui commence à `start` est précédé d'une négation (« pas drôle », « sans humour »)."""
    before = text[:start].split()[-2:]
    return any(word in _NEGATIONS for word in before)


def _nationality(text: str, tokens: list[str], kind: str) -> tuple[str | None, str | None, str | None]:
    """(langue, pays, libellé) si la phrase vise clairement la nationalité de l'œuvre."""
    short_query = len(tokens) <= 4
    for pattern, language, country, movie_label, series_label in _NATIONALITIES:
        for match in re.finditer(rf"(?<= )({pattern})(?= )", text):
            if _negated(text, match.start(1)):
                continue
            words_before = text[:match.start(1)].split()
            near_type = any(word in _TYPE_WORDS for word in words_before[-2:])
            after = text[match.end(1):].split()
            near_type = near_type or bool(after and after[0] in _TYPE_WORDS)
            in_language = words_before[-1:] == ["en"]  # « en français »
            if not (near_type or short_query or in_language):
                continue
            label = movie_label if kind == "movie" else series_label
            value = language if kind == "movie" else country
            if value is None:  # la nationalité existe mais pas pour ce catalogue : on l'ignore
                return None, None, None
            return (value, None, label) if kind == "movie" else (None, value, label)
    return None, None, None


def _genres(text: str, kind: str) -> tuple[list[str], list[str]]:
    genres: list[str] = []
    labels: list[str] = []
    for pattern, movie_genre, series_genre, label in _GENRES:
        for match in re.finditer(rf"(?<= )({pattern})(?= )", text):
            if _negated(text, match.start(1)):
                continue
            if match.group(1).startswith("drole") and text[match.end(1):].split()[:1] in (["de"], ["d"]):
                continue  # « une drôle d'histoire » : étrange, pas amusant
            genre = movie_genre if kind == "movie" else series_genre
            if genre and genre not in genres:
                genres.append(genre)
                labels.append(label)
            break
    return genres[:MAX_GENRES], labels[:MAX_GENRES]


def _years(text: str, today: date) -> tuple[int | None, int | None, str | None]:
    """(année min, année max, libellé) : décennie, année précise, « avant / après », « récent »."""
    m = re.search(r"(?<= )annees (19\d0|20[0-2]0|[5-9]0|00|10)(?= )", text)
    if m:
        value = m.group(1)
        start = int(value) if len(value) == 4 else (1900 + int(value) if int(value) >= 50 else 2000 + int(value))
        return start, start + 9, f"années {start}"
    m = re.search(r"(?<= )(?:en|de) ((?:19|20)\d\d)(?= )", text)
    if m:
        year = int(m.group(1))
        return year, year, f"année {year}"
    m = re.search(r"(?<= )(?:avant|jusqu a) ((?:19|20)\d\d)(?= )", text)
    if m:
        year = int(m.group(1)) - 1
        return None, year, f"avant {year + 1}"
    m = re.search(r"(?<= )(?:apres|depuis) ((?:19|20)\d\d)(?= )", text)
    if m:
        year = int(m.group(1))
        return year, None, f"depuis {year}"
    if re.search(r"(?<= )(?:recents?|recentes?|recemment|derniere?s? sorties?|nouveautes?)(?= )", text):
        year = today.year - RECENT_YEARS
        return year, None, f"depuis {year}"
    return None, None, None


def parse(query: str, kind: str, today: date | None = None) -> Filters:
    """Critères reconnus dans la phrase pour `kind` ("movie" ou "series"). Filtres vides si rien n'est clair."""
    text = _normalize(query)
    tokens = text.split()
    if not tokens:
        return Filters()
    language, country, nat_label = _nationality(text, tokens, kind)
    genres, genre_labels = _genres(text, kind)
    min_year, max_year, year_label = _years(text, today or date.today())
    labels = [label for label in (nat_label, *genre_labels, year_label) if label]
    return Filters(language=language, country=country, genres=tuple(genres),
                   min_year=min_year, max_year=max_year, labels=tuple(labels))
