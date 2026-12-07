"""Bouton « Où regarder en France » : lien de recherche JustWatch construit à partir du titre."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import media  # noqa: E402
from test_media import env  # noqa: E402,F401  (fixture Streamlit simulé partagée avec test_media.py)


@pytest.mark.parametrize("title, query", [
    ("Heat", "Heat"),
    ("  Heat  ", "Heat"),
    ("Le Fabuleux Destin d'Amélie Poulain", "Le+Fabuleux+Destin+d%27Am%C3%A9lie+Poulain"),
    ("Tom & Jerry", "Tom+%26+Jerry"),
])
def test_watch_url_encodes_the_title(title, query):
    assert media.watch_url(title) == "https://www.justwatch.com/fr/recherche?q=" + query


@pytest.mark.parametrize("title", [None, "", "   ", float("nan"), 42])
def test_watch_url_needs_a_real_title(title):
    assert media.watch_url(title) is None


@pytest.mark.parametrize("kind", [media.MOVIE, media.SERIES])
def test_every_fiche_has_a_where_to_watch_button(env, kind):
    fake, _ = env()
    kind.display([{"Titre": "Heat", "Année de sortie": 1995}])
    buttons = [args for name, args in fake.calls if name == "link_button"]
    assert buttons == [("📺 Où regarder en France", "https://www.justwatch.com/fr/recherche?q=Heat")]


def test_no_button_without_a_title(env):
    fake, _ = env()
    media.MOVIE.display([{"Année de sortie": 2000}])
    assert not [1 for name, _ in fake.calls if name == "link_button"]
