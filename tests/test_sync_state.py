"""Date de départ de la synchro TMDB : jamais avancée par un essai (--limit / --dry-run)."""
import datetime as dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import sync_tmdb  # noqa: E402


class FakeDB:
    """Imite SupabaseREST.select pour les deux requêtes de default_since."""

    def __init__(self):
        self.calls = []

    def select(self, table, **params):
        self.calls.append((table, params))
        if table == "movies":
            assert params["tmdb_id"] == "is.null"       # catalogue d'origine uniquement
            return [{"start_year": 2024}]
        assert params["imdb_id"] == "is.null"
        return [{"start_year": 2024}]


def test_default_since_uses_legacy_catalog_not_latest_row(tmp_path, monkeypatch):
    monkeypatch.setattr(sync_tmdb, "STATE_FILE", tmp_path / "state.json")
    db = FakeDB()
    assert sync_tmdb.default_since(db, "movies") == "2024-01-01"
    assert sync_tmdb.default_since(db, "series") == "2024-01-01"


def test_state_file_takes_over_with_30_days_margin(tmp_path, monkeypatch):
    monkeypatch.setattr(sync_tmdb, "STATE_FILE", tmp_path / ".cache" / "state.json")
    sync_tmdb.save_state("movies", "2026-11-27")
    assert sync_tmdb.default_since(FakeDB(), "movies") == (dt.date(2026, 11, 27) - dt.timedelta(days=30)).isoformat()
    assert sync_tmdb.default_since(FakeDB(), "series") == "2024-01-01"   # l'autre type n'est pas affecté


def test_corrupt_state_file_is_ignored(tmp_path, monkeypatch):
    f = tmp_path / "state.json"
    f.write_text("{pas du json", encoding="utf-8")
    monkeypatch.setattr(sync_tmdb, "STATE_FILE", f)
    assert sync_tmdb.default_since(FakeDB(), "movies") == "2024-01-01"


def test_state_date_never_goes_backwards(tmp_path, monkeypatch):
    monkeypatch.setattr(sync_tmdb, "STATE_FILE", tmp_path / "state.json")
    sync_tmdb.save_state("movies", "2026-11-27")
    sync_tmdb.save_state("movies", "2024-12-31")       # rattrapage d'une ancienne période
    assert sync_tmdb.load_state()["movies"] == "2026-11-27"


def test_title_key_ignores_accents_punctuation_and_invisible_chars():
    n = sync_tmdb._norm
    assert n("Alien : Romulus") == n("alien: romulus")
    assert n("L\u2019Idée d\u2019être avec toi") == n("L'idee d'etre avec toi")
    assert n("\u200eAvatar Aang") == n("Avatar  Aang")
    assert n("Vice-versa 2") == n("Vice versa 2")
    assert n("Dune : Deuxième partie") != n("Dune")
