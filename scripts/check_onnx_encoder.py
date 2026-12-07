#!/usr/bin/env python3
"""Vérifie que l'encodeur ONNX léger (onnx_encoder.py) donne les mêmes résultats que sentence-transformers.

Pour chaque requête d'exemple : on encode avec les deux modèles, on compare les deux vecteurs (cosinus), puis on
interroge la vraie base (match_movies / match_series) avec chacun et on compare les 10 premiers résultats.
Les vecteurs du catalogue ont été calculés par sentence-transformers : c'est ce que l'ONNX doit retrouver.

Usage :
    pip3 install onnxruntime tokenizers          # + sentence-transformers, déjà installé en local
    python3 scripts/check_onnx_encoder.py
    python3 scripts/check_onnx_encoder.py --model-file onnx/model_fp16.onnx    # variante plus fidèle (235 Mo)

Prérequis : .env avec SUPABASE_URL et SUPABASE_ANON_KEY. Le premier lancement télécharge ~135 Mo dans .cache/onnx/.
Verdict : « OK » si cosinus min >= 0.97 et recouvrement moyen du top 10 >= 80 %.
"""
from __future__ import annotations

import argparse
import resource
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import embeddings  # noqa: E402
import onnx_encoder  # noqa: E402
from supabase_rest import from_env, load_env  # noqa: E402

QUERIES = [
    "un thriller psychologique dans l'espace", "film français drôle", "séries policières scandinaves", "comédie romantique années 90",
    "un braquage qui tourne mal", "histoire vraie de survie en montagne", "film d'animation pour toute la famille",
    "série médicale avec un médecin cynique", "science-fiction dystopique", "drame sur la guerre", "des zombies dans une ville",
    "un détective qui enquête dans une petite ville", "film de super-héros sombre", "comédie absurde anglaise",
    "série fantastique avec des dragons", "un film qui fait pleurer", "course-poursuite en voiture", "huis clos angoissant",
    "série sur la politique américaine", "western crépusculaire",
]
FUNCTIONS = (("match_movies", "title"), ("match_series", "title"))


def rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return usage / (1024 * 1024 if sys.platform == "darwin" else 1024)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-file", default=onnx_encoder.MODEL_FILE, help="fichier ONNX dans le dépôt Hugging Face")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()

    load_env(ROOT / ".env")
    db = from_env("SUPABASE_ANON_KEY")

    print("Chargement de sentence-transformers (référence)…")
    reference = embeddings.load_model()
    before = rss_mb()
    print(f"Chargement de l'encodeur ONNX ({args.model_file}, téléchargement au premier lancement)…")
    t0 = time.time()
    light = onnx_encoder.OnnxEncoder.load(model_file=args.model_file)
    print(f"  prêt en {time.time() - t0:.1f} s")

    cosines, overlaps, top1, onnx_times = [], [], 0, []
    runs = 0
    for query in QUERIES:
        ref_vec = embeddings.encode(reference, [query], embeddings.QUERY_PREFIX)[0]
        t = time.time()
        light_vec = embeddings.encode(light, [query], embeddings.QUERY_PREFIX)[0]
        onnx_times.append(time.time() - t)
        cosines.append(float(np.dot(ref_vec, light_vec) / (np.linalg.norm(ref_vec) * np.linalg.norm(light_vec))))
        for function, field in FUNCTIONS:
            found = []
            for vec in (ref_vec, light_vec):
                rows = db.rpc(function, {"query_embedding": embeddings.vector_literal(vec), "match_count": args.top})
                found.append([r[field] for r in rows])
            overlaps.append(len(set(found[0]) & set(found[1])) / max(len(found[0]), 1))
            top1 += int(bool(found[0]) and found[0][:1] == found[1][:1])
            runs += 1
        print(f"  cos={cosines[-1]:.4f}  recouvrement top {args.top}: films {overlaps[-2]:.0%} / séries {overlaps[-1]:.0%}  | {query}")

    print("\n=== Résultat ===")
    print(f"cosinus ONNX vs sentence-transformers : moyen {np.mean(cosines):.4f}, minimum {min(cosines):.4f}")
    print(f"recouvrement du top {args.top} : moyen {np.mean(overlaps):.0%}, minimum {min(overlaps):.0%} ; même n°1 : {top1}/{runs}")
    print(f"vitesse ONNX : {np.mean(onnx_times) * 1000:.0f} ms par requête ; mémoire ajoutée par l'encodeur : ~{rss_mb() - before:.0f} Mo")
    ok = min(cosines) >= 0.97 and np.mean(overlaps) >= 0.8
    print("VERDICT :", "OK, l'encodeur ONNX peut remplacer sentence-transformers en ligne." if ok else
          "INSUFFISANT : essayez --model-file onnx/model_fp16.onnx, ou gardez la recherche par mots-clés en ligne.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
