"""Page « Top 10 » : les meilleurs ou les plus populaires, par genre (facultatif) et par époque.

Classer sur la note brute donne des classements absurdes : une série notée 9,4 par 120 personnes passerait devant
une autre notée 8,8 par 15 000. Le classement « Mieux notés » utilise donc une note pondérée par le nombre de
votes (la formule d'IMDb) : un titre peu voté est tiré vers la moyenne du catalogue, d'autant plus qu'il a peu de votes.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

import browse

TOP_N = 10
ALL_PERIODS = "Toutes les époques"
THIS_YEAR = "Cette année"
LAST_YEARS = "3 dernières années"
RECENT_YEARS = 3
MIN_DECADE_TITLES = 10     # une décennie n'est proposée que si elle compte au moins ce nombre de titres

BEST = "Mieux notés"
POPULAR = "Plus populaires"
CRITERIA = [BEST, POPULAR]


def period_options(years: pd.Series, today_year: int | None = None) -> list[str]:
    """Périodes proposées : tout, cette année, les 3 dernières années, puis les décennies assez fournies."""
    years = pd.to_numeric(years, errors="coerce").dropna().astype(int)
    per_decade = (years // 10 * 10).value_counts()
    decades = sorted((int(d) for d, n in per_decade.items() if n >= MIN_DECADE_TITLES), reverse=True)
    return [ALL_PERIODS, THIS_YEAR, LAST_YEARS] + [f"Années {d}" for d in decades]


def year_range(period: str, today_year: int | None = None) -> tuple[int | None, int | None]:
    """(année min, année max) d'une période ; None = pas de borne."""
    today_year = today_year or date.today().year
    if period == THIS_YEAR:
        return today_year, today_year
    if period == LAST_YEARS:
        return today_year - RECENT_YEARS + 1, today_year
    if period.startswith("Années "):
        start = int(period.split()[1])
        return start, start + 9
    return None, None


def weighted_rating(df: pd.DataFrame, rating_col: str = "imdb_rating", votes_col: str = "imdb_votes") -> pd.Series:
    """Note pondérée : v/(v+m)·R + m/(v+m)·C, avec m = nombre de votes médian et C = note moyenne du catalogue.

    Calculée sur tout le catalogue (pas sur la tranche affichée) pour que la note d'un titre ne change pas selon le filtre.
    Sans colonne de votes exploitable, retombe sur la note brute.
    """
    rating = pd.to_numeric(df[rating_col], errors="coerce")
    if votes_col not in df.columns:
        return rating
    votes = pd.to_numeric(df[votes_col], errors="coerce")
    if votes.notna().sum() == 0:
        return rating
    votes = votes.fillna(0)
    m = max(float(votes.median()), 1.0)
    c = float(rating.mean())
    return votes / (votes + m) * rating + m / (votes + m) * c


def top(df: pd.DataFrame, *, genre_col: str, genre: str | None = None, period: str = ALL_PERIODS,
        criterion: str = BEST, n: int = TOP_N, today_year: int | None = None, year_col: str = "start_year",
        rating_col: str = "imdb_rating", votes_col: str = "imdb_votes",
        popularity_col: str = "popularity") -> pd.DataFrame:
    """Les `n` premiers titres du catalogue pour ce genre (exact) et cette période, du premier au dernier."""
    ranked = df.assign(_score=weighted_rating(df, rating_col, votes_col))
    if genre:
        ranked = browse.filter_by_genres(ranked, [genre], genre_col)
    low, high = year_range(period, today_year)
    if low is not None:
        ranked = ranked[ranked[year_col] >= low]
    if high is not None:
        ranked = ranked[ranked[year_col] <= high]
    by = [popularity_col, rating_col] if criterion == POPULAR else ["_score", rating_col]
    return ranked.sort_values(by=by, ascending=False, kind="stable", na_position="last").head(n)


def describe(genre: str | None, period: str, criterion: str) -> str:
    """Phrase qui rappelle ce que montre le classement."""
    parts = ["Les plus populaires" if criterion == POPULAR else "Les mieux notés"]
    if genre:
        parts.append(genre)
    if period != ALL_PERIODS:
        parts.append(period.lower())
    text = " · ".join(parts)
    if criterion != POPULAR:
        text += " — la note tient compte du nombre de votes"
    return text


def rank_line(info: dict) -> str:
    """Ligne sous le titre : « 🏆 n°3 · ⭐ 8.3/10 · 1 234 567 votes » (les éléments manquants sont omis)."""
    parts = [f"🏆 n°{int(info['Rang'])}"]
    rating = pd.to_numeric(info.get("Note moyenne"), errors="coerce")
    if pd.notna(rating):
        parts.append(f"⭐ {rating:.1f}/10")
    votes = pd.to_numeric(info.get("Votes"), errors="coerce")
    if pd.notna(votes):
        parts.append(f"{int(votes):,} votes".replace(",", " "))
    return " · ".join(parts)
