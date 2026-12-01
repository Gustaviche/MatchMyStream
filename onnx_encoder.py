"""Encodeur léger (onnxruntime + tokenizers, sans torch) pour la recherche par description EN LIGNE.

Même modèle que embeddings.py (intfloat/multilingual-e5-small, en version ONNX quantifiée) : mêmes 384 dimensions,
mêmes préfixes « query: » / « passage: », mêmes vecteurs normalisés. L'objet expose .encode(...) comme un
SentenceTransformer, donc embeddings.encode() fonctionne tel quel avec lui.

Les fichiers (~118 Mo + 17 Mo) dépassent la limite de 100 Mo de GitHub : ils sont téléchargés une fois au premier
lancement dans .cache/onnx/ (requests suffit, pas de huggingface_hub).

ATTENTION : la quantification change légèrement les vecteurs. Avant de remplacer le modèle de l'app, lancez
scripts/check_onnx_encoder.py, qui compare cet encodeur à sentence-transformers sur les vraies requêtes.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np

REPO = "Xenova/multilingual-e5-small"
BASE_URL = f"https://huggingface.co/{REPO}/resolve/main/"
MODEL_FILE = "onnx/model_quantized.onnx"        # ~118 Mo ; "onnx/model_fp16.onnx" (235 Mo) ou "onnx/model.onnx" (470 Mo) : plus fidèles
TOKENIZER_FILE = "tokenizer.json"               # ~17 Mo
MAX_LENGTH = 384                                # comme embeddings.MAX_SEQ_LENGTH
DEFAULT_DIR = Path(__file__).resolve().parent / ".cache" / "onnx"


def cache_dir() -> Path:
    """.cache/onnx à côté du code ; si le dossier n'est pas modifiable (hébergement en lecture seule) : dossier temporaire."""
    try:
        DEFAULT_DIR.mkdir(parents=True, exist_ok=True)
        if os.access(DEFAULT_DIR, os.W_OK):
            return DEFAULT_DIR
    except OSError:
        pass
    fallback = Path(tempfile.gettempdir()) / "matchmystream-onnx"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def download(remote: str, directory: Path | None = None, session=None) -> Path:
    """Télécharge `remote` (chemin dans le dépôt Hugging Face) si absent ; renvoie le fichier local."""
    import requests

    directory = directory or cache_dir()
    target = directory / Path(remote).name
    if target.exists() and target.stat().st_size > 0:
        return target
    directory.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    with (session or requests).get(BASE_URL + remote, stream=True, timeout=60) as response:
        response.raise_for_status()
        with open(partial, "wb") as out:
            for chunk in response.iter_content(chunk_size=1 << 20):
                out.write(chunk)
    partial.replace(target)           # le fichier final n'existe jamais à moitié écrit
    return target


def mean_pool(hidden: np.ndarray, attention_mask: np.ndarray) -> np.ndarray:
    """Moyenne des vecteurs des mots réels (le rembourrage est ignoré) : (lot, mots, dim) -> (lot, dim)."""
    mask = attention_mask[:, :, None].astype(hidden.dtype)
    return (hidden * mask).sum(axis=1) / np.maximum(mask.sum(axis=1), 1e-9)


def normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.maximum(norms, 1e-12)


class OnnxEncoder:
    """Remplace SentenceTransformer pour l'encodage seul. `session` et `tokenizer` sont injectables (tests)."""

    def __init__(self, session, tokenizer, max_length: int = MAX_LENGTH):
        self.session = session
        self.tokenizer = tokenizer
        self.max_length = max_length
        self._input_names = {i.name for i in session.get_inputs()}
        self.tokenizer.enable_truncation(max_length=max_length)
        pad_id = self.tokenizer.token_to_id("<pad>")
        self.tokenizer.enable_padding(pad_id=1 if pad_id is None else pad_id, pad_token="<pad>")

    @classmethod
    def load(cls, directory: Path | None = None, model_file: str = MODEL_FILE) -> "OnnxEncoder":
        import onnxruntime
        from tokenizers import Tokenizer

        directory = directory or cache_dir()
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        session = onnxruntime.InferenceSession(str(download(model_file, directory)), options,
                                               providers=["CPUExecutionProvider"])
        return cls(session, Tokenizer.from_file(str(download(TOKENIZER_FILE, directory))))

    def encode(self, texts: list[str], batch_size: int = 32, normalize_embeddings: bool = True,
               show_progress_bar: bool = False) -> np.ndarray:
        """(len(texts), 384) ; mêmes arguments que SentenceTransformer.encode (show_progress_bar est ignoré)."""
        batches = []
        for start in range(0, len(texts), batch_size):
            encodings = self.tokenizer.encode_batch(texts[start:start + batch_size])
            ids = np.array([e.ids for e in encodings], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)
            feed = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._input_names:        # exports de type BERT
                feed["token_type_ids"] = np.zeros_like(ids)
            hidden = self.session.run(None, feed)[0]
            batches.append(mean_pool(hidden, mask))
        vectors = np.concatenate(batches) if batches else np.zeros((0, 0), dtype=np.float32)
        return normalize(vectors) if normalize_embeddings and len(vectors) else vectors
