"""Films et séries : ce qui les distingue (colonnes, vocabulaire) et tout ce qui s'affiche pour eux.

Une seule implémentation sert aux deux types : `MOVIE` et `SERIES` sont deux « fiches d'identité » (`Kind`) qui
disent quelle colonne contient le titre, quels genres proposer, quels mots employer. Les fonctions (fiche d'un titre,
« Ma liste », genres, Top 10, recherche) sont des méthodes de `Kind`, identiques pour les deux.
"""
from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote_plus

import pandas as pd
import streamlit as st
from sklearn.neighbors import NearestNeighbors

import browse
import mylist
import ranking
import semantic
from recommender import keyword_vectorizer

KEYWORD_STOPWORDS = ['le', 'la', 'les', 'un', 'une', 'des', 'de', 'du', "d'", 'en', 'que', 'qui', 'à', 'dans', 'sur',
                     'pour', 'avec', 'sans', 'est', 'et', 'il', 'elle', 'ils', 'elles', 'nous', 'vous', 'ça', 'ce', 'ces']


# Noms français des genres. La base garde les noms d'origine (films : anglais, comme TMDB ; séries : français,
# sauf quelques-uns) : on ne traduit qu'À L'AFFICHAGE. Les filtres, les tris et la recherche continuent d'utiliser
# les valeurs d'origine, donc rien ne change côté base de données.
GENRE_FR = {
    # films
    "Action": "Action", "Adventure": "Aventure", "Animation": "Animation", "Comedy": "Comédie", "Crime": "Crime",
    "Documentary": "Documentaire", "Drama": "Drame", "Family": "Familial", "Fantasy": "Fantastique",
    "History": "Histoire", "Horror": "Horreur", "Music": "Musique", "Mystery": "Mystère", "Romance": "Romance",
    "Science Fiction": "Science-Fiction", "Thriller": "Thriller", "TV Movie": "Téléfilm", "War": "Guerre",
    "Western": "Western",
    # séries (les autres sont déjà en français)
    "Action & Adventure": "Action & Aventure", "Kids": "Enfants", "Reality": "Téléréalité", "Soap": "Feuilleton",
    "Talk": "Talk-show", "War & Politics": "Guerre & Politique", "News": "Actualités", "Musical": "Musical",
}


def genre_label(genre):
    """Nom français d'un genre (inchangé s'il n'est pas dans la table)."""
    return GENRE_FR.get(genre, genre)


def genres_label(genres):
    """« Horror, Science Fiction » -> « Horreur, Science-Fiction » (autre chose qu'un texte : renvoyé tel quel)."""
    if not isinstance(genres, str):
        return genres
    return ", ".join(genre_label(genre.strip()) for genre in genres.split(",") if genre.strip())


JUSTWATCH_SEARCH = "https://www.justwatch.com/fr/recherche?q="


def watch_url(title) -> str | None:
    """Lien « Où regarder en France » : la recherche JustWatch sur le titre (None s'il n'y a pas de titre).

    JustWatch liste les plateformes de streaming, de location et d'achat. Une recherche par titre marche pour tout
    le catalogue ; un lien exact par film n'est pas possible : 294 films sur 2 613 seulement ont un identifiant TMDB.
    """
    if not isinstance(title, str) or not title.strip():
        return None
    return JUSTWATCH_SEARCH + quote_plus(title.strip())


