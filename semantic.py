"""Recherche sémantique : « un thriller psychologique dans l'espace » -> les titres dont la description s'en approche.

La requête est transformée en vecteur par le modèle (chargé une seule fois), puis comparée dans Supabase
(pgvector, fonctions match_movies / match_series) aux vecteurs calculés par scripts/embed_catalog.py.
Les critères nets de la phrase (« français », « comédie », « années 80 »…, voir query_filters.py) sont appliqués
par la base AVANT le classement : on classe parmi les titres qui les respectent.
Si le modèle (sentence-transformers, ou sa version allégée ONNX) ou les vecteurs manquent, search() renvoie None
et l'app retombe sur la recherche par mots-clés.
"""
from __future__ import annotations

import json

import streamlit as st

import db
import embeddings
import query_filters
from supabase_rest import SupabaseREST

N_RESULTS = 30
_FUNCTIONS = {"movie": ("match_movies", "title"), "series": ("match_series", "title")}
# voisins d'un titre : (fonction SQL, nom du paramètre « titre », champ « titre » du résultat)
_SIMILAR = {"movie": ("similar_movies", "p_title", "title"), "series": ("similar_series", "p_title", "title")}


class Unavailable(RuntimeError):
    """La recherche sémantique ne peut pas répondre (modèle absent, vecteurs non calculés, base injoignable)."""


def model_installed() -> bool:
    """Un moteur d'encodage est-il installé ? (sentence-transformers, ou onnxruntime + tokenizers : voir embeddings.py)"""
    return embeddings.backend() is not None


@st.cache_resource(show_spinner="Chargement du modèle de recherche (une seule fois)…")
def _model():
    return embeddings.load_query_model()


def encode_query(query: str) -> list[float]:
    return embeddings.encode(_model(), [query], embeddings.QUERY_PREFIX)[0]


@st.cache_data(ttl=3600, show_spinner=False)
def _search(kind: str, query: str, n: int, criteria_json: str) -> tuple[list[tuple[str, int, float]], bool]:
    """(résultats, critères abandonnés ?), mis en cache par requête : les relances de la page ne recalculent rien.

    criteria_json : paramètres de filtre des fonctions SQL ("{}" = aucun). Si aucun titre ne les respecte tous,
    on relance sans eux (le deuxième élément vaut alors True) plutôt que d'afficher une page vide.
    Les échecs lèvent Unavailable : Streamlit ne met pas en cache une exception.
    """
    url, key = db.credentials()
    if not (url and key):
        raise Unavailable("base de données non configurée")
    if not model_installed():
        raise Unavailable("aucun moteur de recherche par description installé (sentence-transformers, ou onnxruntime + tokenizers)")
    function, title_field = _FUNCTIONS[kind]
    criteria = json.loads(criteria_json)
    try:
        client = SupabaseREST(url, key)
        payload = {"query_embedding": embeddings.vector_literal(encode_query(query)), "match_count": n}
        rows = client.rpc(function, {**payload, **criteria})
        relaxed = False
        if not rows and criteria:
            rows = client.rpc(function, payload)
            relaxed = True
    except Exception as exc:  # noqa: BLE001 - réseau, téléchargement du modèle, fonction absente...
        raise Unavailable(str(exc)) from exc
    if not rows:
        raise Unavailable("les vecteurs du catalogue ne sont pas encore calculés (scripts/embed_catalog.py)")
    return [(r[title_field], int(r["start_year"]), float(r["similarity"])) for r in rows], relaxed


def search(kind: str, query: str, n: int = N_RESULTS) -> list[tuple[str, int, float]] | None:
    """[(titre, année, similarité)] du plus proche au moins proche, ou None si la recherche n'est pas disponible.

    Les critères reconnus dans la phrase sont mémorisés pour criteria_notice().
    """
    query = " ".join(query.split())
    st.session_state["semantic_criteria"] = {}
    if not query:
        return []
    filters = query_filters.parse(query, kind)
    try:
        matches, relaxed = _search(kind, query, n, json.dumps(filters.payload(kind), sort_keys=True))
    except Unavailable as exc:
        st.session_state["semantic_reason"] = str(exc)
        return None
    st.session_state["semantic_criteria"] = {"labels": filters.describe(), "relaxed": relaxed}
    return matches


def criteria_notice() -> str:
    """Phrase qui dit à la personne quels critères de sa phrase ont été appliqués (vide s'il n'y en a pas)."""
    info = st.session_state.get("semantic_criteria") or {}
    labels = info.get("labels")
    if not labels:
        return ""
    if info.get("relaxed"):
        return (f"Aucun titre ne respecte tous ces critères ({labels}) : voici les plus proches par le sens, "
                "sans les critères.")
    return f"Critères pris en compte : {labels}."


@st.cache_data(ttl=3600, show_spinner=False)
def _similar(kind: str, title: str, year: int, n: int) -> list[tuple[str, int, float]]:
    url, key = db.credentials()
    if not (url and key):
        raise Unavailable("base de données non configurée")
    function, title_param, title_field = _SIMILAR[kind]
    try:
        rows = SupabaseREST(url, key).rpc(function, {title_param: title, "p_year": int(year), "match_count": n})
    except Exception as exc:  # noqa: BLE001
        raise Unavailable(str(exc)) from exc
    if not rows:
        raise Unavailable("ce titre n'a pas encore de vecteur (scripts/embed_catalog.py)")
    return [(r[title_field], int(r["start_year"]), float(r["similarity"])) for r in rows]


def similar(kind: str, title: str, year, n: int = N_RESULTS) -> list[tuple[str, int, float]] | None:
    """Titres les plus proches d'un film / d'une série (d'après leurs vecteurs), ou None si indisponible.

    Demande seulement la base : le modèle n'est pas nécessaire (le vecteur du titre est déjà stocké).
    """
    try:
        return _similar(kind, title, int(year), n)
    except Unavailable as exc:
        st.session_state["semantic_reason"] = str(exc)
        return None


def fallback_notice() -> str:
    """Phrase affichée quand l'app retombe sur les mots-clés, avec la raison (utile pour dépanner)."""
    reason = " ".join(str(st.session_state.get("semantic_reason", "")).split())[:240]
    base = "Recherche par mots-clés : la recherche par description n'est pas disponible"
    return f"{base} ({reason})." if reason else f"{base}."


def pick(df, matches, title_col: str, year_col: str = "start_year") -> list:
    """Lignes du catalogue correspondant aux résultats, dans l'ordre de similarité (titres inconnus ignorés)."""
    index = {(title, int(year)): i for i, (title, year) in enumerate(zip(df[title_col], df[year_col]))}
    return [df.iloc[index[(title, year)]] for title, year, _ in matches if (title, year) in index]
