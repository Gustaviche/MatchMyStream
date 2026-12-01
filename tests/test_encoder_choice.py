"""embeddings.backend() / load_query_model() : quel moteur encode les requêtes de l'app, selon ce qui est installé."""
import pytest

import embeddings
import onnx_encoder
import semantic

ST, ONNX = ("sentence_transformers",), ("onnxruntime", "tokenizers")


@pytest.fixture
def installed(monkeypatch):
    """installed("sentence_transformers", "onnxruntime"...) : seuls ces modules existent ; MMS_ENCODER est vidé."""
    monkeypatch.delenv(embeddings.ENCODER_ENV, raising=False)

    def make(*modules):
        monkeypatch.setattr(embeddings.importlib.util, "find_spec", lambda name: object() if name in modules else None)
    return make


def test_exact_engine_is_preferred_when_both_are_installed(installed):
    installed(*ST, *ONNX)
    assert embeddings.backend() == "sentence-transformers"


def test_light_engine_is_used_online_where_torch_is_absent(installed):
    installed(*ONNX)
    assert embeddings.backend() == "onnx"


def test_onnx_needs_both_of_its_modules(installed):
    installed("onnxruntime")                       # tokenizers manque
    assert embeddings.backend() is None


def test_no_engine_at_all(installed):
    installed()
    assert embeddings.backend() is None


def test_env_variable_forces_an_engine_and_never_falls_back_silently(installed, monkeypatch):
    installed(*ST, *ONNX)
    monkeypatch.setenv(embeddings.ENCODER_ENV, "onnx")
    assert embeddings.backend() == "onnx"
    monkeypatch.setenv(embeddings.ENCODER_ENV, " SENTENCE-TRANSFORMERS ")
    assert embeddings.backend() == "sentence-transformers"
    installed(*ONNX)                               # moteur imposé mais absent : None, pas un autre moteur
    monkeypatch.setenv(embeddings.ENCODER_ENV, "sentence-transformers")
    assert embeddings.backend() is None
    monkeypatch.setenv(embeddings.ENCODER_ENV, "n'importe quoi")      # valeur inconnue : on ignore, mode automatique
    assert embeddings.backend() == "onnx"


def test_load_query_model_follows_the_backend(installed, monkeypatch):
    exact, light = object(), object()
    monkeypatch.setattr(embeddings, "load_model", lambda: exact)
    monkeypatch.setattr(onnx_encoder.OnnxEncoder, "load", classmethod(lambda cls: light))
    installed(*ST, *ONNX)
    assert embeddings.load_query_model() is exact
    installed(*ONNX)
    assert embeddings.load_query_model() is light


def test_semantic_availability_follows_the_backend(installed):
    installed(*ONNX)
    assert semantic.model_installed() is True
    installed()
    assert semantic.model_installed() is False