@dataclass(frozen=True)
class Kind:
    key: str                       # « movie » ou « series » (clé de « Ma liste », des vues, des fonctions SQL)
    title_col: str
    genres_col: str
    director_col: str              # réalisateur (films) ou créateurs (séries)
    text_col: str                  # texte indexé par les recherches TF-IDF
    genres: tuple[str, ...]        # genres proposés dans les menus (vocabulaire du catalogue)
    noun: str                      # « film » / « série »
    plural: str
    creator_label: str             # « Réalisateur » / « Créateur » (vue d'une personne)
    list_creator_label: str        # libellé dans « Ma liste »
    msg_added: str
    msg_removed: str
    msg_list_empty: str
    msg_list_header: str
    msg_not_found: str
    placeholder: str               # exemple dans la barre de recherche
    search_label: str
    genre_title: str
    msg_no_keyword_result: str
    msg_top_empty: str

    # ------------------------------------------------------------------ fiches
    def info(self, row) -> dict:
        """Ligne du DataFrame -> dictionnaire utilisé par display()."""
        return {
            'Titre': row[self.title_col],
            'Genres': row[self.genres_col],
            'Année de sortie': row['start_year'],
            'Réalisateur': row[self.director_col],
            'Acteurs': row['actors'],
            'Note moyenne': row['imdb_rating'],
            'Popularité': row['popularity'],
            'Affiche': row['poster_url'],
            'Synopsis': row['overview'],
            'Video': row['trailer_url'],
        }

    def by_genres(self, df: pd.DataFrame, genres: list[str], sort_label: str) -> list[dict]:
        """Tous les titres qui ont les genres demandés, triés selon sort_label."""
        filtered = browse.filter_by_genres(df, genres, self.genres_col)
        ordered = browse.sort_df(filtered, sort_label, self.title_col)
        return [self.info(row) for _, row in ordered.iterrows()]

    def top(self, df: pd.DataFrame, genre=None, period=ranking.ALL_PERIODS, criterion=ranking.BEST) -> list[dict]:
        """Top 10 (genre et période facultatifs), avec le rang pour l'affichage."""
        top = ranking.top(df, genre_col=self.genres_col, genre=genre, period=period, criterion=criterion)
        return [{**self.info(row), 'Rang': rank, 'Votes': row.get('imdb_votes')}
                for rank, (_, row) in enumerate(top.iterrows(), start=1)]

    # ------------------------------------------------------------------ recherche
    def search_semantic(self, df: pd.DataFrame, query: str, n: int = semantic.N_RESULTS):
        """Titres dont la description ressemble à la requête, ou None si la recherche sémantique est indisponible."""
        matches = semantic.search(self.key, query, n)
        if matches is None:
            return None
        return [self.info(row) for row in semantic.pick(df, matches, self.title_col)]

    def recommend_keyword(self, df: pd.DataFrame, query: str, n_neighbors=10, threshold_distance=0.9, stopwords=None):
        """Recherche par mots-clés (TF-IDF), utilisée quand la recherche par description n'est pas disponible."""
        vectorizer = keyword_vectorizer(KEYWORD_STOPWORDS if stopwords is None else stopwords)
        matrix = vectorizer.fit_transform(df[self.text_col])

        knn = NearestNeighbors(n_neighbors=n_neighbors, metric='cosine')
        knn.fit(matrix)
        distances, indices = knn.kneighbors(vectorizer.transform([query]))

        results = []
        for idx, dist in zip(indices[0], distances[0]):
            if dist < threshold_distance:
                row = df.iloc[idx]
                results.append({
                    'Titre': row[self.title_col],
                    'Année de sortie': row['start_year'],
                    'Genres': row[self.genres_col],
                    'Réalisateur': row[self.director_col],
                    'Acteurs': row['actors'],
                    'Synopsis': row['overview'],
                    'Distance': dist,
                    'Affiche': row['poster_url'],
                    'Video': row['trailer_url'],
                })
        return results

    # ------------------------------------------------------------------ « Ma liste »
    def mark_as_seen(self, info: dict) -> None:
        """Ajoute le titre à « Ma liste », ou l'en retire s'il y est déjà."""
        title, year = info['Titre'], int(info['Année de sortie'])
        if mylist.toggle(self.key, title, year):
            st.success(self.msg_added.format(title=title))
        else:
            st.success(self.msg_removed.format(title=title))

    def show_my_list(self, df: pd.DataFrame) -> None:
        entries = mylist.items(self.key)
        if not mylist.user():
            st.info("Connectez-vous (menu « Mon compte ») pour sauvegarder votre liste et la retrouver à chaque visite.")
        if not entries:
            st.write(self.msg_list_empty)
            return

        st.write(self.msg_list_header)
        for title, year in entries:
            found = df[(df[self.title_col] == title) & (df['start_year'] == year)]
            if found.empty:
                st.warning(self.msg_not_found.format(title=title, year=year))
                continue
            row = found.iloc[0]

            col1, col2 = st.columns([1, 2])
            with col1:
                if pd.notna(row['poster_url']):
                    st.image(row['poster_url'], caption=f"{row[self.title_col]} ({year})", use_container_width=True)
            with col2:
                st.write(f"**Genres :** {row[self.genres_col]}")
                st.write(f"**{self.list_creator_label} :** {row[self.director_col]}")
                st.write(f"**Acteurs :** {row['actors']}")
                st.write(f"**Synopsis :** {row['overview']}")
                if st.button(f"Supprimer {row[self.title_col]}", key=f"remove_{self.key}_{title}_{year}"):
                    mylist.remove(self.key, title, year)
                    st.rerun()

            st.markdown("<hr style='border: 2px solid #f08080;'>", unsafe_allow_html=True)

    # ------------------------------------------------------------------ fiches à l'écran
    def display(self, results: list[dict]) -> None:
        """Affiche des fiches : titre, boutons, affiche, bande-annonce, détails."""
        for item in results or []:
            col1, col2 = st.columns([3, 1])
            with col1:
                st.subheader(item.get('Titre', 'Titre inconnu'))
            with col2:
                title = item.get('Titre', 'Titre inconnu')
                year = item.get('Année de sortie', '')
                in_list = year != '' and mylist.contains(self.key, title, year)
                if st.button("✓ Dans ma liste" if in_list else "**Ajouter à ma liste**", key=f"btn_{self.key}_{title}_{year}"):
                    self.mark_as_seen(item)
                if year != '' and st.button("Titres similaires", key=f"sim_{self.key}_{title}_{year}"):
                    browse.open_similar(self.key, title, year)
                    st.rerun()

            if item.get('Rang'):
                st.caption(ranking.rank_line(item))

            if item.get('Rôle'):
                st.caption(f"🎭 {item['Rôle']}")

            if item.get('Raison'):
                st.caption(f"💡 Parce que vous avez aimé **{item['Raison']}**")

            col1, col2 = st.columns([1, 2])
            with col1:
                poster = item.get('Affiche')
                if poster:
                    st.image(poster, caption=item.get('Titre', 'Sans titre'), use_container_width=True)
                else:
                    st.write("Affiche indisponible")
            with col2:
                video = item.get('Video')
                if video:
                    try:
                        st.video(video)
                    except Exception:
                        st.write("Erreur lors de l'affichage de la vidéo")
                else:
                    st.write("Vidéo indisponible")

            link = watch_url(item.get('Titre'))
            if link:
                st.link_button("📺 Où regarder en France", link,
                               help="Plateformes de streaming, de location et d'achat, d'après JustWatch")

            st.write(f"**Genres** : {genres_label(item.get('Genres', 'Non spécifié'))}")
            st.write(f"**Année de sortie** : {item.get('Année de sortie', 'Inconnue')}")
            st.write(f"**Réalisateur** : {item.get('Réalisateur', 'Non spécifié')}")
            st.write(f"**Acteurs** : {item.get('Acteurs', 'Non spécifiés')}")
            browse.person_picker(self.key, item)
            st.write(f"**Synopsis** : {item.get('Synopsis', 'Non disponible')}")

            st.markdown("<hr style='border: 2px solid #f08080;'>", unsafe_allow_html=True)


