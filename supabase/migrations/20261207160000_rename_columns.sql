-- Noms de colonnes plus parlants, et identiques pour les films et les séries.
--
--   movies : rating      -> imdb_rating            series : name             -> title
--            votes       -> imdb_votes                     rating           -> imdb_rating
--            text_concat -> search_text                    votes            -> imdb_votes
--                                                          text_concat      -> search_text
--                                                          country_names    -> countries
--                                                          runtimes         -> episode_runtimes
--                                                          actor_popularity -> average_popularity_cast
--
-- Un renommage ne copie aucune donnée (les lignes, index et contraintes suivent). Les fonctions des séries sont
-- recréées, car leur nom de colonne de retour (name) et de paramètre (p_name) changent ; celles des films ne bougent pas.
-- Pour annuler : supabase/rollbacks/20261207160000_rename_columns.down.sql

alter table public.movies rename column rating to imdb_rating;
alter table public.movies rename column votes to imdb_votes;
alter table public.movies rename column text_concat to search_text;

alter table public.series rename column name to title;
alter table public.series rename column rating to imdb_rating;
alter table public.series rename column votes to imdb_votes;
alter table public.series rename column text_concat to search_text;
alter table public.series rename column country_names to countries;
alter table public.series rename column runtimes to episode_runtimes;
alter table public.series rename column actor_popularity to average_popularity_cast;

comment on column public.movies.imdb_rating is 'Note IMDb';
comment on column public.movies.imdb_votes is 'Nombre de votes IMDb';
comment on column public.series.imdb_rating is 'Note IMDb';
comment on column public.series.imdb_votes is 'Nombre de votes IMDb';
comment on column public.movies.embedding is 'Vecteur e5-small (384) de search_text ; NULL = pas encore calculé.';
comment on column public.series.embedding is 'Vecteur e5-small (384) de search_text ; NULL = pas encore calculé.';

drop function if exists public.match_series(extensions.vector, integer, text, text[], integer, integer);
drop function if exists public.similar_series(text, integer, integer);

create function public.match_series(
  query_embedding extensions.vector(384),
  match_count integer default 30,
  filter_country text default null,         -- pays de production, ex. 'France'
  filter_genres text[] default null,
  min_year integer default null,
  max_year integer default null)
returns table (title text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select s.title, s.start_year::integer, 1 - (s.embedding <=> query_embedding)
  from public.series s
  where s.embedding is not null
    and (filter_country is null or s.countries ilike '%' || filter_country || '%')
    and (filter_genres is null or s.genres ilike all (array(select '%' || g || '%' from unnest(filter_genres) as g)))
    and (min_year is null or s.start_year >= min_year)
    and (max_year is null or s.start_year <= max_year)
  order by s.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 100);
$$;

create function public.similar_series(p_title text, p_year integer, match_count integer default 30)
returns table (title text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select s.title, s.start_year::integer, 1 - (s.embedding <=> q.embedding)
  from public.series s
  join (select embedding from public.series
        where title = p_title and start_year = p_year and embedding is not null limit 1) q on true
  where s.embedding is not null and not (s.title = p_title and s.start_year = p_year)
  order by s.embedding <=> q.embedding
  limit least(greatest(match_count, 1), 100);
$$;
