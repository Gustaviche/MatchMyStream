#!/usr/bin/env python3
"""Fabrique le fond d'écran de l'app : une mosaïque d'affiches de films et/ou de séries du catalogue.

Les affiches viennent de Supabase (colonne poster_url, images hébergées par TMDB) ; elles sont téléchargées une fois
(cache dans .cache/posters), recadrées en 2:3, assemblées en grille, assombries pour que le texte de l'app reste lisible,
puis enregistrées dans static/wallpaper.jpg, que Streamlit sert directement (voir app.py et .streamlit/config.toml).

Usage :
    python3 scripts/make_wallpaper.py                          # 24 × 9 affiches, les films les plus populaires
    python3 scripts/make_wallpaper.py --kinds movies,series    # moitié films, moitié séries
    python3 scripts/make_wallpaper.py --select recent          # les plus récents (popular, rated, recent, random)
    python3 scripts/make_wallpaper.py --cols 30 --rows 11 --tile-width 150 --dim 0.45
    python3 scripts/make_wallpaper.py --dry-run                # liste les titres choisis, sans rien télécharger
    python3 scripts/make_wallpaper.py --source csv             # lit df_films.csv / df_series.csv au lieu de Supabase

Prérequis : pip3 install Pillow requests ; variables .env : SUPABASE_URL et SUPABASE_ANON_KEY (lecture seule suffit).
Le rapport colonnes/lignes de 24 × 9 donne du 16:9 (affiches 2:3) : l'image remplit un écran sans déformation.
"""
from __future__ import annotations

import argparse
import random
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

POSTER_RATIO = 1.5                                   # hauteur / largeur d'une affiche
TMDB_WIDTHS = (92, 154, 185, 342, 500, 780)          # tailles proposées par le CDN d'images de TMDB
POOL_FACTOR = 1.3                                    # affiches candidates en plus, pour remplacer celles qui échouent
SELECTIONS = ("popular", "rated", "recent", "random")
DEFAULT_OUTPUT = ROOT / "static" / "wallpaper.jpg"
CACHE_DIR = ROOT / ".cache" / "posters"


# ---------------------------------------------------------------------------- choix des titres
def load_candidates(source: str, kinds: list[str]) -> dict[str, list[dict]]:
    """{type: [{title, year, poster_url, popularity, votes, rating}]} lu dans Supabase ou dans les CSV locaux."""
    out: dict[str, list[dict]] = {}
    if source == "csv":
        import pandas as pd
        files = {"movies": ("df_films.csv", "title_y", "poster_path"), "series": ("df_series.csv", "name", "poster_path")}
        for kind in kinds:
            name, title_col, poster_col = files[kind]
            df = pd.read_csv(ROOT / name)
            out[kind] = [{"title": r[title_col], "year": r.get("startYear"), "poster_url": r[poster_col],
                          "popularity": r.get("popularity"), "votes": r.get("numVotes"), "rating": r.get("averageRating")}
                         for _, r in df.iterrows()]
        return out
    from supabase_rest import load_env, SupabaseREST
    import os
    load_env()
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("SUPABASE_SERVICE_KEY")
    if not (url and key):
        raise SystemExit("Variables manquantes : SUPABASE_URL et SUPABASE_ANON_KEY (voir .env.example).")
    client = SupabaseREST(url, key)
    for kind in kinds:
        title_field = "title" if kind == "movies" else "name"
        rows = client.select_all(kind, columns=f"id,{title_field},start_year,poster_url,popularity,votes,rating")
        out[kind] = [{"title": r[title_field], "year": r.get("start_year"), "poster_url": r.get("poster_url"),
                      "popularity": r.get("popularity"), "votes": r.get("votes"), "rating": r.get("rating")}
                     for r in rows]
    return out


