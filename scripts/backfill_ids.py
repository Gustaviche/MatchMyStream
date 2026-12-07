#!/usr/bin/env python3
"""Complète dans Supabase les champs qui manquent (tmdb_id, imdb_id, date de sortie, bande-annonce, ...).

Règles de sécurité :
  * on ne remplit QUE les champs vides : une valeur déjà présente n'est jamais modifiée ;
  * un film sans tmdb_id est cherché sur TMDB par titre + année ; la correspondance n'est retenue que si le titre
    correspond (à l'article, à la ponctuation ou au sous-titre près), l'année est proche (±1, ±2 si le réalisateur est
    confirmé) et le réalisateur compatible malgré les différences d'écriture. Au moindre doute (plusieurs candidats,
    réalisateur différent, tmdb_id déjà pris par une autre ligne) rien n'est écrit : le cas va dans le rapport, avec
    les candidats examinés ;
  * un imdb_id déjà en base qui contredit TMDB n'est pas écrasé : il est signalé dans le rapport ;
  * search_text, lemmatized_text et les vecteurs ne sont pas touchés ;
  * chaque écriture est notée dans .cache/backfill_journal.jsonl (ligne, colonnes remplies, valeurs) : comme on ne
    remplit que des cases vides, annuler = remettre ces colonnes à NULL pour ces lignes.

Usage :
    python3 scripts/backfill_ids.py --dry-run --limit 30   # essai : cherche sur TMDB mais n'écrit rien
    python3 scripts/backfill_ids.py                        # films + séries
    python3 scripts/backfill_ids.py --kind series
    python3 scripts/backfill_ids.py --verify               # contrôle seulement les couples tmdb_id / imdb_id déjà en base
    python3 scripts/backfill_ids.py --kind movies --set 54=335977 229=tt8503618   # identifier des films à la main

On peut l'interrompre (Ctrl+C) et le relancer : seules les lignes encore incomplètes sont reprises.
Le rapport détaillé est écrit dans .cache/backfill_report.json.
Variables (fichier .env) : TMDB_READ_TOKEN (ou TMDB_API_KEY), SUPABASE_URL, SUPABASE_SERVICE_KEY.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import sync_tmdb  # noqa: E402
from supabase_rest import SupabaseError, from_env, load_env  # noqa: E402

REPORT_FILE = ROOT / ".cache" / "backfill_report.json"
JOURNAL_FILE = ROOT / ".cache" / "backfill_journal.jsonl"   # une ligne par écriture : de quoi tout annuler si besoin

# Colonnes que le script a le droit de remplir (quand elles sont vides), par table.
FILLABLE = {
    "movies": ("tmdb_id", "imdb_id", "release_date", "trailer_url", "runtime_minutes", "director", "actors",
               "overview", "original_language", "average_popularity_cast", "average_popularity_director"),
    "series": ("imdb_id", "creators", "actors", "overview", "episode_runtimes", "trailer_url", "countries",
               "average_popularity_cast"),
}
TITLE_COLUMN = {"movies": "title", "series": "title"}
# Colonnes lues dans la base : de quoi identifier la ligne + celles qu'on a le droit de remplir.
# tmdb_id doit toujours en faire partie, même pour les séries (où on ne le remplit pas).
READ_COLUMNS = {table: tuple(dict.fromkeys(("id", TITLE_COLUMN[table], "start_year", "tmdb_id", *FILLABLE[table])))
                for table in FILLABLE}
TMDB_KIND = {"movies": "movie", "series": "tv"}
CANDIDATE_YEAR_GAP = 1          # écart d'année toléré entre la base et TMDB
DOMINANCE = 3                   # un candidat l'emporte s'il a au moins 3 fois les votes du suivant


# --------------------------------------------------------------------------- valeurs venues de TMDB
def is_missing(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or (isinstance(value, float) and value != value)


def movie_values(d: dict) -> dict:
    """Ce que TMDB sait d'un film, avec les mêmes règles que sync_tmdb.build_movie_row."""
    credits = d.get("credits") or {}
    cast = (credits.get("cast") or [])[:10]
    directors = [c for c in (credits.get("crew") or []) if c.get("job") == "Director"]
    release = d.get("release_date") or ""
    return {
        "tmdb_id": d.get("id"),
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id") or None,
        "release_date": release if len(release) >= 10 else None,
        "trailer_url": sync_tmdb.pick_trailer(d.get("videos")),
        "runtime_minutes": d.get("runtime") or None,
        "director": sync_tmdb._names(directors) or None,
        "actors": sync_tmdb._names(cast) or None,
        "overview": (d.get("overview") or "").strip() or None,
        "original_language": d.get("original_language") or None,
        "average_popularity_cast": sync_tmdb._avg_popularity(cast),
        "average_popularity_director": sync_tmdb._avg_popularity(directors),
    }


