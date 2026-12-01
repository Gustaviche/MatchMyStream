"""Tests des comptes et de « Ma liste » (hors-ligne : Streamlit et Supabase simulés)."""
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


import auth  # noqa: E402
import mylist  # noqa: E402
import persist  # noqa: E402
from supabase_rest import SupabaseError, SupabaseREST  # noqa: E402


# ------------------------------------------------------------------ faux réseau
class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body
        self.content = b"x" if body is not None else b""

    def json(self):
        return self._body


class FakeHTTP:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return self.responses.pop(0)

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


TOKENS = {"access_token": "AT", "refresh_token": "refresh-token-01", "user": {"id": "u1", "email": "a@b.fr"}}


# ------------------------------------------------------------------ auth.py
def test_sign_in_success_and_failure():
    http = FakeHTTP(Resp(200, TOKENS), Resp(400, {"error_code": "invalid_credentials", "msg": "Invalid login credentials"}))
    s = auth.sign_in("https://x.supabase.co", "sb_publishable_k", " a@b.fr ", "motdepasse", session=http)
    assert s == {"access_token": "AT", "refresh_token": "refresh-token-01", "user_id": "u1", "email": "a@b.fr"}
    url, kw = http.calls[0]
    assert url == "https://x.supabase.co/auth/v1/token" and kw["params"] == {"grant_type": "password"}
    assert kw["json"]["email"] == "a@b.fr" and kw["headers"]["apikey"] == "sb_publishable_k"
    with pytest.raises(auth.AuthError, match="incorrect"):
        auth.sign_in("https://x.supabase.co", "k", "a@b.fr", "mauvais", session=http)


def test_sign_up_validation_and_email_confirmation():
    http = FakeHTTP(Resp(200, {"id": "u1", "email": "a@b.fr"}), Resp(200, TOKENS))
    with pytest.raises(auth.AuthError, match="invalide"):
        auth.sign_up("https://x.supabase.co", "k", "pas-un-mail", "motdepasse", session=http)
    with pytest.raises(auth.AuthError, match="au moins"):
        auth.sign_up("https://x.supabase.co", "k", "a@b.fr", "court", session=http)
    assert http.calls == []                                   # rien n'est envoyé si la saisie est invalide
    assert auth.sign_up("https://x.supabase.co", "k", "a@b.fr", "motdepasse", session=http) is None   # à confirmer
    assert auth.sign_up("https://x.supabase.co", "k", "a@b.fr", "motdepasse", session=http)["user_id"] == "u1"


def test_network_error_is_reported_in_french():
    import requests

    class Down:
        def post(self, *a, **k):
            raise requests.ConnectionError("boom")

    with pytest.raises(auth.AuthError, match="Impossible de joindre"):
        auth.sign_in("https://x.supabase.co", "k", "a@b.fr", "motdepasse", session=Down())


# ------------------------------------------------------------------ SupabaseREST (jeton utilisateur, suppression)
def test_rest_client_uses_user_token_and_delete_needs_a_filter():
    http = FakeHTTP(Resp(200, []))
    api = SupabaseREST("https://x.supabase.co", "sb_publishable_k", session=http, access_token="USER_JWT")
    api.delete("user_list", kind="eq.movie", title="eq.Dune")
    method, url, kw = http.calls[0]
    assert method == "DELETE" and kw["params"] == {"kind": "eq.movie", "title": "eq.Dune"}
    assert kw["headers"]["Authorization"] == "Bearer USER_JWT" and kw["headers"]["apikey"] == "sb_publishable_k"
    with pytest.raises(SupabaseError):
        api.delete("user_list")


# ------------------------------------------------------------------ mylist.py
class FakeStreamlit:
    def __init__(self):
        self.session_state, self.warnings = {}, []

    def warning(self, msg):
        self.warnings.append(msg)


class Backend:
    """Faux Supabase : lignes par utilisateur, jetons valides, journal des appels."""

    def __init__(self):
        self.rows = {"u1": []}
        self.valid = {"AT"}
        self.fail = False
        self.log = []

    def api(self, url, key, access_token=None, **_):
        backend = self

        class API:
            def _check(self):
                if backend.fail:
                    raise SupabaseError("500", 500)
                if access_token not in backend.valid:
                    raise SupabaseError("401 JWT expired", 401)

            def select(self, table, **params):
                self._check()
                return list(backend.rows["u1"])

            def upsert(self, table, rows, on_conflict):
                self._check()
                for r in rows:
                    entry = {k: r[k] for k in ("kind", "title", "start_year")}
                    if entry not in backend.rows["u1"]:
                        backend.rows["u1"].append(entry)
                backend.log.append(("upsert", len(rows)))

            def delete(self, table, **filters):
                self._check()
                backend.rows["u1"] = [r for r in backend.rows["u1"] if not (
                    f"eq.{r['kind']}" == filters["kind"] and f"eq.{r['title']}" == filters["title"]
                    and f"eq.{r['start_year']}" == filters["start_year"])]
                backend.log.append(("delete", filters["title"]))

        return API()


