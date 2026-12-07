"""Le code de l'appli et des scripts ne doit citer que des colonnes qui existent dans le schéma des migrations."""
import re
from pathlib import Path

import db
import sync_tmdb

ROOT = Path(__file__).resolve().parent.parent


def schema() -> dict[str, set[str]]:
    """Colonnes de chaque table après avoir rejoué les migrations (création, ajouts, renommages), dans l'ordre."""
    tables: dict[str, set[str]] = {}
    for migration in sorted((ROOT / "supabase" / "migrations").glob("*.sql")):
        sql = migration.read_text(encoding="utf-8")
        for table, block in re.findall(r"create table if not exists public\.(\w+) \((.*?)\n\);", sql, re.S):
            tables.setdefault(table, set()).update(re.findall(r"^\s+([a-z_]+)\s", block, re.M))
        for table, column in re.findall(r"alter table public\.(\w+) add column (?:if not exists )?(\w+)", sql):
            tables.setdefault(table, set()).add(column)
        for table, old, new in re.findall(r"alter table public\.(\w+) rename column (\w+) to (\w+);", sql):
            tables[table].remove(old)
            tables[table].add(new)
    return tables


def test_the_catalogue_columns_read_by_the_app_exist():
    tables = schema()
    for table, columns in (("movies", db._CATALOG_COLUMNS["movies"]), ("series", db._CATALOG_COLUMNS["series"])):
        missing = set(columns.split(",")) - tables[table]
        assert not missing, (table, missing)


def test_the_rows_written_by_the_tmdb_sync_only_use_existing_columns():
    tables = schema()
    movie = sync_tmdb.build_movie_row(
        {"id": 1, "title": "T", "overview": "O", "poster_path": "/p.jpg", "release_date": "2020-01-01",
         "genres": [{"id": 1, "name": "G"}], "credits": {"cast": [], "crew": []}}, {}, (7.0, 100))
    series = sync_tmdb.build_series_row(
        {"id": 1, "name": "S", "overview": "O", "poster_path": "/p.jpg", "first_air_date": "2020-01-01",
         "genres": [{"id": 1, "name": "G"}], "credits": {"cast": []}}, (7.0, 100))
    assert set(movie) <= tables["movies"] and set(series) <= tables["series"], (
        set(movie) - tables["movies"], set(series) - tables["series"])


def test_the_two_tables_use_the_same_names_for_the_same_things():
    tables = schema()
    shared = {"title", "start_year", "imdb_rating", "imdb_votes", "search_text", "average_popularity_cast",
              "popularity", "poster_url", "trailer_url", "genres", "actors", "overview", "tmdb_id", "imdb_id"}
    assert shared <= tables["movies"] and shared <= tables["series"]
