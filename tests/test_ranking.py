"""Classements « Top 10 » : période, note pondérée par les votes, genre exact (hors-ligne)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import media  # noqa: E402
import ranking  # noqa: E402

TODAY = 2026


def catalogue():
    """Petit catalogue de séries : 'Obscure' a la meilleure note brute mais très peu de votes."""
    rows = [
        ("Obscure", 9.5, 120, 5.0, 2024, "Drame"),
        ("Solide", 8.8, 15000, 40.0, 2023, "Drame, Crime"),
        ("Correct", 7.5, 8000, 90.0, 2015, "Crime"),
        ("Vieux", 8.6, 12000, 10.0, 1995, "Drame"),
        ("Récent", 8.0, 9000, 60.0, 2026, "Comédie"),
        ("Action & Adventure Show", 7.0, 5000, 20.0, 2012, "Action & Adventure"),
    ]
    return pd.DataFrame(rows, columns=["title", "imdb_rating", "imdb_votes", "popularity", "start_year", "genres"])


def titles(df):
    return list(df["title"])


def test_the_weighted_rating_demotes_titles_with_few_votes():
    df = catalogue()
    assert df.sort_values("imdb_rating", ascending=False).iloc[0]["title"] == "Obscure"   # note brute : piège
    best = ranking.top(df, genre_col="genres", today_year=TODAY)
    assert titles(best)[0] == "Solide" and titles(best).index("Obscure") > 1


def test_weighted_rating_is_computed_on_the_whole_catalogue_not_the_slice():
    df = catalogue()
    full = ranking.weighted_rating(df)
    sliced = ranking.top(df, genre_col="genres", genre="Crime", today_year=TODAY)
    assert titles(sliced) == ["Solide", "Correct"]
    assert full[df["title"] == "Solide"].iloc[0] > full[df["title"] == "Correct"].iloc[0]


def test_without_votes_it_falls_back_to_the_raw_rating():
    df = catalogue().drop(columns="imdb_votes")
    assert titles(ranking.top(df, genre_col="genres", today_year=TODAY))[0] == "Obscure"
    df["imdb_votes"] = None
    assert titles(ranking.top(df, genre_col="genres", today_year=TODAY))[0] == "Obscure"


def test_popular_criterion_sorts_by_popularity():
    top = ranking.top(catalogue(), genre_col="genres", criterion=ranking.POPULAR, n=3, today_year=TODAY)
    assert titles(top) == ["Correct", "Récent", "Solide"]


def test_genre_is_an_exact_match():
    df = catalogue()
    assert titles(ranking.top(df, genre_col="genres", genre="Action")) == []                    # pas « Action & Adventure »
    assert titles(ranking.top(df, genre_col="genres", genre="Action & Adventure")) == ["Action & Adventure Show"]
    assert set(titles(ranking.top(df, genre_col="genres", genre="Drame"))) == {"Obscure", "Solide", "Vieux"}


@pytest.mark.parametrize("period, expected", [
    (ranking.ALL_PERIODS, (None, None)),
    (ranking.THIS_YEAR, (2026, 2026)),
    (ranking.LAST_YEARS, (2024, 2026)),
    ("Années 1990", (1990, 1999)),
    ("Années 2020", (2020, 2029)),
])
def test_year_range(period, expected):
    assert ranking.year_range(period, TODAY) == expected


def test_periods_filter_the_ranking():
    df = catalogue()
    assert titles(ranking.top(df, genre_col="genres", period=ranking.THIS_YEAR, today_year=TODAY)) == ["Récent"]
    # « Obscure » reste devant « Récent » : tirée vers la moyenne, elle est encore au-dessus d'une note de 8,0
    assert titles(ranking.top(df, genre_col="genres", period=ranking.LAST_YEARS, today_year=TODAY)) == ["Obscure", "Récent"]
    assert titles(ranking.top(df, genre_col="genres", period="Années 1990", today_year=TODAY)) == ["Vieux"]


def test_period_options_only_offer_decades_with_enough_titles():
    years = pd.Series([1995] * 3 + [2012] * 10 + [2021] * 12 + [None])
    assert ranking.period_options(years) == [ranking.ALL_PERIODS, ranking.THIS_YEAR, ranking.LAST_YEARS,
                                             "Années 2020", "Années 2010"]


def test_top_is_limited_to_ten_and_ranked_from_one():
    df = pd.DataFrame({"title": [f"S{i}" for i in range(25)], "imdb_rating": [7 + i / 100 for i in range(25)],
                       "imdb_votes": 5000, "popularity": 1.0, "start_year": 2020, "genres": "Drame"})
    assert len(ranking.top(df, genre_col="genres")) == ranking.TOP_N
    infos = media.SERIES.top(df.assign(creators="c", actors="a", poster_url="p", overview="o", trailer_url="k"))
    assert [i["Rang"] for i in infos] == list(range(1, 11)) and infos[0]["Titre"] == "S24"
    assert infos[0]["Votes"] == 5000


def test_movies_use_their_own_column_names():
    df = pd.DataFrame({"title": ["Heat", "Alien"], "genres": ["Crime, Thriller", "Horror"], "start_year": [1995, 1979],
                       "imdb_rating": [8.3, 8.5], "imdb_votes": [700000, 900000], "popularity": [30.0, 40.0],
                       "director": "d", "actors": "c", "poster_url": "p", "overview": "o", "trailer_url": "k"})
    infos = media.MOVIE.top(df, "Crime")
    assert [i["Titre"] for i in infos] == ["Heat"] and infos[0]["Rang"] == 1
    assert [i["Titre"] for i in media.MOVIE.top(df, None, "Années 1970")] == ["Alien"]


def test_rank_line_and_description():
    line = ranking.rank_line({"Rang": 3, "Note moyenne": 8.34, "Votes": 1234567})
    assert line == "🏆 n°3 · ⭐ 8.3/10 · 1 234 567 votes"
    assert ranking.rank_line({"Rang": 1, "Note moyenne": float("nan"), "Votes": None}) == "🏆 n°1"
    assert ranking.describe("Comedy", "Années 1990", ranking.BEST) == \
        "Les mieux notés · Comedy · années 1990 — la note tient compte du nombre de votes"
    assert ranking.describe(None, ranking.ALL_PERIODS, ranking.POPULAR) == "Les plus populaires"
