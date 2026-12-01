-- Recherche sémantique : un vecteur (embedding) par film / série, comparé à celui de la requête.
-- Le modèle est intfloat/multilingual-e5-small (384 dimensions) ; les vecteurs sont calculés par
-- scripts/embed_catalog.py. Avec quelques milliers de lignes, un parcours exact suffit (pas d'index).

create extension if not exists vector with schema extensions;

alter table public.movies add column if not exists embedding extensions.vector(384);
alter table public.series add column if not exists embedding extensions.vector(384);

comment on column public.movies.embedding is 'Vecteur e5-small (384) de text_concat ; NULL = pas encore calculé.';
comment on column public.series.embedding is 'Vecteur e5-small (384) de text_concat ; NULL = pas encore calculé.';

-- Les 30 (par défaut) titres les plus proches de query_embedding. Similarité cosinus : 1 = identique.
-- security invoker (défaut) : la RLS de movies / series s'applique.
create or replace function public.match_movies(query_embedding extensions.vector(384), match_count integer default 30)
returns table (title text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select m.title, m.start_year::integer, 1 - (m.embedding <=> query_embedding)
  from public.movies m
  where m.embedding is not null
  order by m.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 100);
$$;

create or replace function public.match_series(query_embedding extensions.vector(384), match_count integer default 30)
returns table (name text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select s.name, s.start_year::integer, 1 - (s.embedding <=> query_embedding)
  from public.series s
  where s.embedding is not null
  order by s.embedding <=> query_embedding
  limit least(greatest(match_count, 1), 100);
$$;
