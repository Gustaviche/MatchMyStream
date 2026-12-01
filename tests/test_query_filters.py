"""Critères lus dans la phrase de recherche (règles simples, sans modèle ni base)."""
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import query_filters as qf  # noqa: E402

TODAY = date(2026, 11, 27)


def parse(query, kind="movie"):
    return qf.parse(query, kind, TODAY)


def test_french_comedy_for_movies_and_series():
    movies = parse("film français drôle")
    assert movies.language == "fr" and movies.genres == ("Comedy",) and movies.country is None
    assert movies.payload("movie") == {"filter_language": "fr", "filter_genres": ["Comedy"]}
    assert movies.describe() == "en français · Comédie"
    series = parse("série française drôle", "series")
    assert series.country == "France" and series.genres == ("Comédie",) and series.language is None
    assert series.payload("series") == {"filter_country": "France", "filter_genres": ["Comédie"]}


def test_accents_case_and_apostrophes_do_not_matter():
    assert parse("UN FILM FRANCAIS DROLE").payload("movie") == parse("un film français drôle").payload("movie")
    assert parse("film d'action").genres == ("Action",)


def test_several_genres_must_all_match():
    assert parse("une comédie romantique").genres == ("Comedy", "Romance")
    assert parse("comédie dramatique").genres == ("Comedy", "Drama")


def test_decades_years_and_ranges():
    f = parse("une comédie des années 80")
    assert (f.min_year, f.max_year) == (1980, 1989) and "années 1980" in f.labels
    assert (parse("films des années 2000").min_year, parse("films des années 2000").max_year) == (2000, 2009)
    assert (parse("série des années 90", "series").min_year, parse("série des années 90", "series").max_year) == (1990, 1999)
    f = parse("film en français sorti en 1995")
    assert (f.min_year, f.max_year) == (1995, 1995)
    f = parse("film de guerre avant 1990")
    assert f.max_year == 1989 and f.min_year is None and f.genres == ("War",)
    assert parse("un thriller depuis 2015").min_year == 2015


def test_recent_means_the_last_three_years():
    assert parse("un film d'action récent").min_year == 2023
    assert qf.parse("un film d'action récent", "movie", date(2030, 1, 1)).min_year == 2027


def test_a_nationality_is_only_a_criterion_when_it_describes_the_title():
    assert parse("un détective français qui enquête à Londres").language is None   # personnage, pas le film
    assert parse("un film sur la résistance française pendant la guerre").language is None
    assert parse("une comédie française").language == "fr"                           # à côté du type d'œuvre
    assert parse("français drôle").language == "fr"                                  # phrase très courte
    assert parse("un film en français avec des enfants et un chien de berger").language == "fr"


def test_negations_and_false_friends_are_ignored():
    assert parse("un film d'horreur pas drôle").genres == ("Horror",)
    assert parse("une histoire sans humour").genres == ()
    assert parse("une drôle d'histoire d'amitié").genres == ()                       # « drôle de » = étrange
    assert parse("2001 l'odyssée de l'espace").payload("movie") == {}               # une année dans un titre


def test_a_genre_missing_from_one_catalog_is_ignored_there_not_everywhere():
    assert parse("film d'horreur").genres == ("Horror",)
    assert parse("série d'horreur", "series").genres == ()
    assert parse("film d'animation familial", "series").genres == ("Animation", "Familial")
    assert parse("film d'animation familial").genres == ("Animation", "Family")


def test_nationality_without_equivalent_in_a_catalog_is_ignored():
    assert parse("film britannique").language is None and not parse("film britannique")
    assert parse("série britannique", "series").country == "Royaume-Uni"
    assert parse("film américain").language == "en"


def test_nothing_recognised_gives_empty_filters():
    f = parse("un thriller psychologique dans l'espace")
    assert f.genres == ("Thriller",)
    for text in ("", "   ", "une histoire qui fait réfléchir"):
        f = parse(text)
        assert not f and f.payload("movie") == {} and f.describe() == ""


def test_at_most_three_genres():
    assert len(parse("comédie romantique d'action et d'aventure fantastique").genres) == qf.MAX_GENRES
