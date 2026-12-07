"""Recherche sémantique (hors-ligne : faux modèle, faux Supabase)."""
import sys
import types
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import db  # noqa: E402
import embeddings  # noqa: E402
import embed_catalog  # noqa: E402
import semantic  # noqa: E402
from supabase_rest import SupabaseError, SupabaseREST  # noqa: E402

VECTOR = [0.5] + [0.0] * (embeddings.DIM - 1)


class FakeAPI:
    """Faux SupabaseREST pour semantic.py : enregistre les appels rpc."""
    rows, error, calls, responses = [], None, [], None

    def __init__(self, url, key):
        pass

    def rpc(self, function, payload=None):
        FakeAPI.calls.append((function, payload))
        if FakeAPI.error:
            raise FakeAPI.error
        if FakeAPI.responses is not None:      # une réponse par appel (pour tester le repli sans critères)
            return FakeAPI.responses.pop(0)
        return FakeAPI.rows


@pytest.fixture
def sem(monkeypatch):
    FakeAPI.rows, FakeAPI.error, FakeAPI.calls, FakeAPI.responses = [], None, [], None
    semantic.st.session_state.clear()
    monkeypatch.setattr(semantic, "SupabaseREST", FakeAPI)
    monkeypatch.setattr(semantic.db, "credentials", lambda: ("https://x.supabase.co", "sb_publishable_k"))
    monkeypatch.setattr(semantic, "model_installed", lambda: True)
    monkeypatch.setattr(semantic, "encode_query", lambda q: VECTOR)
    return FakeAPI


def test_search_movies_calls_the_right_function_and_keeps_the_order(sem):
    sem.rows = [{"title": "Interstellar", "start_year": 2014, "similarity": 0.91},
                {"title": "Gravity", "start_year": 2013, "similarity": 0.88}]
    assert semantic.search("movie", "  un voyage   dans l'espace ", 2) == [("Interstellar", 2014, 0.91),
                                                                          ("Gravity", 2013, 0.88)]
    function, payload = sem.calls[0]
    assert function == "match_movies" and payload["match_count"] == 2
    literal = payload["query_embedding"]
    assert literal.startswith("[0.500000,0.000000") and len(literal.strip("[]").split(",")) == embeddings.DIM


def test_search_series_uses_the_name_field(sem):
    sem.rows = [{"title": "Dark", "start_year": 2017, "similarity": 0.8}]
    assert semantic.search("series", "voyage dans le temps") == [("Dark", 2017, 0.8)]
    assert sem.calls[0][0] == "match_series"


def test_criteria_of_the_sentence_are_sent_to_the_database(sem):
    sem.rows = [{"title": "Le Dîner de cons", "start_year": 1998, "similarity": 0.8}]
    assert semantic.search("movie", "film français drole hier soir", 5) == [("Le Dîner de cons", 1998, 0.8)]
    function, payload = sem.calls[0]
    assert function == "match_movies"
    assert payload["filter_language"] == "fr" and payload["filter_genres"] == ["Comedy"]
    assert "filter_country" not in payload
    assert semantic.criteria_notice() == "Critères pris en compte : en français · Comédie."


def test_series_criteria_use_the_country_not_the_language(sem):
    sem.rows = [{"title": "Dix pour cent", "start_year": 2015, "similarity": 0.8}]
    assert semantic.search("series", "série française drole entre amis", 5) is not None
    payload = sem.calls[0][1]
    assert payload["filter_country"] == "France" and payload["filter_genres"] == ["Comédie"]
    assert "filter_language" not in payload


def test_no_criteria_means_a_plain_call_and_no_notice(sem):
    sem.rows = [{"title": "Interstellar", "start_year": 2014, "similarity": 0.9}]
    assert semantic.search("movie", "un voyage au bout de la galaxie", 3) is not None
    assert set(sem.calls[0][1]) == {"query_embedding", "match_count"}
    assert semantic.criteria_notice() == ""