def _num(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return float("-inf")
    return number if number == number else float("-inf")        # NaN -> -inf (classé en dernier)


def _sort_key(mode: str) -> Callable[[dict], tuple]:
    if mode == "rated":
        return lambda c: (_num(c["rating"]), _num(c["votes"]))
    if mode == "recent":
        return lambda c: (_num(c["year"]), _num(c["popularity"]))
    return lambda c: (_num(c["popularity"]), _num(c["rating"]))


def select_candidates(by_kind: dict[str, list[dict]], count: int, mode: str = "popular", seed: int = 7) -> list[dict]:
    """`count` titres à afficher (plus une réserve), mélangés pour que la grille ne suive pas le classement.

    Sans affiche ou avec une affiche déjà prise : ignoré. Plusieurs types : parts égales (films / séries).
    """
    if mode not in SELECTIONS:
        raise ValueError(f"mode inconnu : {mode}")
    rng = random.Random(seed)
    pool_size = int(count * POOL_FACTOR) + 1
    per_kind = -(-pool_size // len(by_kind))                         # division arrondie au-dessus
    picked: list[dict] = []
    seen: set[str] = set()
    for kind, candidates in by_kind.items():
        usable = [{**c, "kind": kind} for c in candidates
                  if isinstance(c.get("poster_url"), str) and c["poster_url"].startswith("http")]
        if mode == "random":
            rng.shuffle(usable)
        else:
            usable.sort(key=_sort_key(mode), reverse=True)
        chosen = []
        for c in usable:                                            # dédoublonnage APRÈS le tri : on garde le mieux classé
            if c["poster_url"] not in seen:
                seen.add(c["poster_url"])
                chosen.append(c)
            if len(chosen) == per_kind:
                break
        picked.extend(chosen)
    rng.shuffle(picked)
    return picked[:pool_size]


# ---------------------------------------------------------------------------- téléchargement
def poster_url_for(url: str, tile_width: int) -> str:
    """Même affiche, à la plus petite taille TMDB qui couvre la tuile (inutile de télécharger du w500 pour 100 px)."""
    size = next((w for w in TMDB_WIDTHS if w >= tile_width), TMDB_WIDTHS[-1])
    return re.sub(r"/t/p/(?:w\d+|original)/", f"/t/p/w{size}/", url)


def make_fetcher(tile_width: int, cache_dir: Path = CACHE_DIR):
    """Fonction url -> image PIL (ou None en cas d'échec), avec cache disque : un second lancement ne retélécharge rien."""
    import io

    import requests
    from PIL import Image

    cache_dir.mkdir(parents=True, exist_ok=True)
    session = requests.Session()

    def fetch(url: str):
        target = poster_url_for(url, tile_width)
        path = cache_dir / re.sub(r"[^A-Za-z0-9._-]+", "_", target.split("/t/p/")[-1])
        try:
            if not path.exists():
                for attempt in range(3):
                    response = session.get(target, timeout=20)
                    if response.status_code == 200:
                        path.write_bytes(response.content)
                        break
                    if response.status_code == 404 or attempt == 2:
                        return None
            return Image.open(io.BytesIO(path.read_bytes())).convert("RGB")
        except Exception:  # noqa: BLE001 - réseau, fichier abîmé : on passe à l'affiche suivante
            path.unlink(missing_ok=True)
            return None

    return fetch


# ---------------------------------------------------------------------------- assemblage
def compose(images: list, cols: int, rows: int, tile_width: int, dim: float = 0.35, vignette: float = 0.3):
    """Grille cols × rows d'affiches (recadrées en 2:3), assombrie de `dim`, avec un vignettage de force `vignette`."""
    from PIL import Image, ImageEnhance, ImageOps

    if len(images) < cols * rows:
        raise ValueError(f"{cols * rows} affiches nécessaires, {len(images)} fournies")
    tile_height = round(tile_width * POSTER_RATIO)
    canvas = Image.new("RGB", (cols * tile_width, rows * tile_height), "black")
    for i, poster in enumerate(images[:cols * rows]):
        tile = ImageOps.fit(poster, (tile_width, tile_height), method=Image.Resampling.LANCZOS)
        canvas.paste(tile, ((i % cols) * tile_width, (i // cols) * tile_height))
    if dim > 0:
        canvas = ImageEnhance.Brightness(canvas).enhance(1 - dim)
    if vignette > 0:
        # dégradé radial : noir au centre, blanc sur les bords -> les bords s'assombrissent de `vignette` au plus
        edge = Image.radial_gradient("L").resize(canvas.size, Image.Resampling.BILINEAR).point(lambda v: int(v * vignette))
        canvas = Image.composite(Image.new("RGB", canvas.size, "black"), canvas, edge)
    return canvas


def build(candidates: list[dict], fetch: Callable[[str], object], cols: int, rows: int, tile_width: int,
          dim: float = 0.35, vignette: float = 0.3, workers: int = 8, seed: int = 7):
    """(image, nombre d'affiches distinctes, nombre d'échecs). Les échecs sont remplacés par la réserve."""
    needed = cols * rows
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fetched = list(pool.map(lambda c: fetch(c["poster_url"]), candidates))
    good = [img for img in fetched if img is not None]
    failed = len(fetched) - len(good)
    if not good:
        raise SystemExit("Aucune affiche n'a pu être téléchargée (réseau ? image.tmdb.org est-il joignable ?).")
    distinct = min(len(good), needed)
    images = good[:needed]
    if len(images) < needed:                                        # pas assez d'affiches : on en répète, sans en inventer
        rng = random.Random(seed)
        images += [rng.choice(good) for _ in range(needed - len(images))]
    return compose(images, cols, rows, tile_width, dim, vignette), distinct, failed


# ---------------------------------------------------------------------------- programme
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Mosaïque d'affiches pour le fond d'écran de l'app.")
    p.add_argument("--cols", type=int, default=24, help="affiches par ligne (défaut 24)")
    p.add_argument("--rows", type=int, default=9, help="lignes (défaut 9 ; 24 × 9 = 16:9)")
    p.add_argument("--tile-width", type=int, default=100, help="largeur d'une affiche en pixels (défaut 100)")
    p.add_argument("--kinds", default="movies", help="movies, series ou movies,series (défaut movies)")
    p.add_argument("--select", choices=SELECTIONS, default="popular", help="quels titres choisir (défaut popular)")
    p.add_argument("--source", choices=("supabase", "csv"), default="supabase")
    p.add_argument("--dim", type=float, default=0.35, help="assombrissement de 0 à 1 (défaut 0.35)")
    p.add_argument("--vignette", type=float, default=0.3, help="assombrissement des bords de 0 à 1 (défaut 0.3)")
    p.add_argument("--seed", type=int, default=7, help="change l'ordre des affiches dans la grille")
    p.add_argument("--quality", type=int, default=82, help="qualité JPEG (défaut 82)")
    p.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument("--dry-run", action="store_true", help="liste les titres choisis sans télécharger ni écrire")
    args = p.parse_args(argv)
    args.kinds = [k.strip() for k in args.kinds.split(",") if k.strip()]
    if not args.kinds or any(k not in ("movies", "series") for k in args.kinds):
        p.error("--kinds : movies, series ou movies,series")
    if args.cols < 1 or args.rows < 1 or args.tile_width < 20:
        p.error("--cols et --rows doivent être positifs, --tile-width au moins 20")
    if not (0 <= args.dim < 1 and 0 <= args.vignette <= 1):
        p.error("--dim doit être dans [0, 1[ et --vignette dans [0, 1]")
    return args


def main(argv=None) -> None:
    args = parse_args(argv)
    candidates = select_candidates(load_candidates(args.source, args.kinds), args.cols * args.rows, args.select, args.seed)
    print(f"{len(candidates)} affiches candidates ({', '.join(args.kinds)}, tri : {args.select}) "
          f"pour {args.cols} × {args.rows} = {args.cols * args.rows} places.")
    if args.dry_run:
        for c in candidates[:args.cols * args.rows]:
            print(f"  {c['title']} ({c.get('year')})")
        return
    image, distinct, failed = build(candidates, make_fetcher(args.tile_width), args.cols, args.rows, args.tile_width,
                                    args.dim, args.vignette, seed=args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output, "JPEG", quality=args.quality, optimize=True, progressive=True)
    size_kb = args.output.stat().st_size / 1024
    print(f"{distinct} affiches distinctes, {failed} téléchargement(s) échoué(s) remplacé(s).")
    print(f"-> {args.output} ({image.width} × {image.height} px, {size_kb:.0f} Ko)")
    if distinct < args.cols * args.rows:
        print("Attention : moins d'affiches que de places, certaines sont répétées (réduisez --cols/--rows ou ajoutez --kinds movies,series).")


if __name__ == "__main__":
    main()
