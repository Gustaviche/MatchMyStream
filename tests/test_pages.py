"""pages.py : les pages du menu, identiques pour films et séries (Streamlit et recherche simulés)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import media  # noqa: E402
import pages  # noqa: E402


class FakeStreamlit:
    def __init__(self, query="", genres=("", ""), pill=None):
        self.query, self.genres, self.pill = query, list(genres), pill
        self.calls, self.selectbox_options, self.format_funcs = [], [], {}

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args))
        return call

    def text_input(self, label, key=None, **kw):
        self.calls.append(("text_input", (label, key)))
        return self.query

    def selectbox(self, label, options=None, key=None, **kw):
        self.calls.append(("selectbox", (label, key)))
        self.format_funcs[key] = kw.get("format_func")
        if "deuxième" in label:
            return self.genres[1]
        if "genre" in label:
            return self.genres[0]
        return options[0]

    def pills(self, label, options=None, key=None, **kw):
        self.calls.append(("pills", (label, key)))
        self.format_funcs[key] = kw.get("format_func")
        return self.pill

    def radio(self, label, options=None, **kw):
        return options[0]

    def columns(self, spec):
        return [self for _ in range(spec if isinstance(spec, int) else len(spec))]

    def __enter__(self): return self
    def __exit__(self, *exc): return False

    def texts(self, name):
        return [args[0] for n, args in self.calls if n == name]


def _padded(df, n=12):
    """Le TF-IDF/KNN veut au moins 10 titres : on complète avec des titres neutres."""
    filler = pd.concat([df.iloc[[0]].assign(title=f"Filler {i}", text_concat="rien", lemmatized_text="rien", name=f"Filler {i}")
                        for i in range(n)], ignore_index=True)
    return pd.concat([df, filler], ignore_index=True)


DF = pd.DataFrame({
    "title": ["Heat", "Alien"], "genres": ["Crime, Thriller", "Horror"], "start_year": [1995, 1979],
    "director": ["M", "R"], "actors": ["A", "S"], "rating": [8.3, 8.5], "votes": [100, 200], "popularity": [3.0, 4.0],
    "poster_url": "p", "overview": "o", "trailer_url": "k", "text_concat": ["braquage", "monstre"]})


@pytest.fixture
def setup(monkeypatch):
    shown = []

    def make(**kw):
        fake = FakeStreamlit(**kw)
        monkeypatch.setattr(pages, "st", fake)
        monkeypatch.setattr(pages.browse, "show_paginated", lambda results, display, key: shown.append((len(results), key)))
        monkeypatch.setattr(media.Kind, "display", lambda self, results: shown.append(("display", len(results))))
        return fake
    shown.clear()
    return make, shown


def test_home_without_a_query_only_shows_the_search_box(setup, monkeypatch):
    make, shown = setup
    fake = make(query="")
    monkeypatch.setattr(media.Kind, "search_semantic", lambda *a, **k: pytest.fail("pas de recherche sans requête"))
    pages.home(media.MOVIE, DF)
    assert ("text_input", ("Décrivez le film que vous avez envie de voir", "query_movie")) in fake.calls and not shown
    fake = make(query="")
    pages.home(media.SERIES, DF)
    assert ("text_input", ("Décrivez la série que vous avez envie de voir", "query_series")) in fake.calls


def test_home_with_semantic_results_shows_the_criteria_notice(setup, monkeypatch):
    make, shown = setup
    fake = make(query="film français drôle")
    monkeypatch.setattr(media.Kind, "search_semantic", lambda self, df, q: [{"Titre": "Heat"}])
    monkeypatch.setattr(pages.semantic, "criteria_notice", lambda: "Critères pris en compte : en français · Comédie.")
    pages.home(media.MOVIE, DF)
    assert fake.texts("caption") == ["Critères pris en compte : en français · Comédie."]
    assert shown == [(1, "search_movie|film français drôle")]


def test_home_falls_back_to_keywords_with_the_reason(setup, monkeypatch):
    make, shown = setup
    fake = make(query="braquage")
    monkeypatch.setattr(media.Kind, "search_semantic", lambda self, df, q: None)
    monkeypatch.setattr(pages.semantic, "fallback_notice", lambda: "Recherche par mots-clés : indisponible (raison).")
    pages.home(media.MOVIE, _padded(DF))
    assert fake.texts("caption") == ["Recherche par mots-clés : indisponible (raison)."]
    assert shown == [("display", 1)] and not fake.texts("write")                       # « Heat » trouvé
    fake = make(query="zzzzzz")
    series = pd.DataFrame({**DF.to_dict("list"), "lemmatized_text": ["a", "b"], "name": ["Dark", "Friends"],
                           "genres": ["Drame", "Comédie"], "creators": ["x", "y"]})
    pages.home(media.SERIES, _padded(series))
    assert fake.texts("write") == ["Aucune série trouvée, veuillez écrire d'autres mots-clés."]


def test_by_genre_needs_a_genre_then_lists_with_the_sort(setup):
    make, shown = setup
    fake = make(genres=("", ""))
    pages.by_genre(media.MOVIE, DF)
    assert fake.texts("write") == ["Veuillez sélectionner au moins un genre pour voir les recommandations."] and not shown
    fake = make(genres=("Horror", ""))
    pages.by_genre(media.MOVIE, DF)
    assert shown == [(1, "genre_movie|Horror|Mieux notés")]
    assert fake.texts("title") == ["Recommandation de films par genre"]


def test_top10_shows_the_description_or_the_empty_message(setup):
    make, shown = setup
    fake = make(pill="Horror")
    pages.top10(media.MOVIE, DF)
    assert fake.texts("title") == ["Top 10 des films"] and shown == [("display", 1)]
    assert fake.texts("caption")[0].startswith("Les mieux notés · Horreur")
    shown.clear()
    fake = make(pill="Western")
    pages.top10(media.MOVIE, DF)
    assert fake.texts("write") == ["Aucun film pour cette sélection : essayez une autre période ou un autre genre."] and not shown


def test_an_open_view_takes_precedence_over_the_menu_page(monkeypatch):
    calls = []
    monkeypatch.setattr(pages, "st", FakeStreamlit())
    monkeypatch.setattr(pages.similar, "active", lambda kind: kind == "movie")
    monkeypatch.setattr(pages.people, "active", lambda kind: True)
    monkeypatch.setattr(pages.similar, "show", lambda kind, df: calls.append(("similar", kind)))
    monkeypatch.setattr(pages.people, "show", lambda kind, df: calls.append(("people", kind)))
    monkeypatch.setattr(pages, "home", lambda kind, df: calls.append(("home", kind.key)))
    pages.show(media.MOVIE, DF, "Accueil")        # « Titres similaires » ouvert : passe avant tout
    pages.show(media.SERIES, DF, "Accueil")       # vue « personne » ouverte : passe avant la page
    assert calls == [("similar", "movie"), ("people", "series")]
    monkeypatch.setattr(pages.people, "active", lambda kind: False)
    pages.show(media.SERIES, DF, "Accueil")
    assert calls[-1] == ("home", "series")


def test_genre_menus_show_french_names_but_keep_the_database_values(setup):
    make, _ = setup
    fake = make(genres=("", ""))
    pages.by_genre(media.MOVIE, DF)
    pick = fake.format_funcs["genre1_movie"]
    assert pick("Horror") == "Horreur" and pick("") == ""
    assert fake.format_funcs["genre2_movie"]("Science Fiction") == "Science-Fiction"
    fake = make(pill=None)
    pages.top10(media.MOVIE, DF)
    assert fake.format_funcs["movie_top_genre"]("Comedy") == "Comédie"
