<p align="center">
  <img src="static/wallpaper.jpg" alt="Mosaïque d'affiches de films et de séries" width="100%">
</p>

<h1 align="center">🍿 MatchMyStream</h1>

<p align="center">
  <strong>Dites ce que vous avez envie de regarder. On trouve le film ou la série.</strong>
</p>

<!-- Pour afficher un bouton vers l'app en ligne, ajouter ici :
<p align="center"><a href="https://VOTRE-APP.streamlit.app">▶ Essayer MatchMyStream</a></p>
-->

---

## L'idée

Choisir quoi regarder ce soir prend parfois plus de temps que le film lui-même. MatchMyStream part de ce que vous avez en tête, une ambiance, un genre, un titre que vous avez adoré, et vous propose ce qui colle vraiment, parmi **environ 2 600 films et 1 600 séries**. Chaque fiche affiche l'affiche, le synopsis en français, la note et la bande-annonce.

## Ce que vous pouvez faire

### 🔎 Chercher comme on parle

Écrivez simplement ce que vous cherchez :

> « un thriller psychologique qui se passe dans l'espace »
>
> « une comédie française des années 80 »
>
> « film français drôle »

L'appli comprend le **sens** de votre phrase, pas seulement les mots qui la composent. Quand elle y repère un critère clair (un pays, un genre, une époque), elle s'en sert pour affiner les résultats.

### Et aussi

- 🎭 **Par genre** : choisissez un ou deux genres et triez par note, date, popularité ou titre.
- 🏆 **Top 10** : les meilleurs ou les plus populaires, par genre et par période (cette année, les 3 dernières années, une décennie). Le classement tient compte du nombre de votes : un titre noté 9,5 par 100 personnes ne passe pas devant un titre noté 8,8 par 15 000.
- 👤 **Acteurs et réalisateurs** : sur chaque fiche, un clic sur un nom ouvre ses autres films ou séries du catalogue.
- ✨ **Pour vous** : indiquez les titres que vous aimez, l'appli vous en suggère d'autres et explique pourquoi.
- 🧩 **Titres similaires** : un bouton sur chaque fiche pour retrouver des histoires proches.
- 📋 **Ma liste** : gardez de côté ce que vous voulez voir. Elle est enregistrée dans votre compte et vous la retrouvez d'un appareil à l'autre. Sans compte, vous pouvez l'utiliser en invité ; elle est reprise à votre première connexion.

## Comment ça marche, en simple

- **Un catalogue vivant** : films et séries sont rangés dans une base en ligne, complétée régulièrement avec les nouveautés de TMDB. Les notes viennent d'IMDB.
- **Comprendre le sens** : chaque synopsis est transformé en une sorte d'empreinte de son contenu, et votre phrase aussi. L'appli remonte les titres dont l'empreinte ressemble le plus à la vôtre. C'est ce qui permet de trouver un film sans en connaître le titre.
- **Des suggestions qui s'expliquent** : « Pour vous » regarde les synopsis, les genres et la qualité des titres que vous aimez, puis varie les propositions pour ne pas vous resservir dix fois le même film.
- **Des comptes simples** : une adresse e-mail et un mot de passe suffisent, avec l'option « Rester connecté ».

## L'essayer chez soi

```bash
git clone https://github.com/Gustaviche/MatchMyStream.git
cd MatchMyStream
pip3 install -r requirements.txt
streamlit run app.py
```

L'appli s'ouvre dans votre navigateur. Sans base de données configurée, elle fonctionne en lecture seule à partir des fichiers du dépôt (pas de comptes).

Pour la version complète (comptes, recherche par sens, mise à jour du catalogue, mise en ligne), tout est expliqué dans la [documentation technique](docs/TECHNIQUE.md).

## Sous le capot

Python et [Streamlit](https://streamlit.io) pour l'interface, [Supabase](https://supabase.com) pour la base de données et les comptes, scikit-learn pour les recommandations, et un modèle de langage multilingue (`multilingual-e5-small`) pour la recherche par sens. Le projet est couvert par 173 tests automatisés.

## Crédits

- Catalogue, affiches, synopsis et bandes-annonces : [TMDB](https://www.themoviedb.org). *Ce produit utilise l'API TMDB mais n'est ni approuvé ni certifié par TMDB.*
- Notes : jeux de données publics d'[IMDB](https://developer.imdb.com/non-commercial-datasets/).
- Les affiches appartiennent à leurs ayants droit.

Projet sous licence [MIT](LICENSE).