def series_values(d: dict) -> dict:
    """Ce que TMDB sait d'une série, avec les mêmes règles que sync_tmdb.build_series_row."""
    cast = ((d.get("credits") or {}).get("cast") or [])[:8]
    countries = ", ".join(sync_tmdb.COUNTRIES.get(c, c) for c in d.get("origin_country") or [])
    return {
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or None,
        "creators": sync_tmdb._names(d.get("created_by") or []) or None,
        "actors": sync_tmdb._names(cast) or None,
        "overview": (d.get("overview") or "").strip() or None,
        "episode_runtimes": sync_tmdb._episode_runtimes(d),
        "trailer_url": sync_tmdb.pick_trailer(d.get("videos")),
        "countries": countries or None,
        "average_popularity_cast": sync_tmdb._avg_popularity(cast),
    }


VALUES = {"movies": movie_values, "series": series_values}


def fill_patch(table: str, row: dict, values: dict) -> dict:
    """Les seules modifications permises : colonnes vides en base ET renseignées chez TMDB."""
    return {col: values[col] for col in FILLABLE[table]
            if is_missing(row.get(col)) and not is_missing(values.get(col))}


# --------------------------------------------------------------------------- recherche d'un film sans tmdb_id
STOP_WORDS = frozenset("le la les l the un une des de du et and a an".split())
ROMAN = {"ii": "2", "iii": "3", "iv": "4"}
MAX_CANDIDATES = 5            # nombre de fiches TMDB examinées par film
MAX_YEAR_GAP = 2              # écart d'année maximal ; 2 n'est accepté que si le réalisateur est confirmé
SIMILAR_NAME = 0.82           # ressemblance minimale de deux noms écrits différemment (translittération)


def _year(release_date: str | None) -> int | None:
    return int(release_date[:4]) if release_date and release_date[:4].isdigit() else None


def canon(text: str | None) -> tuple[str, ...]:
    """Titre ramené à l'essentiel : sans accents, ponctuation, articles ni « et / & », chiffres romains en chiffres."""
    tokens = [ROMAN.get(t, t) for t in sync_tmdb._norm(text or "").split()]
    return tuple(t for t in tokens if t not in STOP_WORDS)


def main_title(title: str) -> str:
    """« Dune : Première partie » -> « Dune » ; « Kill your darlings - Obsession meurtrière » -> « Kill your darlings »."""
    return re.split(r"\s*(?::|\s[-–—]\s)\s*", title, maxsplit=1)[0].strip()


def title_tier(title: str, result: dict) -> int | None:
    """1 = titre identique, 2 = identique à l'article / ponctuation près, 3 = seul le titre principal correspond."""
    names = [result.get("title"), result.get("original_title")]
    if sync_tmdb._norm(title) in {sync_tmdb._norm(n or "") for n in names}:
        return 1
    wanted = canon(title)
    if wanted and wanted in {canon(n) for n in names}:
        return 2
    main = canon(main_title(title))
    if main and main != wanted and main in {canon(n) for n in names}:
        return 3
    return None


def same_person(a: str, b: str) -> bool:
    """Même personne malgré les différences d'écriture : O'Connor / OConnor, « Kornél Mundruczó » / « Mundruczó Kornél »,
    Mike / Michael Rianda, Ilya Naishuller / Naïchouller."""
    ta, tb = sync_tmdb._norm(a).split(), sync_tmdb._norm(b).split()
    if not ta or not tb:
        return False
    if "".join(ta) == "".join(tb) or sorted(ta) == sorted(tb) or ta[-1] == tb[-1]:
        return True
    return SequenceMatcher(None, "".join(ta), "".join(tb)).ratio() >= SIMILAR_NAME


