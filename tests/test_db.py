"""db.py : les DataFrames ont les noms de colonnes de la base, y compris quand on retombe sur les CSV de secours."""
import pandas as pd

import db


def test_old_csv_columns_are_renamed_to_the_database_names():
    csv = pd.DataFrame({"title_y": ["Heat"], "genres_x": ["Crime"], "startYear": [1995], "cast": ["Al Pacino"],
                        "averageRating": [8.3], "numVotes": [700000], "poster_path": ["p"], "key": ["k"],
                        "runtimeMinutes": [170], "director": ["Michael Mann"], "popularity": [30.0], "text_concat": ["t"]})
    renamed = db.rename_csv_columns(csv)
    assert list(renamed.columns) == ["title", "genres", "start_year", "actors", "imdb_rating", "imdb_votes", "poster_url",
                                     "trailer_url", "runtime_minutes", "director", "popularity", "search_text"]
    assert renamed.loc[0, "title"] == "Heat" and renamed.loc[0, "imdb_votes"] == 700000


def test_series_csv_columns_get_the_same_names_as_the_films():
    csv = pd.DataFrame({"name": ["Dark"], "startYear": [2017], "endYear": [2020], "cast": ["Louis Hofmann"],
                        "country_names": ["Allemagne"], "runtimes": ["60"], "actor_popularity": [2.0]})
    assert list(db.rename_csv_columns(csv).columns) == ["title", "start_year", "end_year", "actors", "countries",
                                                        "episode_runtimes", "average_popularity_cast"]


def test_already_renamed_columns_are_left_alone():
    df = pd.DataFrame({"title": ["Heat"], "start_year": [1995]})
    assert list(db.rename_csv_columns(df).columns) == ["title", "start_year"]


def test_duplicate_names_are_removed_from_the_actors_column():
    cleaned = db.clean_names(pd.DataFrame({"actors": ["X, Y, X, Z"], "director": ["A, A"]}))
    assert list(cleaned["actors"]) == ["X, Y, Z"] and list(cleaned["director"]) == ["A"]
