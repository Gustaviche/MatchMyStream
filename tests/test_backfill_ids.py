"""scripts/backfill_ids.py : on ne remplit que les champs vides, et seulement quand la correspondance est sûre."""
import sys
from argparse import Namespace
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import backfill_ids as bf  # noqa: E402


@pytest.fixture(autouse=True)
def journal(tmp_path, monkeypatch):
    """Le journal des écritures va dans un dossier temporaire, jamais dans .cache du projet."""
    monkeypatch.setattr(bf, "JOURNAL_FILE", tmp_path / "journal.jsonl")
    return bf.JOURNAL_FILE


# --------------------------------------------------------------------------- faux TMDB / faux Supabase
class FakeTMDB:
    def __init__(self, searches=None, details=None, finds=None):
        self.searches, self.detail_data, self.finds, self.calls = searches or {}, details or {}, finds or {}, []

    def get(self, path, **params):
        self.calls.append((path, params))
        if path.startswith("/find/"):
            return {"movie_results": self.finds.get(path.rsplit("/", 1)[-1], [])}
        return {"results": self.searches.get((params["query"], params["language"], params.get("year")), [])}

    def details(self, kind, tmdb_id):
        self.calls.append(("details", kind, tmdb_id))
        return self.detail_data.get((kind, tmdb_id))


class FakeDB:
    def __init__(self, rows):
        self.rows, self.updates = rows, []

    def select_all(self, table, columns="*", order="id"):
        wanted = columns.split(",")
        return [{col: r[col] for col in wanted} for r in self.rows[table]]     # KeyError si une colonne n'existe pas

    def update(self, table, values, **filters):
        self.updates.append((table, filters, values))


def full_row(table, row):
    """Complète une ligne de test avec les colonnes que la vraie table possède et que le test n'a pas précisées."""
    return {**{col: None for col in bf.READ_COLUMNS[table]}, **row}


def run(table, rows, tmdb, **options):
    rows = [full_row(table, r) for r in rows]
    args = Namespace(dry_run=options.get("dry_run", False), verify=options.get("verify", False), limit=0,
                     set=options.get("set"))
    db, report, stats = FakeDB({table: rows}), [], Counter()
    bf.process_table(table, tmdb, db, args, report, stats)
    return db, report, stats


# --------------------------------------------------------------------------- données types
def legacy_film(**changes):
    row = {"id": 1, "title": "Retour vers le futur", "start_year": 1985, "tmdb_id": None, "imdb_id": None,
           "release_date": None, "trailer_url": None, "runtime_minutes": 116, "director": "Robert Zemeckis",
           "actors": "Michael J. Fox", "overview": "Résumé d'origine", "original_language": "en",
           "average_popularity_cast": 3.0, "average_popularity_director": 2.0}
    return {**row, **changes}


def hit(tmdb_id=105, title="Retour vers le futur", year="1985-07-03", votes=20000, original="Back to the Future"):
    return {"id": tmdb_id, "title": title, "original_title": original, "release_date": year, "vote_count": votes}


def film_details(tmdb_id=105, director="Robert Zemeckis"):
    return {"id": tmdb_id, "release_date": "1985-07-03", "runtime": 116, "overview": "Un autre résumé",
            "original_language": "en", "external_ids": {"imdb_id": "tt0088763"},
            "videos": {"results": [{"site": "YouTube", "key": "abc", "type": "Trailer", "official": True}]},
            "credits": {"cast": [{"name": "Autre Acteur", "popularity": 9.0}],
                        "crew": [{"job": "Director", "name": director, "popularity": 7.0}]}}


def tmdb_for(film=None, results=None, details=None):
    film = film or legacy_film()
    key = (film["title"], "fr-FR", film["start_year"])
    return FakeTMDB({key: results if results is not None else [hit()]},
                    {("movie", 105): details if details is not None else film_details()})


