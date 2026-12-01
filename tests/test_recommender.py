"""Tests du moteur de recommandation personnalisée (hors-ligne)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from recommender import Recommender  # noqa: E402

DF = pd.DataFrame({
    "title": ["Space Wars 1", "Space Wars 2", "Space Wars 3", "Love in Paris", "Romance de Noël", "Robot Dreams",
              "Dinosaures du Jurassique"],
    "text": ["guerre galaxie vaisseau empire rebelles", "guerre galaxie vaisseau empire retour",
             "guerre galaxie vaisseau empire fin", "amour paris couple romance printemps",
             "amour noël couple romance famille", "robots intelligence artificielle futur vaisseau",
             "dinosaures parc île scientifiques"],
    "genres": ["Science Fiction, Adventure", "Science Fiction, Adventure", "Science Fiction, Adventure",
               "Romance, Comedy", "Romance, Comedy", "Science Fiction, Animation", "Adventure, Science Fiction"],
    "startYear": [1977, 1980, 1983, 2010, 2012, 2019, 1993],
    "averageRating": [8.0, 7.5, 7.0, 6.5, 6.8, 7.9, 7.6],
    "popularity": [90.0, 70.0, 60.0, 20.0, 15.0, 40.0, 80.0],
})


@pytest.fixture(scope="module")
def engine():
    return Recommender(DF, "title", "text", "genres", year_col="startYear")


def test_liked_titles_are_never_recommended_and_reason_is_a_liked_title(engine):
    recs = engine.recommend(["Space Wars 1"], n=4)
    titles = [engine.titles[r["index"]] for r in recs]
    assert "Space Wars 1" not in titles
    assert all(r["reason"] == "Space Wars 1" for r in recs)


def test_closest_titles_come_first(engine):
    top = [engine.titles[r["index"]] for r in engine.recommend(["Space Wars 1"], n=3)]
    assert top[0] == "Space Wars 2" and "Love in Paris" not in top
    romance = [engine.titles[r["index"]] for r in engine.recommend(["Love in Paris"], n=1)]
    assert romance == ["Romance de Noël"]


def test_mixed_tastes_use_the_closest_liked_title_as_reason(engine):
    recs = engine.recommend(["Space Wars 1", "Love in Paris"], n=6)
    by_title = {engine.titles[r["index"]]: r["reason"] for r in recs}
    assert by_title["Romance de Noël"] == "Love in Paris"
    assert by_title["Space Wars 2"] == "Space Wars 1"


def test_edge_cases(engine):
    assert engine.recommend([]) == []
    assert engine.recommend(["Titre inconnu"]) == []
    recs = engine.recommend(["Space Wars 1", "Space Wars 1", "Titre inconnu"], n=100)
    indexes = [r["index"] for r in recs]
    assert len(indexes) == len(set(indexes)) == len(DF) - 1       # pas de doublon, jamais le titre aimé


@pytest.mark.skipif(not (ROOT / "df_films.csv").exists(), reason="CSV absents")
def test_real_catalogue_franchise_and_speed():
    films = pd.read_csv(ROOT / "df_films.csv")
    engine = Recommender(films, "title_y", "text_concat", "genres_x")
    top = [engine.titles[r["index"]] for r in engine.recommend(["Jurassic Park"], n=5)]
    assert "Jurassic World" in top and "Le monde perdu : Jurassic Park" in top
    anim = [engine.titles[r["index"]] for r in engine.recommend(["Toy Story"], n=3)]
    assert sum(t.startswith("Toy Story") for t in anim) >= 2


def test_titles_can_be_given_as_name_year_pairs():
    homonyms = pd.concat([DF, DF.iloc[[0]].assign(startYear=2000)], ignore_index=True)   # deux "Space Wars 1"
    engine = Recommender(homonyms, "title", "text", "genres", year_col="startYear")
    assert engine.index_of(("Space Wars 1", 1977)) == 0 and engine.index_of(("Space Wars 1", 2000)) == len(DF)
    assert engine.index_of("Space Wars 1") == 0 and engine.index_of(("Space Wars 1", 1999)) is None
    recs = engine.recommend([("Space Wars 1", 2000)], n=3)
    assert len(DF) not in [r["index"] for r in recs]                                       # le titre aimé est exclu
    assert engine.recommend([("Space Wars 1", 1999)]) == []
