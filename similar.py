"""Vue « Titres similaires » : les plus proches voisins d'un film ou d'une série.

Méthode principale : proximité des synopsis (vecteurs stockés dans Supabase, aucun modèle à charger).
Repli : le moteur TF-IDF de « Pour vous », quand le titre n'a pas encore de vecteur ou que la base est injoignable.
"""
from __future__ import annotations

import streamlit as st

import browse
import media
import personalized
import semantic


def active(kind: str) -> bool:
    return browse.current_similar(kind) is not None


def neighbours(kind: str, df, title: str, year: int) -> tuple[list[dict], str]:
    """(fiches, méthode utilisée) : « synopsis » (vecteurs) ou « mots-clés » (repli TF-IDF)."""
    spec = media.KINDS[kind]
    matches = semantic.similar(kind, title, year)
    if matches:
        rows = semantic.pick(df, matches, spec.title_col)
        if rows:
            return [spec.info(row) for row in rows], "synopsis"
    engine = personalized.engine_for(kind, df)
    recommendations = engine.recommend([(title, year)], n=semantic.N_RESULTS)
    return [spec.info(engine.df.iloc[r["index"]]) for r in recommendations], "mots-clés"


def show(kind: str, df) -> None:
    target = browse.current_similar(kind)
    if target is None:
        return
    title, year = target
    spec = media.KINDS[kind]
    if st.button("← Retour", key=f"similar_back_{kind}"):
        browse.close_similar(kind)
        st.rerun()
    st.title("Titres similaires")
    st.subheader(f"à « {title} » ({year})")
    results, method = neighbours(kind, df, title, year)
    st.caption("Classés par proximité de synopsis." if method == "synopsis"
               else "Classés par proximité de mots-clés (les vecteurs de ce titre ne sont pas encore calculés).")
    browse.show_paginated(results, spec.display, f"similar_{kind}|{title}|{year}")
