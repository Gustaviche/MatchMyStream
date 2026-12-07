# Base de données Supabase

Le catalogue (films, séries) est stocké dans Supabase ; l'app le lit via l'API REST avec une clé en lecture seule.

## Mise en place (une fois)

1. **Schéma** : exécuter `supabase/migrations/20261127120000_init_catalog.sql` (SQL Editor du dashboard, ou connecteur Supabase).
2. **Clés** : copier `.env.example` en `.env` et renseigner `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_KEY`, `TMDB_READ_TOKEN`.
3. **Import des CSV existants** :
   ```bash
   pip install -r scripts/requirements.txt
   python scripts/migrate_csv_to_supabase.py --dry-run
   python scripts/migrate_csv_to_supabase.py
   ```
   Sans clé service : `python scripts/migrate_csv_to_supabase.py --export-csv out/` puis *Table Editor > Import data from CSV*.
4. **App** : copier `.streamlit/secrets.toml.example` en `.streamlit/secrets.toml` (clé publishable uniquement) et lancer `streamlit run app.py`. Sans secrets, l'app retombe sur les CSV locaux.

## Ajouter les nouveautés TMDB

```bash
python scripts/sync_tmdb.py --dry-run     # voir ce qui serait ajouté
python scripts/sync_tmdb.py               # écrire dans Supabase
python scripts/sync_tmdb.py --refresh-series   # + mettre à jour les séries en cours
```

Sélection (reprise du notebook) : films et séries en version originale anglaise ou française ; séries TMDB ≥ 7,0 avec ≥ 100 votes ; note et votes IMDB via `title.ratings.tsv.gz` ; seuls les titres ayant une note IMDB sont gardés. Les seuils films (`--min-rating`, `--min-votes`) sont déduits des CSV et à ajuster.

## Sécurité

- Les tables ont la RLS activée : lecture publique, **aucune** écriture avec la clé anon/publishable.
- La clé `service_role` / `sb_secret_…` ne va jamais dans l'app, ni dans git.

## Comptes et « Ma liste »

- Migration : `supabase/migrations/20261127130000_user_list.sql` (table `user_list`, RLS : chaque utilisateur ne voit et ne modifie que ses lignes).
- L'app utilise Supabase Auth (e-mail + mot de passe) via l'API REST ; le menu **Mon compte** gère inscription, connexion et déconnexion.
- Sans compte, « Ma liste » vit dans la session du navigateur. À la connexion, elle est fusionnée avec celle du compte.
- Réglages du dashboard (Authentication) :
  - *Sign In / Providers > Email > Confirm email* : activé par défaut (l'utilisateur doit cliquer le lien reçu). Désactivez-le pour tester sans e-mail.
  - *URL Configuration > Site URL* : mettez l'adresse publique de l'app (le lien de confirmation y redirige).
  - L'envoi d'e-mails par défaut de Supabase est limité à quelques messages par heure : configurez un SMTP personnalisé avant une vraie mise en ligne.
- **Rester connecté** (case cochée par défaut sur la page Mon compte) : le jeton de renouvellement Supabase est gardé 30 jours dans un cookie du navigateur (`mms_refresh`, module `persist.py`), puis relu au rechargement de la page. Le mot de passe n'y figure jamais ; « Se déconnecter » supprime le cookie. Décochée, la connexion ne dure que le temps de l'onglet.
  - Le cookie est écrit par JavaScript : il n'est donc pas `HttpOnly`. Sur une appli publique, gardez le HTTPS (le drapeau `Secure` est alors ajouté automatiquement).
  - Lecture via `st.context.cookies` (Streamlit ≥ 1.37 ; le projet fixe 1.40.1). Sur une version plus ancienne, la connexion redevient simplement valable pour l'onglet.
  - Dans *Authentication > Sessions*, vous pouvez régler la durée de vie des sessions (option « Time-box »), qui limite aussi la durée de la connexion mémorisée.

## Recherche par description (sémantique)

La barre de recherche de l'accueil comprend des phrases (« un thriller psychologique qui se passe dans l'espace ») : le modèle `intfloat/multilingual-e5-small` transforme les synopsis et la requête en vecteurs de 384 nombres, comparés dans Supabase avec **pgvector**.