def test_criteria_are_dropped_when_nothing_matches_them_all(sem):
    sem.responses = [[], [{"title": "Amélie", "start_year": 2001, "similarity": 0.7}]]
    assert semantic.search("movie", "film japonais romantique et rigolo", 4) == [("Amélie", 2001, 0.7)]
    assert len(sem.calls) == 2
    assert "filter_language" in sem.calls[0][1] and "filter_genres" in sem.calls[0][1]
    assert set(sem.calls[1][1]) == {"query_embedding", "match_count"}       # 2e appel : sans critères
    notice = semantic.criteria_notice()
    assert notice.startswith("Aucun titre ne respecte tous ces critères") and "en japonais" in notice


def test_no_rows_even_without_criteria_is_unavailable(sem):
    sem.responses = [[], []]
    assert semantic.search("movie", "film belge triste et sombre", 4) is None
    assert "pas encore calculés" in semantic.st.session_state["semantic_reason"]


@pytest.mark.parametrize("setup, reason", [
    ("no_rows", "pas encore calculés"),
    ("no_model", "sentence-transformers"),
    ("no_db", "non configurée"),
    ("rpc_error", "boom"),
])
def test_search_returns_none_with_a_reason_when_unavailable(sem, monkeypatch, setup, reason):
    if setup == "no_model":
        monkeypatch.setattr(semantic, "model_installed", lambda: False)
    elif setup == "no_db":
        monkeypatch.setattr(semantic.db, "credentials", lambda: (None, None))
    elif setup == "rpc_error":
        sem.error = SupabaseError("boom", 500)
    assert semantic.search("movie", "une histoire d'amour") is None
    assert reason in semantic.st.session_state["semantic_reason"]
    if setup in ("no_model", "no_db"):
        assert sem.calls == []                          # inutile d'interroger la base


def test_empty_query_does_nothing(sem):
    assert semantic.search("movie", "   ") == [] and sem.calls == []


def test_pick_follows_similarity_order_and_distinguishes_homonyms():
    df = pd.DataFrame({"title": ["Evil Dead", "Evil Dead", "Heat"], "start_year": [1981, 2013, 1995]})
    matches = [("Evil Dead", 2013, 0.9), ("Inconnu", 2020, 0.8), ("Heat", 1995, 0.7), ("Evil Dead", 1981, 0.6)]
    rows = semantic.pick(df, matches, "title")
    assert [(r["title"], r["start_year"]) for r in rows] == [("Evil Dead", 2013), ("Heat", 1995), ("Evil Dead", 1981)]


def test_film_wrapper_returns_none_when_unavailable_and_info_dicts_otherwise(monkeypatch):
    import media
    df = pd.DataFrame([{"title": "Heat", "genres": "Crime", "start_year": 1995, "director": "M. Mann", "actors": "Al Pacino",
                        "imdb_rating": 8.3, "popularity": 30.0, "poster_url": "p", "overview": "o", "trailer_url": "k"}])
    monkeypatch.setattr(semantic, "search", lambda kind, q, n: None)
    assert media.MOVIE.search_semantic(df, "braquage") is None
    monkeypatch.setattr(semantic, "search", lambda kind, q, n: [("Heat", 1995, 0.9)])
    assert media.MOVIE.search_semantic(df, "braquage")[0]["Titre"] == "Heat"


# ------------------------------------------------------------------ embeddings.py
class FakeModel:
    def __init__(self):
        self.seen = []

    def encode(self, texts, batch_size, normalize_embeddings, show_progress_bar):
        assert normalize_embeddings is True
        self.seen.extend(texts)
        return [[1.0] + [0.0] * (embeddings.DIM - 1) for _ in texts]


def test_encode_adds_the_prefix_and_cleans_spaces():
    model = FakeModel()
    vectors = embeddings.encode(model, ["  un   film\n d'espace "], embeddings.QUERY_PREFIX)
    assert model.seen == ["query: un film d'espace"] and len(vectors[0]) == embeddings.DIM


def test_vector_literal_checks_the_dimension():
    assert embeddings.vector_literal(VECTOR).startswith("[0.500000,")
    with pytest.raises(ValueError):
        embeddings.vector_literal([0.1, 0.2])


# ------------------------------------------------------------------ scripts/embed_catalog.py
class FakeDB:
    def __init__(self, rows):
        self.rows, self.updates, self.queries = rows, [], []

    def select(self, table, **params):
        self.queries.append((table, params))
        return self.rows[params["offset"]:params["offset"] + params["limit"]]

    def update(self, table, values, **filters):
        self.updates.append((table, values, filters))