# --------------------------------------------------------------------------- films du catalogue d'origine
def test_legacy_film_gets_its_ids_and_only_the_empty_fields():
    db, report, stats = run("movies", [legacy_film()], tmdb_for())
    (table, filters, values), = db.updates
    assert (table, filters) == ("movies", {"id": "eq.1"})
    assert values["tmdb_id"] == 105 and values["imdb_id"] == "tt0088763"
    assert values["release_date"] == "1985-07-03" and values["trailer_url"] == "https://www.youtube.com/watch?v=abc"
    for untouched in ("actors", "overview", "director", "runtime_minutes", "original_language"):
        assert untouched not in values                          # déjà renseignés : jamais écrasés
    assert stats["ligne complétée"] == 1 and not report


def test_dry_run_looks_up_tmdb_but_writes_nothing():
    db, _, stats = run("movies", [legacy_film()], tmdb_for(), dry_run=True)
    assert db.updates == [] and stats["ligne à compléter (essai)"] == 1


def test_not_found_is_reported_not_written():
    db, report, stats = run("movies", [legacy_film()], tmdb_for(results=[]))
    assert db.updates == [] and stats["introuvable"] == 1 and report[0]["status"] == "introuvable"


def test_two_equal_candidates_are_ambiguous():
    two = [hit(105, votes=50), hit(106, votes=40)]
    tmdb = tmdb_for(results=two)
    tmdb.detail_data[("movie", 106)] = film_details(106)
    db, report, _ = run("movies", [legacy_film()], tmdb)
    assert db.updates == [] and report[0]["status"] == "ambigu" and len(report[0]["candidates"]) == 2


def test_a_clearly_dominant_candidate_wins():
    two = [hit(105, votes=20000), hit(106, votes=300)]
    tmdb = tmdb_for(results=two)
    tmdb.detail_data[("movie", 106)] = film_details(106)
    db, _, _ = run("movies", [legacy_film()], tmdb)
    assert db.updates[0][2]["tmdb_id"] == 105


def test_different_director_is_refused():
    db, report, _ = run("movies", [legacy_film()], tmdb_for(details=film_details(director="Quelqu'un D'autre")))
    assert db.updates == [] and report[0]["status"] == "réalisateur différent"
    assert report[0]["candidates"][0]["verdict"] == "différent"          # le rapport montre ce qui a été examiné


def test_tmdb_id_already_used_by_another_row_is_a_duplicate():
    other = legacy_film(id=2, title="Autre titre", tmdb_id=105, imdb_id="tt0088763", release_date="1985-07-03",
                        trailer_url="https://www.youtube.com/watch?v=zzz")
    db, report, stats = run("movies", [legacy_film(), other], tmdb_for())
    assert db.updates == [] and stats["doublon"] == 1 and "ligne 2" in report[0]["detail"]


def test_film_with_a_tmdb_id_is_not_searched_again():
    film = legacy_film(tmdb_id=105, imdb_id=None, release_date="1985-07-03", trailer_url="x")
    tmdb = tmdb_for(film)
    db, _, _ = run("movies", [film], tmdb)
    assert not any(call[0] == "/search/movie" for call in tmdb.calls)
    assert db.updates[0][2] == {"imdb_id": "tt0088763", "updated_at": db.updates[0][2]["updated_at"]}


def test_complete_rows_are_skipped_without_calling_tmdb():
    done = legacy_film(tmdb_id=105, imdb_id="tt1", release_date="1985-07-03", trailer_url="x")
    tmdb = FakeTMDB()
    db, _, _ = run("movies", [done], tmdb)
    assert tmdb.calls == [] and db.updates == []


# --------------------------------------------------------------------------- séries et contrôle des identifiants
def series_row(**changes):
    row = {"id": 7, "title": "Dark", "start_year": 2017, "tmdb_id": 70523, "imdb_id": None, "creators": None,
           "actors": "Louis Hofmann", "overview": "Résumé d'origine", "episode_runtimes": None, "trailer_url": "x",
           "countries": "Allemagne", "average_popularity_cast": 2.0}
    return {**row, **changes}


SERIES_DETAILS = {"id": 70523, "overview": "Autre résumé", "external_ids": {"imdb_id": "tt5753856"},
                  "created_by": [{"name": "Baran bo Odar"}, {"name": "Jantje Friese"}],
                  "last_episode_to_air": {"runtime": 60}, "origin_country": ["DE"],
                  "credits": {"cast": [{"name": "Louis Hofmann", "popularity": 5.0}]}}


