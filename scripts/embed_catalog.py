#!/usr/bin/env python3
"""Calcule les vecteurs (embeddings) des films et séries pour la recherche par description.

À lancer après l'import ou après scripts/sync_tmdb.py : seuls les titres SANS vecteur sont traités
(reprise possible après une interruption). Le premier lancement télécharge le modèle (~470 Mo).

Usage :
    python3 scripts/embed_catalog.py                 # films + séries sans vecteur
    python3 scripts/embed_catalog.py --kind movies
    python3 scripts/embed_catalog.py --all           # recalcule tout (changement de modèle)
    python3 scripts/embed_catalog.py --limit 20 --dry-run

Prérequis : pip3 install sentence-transformers   ; variables .env : SUPABASE_URL, SUPABASE_SERVICE_KEY.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import embeddings  # noqa: E402
from supabase_rest import from_env  # noqa: E402

TABLES = {"movies": "title", "series": "title"}


def pending_rows(db, table: str, recompute: bool, limit: int | None) -> list[dict]:
    """Lignes à traiter, lues en une fois (la liste ne bouge pas pendant les mises à jour)."""
    params = {"select": f"id,{TABLES[table]},search_text", "order": "id"}
    if not recompute:
        params["embedding"] = "is.null"
    rows, offset = [], 0
    while True:
        page = db.select(table, **params, limit=1000, offset=offset)
        rows.extend(page)
        if len(page) < 1000:
            break
        offset += 1000
    rows = [r for r in rows if (r.get("search_text") or "").strip()]
    return rows[:limit] if limit else rows


def embed_table(db, model, table: str, args) -> int:
    rows = pending_rows(db, table, args.all, args.limit)
    print(f"{table} : {len(rows)} titre(s) à traiter")
    if not rows or args.dry_run:
        return 0
    started = time.time()
    done = 0
    for i in range(0, len(rows), args.batch_size):
        batch = rows[i:i + args.batch_size]
        vectors = embeddings.encode(model, [r["search_text"] for r in batch], embeddings.PASSAGE_PREFIX,
                                    batch_size=args.batch_size)
        for row, vector in zip(batch, vectors):
            db.update(table, {"embedding": embeddings.vector_literal(vector)}, id=f"eq.{row['id']}")
        done += len(batch)
        rate = done / max(time.time() - started, 1e-9)
        print(f"  {done}/{len(rows)}  ({rate:.1f} titres/s, reste ~{(len(rows) - done) / rate / 60:.1f} min)", flush=True)
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", choices=("movies", "series", "all"), default="all")
    ap.add_argument("--all", action="store_true", help="recalcule aussi les titres qui ont déjà un vecteur")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--limit", type=int, help="nombre max de titres par type (tests)")
    ap.add_argument("--dry-run", action="store_true", help="compte seulement, n'écrit rien")
    args = ap.parse_args()

    db = from_env("SUPABASE_SERVICE_KEY")
    tables = list(TABLES) if args.kind == "all" else [args.kind]
    model = None
    if not args.dry_run:
        try:
            print(f"Chargement du modèle {embeddings.MODEL_NAME} (téléchargé au premier lancement)…")
            model = embeddings.load_model()
        except ImportError:
            raise SystemExit("sentence-transformers manque : pip3 install sentence-transformers")
    total = sum(embed_table(db, model, table, args) for table in tables)
    print(f"\nTerminé : {total} vecteur(s) écrit(s)." if not args.dry_run else "\n(dry-run : rien n'a été écrit)")


if __name__ == "__main__":
    main()
