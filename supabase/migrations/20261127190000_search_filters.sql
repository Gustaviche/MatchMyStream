-- La recherche par description applique les critères stricts de la phrase (« français », « comédie », « années 80 »)
-- AVANT le classement par sens : on classe parmi les titres qui les respectent, au lieu de filtrer un classement.
-- Les filtres sont facultatifs (NULL = pas de filtre). On remplace les fonctions de 20261127150000.

drop function if exists public.match_movies(extensions.vector, integer);
drop function if exists public.match_series(extensions.vector, integer);

create or replace function public.match_movies(
  query_embedding extensions.vector(384),
  match_count integer default 30,
  filter_language text default null,        -- langue d'origine : 'fr', 'en'
  filter_genres text[] default null,        -- tous requis, ex. {Comedy,Romance}
  min_year integer default null,
  max_year integer default null)
returns table (title text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select m.title, m.start_year::integer, 1 - (m.embedding <=> query_embedding)
  from public.movies m
  where m.embedding is not null
    and (filter_language is null or m.original_language = filter_language)
    and (filter_genres is null or m.genres ilike all (array(select '%' || g || '%' from unnest(filter_genres) as g)))
    and (min_year is null or m.start_year >= min_year)
    and (max_year is null or m.start_year <= max_year)
  order by m.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 100);
$$;

create or replace function public.match_series(
  query_embedding extensions.vector(384),
  match_count integer default 30,
  filter_country text default null,         -- pays de production, ex. 'France'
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
