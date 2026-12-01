"""Tests du filtrage / tri / pagination (hors-ligne, Streamlit simulé)."""
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


import browse  # noqa: E402
import media  # noqa: E402


class FakeStreamlit:
    def __init__(self, clicked=()):
        self.session_state, self.clicked, self.rerun_called, self.captions = {}, set(clicked), False, []

    def write(self, *_): pass
    def caption(self, text): self.captions.append(text)
    def button(self, label, key=None): return key in self.clicked
    def rerun(self): self.rerun_called = True


DF = pd.DataFrame({
    "name": ["B", "A", "C", "D"],
    "genres": ["Action & Adventure, Drame", "Action", "Drame", None],
    "startYear": [2010, 2020, 2020, 1999],
    "averageRating": [7.0, 8.0, 6.5, 9.0],
    "popularity": [10.0, 30.0, 20.0, 5.0],
})


def test_filter_by_genres_is_exact_and_requires_all():
    assert list(browse.filter_by_genres(DF, ["Action"], "genres").name) == ["A"]   # pas 'Action & Adventure'
    assert list(browse.filter_by_genres(DF, ["Drame"], "genres").name) == ["B", "C"]
    assert list(browse.filter_by_genres(DF, ["Action & Adventure", "Drame"], "genres").name) == ["B"]
    assert browse.filter_by_genres(DF, ["Western"], "genres").empty


def test_sort_df_options():
    names = lambda label: list(browse.sort_df(DF, label, "name").name)
    assert names("Plus récents") == ["A", "C", "B", "D"]        # 2020 (note 8 puis 6,5), 2010, 1999
    assert names("Plus anciens") == ["D", "B", "A", "C"]
    assert names("Mieux notés") == ["D", "A", "B", "C"]
    assert names("Plus populaires") == ["A", "C", "B", "D"]
    assert names("Titre (A → Z)") == ["A", "B", "C", "D"]
    assert names("inconnu") == names("Mieux notés")             # libellé inconnu -> tri par défaut


def test_show_paginated_first_page_then_more(monkeypatch):
    results = [{"Titre": f"T{i}"} for i in range(25)]
    shown = []

    fake = FakeStreamlit()
    monkeypatch.setattr(browse, "st", fake)
    browse.show_paginated(results, lambda page: shown.append(len(page)), "k")
    assert shown == [10] and not fake.rerun_called

    fake = FakeStreamlit(clicked={"more_k"})
    monkeypatch.setattr(browse, "st", fake)
    browse.show_paginated(results, lambda page: None, "k")
    assert fake.session_state["shown_k"] == 20 and fake.rerun_called

    fake = FakeStreamlit()
    fake.session_state["shown_k"] = 30                           # tout est déjà affiché : plus de bouton
    monkeypatch.setattr(browse, "st", fake)
    browse.show_paginated(results, lambda page: shown.append(len(page)), "k")
    assert shown[-1] == 25 and not fake.rerun_called


@pytest.mark.skipif(not (ROOT / "df_films.csv").exists(), reason="CSV absents")
def test_movies_and_series_by_genres_on_real_data():
    films = pd.read_csv(ROOT / "df_films.csv")
    res = media.MOVIE.by_genres(films, ["Action", "Comedy"], "Plus récents")
    assert len(res) > 10 and all({"Action", "Comedy"} <= set(r["Genres"].split(", ")) for r in res)
    years = [r["Année de sortie"] for r in res]
    assert years == sorted(years, reverse=True)
    top = media.MOVIE.top(films, "Drama", "Années 2010")
    assert len(top) == 10 and [r["Rang"] for r in top] == list(range(1, 11))
    assert all(2010 <= r["Année de sortie"] <= 2019 and "Drama" in r["Genres"].split(", ") for r in top)

    series = pd.read_csv(ROOT / "df_series.csv")
    res = media.SERIES.by_genres(series, ["Drame"], "Titre (A → Z)")
    assert len(res) > 10 and [r["Titre"] for r in res] == sorted(r["Titre"] for r in res)
    assert len(media.SERIES.top(series, "Crime")) == 10
