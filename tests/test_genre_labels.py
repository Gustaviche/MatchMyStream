"""Noms français des genres : affichage seulement, la base et les filtres gardent les valeurs d'origine."""
import sys
import unicodedata
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import media  # noqa: E402
from test_media import env  # noqa: E402,F401  (fixture Streamlit simulé partagée avec test_media.py)


def _sort_key(label: str) -> str:
    return unicodedata.normalize("NFD", label).encode("ascii", "ignore").decode().casefold()


def test_genre_label_translates_known_genres_and_leaves_the_rest():
    assert media.genre_label("Horror") == "Horreur"
    assert media.genre_label("Science Fiction") == "Science-Fiction"
    assert media.genre_label("Drame") == "Drame"                      # déjà en français
    assert media.genre_label("Inconnu") == "Inconnu"


def test_genres_label_translates_a_comma_separated_list():
    assert media.genres_label("Horror, Science Fiction") == "Horreur, Science-Fiction"
    assert media.genres_label("Action & Adventure, Drame") == "Action & Aventure, Drame"
    assert media.genres_label("Non spécifié") == "Non spécifié"
    nan = float("nan")
    assert media.genres_label(None) is None and media.genres_label(nan) is nan      # pas un texte : renvoyé tel quel


@pytest.mark.parametrize("kind", [media.MOVIE, media.SERIES])
def test_menu_labels_are_unique_and_in_french_alphabetical_order(kind):
    labels = [media.genre_label(genre) for genre in kind.genres]
    assert len(labels) == len(set(labels))
    assert labels == sorted(labels, key=_sort_key)


def test_every_film_genre_has_a_french_name_and_none_is_left_in_english():
    for genre in media.MOVIE.genres:
        assert genre in media.GENRE_FR and media.GENRE_FR[genre]
    assert media.genre_label("Horror") == "Horreur" and "Horror" in media.MOVIE.genres


def test_family_and_documentary_are_offered_for_films():
    assert {"Family", "Documentary"} <= set(media.MOVIE.genres)


def test_the_fiche_shows_genres_in_french(env):
    fake, _ = env()
    media.MOVIE.display([{"Titre": "Alien", "Année de sortie": 1979, "Genres": "Horror, Science Fiction"}])
    assert "**Genres** : Horreur, Science-Fiction" in fake.texts("write")
