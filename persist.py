"""Connexion persistante : le jeton de renouvellement Supabase est gardé dans un cookie du navigateur.

Lecture  : st.context.cookies (côté serveur, au début de la session) -> aucune dépendance supplémentaire.
Écriture : un minuscule script JavaScript (composant sans hauteur) écrit le cookie dans la page.
Le cookie ne contient que le refresh token (jamais le mot de passe) ; il est renouvelé à chaque restauration
(Supabase fait tourner les jetons) et supprimé à la déconnexion.

Les écritures sont mises en attente dans st.session_state puis envoyées par flush(), appelé en haut et
en bas de app.py : ainsi un st.rerun() juste après la connexion ne perd pas l'écriture du cookie.
"""
from __future__ import annotations

import json
import re

import streamlit as st

import auth
import db

COOKIE = "mms_refresh"
MAX_AGE = 30 * 24 * 3600                  # 30 jours
_PENDING = "persist_pending"              # ("set", jeton) ou ("clear", None)
_TRIED = "persist_restore_tried"          # une seule tentative de restauration par session
_TOKEN = re.compile(r"^[A-Za-z0-9._~+/=-]{8,512}$")


# ---------------------------------------------------------------------------- lecture
def _cookies() -> dict:
    """Cookies envoyés par le navigateur à l'ouverture de la session (vide si Streamlit trop ancien)."""
    context = getattr(st, "context", None)
    try:
        return dict(getattr(context, "cookies", None) or {})
    except Exception:  # noqa: BLE001 - une lecture de cookies ne doit jamais faire planter l'app
        return {}


def saved_token() -> str | None:
    token = _cookies().get(COOKIE)
    return token if token and _TOKEN.match(token) else None


# ---------------------------------------------------------------------------- écriture (mise en attente)
def remember(session: dict | None) -> None:
    """Demande l'écriture du cookie avec le jeton de cette session."""
    token = (session or {}).get("refresh_token")
    if token and _TOKEN.match(token):
        st.session_state[_PENDING] = ("set", token)


def forget() -> None:
    """Demande la suppression du cookie."""
    st.session_state[_PENDING] = ("clear", None)


def cookie_script(op: tuple[str, str | None]) -> str:
    """JavaScript qui écrit ou supprime le cookie sur la page parente (Secure seulement en https)."""
    kind, token = op
    if kind == "set":
        value, max_age = token, MAX_AGE
    else:
        value, max_age = "", 0
    attrs = f"{COOKIE}={value}; path=/; max-age={max_age}; SameSite=Lax"
    return ("<script>const p = window.parent; "
            f"p.document.cookie = {json.dumps(attrs)} + (p.location.protocol === 'https:' ? '; Secure' : '');"
            "</script>")


def _emit(html: str) -> None:
    import streamlit.components.v1 as components
    components.html(html, height=0)


def flush() -> None:
    """Envoie au navigateur l'écriture de cookie en attente (sans effet s'il n'y en a pas)."""
    op = st.session_state.pop(_PENDING, None)
    if op:
        _emit(cookie_script(op))


# ---------------------------------------------------------------------------- restauration
def restore() -> dict | None:
    """Au début d'une session : renvoie la session retrouvée grâce au cookie, sinon None.

    Une seule tentative par session. Cookie refusé par Supabase (expiré, révoqué) -> il est supprimé ;
    service injoignable -> on le garde pour la prochaine ouverture.
    """
    if st.session_state.get(_TRIED):
        return None
    st.session_state[_TRIED] = True
    token = saved_token()
    url, key = db.credentials()
    if not (token and url and key):
        return None
    try:
        return auth.refresh(url, key, token)
    except auth.AuthError as exc:
        if exc.status is not None and exc.status < 500 and exc.status != 429:
            forget()
        return None