def test_series_gets_missing_fields_and_keeps_the_others():
    db, _, _ = run("series", [series_row()], FakeTMDB(details={("tv", 70523): SERIES_DETAILS}))
    values = db.updates[0][2]
    assert values["imdb_id"] == "tt5753856" and values["creators"] == "Baran bo Odar, Jantje Friese"
    assert values["episode_runtimes"] == "60"
    assert "overview" not in values and "actors" not in values and "countries" not in values


def test_conflicting_imdb_id_is_reported_and_never_overwritten():
    db, report, stats = run("series", [series_row(imdb_id="tt0000001")], FakeTMDB(details={("tv", 70523): SERIES_DETAILS}))
    assert stats["imdb_id incohérent"] == 1 and report[0]["status"] == "imdb_id incohérent"
    assert all("imdb_id" not in values for _, _, values in db.updates)


def test_verify_mode_only_reads():
    rows = [series_row(imdb_id="tt5753856"), series_row(id=8, tmdb_id=1, imdb_id=None)]
    tmdb = FakeTMDB(details={("tv", 70523): SERIES_DETAILS})
    db, _, stats = run("series", rows, tmdb, verify=True)
    assert db.updates == [] and stats["vérifié"] == 1 and ("details", "tv", 1) not in tmdb.calls


# --------------------------------------------------------------------------- fonctions de base
def test_is_missing_and_fill_patch():
    assert bf.is_missing(None) and bf.is_missing("  ") and bf.is_missing(float("nan")) and not bf.is_missing(0)
    row = {"imdb_id": "", "actors": "Déjà là", "trailer_url": None}
    values = {"imdb_id": "tt1", "actors": "Autre", "trailer_url": None, "colonne_inconnue": 1}
    assert bf.fill_patch("movies", row, values) == {"imdb_id": "tt1"}


# --------------------------------------------------------------------------- noms de colonnes
def test_columns_read_include_tmdb_id_for_series_too():
    assert "tmdb_id" in bf.READ_COLUMNS["series"] and "tmdb_id" in bf.READ_COLUMNS["movies"]
    assert bf.READ_COLUMNS["series"][1] == "title" and bf.READ_COLUMNS["movies"][1] == "title"


def test_every_column_used_exists_in_the_database_schema():
    import re
    sql = "".join(f.read_text(encoding="utf-8") for f in sorted((ROOT / "supabase" / "migrations").glob("*.sql")))
    for table in ("movies", "series"):
        block = re.search(rf"create table if not exists public\.{table} \((.*?)\n\);", sql, re.S).group(1)
        existing = set(re.findall(r"^\s+([a-z_]+)\s", block, re.M))
        # Les migrations suivantes peuvent renommer des colonnes : on les rejoue dans l'ordre.
        for old, new in re.findall(rf"alter table public\.{table} rename column (\w+) to (\w+);", sql):
            existing.remove(old)
            existing.add(new)
        assert set(bf.READ_COLUMNS[table]) <= existing, set(bf.READ_COLUMNS[table]) - existing
        assert set(bf.FILLABLE[table]) <= existing, set(bf.FILLABLE[table]) - existing


def test_series_with_tmdb_id_is_never_searched_as_a_film():
    tmdb = FakeTMDB(details={("tv", 70523): SERIES_DETAILS})
    db, report, stats = run("series", [series_row()], tmdb)
    assert not any(call[0] == "/search/movie" for call in tmdb.calls) and db.updates and not report


def test_series_without_tmdb_id_is_reported_not_crashing():
    db, report, stats = run("series", [series_row(tmdb_id=None)], FakeTMDB())
    assert db.updates == [] and report[0]["status"] == "sans tmdb_id"


def test_rows_without_tmdb_id_come_first_so_a_small_trial_tests_the_search():
    done = legacy_film(id=1, title="A", tmdb_id=9, imdb_id="tt9", release_date="2000-01-01")
    legacy = legacy_film(id=2)
    args = Namespace(dry_run=True, verify=False, limit=1)
    tmdb = tmdb_for(legacy)
    db, report, stats = FakeDB({"movies": [full_row("movies", done), full_row("movies", legacy)]}), [], Counter()
    bf.process_table("movies", tmdb, db, args, report, stats)
    assert ("details", "movie", 105) in tmdb.calls and stats["ligne à compléter (essai)"] == 1


