"""« Ma liste » : en mémoire pour un visiteur, sauvegardée dans Supabase pour un utilisateur connecté.

Un titre est identifié par (titre, année) : deux films homonymes (Evil Dead 1981 / 2013) restent distincts.
L'état vit dans st.session_state :
    mylist_movie / mylist_series : listes de (titre, année)
    auth                         : session de l'utilisateur connecté (ou None)
"""
from __future__ import annotations

import streamlit as st

import auth
import db
import persist
from supabase_rest import SupabaseError, SupabaseREST

KINDS = ("movie", "series")
TABLE = "user_list"
_CONFLICT = "user_id,kind,title,start_year"


def _key(kind: str) -> str:
    return f"mylist_{kind}"


def _entries(kind: str) -> list[tuple[str, int]]:
    return st.session_state.setdefault(_key(kind), [])


def user() -> dict | None:
    return st.session_state.get("auth")


def init() -> None:
    """À appeler au début de chaque exécution du script."""
    st.session_state.setdefault("auth", None)
    for kind in KINDS:
        _entries(kind)
    if user() is None:                              # F5 / nouvel onglet : retrouve la connexion via le cookie
        session = persist.restore()
        if session:
            log_in(session, remember=True)
    _sync_after_login()


# ---------------------------------------------------------------------------- lecture / écriture locale
def items(kind: str) -> list[tuple[str, int]]:
    return list(_entries(kind))


def contains(kind: str, title: str, year) -> bool:
    return (title, int(year)) in _entries(kind)


def add(kind: str, title: str, year) -> None:
    entry = (title, int(year))
    if entry in _entries(kind):
        return
    _entries(kind).append(entry)
    _remote(lambda api, uid: api.upsert(TABLE, [_row(uid, kind, entry)], on_conflict=_CONFLICT))


def remove(kind: str, title: str, year) -> None:
    entry = (title, int(year))
    if entry not in _entries(kind):
        return
    _entries(kind).remove(entry)
    _remote(lambda api, uid: api.delete(TABLE, kind=f"eq.{kind}", title=f"eq.{title}", start_year=f"eq.{entry[1]}"))


def toggle(kind: str, title: str, year) -> bool:
    """Ajoute le titre s'il n'y est pas, le retire sinon. Renvoie True s'il vient d'être ajouté."""
    if contains(kind, title, year):
        remove(kind, title, year)
        return False
    add(kind, title, year)
    return True


# ---------------------------------------------------------------------------- compte
def log_in(session: dict, remember: bool = False) -> None:
    """Enregistre la session ; remember=True la garde dans un cookie pour les prochaines visites."""
    st.session_state["auth"] = session
    st.session_state["auth_remember"] = remember
    if remember:
        persist.remember(session)
    _sync_after_login()


def log_out() -> None:
    session = user()
    url, key = db.credentials()
    if session and url and key:
        auth.sign_out(url, key, session["access_token"])
    st.session_state["auth"] = None
    st.session_state["auth_remember"] = False
    st.session_state["mylist_synced_for"] = None
    persist.forget()
    for kind in KINDS:
        st.session_state[_key(kind)] = []          # poste partagé : on n'y laisse pas la liste
    for seed_key in ("film_seeds", "serie_seeds"):
        st.session_state.pop(seed_key, None)


# ---------------------------------------------------------------------------- Supabase
def _row(user_id: str, kind: str, entry: tuple[str, int]) -> dict:
    return {"user_id": user_id, "kind": kind, "title": entry[0], "start_year": entry[1]}


def _refresh_session() -> bool:
    session = user()
    url, key = db.credentials()
    try:
        st.session_state["auth"] = auth.refresh(url, key, session["refresh_token"])
        if st.session_state.get("auth_remember"):   # le jeton a tourné : le cookie doit suivre
            persist.remember(st.session_state["auth"])
        return True
    except auth.AuthError:
        st.session_state["auth"] = None
        persist.forget()
        st.warning("Votre session a expiré : reconnectez-vous (menu « Mon compte »).")
        return False


def _remote(operation):
    """Exécute operation(api, user_id) avec le jeton de l'utilisateur. Renvoie (réussi, résultat).

    Sans compte connecté, ne fait rien : (False, None). Un jeton expiré est renouvelé une fois.
    """
    session = user()
    url, key = db.credentials()
    if not session or not (url and key):
        return False, None
    for attempt in (1, 2):
        api = SupabaseREST(url, key, access_token=session["access_token"])
        try:
            return True, operation(api, session["user_id"])
        except SupabaseError as exc:
            if exc.status == 401 and attempt == 1 and _refresh_session():
                session = user()
                continue
            if user():
                st.warning("Votre liste n'a pas pu être sauvegardée pour le moment ; "
                           "elle reste disponible pendant cette session.")
            return False, None
    return False, None


def _sync_after_login() -> None:
    """Après connexion : fusionne la liste du visiteur avec celle du compte (union), puis sauvegarde."""
    session = user()
    if not session or st.session_state.get("mylist_synced_for") == session["user_id"]:
        return
    ok, rows = _remote(lambda api, uid: api.select(TABLE, select="kind,title,start_year", order="added_at"))
    if not ok:
        return                                      # nouvel essai à la prochaine exécution
    for kind in KINDS:
        remote = [(r["title"], r["start_year"]) for r in rows if r["kind"] == kind]
        local_only = [e for e in _entries(kind) if e not in remote]
        if local_only:
            _remote(lambda api, uid, k=kind, new=local_only: api.upsert(
                TABLE, [_row(uid, k, e) for e in new], on_conflict=_CONFLICT))
        st.session_state[_key(kind)] = remote + local_only
    st.session_state["mylist_synced_for"] = session["user_id"]
