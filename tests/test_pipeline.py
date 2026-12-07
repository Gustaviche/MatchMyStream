"""Tests hors-ligne : aucun appel réseau (TMDB et Supabase sont simulés)."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import migrate_csv_to_supabase as mig  # noqa: E402
import sync_tmdb as sync  # noqa: E402
from supabase_rest import PAGE_SIZE, SupabaseError, SupabaseREST  # noqa: E402


# ------------------------------------------------------------------ faux objets réseau
class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None, text=""):
        self.status_code, self._payload, self.headers, self.text = status, payload, headers or {}, text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    """Rejoue une liste de réponses et mémorise les requêtes."""

    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)

    def get(self, url, **kw):
        return self.request("GET", url, **kw)


# ------------------------------------------------------------------ migration CSV
@pytest.mark.skipif(not (ROOT / "df_films.csv").exists(), reason="CSV absents")
def test_prepare_movies_and_series_from_real_csv():
    movies = mig.prepare_movies(pd.read_csv(ROOT / "df_films.csv"))
    series = mig.prepare_series(pd.read_csv(ROOT / "df_series.csv"))
    assert len(movies) == 2319 and len(series) == 1463
    assert movies["poster_url"].str.contains("/t/p/w500/").all()
    assert movies["trailer_url"].isna().sum() == 326          # 'indisponible' -> NULL
    assert series["tmdb_id"].is_unique
    records = mig.to_records(series)
    json.dumps(records, allow_nan=False)                      # pas de NaN, types natifs
    assert records[0]["tmdb_id"] == 549 and isinstance(records[0]["in_production"], bool)
    assert any(r["creators"] is None for r in records)        # NaN -> null


# ------------------------------------------------------------------ client Supabase REST
def test_select_all_paginates():
    page1 = [{"id": i} for i in range(PAGE_SIZE)]
    page2 = [{"id": PAGE_SIZE}]
    session = FakeSession([FakeResponse(payload=page1), FakeResponse(payload=page2)])
    rows = SupabaseREST("https://x.supabase.co", "sb_publishable_abc", session=session).select_all("movies")
    assert len(rows) == PAGE_SIZE + 1
    assert [c[2]["params"]["offset"] for c in session.calls] == [0, PAGE_SIZE]
    assert "Authorization" not in session.calls[0][2]["headers"]      # clé sb_ : apikey seul


def test_supabase_error_and_count():
    err = FakeSession([FakeResponse(status=401, text="denied")])
    with pytest.raises(SupabaseError):
        SupabaseREST("https://x.supabase.co", "k", session=err).select("movies")
    ok = FakeSession([FakeResponse(headers={"Content-Range": "0-0/3782"})])
    assert SupabaseREST("https://x.supabase.co", "k", session=ok).count("movies") == 3782


# ------------------------------------------------------------------ TMDB
def test_tmdb_retries_on_429(monkeypatch):
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    session = FakeSession([FakeResponse(status=429, headers={"Retry-After": "0"}), FakeResponse(payload={"ok": 1})])
    assert sync.TMDBClient(token="t", session=session).get("/x") == {"ok": 1}
    assert session.calls[0][2]["headers"]["Authorization"] == "Bearer t"


def test_pick_trailer_prefers_official_trailer():
    videos = {"results": [
        {"site": "Vimeo", "key": "v", "type": "Trailer"},
        {"site": "YouTube", "key": "teaser", "type": "Teaser", "official": True},
        {"site": "YouTube", "key": "clip", "type": "Clip", "official": True},
        {"site": "YouTube", "key": "fan", "type": "Trailer", "official": False},
        {"site": "YouTube", "key": "main", "type": "Trailer", "official": True},
    ]}
    assert sync.pick_trailer(videos) == "https://www.youtube.com/watch?v=main"
    assert sync.pick_trailer({"results": []}) is None


MOVIE = {
    "id": 1, "title": "Dune", "overview": "  Sur Arrakis. ", "release_date": "2025-03-01", "poster_path": "/p.jpg",
    "runtime": 150, "popularity": 90.0, "original_language": "en",
    "genres": [{"id": 878, "name": "Science-Fiction"}, {"id": 12, "name": "Aventure"}],
    "external_ids": {"imdb_id": "tt1"},
    "credits": {"cast": [{"name": f"Acteur {i}", "popularity": float(i)} for i in range(12)],
                "crew": [{"job": "Director", "name": "Denis V", "popularity": 20.0}, {"job": "Writer", "name": "X"}]},
    "videos": {"results": [{"site": "YouTube", "key": "abc", "type": "Trailer", "official": True}]},
}
GENRES_EN = {878: "Science Fiction", 12: "Adventure"}


def test_build_movie_row_matches_csv_conventions():
    row = sync.build_movie_row(MOVIE, GENRES_EN, (8.5, 100000))
    assert row["genres"] == "Science Fiction, Adventure"                  # anglais, comme df_films.csv
    assert row["actors"].count(",") == 9                                   # 10 acteurs max
    assert row["director"] == "Denis V" and row["start_year"] == 2025
    assert row["search_text"].startswith("Dune Sur Arrakis. Science Fiction, Adventure Denis V Acteur 0")
    assert row["poster_url"] == "https://image.tmdb.org/t/p/w500/p.jpg"
    assert row["average_popularity_cast"] == 4.5 and row["trailer_url"].endswith("abc")
    assert sync.build_movie_row({**MOVIE, "overview": ""}, GENRES_EN, (8.5, 1)) is None


SERIES = {
    "id": 7, "name": "Serie Test", "overview": "Un pitch.", "first_air_date": "2025-02-01", "last_air_date": "2026-05-01",
    "poster_path": "/s.jpg", "in_production": True, "number_of_seasons": 2, "number_of_episodes": 16, "popularity": 50.0,
    "genres": [{"id": 18, "name": "Drame"}], "origin_country": ["US", "ZZ"], "created_by": [{"name": "Jane"}],
    "episode_run_time": [], "last_episode_to_air": {"runtime": 52}, "external_ids": {"imdb_id": "tt2"},
    "credits": {"cast": [{"name": "A", "popularity": 2.0}, {"name": "B", "popularity": 4.0}]},
    "videos": {"results": []},
}


def test_build_series_row_matches_csv_conventions():
    row = sync.build_series_row(SERIES, (7.9, 5000), lemmatize=str.lower)
    assert row["countries"] == "États-Unis, ZZ" and row["episode_runtimes"] == "52"
    assert (row["start_year"], row["end_year"]) == (2025, 2026) and row["average_popularity_cast"] == 3.0
    assert row["search_text"] == "Serie Test Jane A, B Un pitch. Drame États-Unis, ZZ"
    assert row["lemmatized_text"] == row["search_text"].lower()


# ------------------------------------------------------------------ flux complet simulé
class FakeDB:
    def __init__(self):
        self.movies = [{"tmdb_id": None, "title": "Ancien Film", "start_year": 2024}]
        self.series = [{"tmdb_id": 549, "in_production": True, "start_year": 2024}]

    def select(self, table, **params):
        if params.get("order", "").startswith("release_date"):
            return []
        return [{"start_year": 2024}]

    def select_all(self, table, columns="*", order="id"):
        return self.movies if table == "movies" else self.series


class FakeTMDB:
    def genre_map(self, kind, language):
        return GENRES_EN

    def discover(self, kind, **params):
        # le même résultat pour en et fr : le doublon doit être ignoré
        yield from ([{"id": 1}, {"id": 2}] if kind == "movie" else [{"id": 7}, {"id": 549}])

    def details(self, kind, tmdb_id):
        if kind == "movie":
            return {**MOVIE, "id": tmdb_id, "title": "Dune" if tmdb_id == 1 else "Mauvais Film",
                    "external_ids": {"imdb_id": f"tt{tmdb_id}"}}
        return {**SERIES, "id": tmdb_id, "external_ids": {"imdb_id": "tt2"}}


def _args(**kw):
    base = dict(since="2025-01-01", until="2026-11-27", min_rating=6.1, min_votes=4500, tmdb_min_votes=300,
                refresh_series=False, limit=None)
    return argparse.Namespace(**{**base, **kw})


def test_sync_movies_applies_imdb_thresholds_and_dedup():
    ratings = pd.DataFrame({"averageRating": [8.0, 5.0], "numVotes": [90000, 90000]}, index=["tt1", "tt2"])
    rows = sync.sync_movies(FakeTMDB(), FakeDB(), ratings, _args())
    assert [r["title"] for r in rows] == ["Dune"]          # tt2 : note 5.0 < 6.1 ; doublon en/fr ignoré


def test_sync_series_skips_known_and_refreshes_in_production():
    ratings = pd.DataFrame({"averageRating": [7.5], "numVotes": [9000]}, index=["tt2"])
    new_only = sync.sync_series(FakeTMDB(), FakeDB(), ratings, _args())
    assert [r["tmdb_id"] for r in new_only] == [7]          # 549 est déjà en base
    refreshed = sync.sync_series(FakeTMDB(), FakeDB(), ratings, _args(refresh_series=True))
    assert sorted(r["tmdb_id"] for r in refreshed) == [7, 549]