def test_every_write_is_journaled_but_a_dry_run_writes_nothing(journal):
    import json
    run("movies", [legacy_film()], tmdb_for(), dry_run=True)
    assert not journal.exists()
    run("movies", [legacy_film()], tmdb_for())
    entry = json.loads(journal.read_text(encoding="utf-8").splitlines()[0])
    assert entry["table"] == "movies" and entry["id"] == 1 and entry["title"] == "Retour vers le futur"
    assert entry["filled"]["tmdb_id"] == 105 and "overview" not in entry["filled"]


# --------------------------------------------------------------------------- titres, noms, années : écarts d'écriture
def test_title_tiers():
    tier = bf.title_tier
    assert tier("Retour vers le futur", hit()) == 1
    assert tier("Thelma et Louise", hit(title="Thelma & Louise", original="Thelma & Louise")) == 2
    assert tier("Le transporteur II", hit(title="Le Transporteur 2", original="Transporter 2")) == 2
    assert tier("Evil Dead", hit(title="The Evil Dead", original="The Evil Dead")) == 2
    assert tier("Dune : Première partie", hit(title="Dune", original="Dune")) == 3
    assert tier("Kill your darlings - Obsession meurtrière", hit(title="Kill Your Darlings", original="Kill Your Darlings")) == 3
    assert tier("Heat", hit(title="Heat Wave", original="Heat Wave")) is None
    assert tier("Le", hit(title="La", original="Les")) is None                # titre fait uniquement d'articles : jamais


def test_same_person_despite_spelling_differences():
    assert bf.same_person("Gavin OConnor", "Gavin O'Connor") and bf.same_person('"Tommy OHaver"', "Tommy O'Haver")
    assert bf.same_person("Kornél Mundruczó", "Mundruczó Kornél")
    assert bf.same_person("Michael Rianda", "Mike Rianda") and bf.same_person("Jason Howden", "Jason Lei Howden")
    assert bf.same_person("Ilya Naishuller", "Ilya Naïchouller") and bf.same_person("Timur Bekmambetov", "Timour Bekmambetov")
    assert bf.same_person("Andrey Konchalovskiy", "Andreï Kontchalovski") and bf.same_person("Andrzej Zulawski", "Andrzej Żuławski")
    assert not bf.same_person("Michael Mann", "Michael Bay") and not bf.same_person("Mike Flanagan", "William Dickerson")
    assert not bf.same_person("Paul Haggis", "Arsen Karougian") and not bf.same_person("", "Heat")


def test_director_verdict():
    assert bf.director_verdict("Adil El Arbi, Bilall Fallah", "Bilall Fallah") == "ok"
    assert bf.director_verdict(None, "X") == "inconnu" and bf.director_verdict("X", None) == "inconnu"
    assert bf.director_verdict("Cathy Yan", "閻羽茜") == "inconnu"                     # écriture non latine : non comparable
    assert bf.director_verdict("Cathy Yan", "閻羽茜, Someone Else") == "différent"
    assert bf.director_verdict("Ron Howard", "Michael Mann") == "différent"


def test_year_gap_of_two_needs_a_confirmed_director():
    candidate = {"tier": 1, "gap": 2}
    assert bf.acceptable(candidate, "ok") and not bf.acceptable(candidate, "inconnu")
    assert not bf.acceptable({"tier": 3, "gap": 1}, "ok") and bf.acceptable({"tier": 3, "gap": 0}, "ok")
    assert not bf.acceptable({"tier": 3, "gap": 0}, "inconnu") and not bf.acceptable({"tier": 1, "gap": 0}, "différent")


def test_known_film_with_a_transliterated_director_is_now_matched():
    db, report, _ = run("movies", [legacy_film(director="Ilya Naishuller")], tmdb_for(details=film_details(director="Ilya Naïchouller")))
    assert db.updates and not report


def test_non_latin_tmdb_director_does_not_block_an_exact_title_and_year():
    db, _, _ = run("movies", [legacy_film(director="Cathy Yan")], tmdb_for(details=film_details(director="閻羽茜")))
    assert db.updates[0][2]["tmdb_id"] == 105


