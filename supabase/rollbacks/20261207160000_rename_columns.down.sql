-- Annule 20261207160000_rename_columns.sql : remet les anciens noms de colonnes et les anciennes fonctions des séries.
-- À exécuter seulement si la migration a été appliquée, et avec l'ancienne version du code (avant le renommage).

alter table public.movies rename column imdb_rating to rating;
alter table public.movies rename column imdb_votes to votes;
alter table public.movies rename column search_text to text_concat;

alter table public.series rename column title to name;
alter table public.series rename column imdb_rating to rating;
alter table public.series rename column imdb_votes to votes;
alter table public.series rename column search_text to text_concat;
alter table public.series rename column countries to country_names;
alter table public.series rename column episode_runtimes to runtimes;
alter table public.series rename column average_popularity_cast to actor_popularity;

comment on column public.movies.rating is 'note IMDB';
comment on column public.movies.votes is 'nombre de votes IMDB';
comment on column public.series.rating is 'note IMDB';
comment on column public.series.votes is 'nombre de votes IMDB';
comment on column public.movies.embedding is 'Vecteur e5-small (384) de text_concat ; NULL = pas encore calculé.';
comment on column public.series.embedding is 'Vecteur e5-small (384) de text_concat ; NULL = pas encore calculé.';

drop function if exists public.match_series(extensions.vector, integer, text, text[], integer, integer);
drop function if exists public.similar_series(text, integer, integer);

create function public.match_series(
  query_embedding extensions.vector(384),
  match_count integer default 30,
  filter_country text default null,
  filter_genres text[] default null,
  min_year integer default null,
  max_year integer default null)
returns table (name text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select s.name, s.start_year::integer, 1 - (s.embedding <=> query_embedding)
  from public.series s
  where s.embedding is not null
    and (filter_country is null or s.country_names ilike '%' || filter_country || '%')
    and (filter_genres is null or s.genres ilike all (array(select '%' || g || '%' from unnest(filter_genres) as g)))
    and (min_year is null or s.start_year >= min_year)
    and (max_year is null or s.start_year <= max_year)
  order by s.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 100);
$$;

create function public.similar_series(p_name text, p_year integer, match_count integer default 30)
returns table (name text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select s.name, s.start_year::integer, 1 - (s.embedding <=> q.embedding)
  from public.series s
  join (select embedding from public.series
        where name = p_name and start_year = p_year and embedding is not null limit 1) q on true
  where s.embedding is not null and not (s.name = p_name and s.start_year = p_year)
  order by s.embedding <=> q.embedding
  limit least(greatest(match_count, 1), 100);
$$;