@pytest.fixture
def raw_env(monkeypatch):
    """Faux Streamlit + faux Supabase, sans appeler mylist.init() (pour tester le démarrage de session)."""
    fake, backend = FakeStreamlit(), Backend()
    monkeypatch.setattr(mylist, "st", fake)
    monkeypatch.setattr(persist, "st", fake)
    monkeypatch.setattr(mylist.db, "credentials", lambda: ("https://x.supabase.co", "sb_publishable_k"))
    monkeypatch.setattr(mylist, "SupabaseREST", backend.api)
    monkeypatch.setattr(mylist.auth, "sign_out", lambda *a, **k: None)
    return fake, backend


@pytest.fixture
def env(raw_env):
    mylist.init()
    return raw_env


SESSION = {"access_token": "AT", "refresh_token": "refresh-token-01", "user_id": "u1", "email": "a@b.fr"}


def test_guest_list_stays_in_session_and_homonyms_are_distinct(env):
    fake, backend = env
    assert mylist.toggle("movie", "Evil Dead", 1981) is True
    assert mylist.toggle("movie", "Evil Dead", 2013) is True          # homonyme : deux entrées
    assert mylist.items("movie") == [("Evil Dead", 1981), ("Evil Dead", 2013)]
    assert mylist.toggle("movie", "Evil Dead", 1981) is False         # un second clic retire la bonne entrée
    assert mylist.items("movie") == [("Evil Dead", 2013)] and mylist.contains("movie", "Evil Dead", 2013.0)
    assert backend.log == []                                          # visiteur : aucun appel réseau


def test_login_merges_guest_list_with_account_list(env):
    fake, backend = env
    backend.rows["u1"] = [{"kind": "movie", "title": "Dune", "start_year": 2021}]
    mylist.add("movie", "Alien", 1979)                                # ajouté avant la connexion
    mylist.log_in(SESSION)
    assert mylist.items("movie") == [("Dune", 2021), ("Alien", 1979)]
    assert {"kind": "movie", "title": "Alien", "start_year": 1979} in backend.rows["u1"]   # envoyé au compte
    mylist.init()                                                     # pas de nouvelle synchro inutile
    assert backend.log.count(("upsert", 1)) == 1


def test_logged_in_changes_are_saved_and_logout_clears_everything(env):
    fake, backend = env
    mylist.log_in(SESSION)
    mylist.add("series", "Dark", 2017)
    assert backend.rows["u1"] == [{"kind": "series", "title": "Dark", "start_year": 2017}]
    mylist.remove("series", "Dark", 2017)
    assert backend.rows["u1"] == []
    mylist.add("series", "Dark", 2017)
    mylist.log_out()
    assert mylist.user() is None and mylist.items("series") == []
    assert backend.rows["u1"] != []                                   # le compte garde sa liste


def test_expired_token_is_refreshed_once(env, monkeypatch):
    fake, backend = env
    mylist.log_in(SESSION)
    backend.valid = {"AT2"}                                           # l'ancien jeton a expiré
    monkeypatch.setattr(mylist.auth, "refresh",
                        lambda url, key, rt: {**SESSION, "access_token": "AT2"})
    mylist.add("movie", "Heat", 1995)
    assert mylist.user()["access_token"] == "AT2" and fake.warnings == []
    assert {"kind": "movie", "title": "Heat", "start_year": 1995} in backend.rows["u1"]


def test_failed_save_keeps_the_local_list_and_warns(env):
    fake, backend = env
    mylist.log_in(SESSION)
    backend.fail = True
    mylist.add("movie", "Heat", 1995)
    assert mylist.contains("movie", "Heat", 1995) and len(fake.warnings) == 1


# ------------------------------------------------------------------ persist.py : connexion qui survit au rechargement
class Browser:
    """Faux navigateur : cookies envoyés à l'ouverture de la session, et scripts reçus par flush()."""

    def __init__(self, fake, monkeypatch, cookies=None):
        fake.context = types.SimpleNamespace(cookies=cookies or {})
        self.scripts = []
        monkeypatch.setattr(persist, "_emit", self.scripts.append)


def test_remembered_login_writes_the_cookie_once(env, monkeypatch):
    fake, backend = env
    browser = Browser(fake, monkeypatch)
    mylist.log_in(SESSION, remember=True)
    persist.flush()
    assert len(browser.scripts) == 1
    script = browser.scripts[0]
    assert "mms_refresh=refresh-token-01; path=/; max-age=2592000; SameSite=Lax" in script and "Secure" in script
    persist.flush()
    assert len(browser.scripts) == 1                                  # déjà envoyé : rien de plus