MOVIE = Kind(
    key="movie", title_col="title", genres_col="genres", director_col="director", text_col="search_text",
    # valeurs de la base (anglais), rangées dans l'ordre alphabétique de leur nom français (voir GENRE_FR)
    genres=("Action", "Animation", "Adventure", "Comedy", "Crime", "Documentary", "Drama", "Family", "Fantasy", "War",
            "History", "Horror", "Music", "Mystery", "Romance", "Science Fiction", "Thriller", "Western"),
    noun="film", plural="films", creator_label="Réalisateur", list_creator_label="Réalisateur",
    msg_added="Vous avez mis **{title}** dans votre liste !",
    msg_removed="Vous avez retiré **{title}** de votre liste.",
    msg_list_empty="Vous n'avez pas mis de films dans votre liste.",
    msg_list_header="Voici les films de votre liste :",
    msg_not_found="Aucun film trouvé pour le titre : {title} ({year})",
    placeholder="ex. un film français drôle, une comédie des années 80, un thriller dans l'espace",
    search_label="Décrivez le film que vous avez envie de voir",
    genre_title="Recommandation de films par genre",
    msg_no_keyword_result="Aucun film trouvé, veuillez écrire d'autres mots-clés.",
    msg_top_empty="Aucun film pour cette sélection : essayez une autre période ou un autre genre.",
)

SERIES = Kind(
    key="series", title_col="title", genres_col="genres", director_col="creators", text_col="lemmatized_text",
    genres=("Action & Adventure", "Animation", "Comédie", "Crime", "Documentaire", "Drame", "Kids", "Familial", "Soap",
            "War & Politics", "Mystère", "Science-Fiction & Fantastique", "Talk", "Reality", "Western"),
    noun="série", plural="séries", creator_label="Créateur", list_creator_label="Créateurs",
    msg_added="Vous avez mis la série **{title}** dans votre liste !",
    msg_removed="La série **{title}** a été retirée de votre liste.",
    msg_list_empty="Vous n'avez pas mis de séries dans votre liste.",
    msg_list_header="Voici les séries de votre liste :",
    msg_not_found="Aucune série trouvée pour le titre : {title} ({year})",
    placeholder="ex. une série britannique policière récente, une série feel-good entre amis",
    search_label="Décrivez la série que vous avez envie de voir",
    genre_title="Recommandation de série par genre",
    msg_no_keyword_result="Aucune série trouvée, veuillez écrire d'autres mots-clés.",
    msg_top_empty="Aucune série pour cette sélection : essayez une autre période ou un autre genre.",
)

KINDS = {MOVIE.key: MOVIE, SERIES.key: SERIES}