def _latin(name: str) -> bool:
    return bool(re.search(r"[a-z]", sync_tmdb._norm(name)))


def director_verdict(db_director: str | None, tmdb_director: str | None) -> str:
    """« ok » : au moins un réalisateur en commun ; « inconnu » : on ne peut pas comparer (liste vide, ou noms écrits
    en caractères non latins chez TMDB) ; « différent » : aucun en commun."""
    mine = [n.strip() for n in (db_director or "").split(",") if n.strip()]
    theirs = [n.strip() for n in (tmdb_director or "").split(",") if n.strip() and _latin(n)]
    if not mine or not theirs:
        return "inconnu"
    return "ok" if any(same_person(a, b) for a in mine for b in theirs) else "différent"


def candidate_pool(tmdb, title: str, year: int) -> list[dict]:
    """Tous les films TMDB dont le titre correspond et dont l'année est proche, du plus sûr au moins sûr."""
    queries = [(title, "fr-FR", year), (title, "en-US", year), (title, "fr-FR", None)]
    if main_title(title) != title:
        queries += [(main_title(title), "fr-FR", year), (main_title(title), "en-US", year)]
    found: dict[int, dict] = {}
    for query, language, only_year in queries:
        params = {"query": query, "language": language, "include_adult": "false"}
        if only_year:
            params["year"] = only_year
        for result in (tmdb.get("/search/movie", **params) or {}).get("results", []):
            result_year, tier = _year(result.get("release_date")), title_tier(title, result)
            if tier is None or result_year is None or abs(result_year - year) > MAX_YEAR_GAP:
                continue
            found.setdefault(result["id"], {"id": result["id"], "title": result.get("title"),
                                            "date": result.get("release_date"), "votes": result.get("vote_count") or 0,
                                            "tier": tier, "gap": abs(result_year - year)})
    return sorted(found.values(), key=lambda c: (c["tier"], c["gap"], -c["votes"]))


def acceptable(candidate: dict, verdict: str) -> bool:
    if verdict == "différent":
        return False
    if candidate["gap"] >= 2 or candidate["tier"] == 3:      # indices plus faibles : le réalisateur doit être confirmé
        return verdict == "ok" and candidate["gap"] <= (2 if candidate["tier"] < 3 else 0)
    return True


def find_movie(tmdb, row: dict) -> dict:
    """Cherche le film sur TMDB. Renvoie {"status": "ok" | "introuvable" | "réalisateur différent" | "ambigu",
    "id", "details", "detail", "candidates"} ; les candidats examinés servent au rapport."""
    pool = candidate_pool(tmdb, row["title"], row["start_year"])
    examined, accepted = [], []
    for candidate in pool[:MAX_CANDIDATES]:
        details = tmdb.details("movie", candidate["id"])
        if not details:
            examined.append({**candidate, "verdict": "fiche absente"})
            continue
        director = movie_values(details)["director"]
        verdict = director_verdict(row.get("director"), director)
        examined.append({**candidate, "verdict": verdict, "director": director})
        if acceptable(candidate, verdict):
            accepted.append((candidate, details))
    if not pool:
        return {"status": "introuvable", "detail": "aucun candidat", "candidates": []}
    if not accepted:
        return {"status": "réalisateur différent", "candidates": examined,
                "detail": f"base : {row.get('director')} / TMDB : " + " ; ".join(
                    f"{c['id']} {c.get('director')}" for c in examined[:3])}
    best, details = accepted[0]
    rivals = [c for c, _ in accepted[1:] if (c["tier"], c["gap"]) == (best["tier"], best["gap"])]
    if rivals and not (best["votes"] >= 10 and best["votes"] >= DOMINANCE * max(rivals[0]["votes"], 1)):
        return {"status": "ambigu", "candidates": examined,
                "detail": "ambigu : " + ", ".join(str(c["id"]) for c in [best, *rivals][:4])}
    return {"status": "ok", "id": best["id"], "details": details, "detail": "", "candidates": examined}


