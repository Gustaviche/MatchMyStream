"""Filtrage par genres, tri et pagination, communs aux films et aux séries."""
from __future__ import annotations

import pandas as pd
import streamlit as st

PAGE_SIZE = 10

# libellé -> (colonnes de tri, ordre croissant ?) ; la colonne du titre dépend du jeu de données
SORT_OPTIONS = ["Mieux notés", "Plus récents", "Plus anciens", "Plus populaires", "Titre (A → Z)"]


def sort_df(df: pd.DataFrame, sort_label: str, title_col: str) -> pd.DataFrame:
    """Trie un catalogue. Les égalités sont départagées par la note, puis la popularité."""
    specs = {
        "Mieux notés": (["averageRating", "popularity"], [False, False]),
        "Plus récents": (["startYear", "averageRating"], [False, False]),
        "Plus anciens": (["startYear", "averageRating"], [True, False]),
        "Plus populaires": (["popularity", "averageRating"], [False, False]),
        "Titre (A → Z)": ([title_col], [True]),
    }
    by, ascending = specs.get(sort_label, specs["Mieux notés"])
    return df.sort_values(by=by, ascending=ascending, kind="stable", na_position="last")


def filter_by_genres(df: pd.DataFrame, genres: list[str], genre_col: str) -> pd.DataFrame:
    """Garde les titres qui possèdent TOUS les genres demandés (correspondance exacte)."""
    tokens = df[genre_col].fillna("").str.split(", ")
    mask = pd.Series(True, index=df.index)
    for genre in genres:
        mask &= tokens.apply(lambda lst, g=genre: g in lst)
    return df[mask]


def show_paginated(results: list[dict], display_fn, state_key: str) -> None:
    """Affiche les résultats par pages de PAGE_SIZE avec un bouton « Afficher plus ».

    ``state_key`` doit changer quand la sélection change (genres, tri...) : la pagination
    repart alors de la première page.
    """
    if not results:
        st.write("Aucun titre ne correspond à cette sélection.")
        return
    count_key = f"shown_{state_key}"
    shown = st.session_state.get(count_key, PAGE_SIZE)
    st.caption(f"{len(results)} titre(s)")
    display_fn(results[:shown])
    if shown < len(results):
        if st.button(f"Afficher plus ({len(results) - shown} restants)", key=f"more_{state_key}"):
            st.session_state[count_key] = shown + PAGE_SIZE
            st.rerun()


# ---------------------------------------------------------------------------- « Titres similaires »
# L'état vit dans st.session_state["similar_<type>"] = (titre, année, page où il a été ouvert) :
# changer de page du menu (st.session_state["page"]) referme la vue.
def open_similar(kind: str, title: str, year) -> None:
    st.session_state.pop(f"person_{kind}", None)
    st.session_state[f"similar_{kind}"] = (title, int(year), st.session_state.get("page"))


def current_similar(kind: str) -> tuple[str, int] | None:
    state = st.session_state.get(f"similar_{kind}")
    if state and state[2] == st.session_state.get("page"):
        return state[0], state[1]
    st.session_state.pop(f"similar_{kind}", None)
    return None


def close_similar(kind: str) -> None:
    st.session_state.pop(f"similar_{kind}", None)


# ---------------------------------------------------------------------------- noms cliquables (acteurs, réalisateurs)
# L'état vit dans st.session_state["person_<type>"] = (nom, titre d'origine, année d'origine, page) ; comme pour
# « Titres similaires », changer de page du menu referme la vue.
MAX_NAMES_SHOWN = 12          # certaines séries ont plus de 50 acteurs : on propose les premiers (les mieux placés)
_NAMES_PER_ROW = 3


def split_names(cell) -> list[str]:
    """« A, B , C » -> ["A", "B", "C"] sans doublon, dans l'ordre (valeur manquante -> liste vide).

    Le catalogue répète parfois un acteur (« Christian Bale, Christian Bale ») : un doublon créerait deux boutons
    identiques, ce que Streamlit refuse.
    """
    if not isinstance(cell, str):
        return []
    seen, names = set(), []
    for name in (part.strip() for part in cell.split(",")):
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            names.append(name)
    return names


def open_person(kind: str, name: str, title: str, year) -> None:
    st.session_state.pop(f"similar_{kind}", None)
    st.session_state[f"person_{kind}"] = (name, title, int(year), st.session_state.get("page"))


def current_person(kind: str) -> tuple[str, str, int] | None:
    state = st.session_state.get(f"person_{kind}")
    if state and state[3] == st.session_state.get("page"):
        return state[0], state[1], state[2]
    st.session_state.pop(f"person_{kind}", None)
    return None


def close_person(kind: str) -> None:
    st.session_state.pop(f"person_{kind}", None)


def person_picker(kind: str, info: dict) -> None:
    """Menu « voir d'autres films de… » : un bouton par réalisateur (ou créateur) et par acteur du titre."""
    title, year = info.get("Titre"), info.get("Année de sortie")
    if not title or year in (None, ""):
        return
    groups = [("Créateur" if kind == "series" else "Réalisateur", split_names(info.get("Réalisateur"))),
              ("Acteurs", split_names(info.get("Acteurs"))[:MAX_NAMES_SHOWN])]
    groups = [(label, names) for label, names in groups if names]
    if not groups:
        return
    noun = "séries" if kind == "series" else "films"
    with st.popover(f"👤 Voir d'autres {noun} de…"):
        for label, names in groups:
            st.caption(label)
            for start in range(0, len(names), _NAMES_PER_ROW):
                row = names[start:start + _NAMES_PER_ROW]
                for name, column in zip(row, st.columns(_NAMES_PER_ROW)):
                    with column:
                        if st.button(name, key=f"person_{kind}_{title}_{year}_{label}_{name}"):
                            open_person(kind, name, title, year)
                            st.rerun()
