"""Accès aux données de l'app : Supabase en priorité, CSV locaux en secours.

Les DataFrames renvoyés ont exactement les noms de colonnes de la base (title, start_year, genres, actors, imdb_rating,
imdb_votes, poster_url, trailer_url...). Seuls les CSV de secours gardent les anciens noms (title_y, startYear, cast...) :
ils sont renommés à la lecture, voir CSV_COLUMNS.
media.py est le seul endroit qui connaît les colonnes propres à chaque type (une « fiche d'identité » par type).
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from supabase_rest import SupabaseREST

ROOT = Path(__file__).resolve().parent

# ancien nom (CSV de secours) -> nom dans la base. Les colonnes absentes de ce tableau gardent leur nom.
CSV_COLUMNS = {
    "title_y": "title",
    "genres_x": "genres",
    "startYear": "start_year",
    "endYear": "end_year",
    "runtimeMinutes": "runtime_minutes",
    "cast": "actors",
    "averageRating": "imdb_rating",
    "numVotes": "imdb_votes",
    "poster_path": "poster_url",
    "key": "trailer_url",
    "text_concat": "search_text",
    "name": "title",                              # séries
    "country_names": "countries",
    "runtimes": "episode_runtimes",
    "actor_popularity": "average_popularity_cast",
}
# Colonnes lues dans la base. Liste explicite : « * » ramènerait aussi la colonne embedding
# (384 nombres par ligne), inutile pour l'affichage et très lourde.
_CATALOG_COLUMNS = {
    "movies": "id,tmdb_id,imdb_id,title,start_year,release_date,director,actors,overview,genres,runtime_minutes,"
              "imdb_rating,imdb_votes,original_language,average_popularity_cast,average_popularity_director,popularity,"
              "poster_url,trailer_url,search_text",
    "series": "id,tmdb_id,imdb_id,title,start_year,end_year,in_production,creators,actors,overview,genres,"
              "countries,episode_runtimes,average_popularity_cast,number_of_seasons,number_of_episodes,imdb_rating,"
              "imdb_votes,popularity,poster_url,trailer_url,search_text,lemmatized_text",
}
# colonnes texte qui ne doivent jamais être nulles (le TF-IDF plante sur None)
_TEXT_COLUMNS = ("search_text", "lemmatized_text")


def credentials() -> tuple[str | None, str | None]:
    """URL + clé publishable : st.secrets d'abord, variables d'environnement ensuite."""
    try:
        return st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_ANON_KEY"]
    except Exception:  # pas de secrets.toml, ou clé absente
        return os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_ANON_KEY")


# Les fonctions en cache reçoivent la liste des colonnes / la table de renommage en argument : Streamlit ne clé son cache
# que sur le code de la fonction et ses arguments, pas sur les constantes du module. Sans cela, après un renommage de
# colonnes, une appli déjà démarrée garderait en cache (une heure, ou jusqu'au redémarrage pour les CSV) un catalogue
# aux anciens noms et planterait (KeyError) alors que le code est à jour.
@st.cache_data(ttl=3600, show_spinner="Chargement du catalogue…")
def _fetch(table: str, columns: str) -> pd.DataFrame:
    url, key = credentials()
    rows = SupabaseREST(url, key).select_all(table, columns=columns)
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError(f"La table {table} est vide.")
    for col in _TEXT_COLUMNS:
        if col in df.columns:
            df[col] = df[col].fillna("")
    return clean_names(df)


_NAME_COLUMNS = ("director", "creators", "actors")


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


def rename_csv_columns(df: pd.DataFrame, mapping: dict[str, str] | None = None) -> pd.DataFrame:
    """Donne aux colonnes d'un CSV de secours les noms de la base."""
    return df.rename(columns=CSV_COLUMNS if mapping is None else mapping)


@st.cache_data(show_spinner=False)
def _read_csv(name: str, renames: tuple[tuple[str, str], ...]) -> pd.DataFrame:
    return clean_names(rename_csv_columns(pd.read_csv(ROOT / name), dict(renames)))


def _load(table: str, csv_name: str) -> pd.DataFrame:
    url, key = credentials()
    if url and key:
        try:
            return _fetch(table, _CATALOG_COLUMNS[table])
        except Exception as exc:  # base injoignable, table vide...
            st.warning(f"Base de données indisponible ({exc}). Données locales (CSV) utilisées.")
    return _read_csv(csv_name, tuple(CSV_COLUMNS.items()))


def load_movies() -> pd.DataFrame:
    return _load("movies", "df_films.csv")


def load_series() -> pd.DataFrame:
    return _load("series", "df_series.csv")
