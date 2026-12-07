"""Page « Pour vous » : recommandations personnalisées à partir de « Ma liste »."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import browse
import media
import mylist
from recommender import Recommender

N_RECOMMENDATIONS = 30


def _signature(df: pd.DataFrame, title_col: str) -> tuple[int, int]:
    """Empreinte du catalogue : le moteur est reconstruit si le contenu change."""
    return len(df), int(pd.util.hash_pandas_object(df[title_col], index=False).sum()) % (2 ** 31)


@st.cache_resource(show_spinner="Préparation du moteur de recommandation…")
def _engine(kind: str, signature: tuple, _df: pd.DataFrame) -> Recommender:
    spec = media.KINDS[kind]
    return Recommender(_df, spec.title_col, spec.text_col, spec.genres_col, year_col="start_year")


def engine_for(kind: str, df: pd.DataFrame) -> Recommender:
    """Moteur TF-IDF du catalogue (mis en cache), pour les autres pages."""
    return _engine(kind, _signature(df, media.KINDS[kind].title_col), df)


def show_for_you(kind: str, df: pd.DataFrame) -> None:
    spec = media.KINDS[kind]
    st.title("Pour vous")
    engine = _engine(kind, _signature(df, spec.title_col), df)

    labels = {f"{title} ({int(year)})": (title, int(year))
              for title, year in zip(engine.df[spec.title_col], engine.df["start_year"])}
    seeds = st.multiselect(f"Ajoutez des {spec.plural} que vous aimez", sorted(labels),
                           key=f"{kind}_seeds", placeholder="Tapez un titre…")
    liked = list(dict.fromkeys(mylist.items(kind) + [labels[s] for s in seeds if s in labels]))
    if not liked:
        st.info("Ajoutez des titres à « Ma liste » ou choisissez-en ci-dessus : "
                "vos recommandations apparaîtront ici.")
        return

    recommendations = engine.recommend(liked, n=N_RECOMMENDATIONS)
    if not recommendations:
        st.write("Aucune recommandation pour cette sélection.")
        return

    names = [f"{title} ({year})" for title, year in liked]
    st.caption("Basé sur : " + ", ".join(names[:5]) + (f" et {len(names) - 5} autre(s)" if len(names) > 5 else ""))
    results = []
    for rec in recommendations:
        info = spec.info(engine.df.iloc[rec["index"]])
        info["Raison"] = rec["reason"]
        results.append(info)
    browse.show_paginated(results, spec.display, f"pour_vous_{kind}|{'|'.join(names)}")
