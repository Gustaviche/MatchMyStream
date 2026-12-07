#!/usr/bin/env python3
"""Importe df_films.csv et df_series.csv dans Supabase (une seule fois).

Usage :
    python scripts/migrate_csv_to_supabase.py --dry-run          # contrôle sans rien écrire
    python scripts/migrate_csv_to_supabase.py                    # import (tables vides requises)
    python scripts/migrate_csv_to_supabase.py --replace          # vide les tables puis réimporte
    python scripts/migrate_csv_to_supabase.py --export-csv out/  # CSV propres pour l'import du dashboard

Variables (fichier .env) : SUPABASE_URL, SUPABASE_SERVICE_KEY.
Transformations : colonnes renommées pour le schéma, affiches TMDB 'original' -> 'w500'
(images beaucoup plus légères), 'indisponible' -> NULL pour les bandes-annonces.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from supabase_rest import from_env  # noqa: E402


def _shrink_poster(url):
    return url.replace("/t/p/original/", "/t/p/w500/") if isinstance(url, str) else None


def _clean_trailer(url):
    return url if isinstance(url, str) and url.startswith("http") else None


def prepare_movies(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "title": df["title_y"],
        "start_year": df["startYear"],
        "director": df["director"],
        "actors": df["cast"],
        "overview": df["overview"],
        "genres": df["genres_x"],
        "runtime_minutes": df["runtimeMinutes"],
        "imdb_rating": df["averageRating"],
        "imdb_votes": df["numVotes"],
        "original_language": df["original_language"],
        "average_popularity_cast": df["average_popularity_cast"],
        "average_popularity_director": df["average_popularity_director"],
        "popularity": df["popularity"],
        "poster_url": df["poster_path"].map(_shrink_poster),
        "trailer_url": df["key"].map(_clean_trailer),
        "search_text": df["text_concat"],
    })


def prepare_series(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "tmdb_id": df["id"],
        "title": df["name"],
        "start_year": df["startYear"],
        "end_year": df["endYear"],
        "in_production": df["in_production"],
        "creators": df["creators"],
        "actors": df["cast"],
        "overview": df["overview"],
        "genres": df["genres"],
        "countries": df["country_names"],
        "episode_runtimes": df["runtimes"],
        "average_popularity_cast": df["actor_popularity"],
        "number_of_seasons": df["number_of_seasons"],
        "number_of_episodes": df["number_of_episodes"],
        "imdb_rating": df["averageRating"],
        "imdb_votes": df["numVotes"],
        "popularity": df["popularity"],
        "poster_url": df["poster_path"].map(_shrink_poster),
        "trailer_url": df["key"].map(_clean_trailer),
        "search_text": df["text_concat"],
        "lemmatized_text": df["lemmatized_text"],
    })


def to_records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> liste de dicts JSON-compatibles (NaN -> null, types numpy -> natifs)."""
    return json.loads(df.to_json(orient="records", force_ascii=False))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--films", default=str(ROOT / "df_films.csv"))
    ap.add_argument("--series", default=str(ROOT / "df_series.csv"))
    ap.add_argument("--replace", action="store_true", help="vide les tables avant l'import")
    ap.add_argument("--dry-run", action="store_true", help="n'écrit rien, affiche un résumé")
    ap.add_argument("--export-csv", metavar="DIR", help="écrit movies.csv / series.csv prêts pour le dashboard")
    args = ap.parse_args()

    movies = prepare_movies(pd.read_csv(args.films))
    series = prepare_series(pd.read_csv(args.series))
    print(f"films : {len(movies)} lignes | séries : {len(series)} lignes")

    if args.export_csv:
        out = Path(args.export_csv)
        out.mkdir(parents=True, exist_ok=True)
        movies.to_csv(out / "movies.csv", index=False)
        series.to_csv(out / "series.csv", index=False)
        print(f"CSV écrits dans {out}/ (import : Table Editor > Import data from CSV)")
        return
    if args.dry_run:
        print(movies.head(2).T.to_string(max_colwidth=60))
        return

    db = from_env("SUPABASE_SERVICE_KEY")
    for table, df in (("movies", movies), ("series", series)):
        n = db.count(table)
        if n and not args.replace:
            sys.exit(f"La table {table} contient déjà {n} lignes. Relancez avec --replace pour la réimporter.")
        if n:
            db.delete_all(table)
    print(f"movies : {db.insert('movies', to_records(movies))} lignes insérées")
    print(f"series : {db.upsert('series', to_records(series), on_conflict='tmdb_id')} lignes insérées")


if __name__ == "__main__":
    main()