class Args:
    all, limit, dry_run, batch_size = False, None, False, 2


def test_embed_only_titles_without_vector_and_skip_empty_text():
    rows = [{"id": 1, "title": "A", "search_text": "synopsis a"}, {"id": 2, "title": "B", "search_text": "  "},
            {"id": 3, "title": "C", "search_text": "synopsis c"}, {"id": 4, "title": "D", "search_text": "synopsis d"}]
    db_ = FakeDB(rows)
    done = embed_catalog.embed_table(db_, FakeModel(), "movies", Args())
    assert done == 3 and db_.queries[0][1]["embedding"] == "is.null"
    assert [u[2] for u in db_.updates] == [{"id": "eq.1"}, {"id": "eq.3"}, {"id": "eq.4"}]
    assert all(len(u[1]["embedding"].strip("[]").split(",")) == embeddings.DIM for u in db_.updates)


def test_embed_all_recomputes_and_dry_run_writes_nothing():
    rows = [{"id": 1, "title": "A", "search_text": "synopsis a"}]
    args = Args()
    args.all = True
    db_ = FakeDB(rows)
    embed_catalog.embed_table(db_, FakeModel(), "series", args)
    assert "embedding" not in db_.queries[0][1] and len(db_.updates) == 1
    args.dry_run = True
    db2 = FakeDB(rows)
    assert embed_catalog.embed_table(db2, None, "series", args) == 0 and db2.updates == []


# ------------------------------------------------------------------ supabase_rest.py / db.py
class Session:
    def __init__(self):
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))

        class R:
            status_code, content, text = 200, b"[]", ""

            def json(self):
                return [{"title": "x"}]
        return R()


def test_rest_update_and_rpc():
    session = Session()
    api = SupabaseREST("https://x.supabase.co", "sb_secret_k", session=session)
    api.update("movies", {"embedding": "[1]"}, id="eq.7")
    method, url, kw = session.calls[0]
    assert method == "PATCH" and url.endswith("/rest/v1/movies") and kw["params"] == {"id": "eq.7"}
    assert api.rpc("match_movies", {"match_count": 3}) == [{"title": "x"}]
    method, url, kw = session.calls[1]
    assert method == "POST" and url.endswith("/rest/v1/rpc/match_movies") and kw["json"] == {"match_count": 3}
    with pytest.raises(SupabaseError):
        api.update("movies", {"embedding": "[1]"})          # jamais sans filtre


def test_catalog_never_downloads_the_embedding_column():
    used = {"movies": {"title", "start_year", "genres", "actors", "runtime_minutes", "imdb_rating", "imdb_votes", "poster_url", "trailer_url"},
            "series": {"title", "start_year", "end_year", "genres", "actors", "imdb_rating", "imdb_votes", "poster_url", "trailer_url"}}
    for table in ("movies", "series"):
        columns = db._CATALOG_COLUMNS[table].split(",")
        assert "embedding" not in columns
        assert used[table] <= set(columns)                  # les colonnes que l'app affiche sont bien lues


# ------------------------------------------------------------------ repli par mots-clés
def test_keyword_search_ignores_accents_and_generic_words():
    from recommender import keyword_vectorizer
    vectorizer = keyword_vectorizer()
    vectorizer.fit(["Une comédie très drôle", "Un thriller dans l'espace"])
    terms = set(vectorizer.get_feature_names_out())
    assert "drole" in terms and "film" not in vectorizer.build_analyzer()("film drole")
    query = vectorizer.transform(["film DRÔLE"])
    assert query.nnz == 1                                                    # « drole » seul : « film » est ignoré


def test_fallback_notice_gives_the_reason(monkeypatch):
    monkeypatch.setattr(semantic, "st", types.SimpleNamespace(session_state={}))
    assert semantic.fallback_notice().endswith("disponible.")
    semantic.st.session_state["semantic_reason"] = "sentence-transformers n'est pas\ninstallé"
    assert "(sentence-transformers n'est pas installé)" in semantic.fallback_notice()
