"""« Titres similaires » : voisins par vecteurs, repli TF-IDF, navigation (hors-ligne)."""
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import browse  # noqa: E402
import semantic  # noqa: E402
import similar  # noqa: E402


class FakeAPI:
    rows, error, calls = [], None, []

    def __init__(self, url, key):
        pass

    def rpc(self, function, payload=None):
        FakeAPI.calls.append((function, payload))
        if FakeAPI.error:
            raise FakeAPI.error
        return FakeAPI.rows


@pytest.fixture
def api(monkeypatch):
    FakeAPI.rows, FakeAPI.error, FakeAPI.calls = [], None, []
    semantic.st.session_state.clear()
    monkeypatch.setattr(semantic, "SupabaseREST", FakeAPI)
    monkeypatch.setattr(semantic.db, "credentials", lambda: ("https://x.supabase.co", "sb_publishable_k"))
    return FakeAPI


# ------------------------------------------------------------------ semantic.similar
def test_similar_movies_calls_sql_without_needing_the_model(api, monkeypatch):
    monkeypatch.setattr(semantic, "model_installed", lambda: False)            # modèle absent : sans importance
    api.rows = [{"title": "Dune", "start_year": 1984, "similarity": 0.9}]
    assert semantic.similar("movie", "Dune : Deuxième partie", 2024.0, 5) == [("Dune", 1984, 0.9)]
    assert api.calls == [("similar_movies", {"p_title": "Dune : Deuxième partie", "p_year": 2024, "match_count": 5})]


def test_similar_series_uses_title_field_and_param(api):
    api.rows = [{"title": "Dark", "start_year": 2017, "similarity": 0.8}]
    assert semantic.similar("series", "Dark", 2017) == [("Dark", 2017, 0.8)]
    assert api.calls[0][0] == "similar_series" and api.calls[0][1]["p_title"] == "Dark"


def test_similar_is_none_without_vector_or_database(api, monkeypatch):
    assert semantic.similar("movie", "Inconnu", 2000) is None                  # liste vide = pas de vecteur
    assert "vecteur" in semantic.st.session_state["semantic_reason"]
    monkeypatch.setattr(semantic.db, "credentials", lambda: (None, None))
    assert semantic.similar("movie", "Autre", 2001) is None


# ------------------------------------------------------------------ browse : navigation
@pytest.fixture
def nav(monkeypatch):
    fake = types.SimpleNamespace(session_state={})
    monkeypatch.setattr(browse, "st", fake)
    return fake


def test_similar_view_closes_when_the_page_changes(nav):
    nav.session_state["page"] = "Accueil"
    browse.open_similar("movie", "Heat", 1995.0)
    assert browse.current_similar("movie") == ("Heat", 1995) and browse.current_similar("series") is None
    nav.session_state["page"] = "Top 10"                                       # autre page du menu
    assert browse.current_similar("movie") is None
    nav.session_state["page"] = "Accueil"
    assert browse.current_similar("movie") is None                             # et ne revient pas toute seule


def test_close_similar(nav):
    nav.session_state["page"] = "Top 10"
    browse.open_similar("series", "Dark", 2017)
    browse.close_similar("series")
    assert browse.current_similar("series") is None


# ------------------------------------------------------------------ similar.py
FILMS = pd.DataFrame({
    "title": ["Dune", "Dune : Deuxième partie", "Heat", "Alien"], "start_year": [1984, 2024, 1995, 1979],
    "genres": ["SF"] * 4, "director": ["a"] * 4, "actors": ["b"] * 4, "imdb_rating": [6.5, 8.5, 8.3, 8.5],
    "popularity": [1.0] * 4, "poster_url": ["p"] * 4, "overview": ["o"] * 4, "trailer_url": ["k"] * 4})


def test_neighbours_use_vectors_when_available(monkeypatch):
    monkeypatch.setattr(semantic, "similar", lambda kind, t, y, n=30: [("Dune", 1984, 0.9), ("Alien", 1979, 0.8)])
    infos, method = similar.neighbours("movie", FILMS, "Dune : Deuxième partie", 2024)
    assert method == "synopsis" and [i["Titre"] for i in infos] == ["Dune", "Alien"]


class FakeEngine:
    def __init__(self):
        self.df = FILMS

    def recommend(self, liked, n):
        assert liked == [("Dune : Deuxième partie", 2024)]
        return [{"index": 2, "score": 1.0, "reason": "x"}, {"index": 3, "score": 0.9, "reason": "x"}]


@pytest.mark.parametrize("matches", [None, [("Titre absent du catalogue chargé", 2001, 0.9)]])
def test_neighbours_fall_back_to_tfidf(monkeypatch, matches):
    monkeypatch.setattr(semantic, "similar", lambda kind, t, y, n=30: matches)
    monkeypatch.setattr(similar.personalized, "engine_for", lambda kind, df: FakeEngine())
    infos, method = similar.neighbours("movie", FILMS, "Dune : Deuxième partie", 2024)
    assert method == "mots-clés" and [i["Titre"] for i in infos] == ["Heat", "Alien"]


class FakeSt:
    def __init__(self, back=False):
        self.back, self.out, self.session_state = back, [], {"page": "Accueil"}

    def button(self, label, key=None):
        return self.back

    def title(self, t):
        self.out.append(("title", t))

    def subheader(self, t):
        self.out.append(("subheader", t))

    def caption(self, t):
        self.out.append(("caption", t))

    def rerun(self):
        self.out.append(("rerun",))


def test_show_displays_header_results_and_back_button(monkeypatch):
    fake = FakeSt()
    for module in (similar, browse):
        monkeypatch.setattr(module, "st", fake)
    monkeypatch.setattr(semantic, "similar", lambda kind, t, y, n=30: [("Dune", 1984, 0.9)])
    shown = []
    monkeypatch.setattr(browse, "show_paginated", lambda results, fn, key: shown.append((len(results), key)))
    browse.open_similar("movie", "Dune : Deuxième partie", 2024)
    assert similar.active("movie")
    similar.show("movie", FILMS)
    assert ("subheader", "à « Dune : Deuxième partie » (2024)") in fake.out
    assert shown == [(1, "similar_movie|Dune : Deuxième partie|2024")]

    fake.back = True                                                           # clic sur « Retour »
    similar.show("movie", FILMS)
    assert not similar.active("movie") and ("rerun",) in fake.out
