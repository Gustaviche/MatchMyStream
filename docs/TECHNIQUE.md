# Documentation technique

Ce document rassemble tout ce qui concerne l'installation complète, la base de données, l'architecture et la mise en ligne de MatchMyStream. Pour une présentation du projet, voir le [README](../README.md). Les commandes se lancent depuis la racine du dépôt.

## Détail des fonctionnalités

| | |
|---|---|
| **Recherche par description** | « un thriller psychologique qui se passe dans l'espace » : comparaison du sens des synopsis (embeddings multilingues + pgvector). Les critères nets de la phrase (« français », « comédie », « années 80 », « récent ») sont appliqués comme filtres. Sans modèle installé, retombe sur les mots-clés. |
| **Recommandation par genre** | Un ou deux genres, tri par note, date, popularité ou titre, résultats paginés. |
| **Top 10** | Les 10 meilleurs (ou plus populaires) titres, par genre facultatif et par période (cette année, 3 dernières années, par décennie). « Mieux notés » utilise une note pondérée par le nombre de votes, pour qu'un titre noté 9,5 par 100 personnes ne passe pas devant un titre noté 8,8 par 15 000. |
| **Acteurs et réalisateurs** | Menu « Voir d'autres films de… » sur chaque fiche : un clic sur un nom ouvre ses autres titres du catalogue (rôle indiqué, tri au choix). |
| **Fond d'écran** | Mosaïque d'affiches fabriquée à partir du catalogue : `python3 scripts/make_wallpaper.py` (options : `--kinds movies,series`, `--select popular/rated/recent/random`, `--dim`, `--cols/--rows`). Résultat dans `static/wallpaper.jpg`, utilisé automatiquement par l'app. |
| **Pour vous** | Recommandations à partir de vos titres aimés (TF-IDF + genres + qualité, diversifiées), avec la raison de chaque suggestion. |
| **Titres similaires** | Bouton sur chaque fiche : les titres dont le synopsis est le plus proche. |
| **Ma liste** | Sauvegardée dans votre compte (Supabase Auth, e-mail + mot de passe), fusionnée avec la liste « invité » à la connexion. Option « Rester connecté » (cookie, 30 jours). |

## Installation

```bash
git clone https://github.com/Gustaviche/MatchMyStream.git && cd MatchMyStream
pip3 install -r requirements.txt
cp .streamlit/secrets.toml.example .streamlit/secrets.toml   # puis renseignez l'URL et la clé publishable Supabase
streamlit run app.py
```

Sans Supabase configuré, l'app fonctionne en lecture seule sur `df_films.csv` / `df_series.csv` (pas de comptes).

**Recherche par description (optionnel, en local)** : `pip3 install -r requirements-semantic.txt`, puis `python3 scripts/embed_catalog.py` (calcule les vecteurs, ~470 Mo de modèle au premier lancement).

## Base de données et scripts

Tout est détaillé dans [`supabase/README.md`](../supabase/README.md) : schéma (`supabase/migrations/`), comptes et sécurité (RLS), réglages d'authentification.

```bash
cp .env.example .env        # SUPABASE_URL, SUPABASE_SERVICE_KEY, TMDB_READ_TOKEN
pip3 install -r scripts/requirements.txt

python3 scripts/sync_tmdb.py --dry-run   # nouveautés TMDB : liste sans écrire
python3 scripts/sync_tmdb.py             # ajoute les nouveaux films et séries
python3 scripts/embed_catalog.py         # calcule les vecteurs des nouveaux titres
```

`sync_tmdb.py` repart de la dernière synchro complète ; un passage par semaine ou par mois suffit. La clé `SUPABASE_SERVICE_KEY` ne sert qu'aux scripts : ne la mettez jamais dans l'app ni dans un dépôt.

## Architecture

```
app.py            page, menu, onglets Films / Séries
media.py          un type de contenu (films ou séries) : colonnes, libellés, fiches, recherche
pages.py          les pages du menu, communes aux films et aux séries
browse.py         tri, filtre par genre, pagination, navigation « Titres similaires »
personalized.py   page « Pour vous »                   recommender.py    moteur de recommandation
semantic.py       recherche par description, voisins   embeddings.py     choix du moteur, format des vecteurs
onnx_encoder.py   encodeur léger (sans torch) pour la mise en ligne
query_filters.py  critères lus dans la phrase          ranking.py        page « Top 10 » (note pondérée, périodes)
people.py         vue « films d'une personne »
similar.py        vue « Titres similaires »
db.py             catalogue (Supabase, repli CSV)      supabase_rest.py  client REST minimal
auth.py           Supabase Auth                        mylist.py         « Ma liste » (session + base)
account.py        page « Mon compte »                  persist.py        connexion persistante (cookie)
scripts/          migration CSV, synchro TMDB, calcul des vecteurs, fond d'écran
tests/            173 tests hors-ligne (python3 -m pytest)
```

## Mise en ligne (Streamlit Community Cloud)

1. Poussez le dépôt sur GitHub (`.env` et `.streamlit/secrets.toml` sont ignorés par git : vérifiez avec `git status`).
2. Créez l'app sur [share.streamlit.io](https://share.streamlit.io) (fichier principal : `app.py`). Dans **Advanced settings**, choisissez **Python 3.12** (ou 3.11) : la version par défaut est plus récente et `numpy==1.26.4` n'y est pas disponible. Elle ne se règle qu'à la création de l'app (`runtime.txt` est ignoré).
3. *App settings > Secrets* : collez `SUPABASE_URL` et `SUPABASE_ANON_KEY` (clé **publishable** uniquement), plus la ligne `MMS_ENCODER = "onnx"` : elle impose l'encodeur léger en ligne (sinon, si sentence-transformers se retrouve installé dans l'environnement, l'app le préfère et charge torch, trop lourd pour l'offre gratuite).
4. Dashboard Supabase > *Authentication > URL Configuration* : mettez l'adresse publique de l'app dans **Site URL**, et configurez un SMTP avant d'ouvrir les inscriptions (le service d'e-mails par défaut est très limité).
5. La recherche par description marche en ligne sans installer sentence-transformers (trop lourd pour l'offre gratuite) : l'app utilise l'encodeur léger `onnx_encoder.py` (vecteurs très proches du moteur exact : cosinus moyen 0,997, et en moyenne 9 titres sur 10 identiques dans les 10 premiers, mesuré avec `scripts/check_onnx_encoder.py`). Au premier lancement, il télécharge ~135 Mo depuis Hugging Face (quelques secondes), puis occupe ~270 Mo de mémoire. Si ce téléchargement échoue, la recherche retombe sur les mots-clés (le message affiché donne la raison) ; « Titres similaires » et « Pour vous » ne sont pas concernés.

**Si l'app existait déjà avec un ancien `requirements.txt`** (celui qui contenait torch / transformers), son environnement garde ces paquets et peut entrer en conflit avec `tokenizers` : supprimez l'app dans le dashboard Streamlit et recréez-la (même dépôt, Python 3.12) pour repartir d'un environnement propre.

**Fond d'écran** : l'image `static/wallpaper.jpg` est servie par Streamlit (`enableStaticServing = true` dans `.streamlit/config.toml`) à l'adresse *relative* `app/static/wallpaper.jpg`. Le dossier `static/` doit donc être versionné dans git ; sinon l'app retombe sur une affiche du dépôt GitHub.

## Technologies

Streamlit, pandas, scikit-learn, Supabase (PostgreSQL, Auth, pgvector), API TMDB, datasets IMDB, sentence-transformers et onnxruntime (`intfloat/multilingual-e5-small`).

Projet sous licence MIT.
