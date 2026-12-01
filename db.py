"""Accès aux données de l'app : Supabase en priorité, CSV locaux en secours.

Les DataFrames renvoyés gardent volontairement les anciens noms de colonnes
(title_y, genres_x, startYear, cast, averageRating, poster_path, key...), qui sont aussi ceux des CSV de secours.
media.py est le seul endroit qui les connaît (une « fiche d'identité » par type) : renommer proprement les
colonnes ne demanderait plus de toucher que db.py et media.py.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from supabase_rest import SupabaseREST

ROOT = Path(__file__).resolve().parent

# nouveau nom (base) -> ancien nom (CSV / code existant)
_MOVIE_COLUMNS = {
    "title": "title_y",
    "start_year": "startYear",
    "genres": "genres_x",
    "actors": "cast",
    "runtime_minutes": "runtimeMinutes",
    "rating": "averageRating",
    "votes": "numVotes",
    "poster_url": "poster_path",
    "trailer_url": "key",
}
_SERIES_COLUMNS = {
    "start_year": "startYear",
    "end_year": "endYear",
    "actors": "cast",
    "rating": "averageRating",
    "votes": "numVotes",
    "poster_url": "poster_path",
    "trailer_url": "key",
}
# Colonnes lues dans la base. Liste explicite : « * » ramènerait aussi la colonne embedding
# (384 nombres par ligne), inutile pour l'affichage et très lourde.
_CATALOG_COLUMNS = {
    "movies": "id,tmdb_id,imdb_id,title,start_year,release_date,director,actors,overview,genres,runtime_minutes,"
              "rating,votes,original_language,average_popularity_cast,average_popularity_director,popularity,"
              "poster_url,trailer_url,text_concat",
    "series": "id,tmdb_id,imdb_id,name,start_year,end_year,in_production,creators,actors,overview,genres,"
              "country_names,runtimes,actor_popularity,number_of_seasons,number_of_episodes,rating,votes,popularity,"
              "poster_url,trailer_url,text_concat,lemmatized_text",
}
# colonnes texte qui ne doivent jamais être nulles (le TF-IDF plante sur None)
_TEXT_COLUMNS = ("text_concat", "lemmatized_text")


def credentials() -> tuple[str | None, str | None]:
    """URL + clé publishable : st.secrets d'abord, variables d'environnement ensuite."""
    try:
        return st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_ANON_KEY"]
    except Exception:  # pas de secrets.toml, ou clé absente
        return os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_ANON_KEY")


@st.cache_data(ttl=3600, show_spinner="Chargement du catalogue…")
def _fetch(table: str) -> pd.DataFrame:
    url, key = credentials()
    rows = SupabaseREST(url, key).select_all(table, columns=_CATALOG_COLUMNS[table])
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError(f"La table {table} est vide.")
    rename = _MOVIE_COLUMNS if table == "movies" else _SERIES_COLUMNS
    df = df.rename(columns=rename)
    for col in _TEXT_COLUMNS:
        if col in df.columns:
            df[col] = df[col].fillna("")
    return clean_names(df)


_NAME_COLUMNS = ("director", "creators", "cast")


def clean_names(df: pd.DataFrame) -> pd.DataFrame:
    """Retire les noms répétés dans les listes de réalisateurs / acteurs (« A, A, B » -> « A, B »)."""
    def dedupe(cell):
        if not isinstance(cell, str):
            return cell
        seen, names = set(), []
        for name in (part.strip() for part in cell.split(",")):
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                names.append(name)
        return ", ".join(names)

    for col in _NAME_COLUMNS:
        if col in df.columns:
            df[col] = df[col].map(dedupe)
    return df


@st.cache_data(show_spinner=False)
def _read_csv(name: str) -> pd.DataFrame:
    return clean_names(pd.read_csv(ROOT / name))


def _load(table: str, csv_name: str) -> pd.DataFrame:
    url, key = credentials()
    if url and key:
        try:
            return _fetch(table)
        except Exception as exc:  # base injoignable, table vide...
            st.warning(f"Base de données indisponible ({exc}). Données locales (CSV) utilisées.")
    return _read_csv(csv_name)


def load_movies() -> pd.DataFrame:
    return _load("movies", "df_films.csv")


def load_series() -> pd.DataFrame:
    return _load("series", "df_series.csv")
