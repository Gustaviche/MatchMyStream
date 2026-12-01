"""Client minimal pour l'API REST (PostgREST) de Supabase, basé sur ``requests``.

Utilisé par l'app Streamlit (lecture avec la clé publishable/anon) et par les scripts
d'import / de synchronisation (écriture avec la clé service_role). Aucune dépendance
en plus de ``requests``.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import requests

PAGE_SIZE = 1000  # limite par défaut de PostgREST


class SupabaseError(RuntimeError):
    """Erreur renvoyée par l'API Supabase (``status`` = code HTTP, s'il y en a un)."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def load_env(path: str | os.PathLike = ".env") -> None:
    """Charge un fichier .env (KEY=VALUE) dans os.environ sans écraser l'existant."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


class SupabaseREST:
    def __init__(self, url: str, key: str, session: requests.Session | None = None, timeout: int = 30,
                 access_token: str | None = None):
        """``access_token`` : JWT d'un utilisateur connecté (la RLS s'applique alors à son compte)."""
        if not url or not key:
            raise SupabaseError("URL ou clé Supabase manquante.")
        self.base = url.rstrip("/") + "/rest/v1"
        self.session = session or requests.Session()
        self.timeout = timeout
        self.headers = {"apikey": key, "Content-Type": "application/json"}
        if access_token:
            self.headers["Authorization"] = f"Bearer {access_token}"
        elif key.startswith("eyJ"):  # ancienne clé JWT (anon / service_role)
            self.headers["Authorization"] = f"Bearer {key}"

    # -- bas niveau -------------------------------------------------------------------
    def _request(self, method: str, table: str, *, params=None, json=None, headers=None, retries: int = 4):
        url = f"{self.base}/{table}"
        merged = {**self.headers, **(headers or {})}
        for attempt in range(retries):
            resp = self.session.request(method, url, params=params, json=json, headers=merged, timeout=self.timeout)
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code >= 400:
                raise SupabaseError(f"{method} {table} -> {resp.status_code}: {resp.text[:300]}", resp.status_code)
            return resp
        raise SupabaseError(f"{method} {table}: échec après {retries} tentatives")

    # -- lecture ----------------------------------------------------------------------
    def select(self, table: str, **params) -> list[dict]:
        """GET simple. Ex: select('movies', select='id,title', order='id.desc', limit=1)."""
        return self._request("GET", table, params=params).json()

    def select_all(self, table: str, columns: str = "*", order: str = "id") -> list[dict]:
        """Lit toute la table en paginant par PAGE_SIZE."""
        rows: list[dict] = []
        offset = 0
        while True:
            page = self.select(table, select=columns, order=order, limit=PAGE_SIZE, offset=offset)
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += PAGE_SIZE

    def count(self, table: str) -> int:
        resp = self._request("HEAD", table, params={"select": "id"}, headers={"Prefer": "count=exact"})
        # Content-Range: 0-0/3782  ou  */0
        return int(resp.headers["Content-Range"].split("/")[-1])

    # -- écriture (clé service_role) --------------------------------------------------
    def insert(self, table: str, rows: list[dict], batch_size: int = 200) -> int:
        for i in range(0, len(rows), batch_size):
            self._request("POST", table, json=rows[i:i + batch_size], headers={"Prefer": "return=minimal"})
        return len(rows)

    def upsert(self, table: str, rows: list[dict], on_conflict: str, batch_size: int = 200) -> int:
        for i in range(0, len(rows), batch_size):
            self._request(
                "POST", table, params={"on_conflict": on_conflict}, json=rows[i:i + batch_size],
                headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
            )
        return len(rows)

    def update(self, table: str, values: dict, **filters: str) -> None:
        """Modifie les lignes qui correspondent. Ex: update('movies', {'embedding': '[...]'}, id='eq.12')."""
        if not filters:
            raise SupabaseError("update() exige au moins un filtre.")
        self._request("PATCH", table, params=filters, json=values, headers={"Prefer": "return=minimal"})

    def rpc(self, function: str, payload: dict | None = None):
        """Appelle une fonction SQL (POST /rpc/<fonction>) et renvoie son résultat JSON."""
        return self._request("POST", f"rpc/{function}", json=payload or {}).json()

    def delete_all(self, table: str) -> None:
        self._request("DELETE", table, params={"id": "gte.0"}, headers={"Prefer": "return=minimal"})

    def delete(self, table: str, **filters: str) -> None:
        """Supprime les lignes qui correspondent. Ex: delete('user_list', kind='eq.movie', title='eq.Dune')."""
        if not filters:
            raise SupabaseError("delete() exige au moins un filtre.")
        self._request("DELETE", table, params=filters, headers={"Prefer": "return=minimal"})


def from_env(key_var: str) -> SupabaseREST:
    """Crée un client depuis SUPABASE_URL et la variable ``key_var`` (après lecture de .env)."""
    load_env()
    url, key = os.environ.get("SUPABASE_URL"), os.environ.get(key_var)
    if not url or not key:
        raise SystemExit(f"Variables manquantes : SUPABASE_URL et {key_var} (voir .env.example).")
    return SupabaseREST(url, key)