def test_famous_film_one_year_off_beats_obscure_homonyms_when_the_director_matches():
    """Cas « Split » : des films obscurs du même titre et de la même année, le vrai est daté d'un an plus tard."""
    obscure = [hit(1, year="1985-05-01", votes=3), hit(2, year="1985-06-01", votes=2)]
    famous = hit(105, year="1986-02-01", votes=20000)
    tmdb = tmdb_for(results=obscure + [famous])
    for other in (1, 2):
        tmdb.detail_data[("movie", other)] = film_details(other, director="Inconnu Total")
    db, report, _ = run("movies", [legacy_film()], tmdb)
    assert db.updates[0][2]["tmdb_id"] == 105 and not report


def test_subtitle_title_is_matched_only_with_exact_year_and_confirmed_director():
    film = legacy_film(title="Dune : Première partie", start_year=2021, director="Denis Villeneuve")
    key = ("Dune : Première partie", "fr-FR", 2021)
    short = {("Dune", "fr-FR", 2021): [hit(105, title="Dune", original="Dune", year="2021-09-15")]}
    tmdb = FakeTMDB({key: [], **short}, {("movie", 105): film_details(105, director="Denis Villeneuve")})
    db, report, _ = run("movies", [film], tmdb)
    assert db.updates[0][2]["tmdb_id"] == 105
    tmdb = FakeTMDB({key: [], **short}, {("movie", 105): film_details(105, director="Quelqu'un D'autre")})
    db, report, _ = run("movies", [film], tmdb)
    assert db.updates == [] and report[0]["status"] == "réalisateur différent"


def test_not_found_report_keeps_a_clear_reason():
    _, report, _ = run("movies", [legacy_film()], tmdb_for(results=[]))
    assert report[0]["detail"] == "aucun candidat" and report[0]["candidates"] == []


# --------------------------------------------------------------------------- identifiants choisis à la main (--set)
def test_parse_manual():
    assert bf.parse_manual(["54=335977", "229=tt8503618"]) == {54: 335977, 229: "tt8503618"} and bf.parse_manual(None) == {}
    for bad in ("54", "x=1", "54=abc", "54=tt"):
        with pytest.raises(ValueError):
            bf.parse_manual([bad])


def test_manual_tmdb_number_fills_the_film_without_any_search():
    tmdb = tmdb_for(results=[])
    db, report, _ = run("movies", [legacy_film()], tmdb, set=["1=105"])
    assert db.updates[0][2]["tmdb_id"] == 105 and not report
    assert not any(call[0] == "/search/movie" for call in tmdb.calls)


def test_manual_imdb_number_is_converted_by_tmdb():
    tmdb = tmdb_for(results=[])
    tmdb.finds["tt0088763"] = [{"id": 105}]
    db, _, _ = run("movies", [legacy_film()], tmdb, set=["1=tt0088763"])
    assert db.updates[0][2]["tmdb_id"] == 105 and db.updates[0][2]["imdb_id"] == "tt0088763"


def test_manual_choice_accepts_a_different_director_but_not_a_different_year():
    db, report, _ = run("movies", [legacy_film(director="Autre")], tmdb_for(), set=["1=105"])
    assert db.updates                                                      # titre et réalisateur : à la main, on fait confiance
    wrong_year = film_details(105); wrong_year["release_date"] = "2005-01-01"
    db, report, _ = run("movies", [legacy_film()], tmdb_for(details=wrong_year), set=["1=105"])
    assert db.updates == [] and report[0]["status"] == "année différente"


def test_manual_choice_only_touches_the_listed_rows_and_never_an_identified_one():
    rows = [legacy_film(id=1), legacy_film(id=2, title="Autre", tmdb_id=9, imdb_id="tt9", release_date="2000-01-01", trailer_url="x")]
    db, report, stats = run("movies", rows, tmdb_for(), set=["1=105", "2=105", "99=105"])
    assert [u[1] for u in db.updates] == [{"id": "eq.1"}]
    assert {r["status"] for r in report} == {"déjà identifié", "ligne inconnue"}
