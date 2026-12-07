"""Vue « films d'une personne » : les autres titres d'un acteur, d'un réalisateur ou d'un créateur de série.

On y arrive depuis le menu « Voir d'autres films de… » de chaque fiche (browse.person_picker). Les noms viennent des
colonnes réalisateur / acteurs du catalogue ; la correspondance est exacte (au prénom et au nom près, sans tenir
compte des majuscules).
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import browse
import media


def active(kind: str) -> bool:
    return browse.current_person(kind) is not None


def _has_name(column: pd.Series, name: str) -> pd.Series:
    wanted = name.casefold()
    return column.apply(lambda cell: any(n.casefold() == wanted for n in browse.split_names(cell)))


def credits(df: pd.DataFrame, name: str, *, director_col: str, cast_col: str, director_label: str,
            title_col: str, year_col: str = "start_year", exclude: tuple[str, int] | None = None) -> pd.DataFrame:
    """Titres du catalogue où la personne figure, avec une colonne « _role » (« Réalisateur », « Acteur »…).

    `exclude` = (titre, année) du titre d'où l'on vient : on cherche « les autres ».
    """
    directed = _has_name(df[director_col], name)
    acted = _has_name(df[cast_col], name)
    found = df[directed | acted].copy()
    found["_role"] = [
        f"{director_label} et acteur" if d and a else director_label if d else "Acteur"
        for d, a in zip(directed[directed | acted], acted[directed | acted])
    ]
    if exclude is not None:
        title, year = exclude
        found = found[~((found[title_col] == title) & (found[year_col] == year))]
    return found


def summary(roles: list[str], noun: str) -> str:
    """« 3 autres films dans le catalogue » (accord au pluriel)."""
    plural = "s" if len(roles) > 1 else ""
    return f"{len(roles)} autre{plural} {noun}{plural} dans le catalogue"


def show(kind: str, df: pd.DataFrame) -> None:
    target = browse.current_person(kind)
    if target is None:
        return
    name, origin_title, origin_year = target
    spec = media.KINDS[kind]
    if st.button("← Retour", key=f"person_back_{kind}"):
        browse.close_person(kind)
        st.rerun()
    st.title(name)
    found = credits(df, name, director_col=spec.director_col, cast_col="actors", director_label=spec.creator_label,
                    title_col=spec.title_col, exclude=(origin_title, origin_year))
    if found.empty:
        st.write(f"Aucun autre titre de {name} dans le catalogue (en dehors de « {origin_title} »).")
        return
    st.caption(f"{summary(list(found['_role']), spec.noun)}, en dehors de « {origin_title} ».")
    sort_label = st.selectbox("Trier par :", browse.SORT_OPTIONS, key=f"person_sort_{kind}")
    ordered = browse.sort_df(found, sort_label, spec.title_col)
    results = [{**spec.info(row), "Rôle": row["_role"]} for _, row in ordered.iterrows()]
    browse.show_paginated(results, spec.display, f"person_{kind}|{name}|{sort_label}")