def parse_manual(pairs) -> dict:
    """["54=335977", "229=tt8503618"] -> {54: 335977, 229: "tt8503618"} : numéro de ligne -> numéro TMDB ou IMDb."""
    manual = {}
    for pair in pairs or []:
        row_id, _, target = pair.partition("=")
        if not row_id.isdigit() or not (target.isdigit() or re.fullmatch(r"tt\d+", target)):
            raise ValueError(f"« {pair} » : attendu LIGNE=NUMÉRO_TMDB ou LIGNE=ttNUMÉRO_IMDB")
        manual[int(row_id)] = int(target) if target.isdigit() else target
    return manual


def resolve_manual(tmdb, row: dict, target) -> dict:
    """Identifiant choisi à la main : numéro TMDB, ou numéro IMDb (tt…) que TMDB convertit. Seule l'année est vérifiée."""
    tmdb_id = target
    if isinstance(target, str):
        found = (tmdb.get(f"/find/{target}", external_source="imdb_id") or {}).get("movie_results") or []
        if not found:
            return {"status": "introuvable", "detail": f"{target} est inconnu de TMDB", "candidates": []}
        tmdb_id = found[0]["id"]
    details = tmdb.details("movie", tmdb_id)
    if not details:
        return {"status": "fiche TMDB absente", "detail": f"tmdb_id {tmdb_id}", "candidates": []}
    year = _year(details.get("release_date"))
    if year is None or abs(year - row["start_year"]) > MAX_YEAR_GAP:
        return {"status": "année différente", "candidates": [],
                "detail": f"base : {row['start_year']} / TMDB : {details.get('release_date')} (tmdb_id {tmdb_id})"}
    return {"status": "ok", "id": tmdb_id, "details": details, "detail": "", "candidates": []}


# --------------------------------------------------------------------------- traitement
def _row_report(table: str, row: dict, status: str, detail: str = "", **extra) -> dict:
    return {"table": table, "id": row["id"], "title": row.get(TITLE_COLUMN[table]), "year": row.get("start_year"),
            "status": status, "detail": detail, **extra}


