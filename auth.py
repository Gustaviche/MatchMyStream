"""Authentification Supabase Auth (GoTrue) par e-mail + mot de passe, via l'API REST."""
from __future__ import annotations

import requests

TIMEOUT = 20
MIN_PASSWORD_LENGTH = 8

_MESSAGES = {
    "invalid_credentials": "E-mail ou mot de passe incorrect.",
    "email_not_confirmed": "E-mail pas encore confirmé : cliquez sur le lien reçu par e-mail.",
    "user_already_exists": "Un compte existe déjà avec cet e-mail.",
    "weak_password": "Mot de passe trop faible : choisissez-en un plus long ou plus varié.",
    "over_email_send_rate_limit": "Trop d'e-mails envoyés pour le moment : réessayez dans quelques minutes.",
    "over_request_rate_limit": "Trop de tentatives : réessayez dans quelques minutes.",
    "email_address_invalid": "Adresse e-mail invalide.",
    "validation_failed": "Adresse e-mail ou mot de passe invalide.",
    "signup_disabled": "Les inscriptions sont désactivées.",
}


class AuthError(Exception):
    """Erreur d'authentification, avec un message prêt à afficher à l'utilisateur.

    status : code HTTP renvoyé par le service ; None si le service n'a pas pu être joint.
    """

    def __init__(self, message: str = "", status: int | None = None):
        super().__init__(message)
        self.status = status


def _post(url: str, key: str, path: str, payload: dict, session=None, params: dict | None = None,
          token: str | None = None) -> dict:
    headers = {"apikey": key, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        resp = (session or requests).post(f"{url.rstrip('/')}/auth/v1/{path}", json=payload, params=params,
                                          headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise AuthError("Impossible de joindre le service de comptes. Réessayez dans un instant.") from exc
    body = resp.json() if resp.content else {}
    if resp.status_code >= 400:
        code = body.get("error_code") or body.get("error") or ""
        raise AuthError(_MESSAGES.get(code) or body.get("msg") or body.get("message") or f"Erreur {resp.status_code}",
                        status=resp.status_code)
    return body


def _session_from(body: dict) -> dict:
    user = body.get("user") or {}
    return {
        "access_token": body["access_token"],
        "refresh_token": body["refresh_token"],
        "user_id": user.get("id"),
        "email": user.get("email"),
    }


def validate(email: str, password: str) -> None:
    if "@" not in email or "." not in email.split("@")[-1]:
        raise AuthError("Adresse e-mail invalide.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Le mot de passe doit faire au moins {MIN_PASSWORD_LENGTH} caractères.")


def sign_up(url: str, key: str, email: str, password: str, session=None) -> dict | None:
    """Crée un compte. Renvoie la session si la connexion est immédiate, None si l'e-mail doit être confirmé."""
    validate(email, password)
    body = _post(url, key, "signup", {"email": email.strip(), "password": password}, session)
    return _session_from(body) if body.get("access_token") else None


def sign_in(url: str, key: str, email: str, password: str, session=None) -> dict:
    body = _post(url, key, "token", {"email": email.strip(), "password": password}, session,
                 params={"grant_type": "password"})
    return _session_from(body)


def refresh(url: str, key: str, refresh_token: str, session=None) -> dict:
    body = _post(url, key, "token", {"refresh_token": refresh_token}, session, params={"grant_type": "refresh_token"})
    return _session_from(body)


def sign_out(url: str, key: str, access_token: str, session=None) -> None:
    try:
        _post(url, key, "logout", {}, session, token=access_token)
    except AuthError:
        pass  # la session locale est de toute façon supprimée
