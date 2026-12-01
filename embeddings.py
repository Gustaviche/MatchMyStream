"""Plongements (embeddings) de textes : partagé entre l'app (requête) et scripts/embed_catalog.py (catalogue).

Modèle : intfloat/multilingual-e5-small (384 dimensions, français compris). Ce modèle attend un préfixe
« query: » pour une recherche et « passage: » pour les textes indexés. Changer de modèle ou de dimension
exige de recalculer tous les vecteurs (embed_catalog.py --all) et de recréer les colonnes vector(...).
"""
from __future__ import annotations

import importlib.util
import os

MODEL_NAME = "intfloat/multilingual-e5-small"
DIM = 384
QUERY_PREFIX = "query: "
PASSAGE_PREFIX = "passage: "
MAX_SEQ_LENGTH = 384


# Moteurs capables d'encoder une requête, par ordre de préférence, avec les modules Python qu'ils exigent.
#  - sentence-transformers : le moteur EXACT, celui qui a calculé les vecteurs du catalogue (lourd : torch) ;
#  - onnx : même modèle en version allégée (voir onnx_encoder.py), pour l'hébergement gratuit. Vérifié avec
#    scripts/check_onnx_encoder.py : cosinus moyen 0,997 avec le moteur exact.
BACKENDS = {"sentence-transformers": ("sentence_transformers",), "onnx": ("onnxruntime", "tokenizers")}
ENCODER_ENV = "MMS_ENCODER"           # « onnx » ou « sentence-transformers » pour imposer un moteur (sinon : automatique)


def available_backends() -> list[str]:
    """Moteurs installés, du préféré au moins préféré (MMS_ENCODER=... n'en garde qu'un, sans repli sur l'autre)."""
    wanted = os.environ.get(ENCODER_ENV, "").strip().lower()
    return [name for name in ([wanted] if wanted in BACKENDS else list(BACKENDS))
            if all(importlib.util.find_spec(module) for module in BACKENDS[name])]


def backend() -> str | None:
    """Moteur préféré pour encoder les requêtes de l'app, ou None s'il n'y en a aucun d'installé."""
    found = available_backends()
    return found[0] if found else None


def load_model():
    """Le moteur exact (sentence-transformers) : toujours utilisé pour CALCULER les vecteurs du catalogue."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(MODEL_NAME)
    model.max_seq_length = MAX_SEQ_LENGTH
    return model


def load_query_model():
    """Le modèle qui encode les requêtes de l'app ; même interface .encode() pour les deux moteurs.

    Un moteur installé mais cassé (paquets en désaccord, modèle introuvable...) ne bloque pas la recherche :
    on essaie le suivant. Si tous échouent, l'erreur les cite tous (l'app l'affiche en repliant sur les mots-clés).
    """
    errors = []
    for name in available_backends():
        try:
            if name == "onnx":
                from onnx_encoder import OnnxEncoder

                return OnnxEncoder.load()
            return load_model()
        except Exception as exc:  # noqa: BLE001 - ImportError, désaccord de versions, réseau...
            errors.append(f"{name} : {' '.join(str(exc).split())[:200]}")
    raise RuntimeError(" || ".join(errors) or "aucun moteur de recherche par description installé")


def encode(model, texts: list[str], prefix: str, batch_size: int = 32) -> list[list[float]]:
    """Vecteurs normalisés (similarité cosinus = produit scalaire), un par texte."""
    vectors = model.encode([prefix + " ".join(t.split()) for t in texts], batch_size=batch_size,
                           normalize_embeddings=True, show_progress_bar=False)
    return [[float(x) for x in v] for v in vectors]


def vector_literal(vector: list[float]) -> str:
    """Format texte attendu par pgvector / PostgREST : « [0.1,0.2,...] »."""
    if len(vector) != DIM:
        raise ValueError(f"Vecteur de {len(vector)} dimensions au lieu de {DIM}.")
    return "[" + ",".join(f"{x:.6f}" for x in vector) + "]"
