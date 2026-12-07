"""media.py : fiches, « Ma liste », recherche par mots-clés, pour les films ET les séries (Streamlit simulé)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import browse  # noqa: E402
import media  # noqa: E402


class FakeStreamlit:
    """Enregistre les appels ; `clicked` = clés des boutons « cliqués »."""

    def __init__(self, clicked=()):
        self.session_state = {"page": "Accueil"}
        self.clicked, self.calls, self.keys = set(clicked), [], []
        self.rerun_called = False

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append((name, args))
            return None
        return call

    def columns(self, spec):
        n = len(spec) if isinstance(spec, list) else spec
        return [self for _ in range(n)]

    def button(self, label, key=None, **kw):
        self.keys.append(key)
        self.calls.append(("button", (label,)))
        return key in self.clicked

    def popover(self, label): return self

    def rerun(self): self.rerun_called = True
    def __enter__(self): return self
    def __exit__(self, *exc): return False

    def texts(self, kind):
        return [args[0] for name, args in self.calls if name == kind]


class FakeList:
    def __init__(self, items=None, user=None, present=()):
        self.stored, self._user, self.present = items or {}, user, set(present)
        self.removed, self.toggled = [], []

    def items(self, kind): return self.stored.get(kind, [])
    def user(self): return self._user
    def contains(self, kind, title, year): return (kind, title, year) in self.present
    def remove(self, kind, title, year): self.removed.append((kind, title, year))
    def toggle(self, kind, title, year):
        self.toggled.append((kind, title, year))
        return (kind, title, year) not in self.present


@pytest.fixture
def env(monkeypatch):
    def make(clicked=(), **list_kwargs):
        fake, mylist = FakeStreamlit(clicked), FakeList(**list_kwargs)
        monkeypatch.setattr(media, "st", fake)
        monkeypatch.setattr(browse, "st", fake)
        monkeypatch.setattr(media, "mylist", mylist)
        return fake, mylist
    return make


FILMS = pd.DataFrame({
    "title": ["Heat", "Alien"], "genres": ["Crime, Thriller", "Horror, Science Fiction"], "start_year": [1995, 1979],
    "director": ["Michael Mann", "Ridley Scott"], "actors": ["Al Pacino", "Sigourney Weaver"],
    "imdb_rating": [8.3, 8.5], "popularity": [30.0, 40.0], "poster_url": ["http://p/h.jpg", None],
    "overview": ["braquage à Los Angeles", "monstre dans l'espace"], "trailer_url": ["http://v/h", None],
    "search_text": ["braquage polar los angeles", "monstre espace vaisseau"]})
SERIES = pd.DataFrame({
    "title": ["Dark", "Friends"], "genres": ["Drame", "Comédie"], "start_year": [2017, 1994],
    "creators": ["Baran bo Odar", "David Crane"], "actors": ["Louis Hofmann", "Jennifer Aniston"],
    "imdb_rating": [8.7, 8.9], "popularity": [50.0, 60.0], "poster_url": ["http://p/d.jpg", "http://p/f.jpg"],
    "overview": ["voyage dans le temps", "bande d'amis à New York"], "trailer_url": ["http://v/d", "http://v/f"],
    "lemmatized_text": ["voyage temps famille", "ami new york café"], "search_text": ["x", "y"]})


def test_each_kind_reads_its_own_columns():
    film = media.MOVIE.info(FILMS.iloc[0])
    assert film["Titre"] == "Heat" and film["Réalisateur"] == "Michael Mann" and film["Genres"] == "Crime, Thriller"
    serie = media.SERIES.info(SERIES.iloc[0])
    assert serie["Titre"] == "Dark" and serie["Réalisateur"] == "Baran bo Odar" and serie["Genres"] == "Drame"
    assert set(film) == set(serie)                                   # même forme de fiche pour les deux types


def test_kinds_are_registered_by_key_and_genre_lists_have_no_duplicates():
    assert media.KINDS == {"movie": media.MOVIE, "series": media.SERIES}
    for kind in media.KINDS.values():
        assert len(set(kind.genres)) == len(kind.genres)


def test_mark_as_seen_uses_each_kinds_wording(env):
    fake, mylist = env()
    media.MOVIE.mark_as_seen({"Titre": "Heat", "Année de sortie": 1995})
    media.SERIES.mark_as_seen({"Titre": "Dark", "Année de sortie": 2017})
    assert mylist.toggled == [("movie", "Heat", 1995), ("series", "Dark", 2017)]
    assert fake.texts("success") == ["Vous avez mis **Heat** dans votre liste !",
                                     "Vous avez mis la série **Dark** dans votre liste !"]
    fake, mylist = env(present={("movie", "Heat", 1995), ("series", "Dark", 2017)})
    media.MOVIE.mark_as_seen({"Titre": "Heat", "Année de sortie": 1995})
    media.SERIES.mark_as_seen({"Titre": "Dark", "Année de sortie": 2017})
    assert fake.texts("success") == ["Vous avez retiré **Heat** de votre liste.", "La série **Dark** a été retirée de votre liste."]


def test_my_list_when_empty_or_guest(env):
    fake, _ = env()
    media.MOVIE.show_my_list(FILMS)
    media.SERIES.show_my_list(SERIES)
    assert fake.texts("write") == ["Vous n'avez pas mis de films dans votre liste.", "Vous n'avez pas mis de séries dans votre liste."]
    assert len(fake.texts("info")) == 2                              # invité : invitation à se connecter


def test_my_list_shows_titles_warns_about_unknown_ones_and_can_remove(env):
    fake, mylist = env(clicked={"remove_series_Dark_2017"}, user={"email": "a@b.c"},
                       items={"series": [("Dark", 2017), ("Inconnue", 1999)]})
    media.SERIES.show_my_list(SERIES)
    assert fake.texts("warning") == ["Aucune série trouvée pour le titre : Inconnue (1999)"]
    assert "**Créateurs :** Baran bo Odar" in fake.texts("write")
    assert mylist.removed == [("series", "Dark", 2017)] and fake.rerun_called and not fake.texts("info")


def test_widget_keys_are_unique_within_and_across_kinds(env):
    """Les deux onglets sont affichés en même temps : une même fiche (titre, année) ne doit pas produire deux clés égales."""
    fake, _ = env()
    item = {"Titre": "Same", "Année de sortie": 2000, "Réalisateur": "A", "Acteurs": "B, C", "Genres": "g"}
    media.MOVIE.display([item])
    media.SERIES.display([item])
    assert len(fake.keys) == len(set(fake.keys)) and len(fake.keys) >= 8


def test_display_similar_button_opens_the_similar_view(env):
    fake, _ = env(clicked={"sim_series_Dark_2017"})
    media.SERIES.display([{"Titre": "Dark", "Année de sortie": 2017}])
    assert browse.current_similar("series") == ("Dark", 2017) and fake.rerun_called


def test_display_shows_rank_role_and_reason_lines_when_present(env):
    fake, _ = env()
    media.MOVIE.display([{"Titre": "Heat", "Année de sortie": 1995, "Rang": 2, "Note moyenne": 8.3, "Rôle": "Acteur",
                          "Raison": "Alien"}])
    captions = fake.texts("caption")
    assert any(c.startswith("🏆 n°2") for c in captions) and "🎭 Acteur" in captions
    assert any("Parce que vous avez aimé **Alien**" in c for c in captions)


def test_display_handles_missing_media_and_empty_results(env):
    fake, _ = env()
    media.MOVIE.display([])
    media.MOVIE.display(None)
    media.MOVIE.display([{"Titre": "X", "Année de sortie": 2000}])
    assert "Affiche indisponible" in fake.texts("write") and "Vidéo indisponible" in fake.texts("write")


def test_keyword_search_uses_each_kinds_text_column():
    assert media.MOVIE.recommend_keyword(FILMS, "braquage", n_neighbors=2)[0]["Titre"] == "Heat"
    assert media.SERIES.recommend_keyword(SERIES, "voyage temps", n_neighbors=2)[0]["Titre"] == "Dark"
    assert media.SERIES.recommend_keyword(SERIES, "zzzz inconnu", n_neighbors=2) == []


def test_semantic_search_wrapper(monkeypatch):
    monkeypatch.setattr(media.semantic, "search", lambda kind, q, n: None)
    assert media.MOVIE.search_semantic(FILMS, "braquage") is None
    seen = []
    monkeypatch.setattr(media.semantic, "search", lambda kind, q, n: seen.append(kind) or [("Dark", 2017, 0.9)])
    assert [r["Titre"] for r in media.SERIES.search_semantic(SERIES, "voyage")] == ["Dark"] and seen == ["series"]


def test_by_genres_and_top_for_both_kinds():
    assert [i["Titre"] for i in media.MOVIE.by_genres(FILMS, ["Horror"], "Mieux notés")] == ["Alien"]
    assert [i["Titre"] for i in media.SERIES.by_genres(SERIES, ["Comédie"], "Mieux notés")] == ["Friends"]
    assert [i["Rang"] for i in media.SERIES.top(SERIES)] == [1, 2]
