"""Noms cliquables et vue « films d'une personne » (hors-ligne, Streamlit simulé)."""
import sys
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import browse  # noqa: E402
import people  # noqa: E402

FILMS = pd.DataFrame({
    "title_y": ["Heat", "Collateral", "Le Parrain", "Gran Torino", "Sans nom"],
    "startYear": [1995, 2004, 1972, 2008, 2000],
    "director": ["Michael Mann", "Michael Mann", "Francis Ford Coppola", "Clint Eastwood", None],
    "cast": ["Al Pacino, Robert De Niro", "Tom Cruise, Jamie Foxx", "Marlon Brando, Al Pacino",
             "Clint Eastwood, Bee Vang", None],
})


def credits(name, exclude=None):
    return people.credits(FILMS, name, director_col="director", cast_col="cast", director_label="Réalisateur",
                          title_col="title_y", exclude=exclude)


def test_split_names_handles_spaces_and_missing_values():
    assert browse.split_names("A B,  C ,D") == ["A B", "C", "D"]
    assert browse.split_names(None) == [] and browse.split_names(float("nan")) == [] and browse.split_names("") == []


def test_split_names_drops_repeated_names_keeping_the_order():
    assert browse.split_names("Christian Bale, Christian Bale, Heath Ledger, christian bale") == ["Christian Bale", "Heath Ledger"]


def test_credits_find_a_person_as_actor_or_director_with_the_role():
    found = credits("Al Pacino")
    assert list(found["title_y"]) == ["Heat", "Le Parrain"] and set(found["_role"]) == {"Acteur"}
    found = credits("Michael Mann")
    assert list(found["title_y"]) == ["Heat", "Collateral"] and set(found["_role"]) == {"Réalisateur"}
    found = credits("Clint Eastwood")
    assert list(found["_role"]) == ["Réalisateur et acteur"]


def test_credits_match_whole_names_and_ignore_case():
    assert list(credits("al pacino")["title_y"]) == ["Heat", "Le Parrain"]
    assert credits("Pacino").empty and credits("Al").empty          # pas de correspondance partielle
    assert credits("Inconnu").empty


def test_credits_can_leave_out_the_title_we_came_from():
    assert list(credits("Al Pacino", exclude=("Heat", 1995))["title_y"]) == ["Le Parrain"]
    assert len(credits("Al Pacino", exclude=("Heat", 1996))) == 2     # même titre, autre année : conservé


def test_summary_agrees_in_number():
    assert people.summary(["Acteur"], "film") == "1 autre film dans le catalogue"
    assert people.summary(["Acteur", "Acteur"], "série") == "2 autres séries dans le catalogue"


# ------------------------------------------------------------------ navigation et menu
class FakeStreamlit:
    def __init__(self, clicked=()):
        self.session_state = {"page": "Accueil"}
        self.clicked, self.rerun_called = set(clicked), False
        self.captions, self.buttons, self.popovers = [], [], []

    @contextmanager
    def popover(self, label):
        self.popovers.append(label)
        yield

    def caption(self, text): self.captions.append(text)

    def columns(self, n):
        @contextmanager
        def column():
            yield
        return [column() for _ in range(n)]

    def button(self, label, key=None):
        self.buttons.append((label, key))
        return key in self.clicked

    def rerun(self): self.rerun_called = True


@pytest.fixture
def fake(monkeypatch):
    fake = FakeStreamlit()
    monkeypatch.setattr(browse, "st", fake)
    return fake


def test_open_person_stores_the_page_and_closes_the_similar_view(fake):
    fake.session_state["similar_movie"] = ("Heat", 1995, "Accueil")
    browse.open_person("movie", "Al Pacino", "Heat", 1995)
    assert "similar_movie" not in fake.session_state
    assert browse.current_person("movie") == ("Al Pacino", "Heat", 1995)
    browse.open_similar("movie", "Heat", 1995)                       # et inversement
    assert browse.current_person("movie") is None and browse.current_similar("movie") == ("Heat", 1995)


