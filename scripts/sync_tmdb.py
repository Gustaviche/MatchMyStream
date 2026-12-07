#!/usr/bin/env python3
"""Ajoute dans Supabase les nouveaux films / séries depuis l'API TMDB.

Reprend la méthode du notebook d'origine : sélection via /discover (langues en + fr),
détails en fr-FR, bande-annonce YouTube, note et nombre de votes IMDB (via
title.ratings.tsv.gz), texte indexé (search_text) et lemmatisation spaCy pour les séries.

Usage :
    python scripts/sync_tmdb.py --dry-run                  # liste ce qui serait ajouté
    python scripts/sync_tmdb.py                            # films + séries depuis la dernière synchro
    python scripts/sync_tmdb.py --kind movies --since 2025-01-01 --limit 20
    python scripts/sync_tmdb.py --refresh-series           # met aussi à jour les séries en cours

Variables (fichier .env) : TMDB_READ_TOKEN (ou TMDB_API_KEY), SUPABASE_URL, SUPABASE_SERVICE_KEY.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import unicodedata
from pathlib import Path
from statistics import mean

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from supabase_rest import from_env, load_env  # noqa: E402

TMDB = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/w500"
IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
LANGUAGES = ("en", "fr")  # comme le notebook : séries/films originaux en anglais et en français
VIDEO_LANGS = "fr,en,null"

COUNTRIES = {
    "US": "États-Unis", "GB": "Royaume-Uni", "CA": "Canada", "FR": "France", "AU": "Australie",
    "BE": "Belgique", "IT": "Italie", "NG": "Nigéria", "JP": "Japon", "ES": "Espagne", "IE": "Irlande",
    "DE": "Allemagne", "ZA": "Afrique du Sud", "MX": "Mexique", "NZ": "Nouvelle-Zélande",
    "TR": "Turquie", "IL": "Israël", "KR": "Corée du Sud", "CN": "Chine", "IN": "Inde",
    "SE": "Suède", "DK": "Danemark", "NO": "Norvège", "BR": "Brésil", "NL": "Pays-Bas", "CH": "Suisse",
}


# --------------------------------------------------------------------------- TMDB
class TMDBClient:
    def __init__(self, token: str | None = None, api_key: str | None = None,
                 session: requests.Session | None = None, pause: float = 0.03):
        if not (token or api_key):
            raise SystemExit("TMDB_READ_TOKEN (ou TMDB_API_KEY) manquant : voir .env.example.")
        self.session = session or requests.Session()
        self.headers = {"accept": "application/json"}
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        self.api_key = None if token else api_key
        self.pause = pause

    def get(self, path: str, **params):
        if self.api_key:
            params["api_key"] = self.api_key
        for attempt in range(5):
            resp = self.session.get(f"{TMDB}{path}", params=params, headers=self.headers, timeout=30)
            if resp.status_code == 429:
                time.sleep(float(resp.headers.get("Retry-After", 2)))
                continue
            if resp.status_code >= 500:
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            time.sleep(self.pause)
            return resp.json()
        raise RuntimeError(f"TMDB : échecs répétés sur {path}")

    def discover(self, kind: str, **params):
        """Parcourt toutes les pages de /discover/{kind} (TMDB plafonne à 500 pages)."""
        page = 1
        while True:
            data = self.get(f"/discover/{kind}", page=page, **params)
            if not data:
                return
            yield from data.get("results", [])
            if page >= min(data.get("total_pages", 1), 500):
                return
            page += 1

    def genre_map(self, kind: str, language: str) -> dict[int, str]:
        data = self.get(f"/genre/{kind}/list", language=language) or {}
        return {g["id"]: g["name"] for g in data.get("genres", [])}

    def details(self, kind: str, tmdb_id: int):
        return self.get(f"/{kind}/{tmdb_id}", language="fr-FR",
                        append_to_response="credits,videos,external_ids", include_video_language=VIDEO_LANGS)


# --------------------------------------------------------------------------- IMDB
def load_imdb_ratings(path: str | None = None, cache_dir: Path = ROOT / ".cache", max_age_days: int = 7):
    """Renvoie un DataFrame indexé par tconst (colonnes averageRating, numVotes)."""
    import pandas as pd

    if path is None:
        cache_dir.mkdir(exist_ok=True)
        target = cache_dir / "title.ratings.tsv.gz"
        if not target.exists() or time.time() - target.stat().st_mtime > max_age_days * 86400:
            print("Téléchargement de title.ratings.tsv.gz (IMDB)…")
            with requests.get(IMDB_RATINGS_URL, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(target, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        path = str(target)
    return pd.read_csv(path, sep="\t").set_index("tconst")


def imdb_lookup(ratings, imdb_id: str | None):
    """(note, votes) pour un tconst IMDB, ou None."""
    if not imdb_id or imdb_id not in ratings.index:
        return None
    row = ratings.loc[imdb_id]
    return float(row["averageRating"]), int(row["numVotes"])


# --------------------------------------------------------------------------- construction des lignes
def _clean(text) -> str:
    """Espaces normalisés et caractères invisibles retirés (TMDB met parfois une marque U+200E devant un titre)."""
    visible = "".join(c for c in (text or "") if unicodedata.category(c) != "Cf")
    return " ".join(visible.split())


def join_text(*parts) -> str:
    return " ".join(p for p in (_clean(x) for x in parts) if p)


def _names(people, limit: int | None = None) -> str:
    seen = dict.fromkeys(p["name"] for p in people if p.get("name"))
    return ", ".join(list(seen)[:limit])


def _avg_popularity(people):
    values = [p["popularity"] for p in people if p.get("popularity") is not None]
    return round(mean(values), 4) if values else None


def pick_trailer(videos) -> str | None:
    """Meilleure vidéo YouTube : bande-annonce officielle > bande-annonce > teaser > reste."""
    yt = [v for v in (videos or {}).get("results", []) if v.get("site") == "YouTube" and v.get("key")]
    if not yt:
        return None
    best = min(yt, key=lambda v: (v.get("type") != "Trailer", v.get("type") != "Teaser", not v.get("official")))
    return f"https://www.youtube.com/watch?v={best['key']}"


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def build_movie_row(d: dict, genres_en: dict[int, str], imdb: tuple[float, int]) -> dict | None:
    overview = (d.get("overview") or "").strip()
    release = d.get("release_date") or ""
    title = _clean(d.get("title"))
    if not (title and overview and d.get("poster_path") and len(release) >= 10):
        return None
    credits = d.get("credits") or {}
    cast = (credits.get("cast") or [])[:10]
    directors = [c for c in (credits.get("crew") or []) if c.get("job") == "Director"]
    genres = ", ".join(genres_en.get(g["id"], g["name"]) for g in d.get("genres", []))
    director, actors = _names(directors), _names(cast)
    return {
        "tmdb_id": d["id"],
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id"),
        "title": title,
        "start_year": int(release[:4]),
        "release_date": release,
        "director": director,
        "actors": actors,
        "overview": overview,
        "genres": genres,
        "runtime_minutes": d.get("runtime") or None,
        "imdb_rating": imdb[0],
        "imdb_votes": imdb[1],
        "original_language": d.get("original_language"),
        "average_popularity_cast": _avg_popularity(cast),
        "average_popularity_director": _avg_popularity(directors),
        "popularity": d.get("popularity"),
        "poster_url": IMG + d["poster_path"],
        "trailer_url": pick_trailer(d.get("videos")),
        "search_text": join_text(title, overview, genres, director, actors),
        "updated_at": _now(),
    }


def _episode_runtimes(d: dict) -> str | None:
    runtimes = d.get("episode_run_time") or []
    if not runtimes:  # TMDB a déprécié ce champ : repli sur le dernier épisode diffusé
        last = (d.get("last_episode_to_air") or {}).get("runtime")
        runtimes = [last] if last else []
    return ", ".join(str(r) for r in runtimes) or None


def build_series_row(d: dict, imdb: tuple[float, int], lemmatize=None) -> dict | None:
    overview = (d.get("overview") or "").strip()
    first = d.get("first_air_date") or ""
    name = _clean(d.get("name"))
    if not (name and d.get("poster_path") and len(first) >= 4):
        return None
    credits = d.get("credits") or {}
    cast = (credits.get("cast") or [])[:8]
    creators = _names(d.get("created_by") or [])
    actors = _names(cast)
    genres = ", ".join(g["name"] for g in d.get("genres", []))
    countries = ", ".join(COUNTRIES.get(c, c) for c in d.get("origin_country") or [])
    text = join_text(name, creators, actors, overview, genres, countries)
    last = d.get("last_air_date") or ""
    return {
        "tmdb_id": d["id"],
        "imdb_id": (d.get("external_ids") or {}).get("imdb_id"),
        "title": name,
        "start_year": int(first[:4]),
        "end_year": int(last[:4]) if len(last) >= 4 else None,
        "in_production": d.get("in_production"),
        "creators": creators or None,
        "actors": actors or None,
        "overview": overview or None,
        "genres": genres,
        "countries": countries or None,
        "episode_runtimes": _episode_runtimes(d),
        "average_popularity_cast": _avg_popularity(cast),
        "number_of_seasons": d.get("number_of_seasons"),
        "number_of_episodes": d.get("number_of_episodes"),
        "imdb_rating": imdb[0],
        "imdb_votes": imdb[1],
        "popularity": d.get("popularity"),
        "poster_url": IMG + d["poster_path"],
        "trailer_url": pick_trailer(d.get("videos")),
        "search_text": text,
        "lemmatized_text": lemmatize(text) if lemmatize else text,
        "updated_at": _now(),
    }


def make_lemmatizer():
    """Lemmatiseur spaCy (fr_core_news_sm) comme dans le notebook ; None si indisponible."""
    try:
        import spacy
        nlp = spacy.load("fr_core_news_sm")
    except Exception:
        print("spaCy / fr_core_news_sm absent : lemmatized_text = search_text "
              "(pip install spacy && python -m spacy download fr_core_news_sm).")
        return None
    return lambda text: " ".join(tok.lemma_ for tok in nlp(text))


# --------------------------------------------------------------------------- synchronisation
def _norm(title: str) -> str:
    """Clé de comparaison des titres : sans accents, ponctuation ni caractères invisibles.

    Les films du catalogue d'origine n'ont ni tmdb_id ni imdb_id : le titre + l'année sont leur seule identité.
    """
    base = unicodedata.normalize("NFKD", _clean(title)).casefold()
    base = "".join(c for c in base if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in base).split())


STATE_FILE = ROOT / ".cache" / "sync_state.json"


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(table: str, date: str) -> None:
    """Mémorise la date couverte par une synchro COMPLÈTE (jamais après --limit ni --dry-run)."""
    state = load_state()
    state[table] = max(date, state.get(table, ""))
    STATE_FILE.parent.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def default_since(db, table: str) -> str:
    """Date de départ par défaut.

    1. dernière synchro complète (fichier .cache/sync_state.json) moins 30 jours de marge ;
    2. sinon 1er janvier de la dernière année du catalogue d'origine (lignes importées des CSV : films sans
       tmdb_id, séries sans imdb_id) : cette dernière année est incomplète, les doublons sont écartés ensuite.
    On n'utilise PAS la date maximale en base : après un essai avec --limit elle avance trop loin
    et la synchro suivante sauterait tout ce qui précède.
    """
    saved = load_state().get(table)
    if saved:
        return (dt.date.fromisoformat(saved) - dt.timedelta(days=30)).isoformat()
    if table == "movies":
        last = db.select("movies", select="start_year", tmdb_id="is.null", order="start_year.desc", limit=1)
        return f"{last[0]['start_year']}-01-01" if last else "2000-01-01"
    last = db.select("series", select="start_year", imdb_id="is.null", order="start_year.desc", limit=1)
    return f"{last[0]['start_year']}-01-01" if last else "1989-01-01"


def sync_movies(tmdb, db, ratings, args) -> list[dict]:
    since = args.since or default_since(db, "movies")
    print(f"Films : candidats TMDB du {since} au {args.until}")
    known = db.select_all("movies", columns="tmdb_id,title,start_year")
    known_ids = {r["tmdb_id"] for r in known if r["tmdb_id"]}
    known_titles = {(_norm(r["title"]), r["start_year"]) for r in known}
    genres_en = tmdb.genre_map("movie", "en")
    rows: dict[int, dict] = {}
    for lang in LANGUAGES:
        for item in tmdb.discover("movie", language="fr-FR", with_original_language=lang, sort_by="popularity.desc",
                                  **{"primary_release_date.gte": since, "primary_release_date.lte": args.until,
                                     "vote_count.gte": args.tmdb_min_votes}):
            if item["id"] in known_ids or item["id"] in rows:
                continue
            d = tmdb.details("movie", item["id"])
            if not d:
                continue
            imdb = imdb_lookup(ratings, (d.get("external_ids") or {}).get("imdb_id"))
            if not imdb or imdb[0] < args.min_rating or imdb[1] < args.min_votes:
                continue
            row = build_movie_row(d, genres_en, imdb)
            if row and (_norm(row["title"]), row["start_year"]) not in known_titles:
                rows[row["tmdb_id"]] = row
            if args.limit and len(rows) >= args.limit:
                return list(rows.values())
    return list(rows.values())


def sync_series(tmdb, db, ratings, args) -> list[dict]:
    since = args.since or default_since(db, "series")
    print(f"Séries : candidates TMDB du {since} au {args.until}")
    known = db.select_all("series", columns="tmdb_id,in_production")
    known_ids = {r["tmdb_id"] for r in known}
    lemmatize = make_lemmatizer()
    rows: dict[int, dict] = {}

    def add(tmdb_id):
        d = tmdb.details("tv", tmdb_id)
        if not d:
            return
        imdb = imdb_lookup(ratings, (d.get("external_ids") or {}).get("imdb_id"))
        row = build_series_row(d, imdb, lemmatize) if imdb else None
        if row:
            rows[tmdb_id] = row

    for lang in LANGUAGES:
        for item in tmdb.discover("tv", language="fr-FR", with_original_language=lang, sort_by="popularity.desc",
                                  **{"first_air_date.gte": since, "first_air_date.lte": args.until,
                                     "vote_average.gte": 7.0, "vote_average.lte": 10.0, "vote_count.gte": 100}):
            if item["id"] not in known_ids and item["id"] not in rows:
                add(item["id"])
                if args.limit and len(rows) >= args.limit:
                    return list(rows.values())
    if args.refresh_series:
        in_prod = [r["tmdb_id"] for r in known if r.get("in_production")]
        print(f"Mise à jour de {len(in_prod)} séries en cours de production")
        for tmdb_id in in_prod:
            add(tmdb_id)
    return list(rows.values())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", choices=("movies", "series", "all"), default="all")
    ap.add_argument("--since", help="date de début YYYY-MM-DD (défaut : dernière synchro complète, sinon fin du catalogue d'origine)")
    ap.add_argument("--until", default=dt.date.today().isoformat())
    # Seuils films : déduits des CSV existants (min. observé 6,1 / 4 646 votes IMDB) -> à ajuster.
    ap.add_argument("--min-rating", type=float, default=6.1, help="note IMDB minimale (films)")
    ap.add_argument("--min-votes", type=int, default=4500, help="votes IMDB minimum (films)")
    ap.add_argument("--tmdb-min-votes", type=int, default=300, help="pré-filtre TMDB vote_count (films)")
    ap.add_argument("--refresh-series", action="store_true", help="met aussi à jour les séries en production")
    ap.add_argument("--imdb-ratings", help="chemin d'un title.ratings.tsv(.gz) local (sinon téléchargé)")
    ap.add_argument("--limit", type=int, help="nombre max de lignes à ajouter par type (tests)")
    ap.add_argument("--dry-run", action="store_true", help="n'écrit rien dans Supabase")
    args = ap.parse_args()

    load_env()
    tmdb = TMDBClient(os.environ.get("TMDB_READ_TOKEN"), os.environ.get("TMDB_API_KEY"))
    db = from_env("SUPABASE_SERVICE_KEY")
    ratings = load_imdb_ratings(args.imdb_ratings)

    jobs = []
    if args.kind in ("movies", "all"):
        jobs.append(("movies", sync_movies(tmdb, db, ratings, args)))
    if args.kind in ("series", "all"):
        jobs.append(("series", sync_series(tmdb, db, ratings, args)))

    for table, rows in jobs:
        label = "title"
        print(f"\n{table} : {len(rows)} ligne(s) à écrire")
        for r in rows[:15]:
            print(f"  - {r[label]} ({r['start_year']})  IMDB {r['imdb_rating']} / {r['imdb_votes']} votes")
        if rows and not args.dry_run:
            db.upsert(table, rows, on_conflict="tmdb_id")
            print(f"  -> {len(rows)} ligne(s) écrites dans {table}")
        if not args.dry_run and not args.limit:
            save_state(table, args.until)
    if args.dry_run:
        print("\n(dry-run : rien n'a été écrit)")
    elif any(rows for _, rows in jobs) and not args.limit:
        print("\nPensez à calculer les vecteurs des nouveaux titres (recherche par description) :"
              "\n    python3 scripts/embed_catalog.py")


if __name__ == "__main__":
    main()