- Migration : `supabase/migrations/20261127150000_semantic_search.sql` (colonne `embedding` sur `movies` et `series`, fonctions `match_movies` / `match_series`).
- **Calcul des vecteurs** (une fois, puis après chaque `sync_tmdb.py`) :
  ```
  pip3 install -r requirements-semantic.txt   # sentence-transformers : le moteur exact des vecteurs
  python3 scripts/embed_catalog.py            # seuls les titres sans vecteur sont traités
  ```
  Le premier lancement télécharge le modèle (~470 Mo) ; comptez quelques minutes pour ~4 200 titres. `--all` recalcule tout (changement de modèle).
- L'app encode la requête avec sentence-transformers s'il est installé (le moteur exact, ~500 Mo de mémoire), sinon avec l'encodeur léger ONNX de `onnx_encoder.py` (~270 Mo ; `MMS_ENCODER=onnx` pour l'imposer). Sans aucun des deux, ou sans vecteurs en base, la recherche retombe automatiquement sur les mots-clés.
- Le catalogue chargé par l'app n'inclut jamais la colonne `embedding` (liste de colonnes explicite dans `db.py`).
- **Critères de la phrase** : « français », « drôle », « comédie romantique », « années 80 », « avant 1990 », « récent »… sont reconnus par `query_filters.py` et appliqués par la base **avant** le classement (migration `20261127190000_search_filters.sql` : paramètres facultatifs `filter_language` / `filter_country`, `filter_genres`, `min_year`, `max_year`). Le reste de la phrase est classé par le sens. Un mot n'est un critère que s'il est clair : « un détective français à Londres » ne limite pas aux films français. Les films n'ont que la langue d'origine (pas le pays) ; les séries ont le pays de production. Si aucun titre ne respecte tous les critères, l'app l'indique et affiche les plus proches sans eux.
- Un index n'est pas nécessaire à cette taille (parcours exact en quelques millisecondes) ; au-delà de ~50 000 titres, ajoutez un index HNSW.

## Titres similaires

Chaque fiche a un bouton **Titres similaires** : il affiche les films (ou séries) dont le synopsis est le plus proche, d'après les vecteurs stockés en base.

- Migration : `supabase/migrations/20261127170000_similar_titles.sql` (fonctions `similar_movies` / `similar_series`).
- Aucun modèle n'est chargé par l'app pour cette fonction : seul le vecteur déjà stocké du titre est utilisé.
- Un titre sans vecteur (ou une base injoignable) bascule automatiquement sur le moteur TF-IDF de « Pour vous », et la vue l'indique.
- La vue se referme avec « ← Retour » ou en changeant de page du menu.

## Noms des colonnes

Les films et les séries utilisent les mêmes noms pour les mêmes informations (migration `20261207160000_rename_columns.sql`) :

| Information | Colonne (films et séries) | Avant |
|---|---|---|
| Titre | `title` | séries : `name` |
| Note / votes IMDb | `imdb_rating` / `imdb_votes` | `rating` / `votes` |
| Texte indexé (recherche par mots-clés, vecteurs) | `search_text` | `text_concat` |
| Popularité moyenne des acteurs | `average_popularity_cast` | séries : `actor_popularity` |
| Pays de production (séries) | `countries` | `country_names` |
| Durées d'épisode (séries) | `episode_runtimes` | `runtimes` |

- Un renommage ne copie rien : les données, index et contraintes suivent. Les fonctions `match_series` et `similar_series` ont été recréées (colonne de retour `title`, paramètre `p_title`).
- Le déploiement du code et la migration doivent se faire ensemble : l'ancienne version de l'appli ne trouve plus les anciens noms (elle retombe alors sur les CSV du dépôt, puis fonctionne normalement une fois la nouvelle version en ligne).
- Pour annuler : `supabase/rollbacks/20261207160000_rename_columns.down.sql` (à exécuter avec l'ancienne version du code).
- Les CSV du dépôt gardent leurs anciens noms (`title_y`, `averageRating`, `name`, …) : `db.rename_csv_columns` les convertit à la lecture.