def write_journal(table: str, row: dict, patch: dict) -> None:
    JOURNAL_FILE.parent.mkdir(exist_ok=True)
    entry = {"table": table, "id": row["id"], "title": row.get(TITLE_COLUMN[table]), "filled": patch}
    with JOURNAL_FILE.open("a", encoding="utf-8") as journal:
        journal.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def process_table(table: str, tmdb, db, args, report: list[dict], stats: Counter) -> None:
    rows = db.select_all(table, columns=",".join(READ_COLUMNS[table]))
    taken = {r["tmdb_id"]: r["id"] for r in rows if r.get("tmdb_id")}   # tmdb_id est unique en base
    if args.verify:
        todo = [r for r in rows if r.get("tmdb_id") and r.get("imdb_id")]
    else:
        todo = [r for r in rows if any(is_missing(r.get(col)) for col in FILLABLE[table])]
    todo.sort(key=lambda r: bool(r.get("tmdb_id")))               # sans tmdb_id d'abord (tri stable)
    manual = parse_manual(getattr(args, "set", None)) if table == "movies" else {}
    if manual:
        todo = [r for r in rows if r["id"] in manual]
        missing = set(manual) - {r["id"] for r in todo}
        for row_id in sorted(missing):
            stats["ligne inconnue"] += 1
            report.append({"table": table, "id": row_id, "title": None, "year": None, "status": "ligne inconnue", "detail": ""})
    if args.limit:
        todo = todo[:args.limit]
    print(f"\n{table} : {len(rows)} lignes, {len(todo)} à traiter" + (" (essai : rien ne sera écrit)" if args.dry_run else ""))

    for n, row in enumerate(todo, 1):
        if n % 50 == 0:
            print(f"  {n}/{len(todo)}…")
        tmdb_id, details = row.get("tmdb_id"), None
        if manual:                                                # numéro choisi à la main (--set)
            match = resolve_manual(tmdb, row, manual[row["id"]]) if not tmdb_id else \
                {"status": "déjà identifié", "detail": f"tmdb_id {tmdb_id}", "candidates": []}
        elif not tmdb_id and table != "movies":                   # aucune série dans ce cas aujourd'hui
            match = {"status": "sans tmdb_id", "detail": "la recherche par titre n'existe que pour les films", "candidates": []}
        elif not tmdb_id:                                         # films du catalogue d'origine
            match = find_movie(tmdb, row)
        else:
            match = {"status": "ok", "id": tmdb_id, "details": None}
        if match["status"] != "ok":
            stats[match["status"]] += 1
            report.append(_row_report(table, row, match["status"], match["detail"], candidates=match["candidates"]))
            continue
        tmdb_id, details = match["id"], match["details"]
        if not row.get("tmdb_id") and tmdb_id in taken:
            stats["doublon"] += 1
            report.append(_row_report(table, row, "doublon", f"tmdb_id {tmdb_id} déjà utilisé par la ligne {taken[tmdb_id]}"))
            continue
        details = details or tmdb.details(TMDB_KIND[table], tmdb_id)
        if not details:
            stats["fiche TMDB absente"] += 1
            report.append(_row_report(table, row, "fiche TMDB absente", f"tmdb_id {tmdb_id}"))
            continue
        values = VALUES[table](details)
        if row.get("imdb_id") and values.get("imdb_id") and row["imdb_id"] != values["imdb_id"]:
            stats["imdb_id incohérent"] += 1
            report.append(_row_report(table, row, "imdb_id incohérent",
                                      f"base : {row['imdb_id']} / TMDB : {values['imdb_id']}", tmdb_id=tmdb_id))
        if args.verify:
            stats["vérifié"] += 1
            continue
        patch = fill_patch(table, row, {**values, "tmdb_id": tmdb_id})
        if not patch:
            stats["rien à remplir"] += 1
            continue
        if args.dry_run:
            print(f"  {row[TITLE_COLUMN[table]]} ({row.get('start_year')}) → " + ", ".join(
                f"{col}={patch[col]}" for col in ("tmdb_id", "imdb_id") if col in patch)
                + f"  [+{len(patch)} champ(s)]")
        else:
            try:
                db.update(table, {**patch, "updated_at": sync_tmdb._now()}, id=f"eq.{row['id']}")
            except SupabaseError as exc:
                stats["erreur d'écriture"] += 1
                report.append(_row_report(table, row, "erreur d'écriture", str(exc)[:200]))
                continue
            write_journal(table, row, patch)
        if "tmdb_id" in patch:
            taken[tmdb_id] = row["id"]
        stats["ligne à compléter (essai)" if args.dry_run else "ligne complétée"] += 1
        for col in patch:
            stats[f"champ {col}"] += 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kind", choices=["movies", "series", "all"], default="all")
    parser.add_argument("--dry-run", action="store_true", help="cherche sur TMDB mais n'écrit rien dans Supabase")
    parser.add_argument("--verify", action="store_true", help="vérifie seulement les couples tmdb_id / imdb_id existants")
    parser.add_argument("--limit", type=int, default=0, help="nombre maximal de lignes par table (essais)")
    parser.add_argument("--set", nargs="+", metavar="LIGNE=ID", help="films à identifier à la main : numéro de ligne = "
                        "numéro TMDB ou IMDb (ex. 54=335977 229=tt8503618) ; seule l'année est vérifiée")
    args = parser.parse_args(argv)
    try:
        parse_manual(args.set)
    except ValueError as exc:
        parser.error(str(exc))

    load_env()
    tmdb = sync_tmdb.TMDBClient(os.environ.get("TMDB_READ_TOKEN"), os.environ.get("TMDB_API_KEY"))
    db = from_env("SUPABASE_SERVICE_KEY")

    tables = ["movies", "series"] if args.kind == "all" else [args.kind]
    report: list[dict] = []
    stats: Counter = Counter()
    try:
        for table in tables:
            process_table(table, tmdb, db, args, report, stats)
    except KeyboardInterrupt:
        print("\nInterrompu : ce qui est déjà écrit est conservé, relancez pour continuer.")
    finally:
        REPORT_FILE.parent.mkdir(exist_ok=True)
        REPORT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== Résumé ===")
    for label, count in sorted(stats.items()):
        print(f"  {label} : {count}")
    print(f"Rapport détaillé : {REPORT_FILE} ({len(report)} cas à relire)")
    print(f"Journal des écritures : {JOURNAL_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
