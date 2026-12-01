"""Recommandations personnalisées par contenu : « vous avez aimé X, essayez Y ».

Pour un ensemble de titres aimés, chaque titre du catalogue reçoit un score qui combine :
  * la similarité de texte (TF-IDF sur synopsis, genres, réalisateur, acteurs),
  * la similarité de genres,
  * un a priori de qualité (note IMDB et popularité).
La similarité à l'ensemble des titres aimés mélange la moyenne (goûts communs) et le maximum
(un titre très proche d'UN titre aimé suffit : utile quand les goûts sont variés).
Un tri MMR évite de proposer dix suites de la même saga, et chaque recommandation est
accompagnée du titre aimé dont elle est la plus proche.
"""
from __future__ import annotations

import unicodedata

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import MultiLabelBinarizer, normalize

W_TEXT, W_GENRE, W_QUALITY = 0.60, 0.25, 0.15
MEAN_VS_MAX = 0.5   # 0 = uniquement le titre aimé le plus proche, 1 = uniquement la moyenne
MMR_LAMBDA = 0.75   # 1 = pertinence seule, 0 = diversité seule

_STOPWORDS = """le la les un une des de du d l au aux en que qui quoi dont ou où et ni mais donc car
il elle ils elles on nous vous je tu ce cet cette ces se sa son ses leur leurs mon ma mes ton ta tes
dans sur sous pour par avec sans vers chez entre est sont etre ete fait faire plus pas ne y a ont
son sa lui eux the of and to in is his her their with for from by an as at on it that this""".split()


def _strip(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


_GENERIC_WORDS = ["film", "films", "serie", "series", "regarder", "voir"]   # présents partout : sans intérêt pour chercher


def keyword_vectorizer(stopwords=None) -> TfidfVectorizer:
    """TF-IDF de la recherche par mots-clés : « drole » trouve « drôle », « francais » trouve « français »."""
    words = _STOPWORDS + _GENERIC_WORDS + list(stopwords or [])
    return TfidfVectorizer(stop_words=sorted({_strip(w.lower()) for w in words}), strip_accents="unicode",
                           sublinear_tf=True)


class Recommender:
    def __init__(self, df: pd.DataFrame, title_col: str, text_col: str, genre_col: str,
                 year_col: str | None = None):
        self.df = df.reset_index(drop=True)
        self.titles = self.df[title_col].tolist()
        self._first = {}                 # titre -> première ligne
        self._by_key = {}                # (titre, année) -> ligne : distingue les films homonymes
        years = self.df[year_col].tolist() if year_col else [None] * len(self.titles)
        for i, (title, year) in enumerate(zip(self.titles, years)):
            self._first.setdefault(title, i)
            if year is not None:
                self._by_key.setdefault((title, int(year)), i)

        vectorizer = TfidfVectorizer(
            stop_words=sorted({_strip(w) for w in _STOPWORDS}), strip_accents="unicode",
            sublinear_tf=True, ngram_range=(1, 2), min_df=2, max_df=0.5,
        )
        self.X = normalize(vectorizer.fit_transform(self.df[text_col].fillna("")))

        genres = self.df[genre_col].fillna("").str.split(", ").apply(lambda g: [x for x in g if x])
        self.G = normalize(MultiLabelBinarizer().fit_transform(genres).astype(float))
        self.quality = self._quality()

    def _quality(self) -> np.ndarray:
        rating = pd.to_numeric(self.df.get("averageRating"), errors="coerce").fillna(6.5)
        popularity = pd.to_numeric(self.df.get("popularity"), errors="coerce").fillna(0)
        rating_n = ((rating - 6.0) / 4.0).clip(0, 1)
        popularity_n = popularity.rank(pct=True)
        return (0.7 * rating_n + 0.3 * popularity_n).to_numpy()

    def index_of(self, item) -> int | None:
        """Ligne d'un titre, donné soit par son nom, soit par le couple (nom, année)."""
        return self._by_key.get(item) if isinstance(item, tuple) else self._first.get(item)

    def recommend(self, liked: list, n: int = 10) -> list[dict]:
        """Renvoie jusqu'à n recommandations : [{'index', 'score', 'reason'}], meilleures d'abord.

        ``liked`` : titres aimés, chacun donné par son nom ou par le couple (nom, année).
        Les titres inconnus sont ignorés.
        """
        liked = list(dict.fromkeys(i for i in map(self.index_of, dict.fromkeys(liked)) if i is not None))
        if not liked:
            return []

        text_sims = (self.X @ self.X[liked].T).toarray()          # (N, L)
        genre_sims = self.G @ self.G[liked].T                     # (N, L), G est dense

        def aggregate(sims: np.ndarray) -> np.ndarray:
            return MEAN_VS_MAX * sims.mean(axis=1) + (1 - MEAN_VS_MAX) * sims.max(axis=1)

        candidates_mask = np.ones(len(self.titles), dtype=bool)
        candidates_mask[liked] = False
        text = aggregate(text_sims)
        text = text / (text[candidates_mask].max() or 1.0)
        score = W_TEXT * text + W_GENRE * aggregate(genre_sims) + W_QUALITY * self.quality
        score[~candidates_mask] = -np.inf

        pool = np.argsort(-score)[: max(5 * n, 50)]
        pool = pool[np.isfinite(score[pool])]
        chosen = self._mmr(pool, score, n)

        affinity = text_sims + 0.5 * genre_sims                    # pour expliquer le choix
        return [
            {"index": int(i), "score": float(score[i]), "reason": self.titles[liked[int(np.argmax(affinity[i]))]]}
            for i in chosen
        ]

    def _mmr(self, pool: np.ndarray, score: np.ndarray, n: int) -> list[int]:
        """Re-classement MMR : pertinence moins redondance avec ce qui est déjà sélectionné."""
        relevance = score[pool]
        spread = relevance.max() - relevance.min()
        relevance = (relevance - relevance.min()) / (spread or 1.0)
        similarity = (self.X[pool] @ self.X[pool].T).toarray()
        selected: list[int] = []
        remaining = list(range(len(pool)))
        while remaining and len(selected) < n:
            if selected:
                redundancy = similarity[np.ix_(remaining, selected)].max(axis=1)
            else:
                redundancy = np.zeros(len(remaining))
            mmr = MMR_LAMBDA * relevance[remaining] - (1 - MMR_LAMBDA) * redundancy
            best = remaining[int(np.argmax(mmr))]
            selected.append(best)
            remaining.remove(best)
        return [int(pool[i]) for i in selected]