def test_login_without_remember_writes_no_cookie(env, monkeypatch):
    fake, backend = env
    browser = Browser(fake, monkeypatch)
    mylist.log_in(SESSION, remember=False)
    persist.flush()
    assert browser.scripts == []


def test_reload_restores_the_session_and_rotates_the_cookie(raw_env, monkeypatch):
    fake, backend = raw_env
    backend.rows["u1"] = [{"kind": "movie", "title": "Dune", "start_year": 2021}]
    browser = Browser(fake, monkeypatch, cookies={"mms_refresh": "refresh-old-01"})
    calls = []
    monkeypatch.setattr(mylist.auth, "refresh",
                        lambda url, key, rt: calls.append(rt) or {**SESSION, "refresh_token": "refresh-new-01"})
    mylist.init()
    assert calls == ["refresh-old-01"] and mylist.user()["email"] == "a@b.fr"
    assert mylist.items("movie") == [("Dune", 2021)]                  # la liste du compte est rechargée
    persist.flush()
    assert "mms_refresh=refresh-new-01;" in browser.scripts[0]                # Supabase a fait tourner le jeton
    mylist.init()                                                     # exécutions suivantes : pas de nouvel appel
    assert calls == ["refresh-old-01"]


def test_refused_cookie_is_deleted_and_not_retried(raw_env, monkeypatch):
    fake, backend = raw_env
    browser = Browser(fake, monkeypatch, cookies={"mms_refresh": "refresh-revoked"})
    calls = []

    def refuse(url, key, rt):
        calls.append(rt)
        raise auth.AuthError("Invalid Refresh Token", status=400)

    monkeypatch.setattr(mylist.auth, "refresh", refuse)
    mylist.init()
    mylist.init()
    assert mylist.user() is None and calls == ["refresh-revoked"]
    persist.flush()
    assert "mms_refresh=; path=/; max-age=0" in browser.scripts[0]


def test_unreachable_service_keeps_the_cookie(raw_env, monkeypatch):
    fake, backend = raw_env
    browser = Browser(fake, monkeypatch, cookies={"mms_refresh": "refresh-still-ok"})

    def down(url, key, rt):
        raise auth.AuthError("Impossible de joindre le service de comptes.")   # status None

    monkeypatch.setattr(mylist.auth, "refresh", down)
    mylist.init()
    persist.flush()
    assert mylist.user() is None and browser.scripts == []            # le cookie reste pour la prochaine visite


def test_logout_deletes_the_cookie(env, monkeypatch):
    fake, backend = env
    browser = Browser(fake, monkeypatch)
    mylist.log_in(SESSION, remember=True)
    persist.flush()
    mylist.log_out()
    persist.flush()
    assert "mms_refresh=; path=/; max-age=0" in browser.scripts[-1]
    assert fake.session_state["auth_remember"] is False


def test_token_rotation_during_the_session_updates_the_cookie_only_if_remembered(env, monkeypatch):
    fake, backend = env
    browser = Browser(fake, monkeypatch)
    monkeypatch.setattr(mylist.auth, "refresh",
                        lambda url, key, rt: {**SESSION, "access_token": "AT2", "refresh_token": "refresh-token-02"})
    for remember, expected in ((True, 1), (False, 0)):
        browser.scripts.clear()
        mylist.log_in(SESSION, remember=remember)
        persist.flush()
        browser.scripts.clear()
        backend.valid = {"AT2"}
        mylist.add("movie", f"Heat {remember}", 1995)                 # 401 -> renouvellement du jeton
        persist.flush()
        assert len(browser.scripts) == expected
        if expected:
            assert "mms_refresh=refresh-token-02;" in browser.scripts[0]
        backend.valid = {"AT"}


def test_malformed_cookie_or_token_is_never_used(raw_env, monkeypatch):
    fake, backend = raw_env
    Browser(fake, monkeypatch, cookies={"mms_refresh": 'x"; alert(1)//'})
    monkeypatch.setattr(mylist.auth, "refresh", lambda *a: pytest.fail("ne doit pas être appelé"))
    mylist.init()
    assert mylist.user() is None
    persist.remember({"refresh_token": 'x"; alert(1)//'})              # jamais écrit dans la page
    assert persist._PENDING not in fake.session_state


def test_old_streamlit_without_context_simply_disables_restoring(raw_env, monkeypatch):
    fake, backend = raw_env                                           # FakeStreamlit n'a pas d'attribut context
    monkeypatch.setattr(mylist.auth, "refresh", lambda *a: pytest.fail("ne doit pas être appelé"))
    mylist.init()
    assert mylist.user() is None
