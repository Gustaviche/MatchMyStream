"""Les pages du menu (Accueil, genres, Top 10, Ma liste, Pour vous), écrites une seule fois pour les films et les séries.

app.py affiche l'onglet Films avec `media.MOVIE` et l'onglet Séries avec `media.SERIES` : tout ce qui diffère
(colonnes, genres, vocabulaire) est dans media.py.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import browse
import people
import personalized
import ranking
import semantic
import similar
from media import Kind, genre_label


def show(kind: Kind, df: pd.DataFrame, selection: str) -> None:
    """Affiche la page `selection` du menu pour ce type de titres (une vue ouverte, comme « Titres similaires », passe avant)."""
    if similar.active(kind.key):
        similar.show(kind.key, df)
    elif people.active(kind.key):
        people.show(kind.key, df)
    elif selection == "Accueil":
        home(kind, df)
    elif selection == "Recommandation par genre":
        by_genre(kind, df)
    elif selection == "Top 10":
        top10(kind, df)
    elif selection == "Ma liste":
        st.title("Ma liste")
        kind.show_my_list(df)
    elif selection == "Pour vous":
        personalized.show_for_you(kind.key, df)


def home(kind: Kind, df: pd.DataFrame) -> None:
    st.title("Bienvenue sur MatchMyStream !")
    st.subheader("L'IA au service de vos soirées chill !")
    st.title("Recommandations")
    # Recherche par description : « un thriller psychologique qui se passe dans l'espace »
    query = st.text_input(kind.search_label, key=f"query_{kind.key}", placeholder=kind.placeholder)
    if not query:
        return
    results = kind.search_semantic(df, query)
    if results is not None:
        notice = semantic.criteria_notice()
        if notice:
            st.caption(notice)               # ex. « Critères pris en compte : en français · Comédie »
        browse.show_paginated(results, kind.display, f"search_{kind.key}|{query}")
        return
    # Modèle ou vecteurs absents : recherche par mots-clés, comme avant
    st.caption(semantic.fallback_notice())
    results = kind.recommend_keyword(df, query, n_neighbors=10, threshold_distance=0.9, stopwords=None)
    if results:
        kind.display(results)
    else:
        st.write(kind.msg_no_keyword_result)


def by_genre(kind: Kind, df: pd.DataFrame) -> None:
    st.title(kind.genre_title)
    # format_func : le menu affiche le nom français, mais la valeur choisie reste celle de la base (pour le filtre)
    label = lambda genre: genre_label(genre) if genre else ""    # noqa: E731
    genre_1 = st.selectbox("Sélectionner un genre :", ["", *kind.genres], format_func=label, key=f"genre1_{kind.key}")
    genre_2 = st.selectbox("Sélectionner un deuxième genre (optionnel) :", ["", *kind.genres], format_func=label,
                           key=f"genre2_{kind.key}")
    user_genres = [genre_1] + ([genre_2] if genre_2 else [])
    if "" in user_genres:
        st.write("Veuillez sélectionner au moins un genre pour voir les recommandations.")
        return
    sort_label = st.selectbox("Trier par :", browse.SORT_OPTIONS, key=f"{kind.key}_genre_sort")
    results = kind.by_genres(df, user_genres, sort_label)
    browse.show_paginated(results, kind.display, f"genre_{kind.key}|{'+'.join(user_genres)}|{sort_label}")


def top10(kind: Kind, df: pd.DataFrame) -> None:
    """Un genre (facultatif), une période et un critère : sans rien choisir, le Top 10 de tous les titres."""
    st.title(f"Top 10 des {kind.plural}")
    genre = st.pills("Genre (facultatif)", options=list(kind.genres), format_func=genre_label, key=f"{kind.key}_top_genre")
    col_period, col_criterion = st.columns(2)
    with col_period:
        period = st.selectbox("Période", ranking.period_options(df["start_year"]), key=f"{kind.key}_top_period")
    with col_criterion:
        criterion = st.radio("Classement", ranking.CRITERIA, horizontal=True, key=f"{kind.key}_top_criterion")

    results = kind.top(df, genre, period, criterion)
    if results:
        st.caption(ranking.describe(genre_label(genre) if genre else genre, period, criterion))
        kind.display(results)
    else:
        st.write(kind.msg_top_empty)
