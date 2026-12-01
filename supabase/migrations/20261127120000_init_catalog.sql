-- MatchMyStream : catalogue films / séries
-- Lecture publique (clé anon/publishable), écriture réservée à la clé service_role
-- (scripts/migrate_csv_to_supabase.py et scripts/sync_tmdb.py).

create table if not exists public.movies (
  id                           bigint generated always as identity primary key,
  tmdb_id                      integer unique,          -- NULL pour les films importés depuis l'ancien CSV
  imdb_id                      text,
  title                        text    not null,
  start_year                   integer not null,
  release_date                 date,
  director                     text,
  actors                       text,
  overview                     text,
  genres                       text    not null default '',   -- "Action, Comedy" (noms TMDB en anglais)
  runtime_minutes              integer,
  rating                       numeric(3,1),                  -- note IMDB
  votes                        integer,                       -- nombre de votes IMDB
  original_language            text,
  average_popularity_cast      double precision,
  average_popularity_director  double precision,
  popularity                   double precision,
  poster_url                   text,
  trailer_url                  text,
  text_concat                  text    not null default '',   -- texte indexé par le TF-IDF de l'app
  created_at                   timestamptz not null default now(),
  updated_at                   timestamptz not null default now()
);

create table if not exists public.series (
  id                  bigint generated always as identity primary key,
  tmdb_id             integer not null unique,
  imdb_id             text,
  name                text    not null,
  start_year          integer,
  end_year            integer,
  in_production       boolean,
  creators            text,
  actors              text,
  overview            text,
  genres              text    not null default '',            -- noms TMDB en français
  country_names       text,
  runtimes            text,                                   -- "42" ou "42, 45"
  actor_popularity    double precision,
  number_of_seasons   integer,
  number_of_episodes  integer,
  rating              numeric(3,1),                           -- note IMDB
  votes               integer,                                -- nombre de votes IMDB
  popularity          double precision,
  poster_url          text,
  trailer_url         text,
  text_concat         text    not null default '',
  lemmatized_text     text    not null default '',            -- texte lemmatisé (spaCy fr) utilisé par la recherche
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

create index if not exists movies_start_year_idx on public.movies (start_year);
create index if not exists series_start_year_idx on public.series (start_year);

-- Sécurité : RLS activée, lecture seule pour anon/authenticated.
-- Aucune policy d'écriture : seul service_role (qui contourne la RLS) peut écrire.
alter table public.movies enable row level security;
alter table public.series enable row level security;

drop policy if exists "movies_public_read" on public.movies;
create policy "movies_public_read" on public.movies
  for select to anon, authenticated using (true);

drop policy if exists "series_public_read" on public.series;
create policy "series_public_read" on public.series
  for select to anon, authenticated using (true);