def test_person_view_closes_when_the_menu_page_changes(fake):
    browse.open_person("movie", "Al Pacino", "Heat", 1995)
    fake.session_state["page"] = "Top 10"
    assert browse.current_person("movie") is None and "person_movie" not in fake.session_state


def test_person_views_of_movies_and_series_are_independent(fake):
    browse.open_person("movie", "Al Pacino", "Heat", 1995)
    assert browse.current_person("series") is None and browse.current_person("movie") is not None
    browse.close_person("movie")
    assert browse.current_person("movie") is None


def test_picker_lists_directors_then_the_first_actors_and_opens_the_view_on_click(monkeypatch):
    fake = FakeStreamlit(clicked={"person_movie_Heat_1995_Acteurs_Al Pacino"})
    monkeypatch.setattr(browse, "st", fake)
    info = {"Titre": "Heat", "Année de sortie": 1995, "Réalisateur": "Michael Mann",
            "Acteurs": "Al Pacino, Robert De Niro"}
    browse.person_picker("movie", info)
    assert fake.popovers == ["👤 Voir d'autres films de…"]
    assert [label for label, _ in fake.buttons] == ["Michael Mann", "Al Pacino", "Robert De Niro"]
    assert fake.captions == ["Réalisateur", "Acteurs"]
    assert fake.rerun_called and browse.current_person("movie") == ("Al Pacino", "Heat", 1995)


def test_picker_for_series_says_creator_and_caps_long_cast_lists(fake):
    cast = ", ".join(f"Acteur {i}" for i in range(60))
    browse.person_picker("series", {"Titre": "Dark", "Année de sortie": 2017, "Réalisateur": "Baran bo Odar, Jantje Friese",
                                    "Acteurs": cast})
    assert fake.popovers == ["👤 Voir d'autres séries de…"] and fake.captions[0] == "Créateur"
    assert len(fake.buttons) == 2 + browse.MAX_NAMES_SHOWN


def test_picker_shows_nothing_without_names_or_year(fake):
    browse.person_picker("movie", {"Titre": "X", "Année de sortie": 2000, "Réalisateur": None, "Acteurs": float("nan")})
    browse.person_picker("movie", {"Titre": "Y", "Année de sortie": "", "Réalisateur": "A", "Acteurs": "B"})
    assert fake.popovers == [] and fake.buttons == []


def test_picker_never_creates_two_buttons_with_the_same_key(fake):
    """Régression : « Christian Bale, Christian Bale » dans le catalogue faisait planter la page Top 10."""
    browse.person_picker("movie", {"Titre": "The Dark Knight : Le Chevalier noir", "Année de sortie": 2008,
                                   "Réalisateur": "Christopher Nolan",
                                   "Acteurs": "Christian Bale, Christian Bale, Heath Ledger"})
    keys = [key for _, key in fake.buttons]
    assert len(keys) == len(set(keys)) == 3
    assert [label for label, _ in fake.buttons] == ["Christopher Nolan", "Christian Bale", "Heath Ledger"]


def test_a_name_that_is_both_director_and_actor_gets_one_button_per_role(fake):
    browse.person_picker("movie", {"Titre": "Gran Torino", "Année de sortie": 2008, "Réalisateur": "Clint Eastwood",
                                   "Acteurs": "Clint Eastwood, Bee Vang"})
    keys = [key for _, key in fake.buttons]
    assert len(keys) == len(set(keys)) == 3


def test_catalog_names_are_cleaned_when_loaded():
    import db
    df = pd.DataFrame({"director": ["A, A", None], "cast": ["X, Y, X, Z", "Solo"], "title_y": ["t1", "t2"]})
    cleaned = db.clean_names(df)
    assert list(cleaned["cast"]) == ["X, Y, Z", "Solo"] and list(cleaned["director"])[0] == "A" and pd.isna(cleaned["director"][1])
