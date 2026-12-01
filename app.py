from pathlib import Path

import streamlit as st
from streamlit_option_menu import option_menu

import account
import db
import media
import mylist
import pages
import persist

# set_page_config doit être la toute première commande Streamlit (avant le chargement des données)
st.set_page_config(
    page_title="MatchMyStream",
    page_icon="🍿",
    layout="centered",
    initial_sidebar_state="expanded"
)

# Catalogue lu dans Supabase (mis en cache 1 h) ; repli sur les CSV locaux si la base est injoignable
df_movies = db.load_movies()
df_series = db.load_series()

# Fond d'écran : static/wallpaper.jpg (fabriqué par scripts/make_wallpaper.py, servi par Streamlit grâce à
# server.enableStaticServing dans .streamlit/config.toml) ; à défaut, l'ancienne mosaïque hébergée sur GitHub.
# L'adresse est RELATIVE (« app/static/... », comme dans la doc Streamlit) : avec une barre oblique au début
# (« /app/static/... »), l'image ne s'affichait pas une fois l'app en ligne sur Streamlit Cloud.
WALLPAPER_FILE = Path(__file__).parent / "static" / "wallpaper.jpg"
WALLPAPER_FALLBACK = "https://raw.githubusercontent.com/Gustaviche/MatchMyStream/refs/heads/main/poster_films.jpg"


def wallpaper_url() -> str:
    if WALLPAPER_FILE.exists():
        # ?v= : le navigateur recharge l'image si elle change
        return f"app/static/wallpaper.jpg?v={int(WALLPAPER_FILE.stat().st_mtime)}"
    return WALLPAPER_FALLBACK


def background():
    st.markdown("""
    <style>
    /* Fond global pour l'application */
    .stApp {
        background-image: url('__WALLPAPER__');
        background-size: cover;
        background-repeat: no-repeat;
        background-attachment: fixed;
    }

    /* Ciblage des widgets (conteneur principal) */
    div.block-container {
        background: rgba(0, 0, 0, 0.85); /* Transparence blanche */
        border-radius: 15px; /* Coins arrondis */
        padding: 20px; /* Espacement interne */
                }
                
    div.data-v-5af006b8{
                 border-radius: 15px;
                }
     }
    </style>
    """.replace("__WALLPAPER__", wallpaper_url()), unsafe_allow_html=True)

def center_content():
    st.markdown("""
    <style>
    .main {
        display: flex;
        justify-content: center;
        align-items: center;
        height: 100%;
        text-align: center;
    }
    </style>
    """, unsafe_allow_html=True)

# « Ma liste » (sauvegardée dans Supabase pour un utilisateur connecté) et état de connexion
mylist.init()
persist.flush()      # écrit/supprime le cookie de connexion s'il y a lieu

background()

center_content()

# Menu de navigation
with st.sidebar:
    selection = option_menu(
        menu_title="Menu",  # Titre du menu dans la sidebar
        options=["Accueil", "Recommandation par genre","Top 10","Pour vous","Ma liste","Mon compte"],
        icons=["house-door", "film","bar-chart","stars","clipboard2-check","person-circle"],
        default_index=0,
        orientation="vertical",  # Menu vertical
        styles={
            "background-color" : "#000000",
            "container": {"padding": "5px"},
            "icon": {"font-size": "20px", "color": "#ffffff"},
            "nav-link": {
                "font-size": "16px", 
                "text-align": "left", 
                "margin": "10px", 
                "--hover-color": "#ff4242"
            },
            "nav-link-selected": {"background-color": "#7b0000"}
        }
    )
    account.sidebar_status()

st.session_state["page"] = selection      # sert à refermer « Titres similaires » quand on change de page

# La page « Mon compte » s'affiche seule, sans les onglets Films / Séries
if selection == "Mon compte":
    account.show_account()
    persist.flush()
    st.stop()

# Onglets Films / Séries : mêmes pages, mêmes fonctions (voir pages.py et media.py)
tab_movies, tab_series = st.tabs(["🎥 Films", "📺 Séries"])
with tab_movies:
    pages.show(media.MOVIE, df_movies, selection)
with tab_series:
    pages.show(media.SERIES, df_series, selection)

persist.flush()          # jeton renouvelé pendant cette exécution (ex. liste sauvegardée après expiration)
