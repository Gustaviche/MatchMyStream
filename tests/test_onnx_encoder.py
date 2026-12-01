"""onnx_encoder.py : la logique (padding, moyenne, normalisation, lots, téléchargement) avec un faux modèle.

Ces tests ne prouvent PAS que le vrai modèle ONNX donne les mêmes vecteurs que sentence-transformers :
c'est le rôle de scripts/check_onnx_encoder.py, qui a besoin du modèle et du réseau.
"""
import types

import numpy as np
import pytest

import embeddings
import onnx_encoder
from onnx_encoder import OnnxEncoder

DIM = embeddings.DIM


class FakeTokenizer:
    """Un « mot » = un caractère ; id = code du caractère. Rembourre avec pad_id comme le vrai tokenizer."""
    def __init__(self, pad_token_id=1):
        self.pad_token_id, self.truncation, self.padding = pad_token_id, None, None

    def enable_truncation(self, max_length):
        self.truncation = max_length

    def enable_padding(self, pad_id, pad_token):
        self.padding = (pad_id, pad_token)

    def token_to_id(self, token):
        return self.pad_token_id

    def encode_batch(self, texts):
        rows = [[ord(c) for c in t][: self.truncation] for t in texts]
        width = max(len(r) for r in rows)
        pad = self.padding[0]
        return [types.SimpleNamespace(ids=r + [pad] * (width - len(r)), attention_mask=[1] * len(r) + [0] * (width - len(r)))
                for r in rows]


class FakeSession:
    """Renvoie pour chaque mot un vecteur déterministe : la valeur de l'id répétée sur DIM dimensions (le rembourrage = 9999)."""
    def __init__(self, inputs=("input_ids", "attention_mask")):
        self.names, self.calls = list(inputs), []

    def get_inputs(self):
        return [types.SimpleNamespace(name=n) for n in self.names]

    def run(self, _outputs, feed):
        self.calls.append(feed)
        ids = feed["input_ids"].astype(np.float32)
        hidden = np.repeat(np.where(feed["attention_mask"] == 1, ids, 9999.0)[:, :, None], DIM, axis=2)
        return [hidden]


def test_padding_is_ignored_and_vectors_are_unit_length():
    encoder = OnnxEncoder(FakeSession(), FakeTokenizer())
    short, long = encoder.encode(["ab", "abcdef"], normalize_embeddings=False)
    assert short[0] == pytest.approx((ord("a") + ord("b")) / 2)                  # moyenne sur 2 mots, pas sur 6
    assert long[0] == pytest.approx(np.mean([ord(c) for c in "abcdef"]))
    unit = encoder.encode(["ab", "abcdef"])
    assert np.linalg.norm(unit, axis=1) == pytest.approx([1.0, 1.0])


def test_batches_keep_the_order_and_the_shape():
    session = FakeSession()
    texts = ["a", "bb", "ccc", "dddd", "eeeee"]
    out = OnnxEncoder(session, FakeTokenizer()).encode(texts, batch_size=2, normalize_embeddings=False)
    assert out.shape == (5, DIM) and len(session.calls) == 3
    assert [round(float(v[0])) for v in out] == [ord(t[0]) for t in texts]


def test_token_type_ids_are_sent_only_when_the_model_asks_for_them():
    plain, bert = FakeSession(), FakeSession(("input_ids", "attention_mask", "token_type_ids"))
    OnnxEncoder(plain, FakeTokenizer()).encode(["ab"])
    OnnxEncoder(bert, FakeTokenizer()).encode(["ab"])
    assert "token_type_ids" not in plain.calls[0]
    assert bert.calls[0]["token_type_ids"].shape == bert.calls[0]["input_ids"].shape and not bert.calls[0]["token_type_ids"].any()
    assert plain.calls[0]["input_ids"].dtype == np.int64                          # onnxruntime exige du int64


def test_tokenizer_setup_truncation_and_pad_fallback():
    tok = FakeTokenizer(pad_token_id=None)
    OnnxEncoder(FakeSession(), tok, max_length=7)
    assert tok.truncation == 7 and tok.padding == (1, "<pad>")                    # XLM-R : <pad> = 1 si le tokenizer ne le dit pas
    tok = FakeTokenizer(pad_token_id=5)
    OnnxEncoder(FakeSession(), tok)
    assert tok.truncation == onnx_encoder.MAX_LENGTH and tok.padding == (5, "<pad>")


def test_empty_input():
    assert len(OnnxEncoder(FakeSession(), FakeTokenizer()).encode([])) == 0


def test_works_as_a_drop_in_for_embeddings_encode():
    session, tok = FakeSession(), FakeTokenizer()
    vectors = embeddings.encode(OnnxEncoder(session, tok), ["un  thriller\n spatial"], embeddings.QUERY_PREFIX)
    assert len(vectors) == 1 and len(vectors[0]) == DIM and all(isinstance(x, float) for x in vectors[0])
    sent = "".join(chr(i) for i in session.calls[0]["input_ids"][0])
    assert sent == "query: un thriller spatial"                                   # préfixe ajouté, espaces normalisés
    assert embeddings.vector_literal(vectors[0]).startswith("[")                  # format attendu par pgvector


class FakeResponse:
    def __init__(self, chunks, fail=False):
        self.chunks, self.fail = chunks, fail

    def __enter__(self): return self
    def __exit__(self, *exc): return False
    def raise_for_status(self):
        if self.fail:
            raise RuntimeError("404")
    def iter_content(self, chunk_size):
        yield from self.chunks


class FakeHTTP:
    def __init__(self, response):
        self.response, self.urls = response, []

    def get(self, url, stream, timeout):
        self.urls.append(url)
        return self.response


def test_download_is_atomic_and_cached(tmp_path):
    http = FakeHTTP(FakeResponse([b"abc", b"def"]))
    path = onnx_encoder.download("onnx/model_quantized.onnx", tmp_path, session=http)
    assert path == tmp_path / "model_quantized.onnx" and path.read_bytes() == b"abcdef"
    assert http.urls == ["https://huggingface.co/Xenova/multilingual-e5-small/resolve/main/onnx/model_quantized.onnx"]
    assert not list(tmp_path.glob("*.part"))
    onnx_encoder.download("onnx/model_quantized.onnx", tmp_path, session=http)
    assert len(http.urls) == 1                                                    # déjà là : pas de second téléchargement


def test_failed_download_leaves_no_file(tmp_path):
    with pytest.raises(RuntimeError):
        onnx_encoder.download("tokenizer.json", tmp_path, session=FakeHTTP(FakeResponse([], fail=True)))
    assert not (tmp_path / "tokenizer.json").exists()


def test_cache_dir_falls_back_to_a_temp_folder_when_the_repo_is_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(onnx_encoder, "DEFAULT_DIR", tmp_path / "repo" / ".cache" / "onnx")
    assert onnx_encoder.cache_dir() == tmp_path / "repo" / ".cache" / "onnx"            # cas normal
    monkeypatch.setattr(onnx_encoder.os, "access", lambda path, mode: False)             # lecture seule
    monkeypatch.setattr(onnx_encoder.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    assert onnx_encoder.cache_dir() == tmp_path / "tmp" / "matchmystream-onnx"
