-- « Titres similaires » : les plus proches voisins d'un film / d'une série, d'après leurs vecteurs.
-- Renvoie une liste vide si le titre n'a pas (encore) de vecteur : l'app utilise alors son repli TF-IDF.

create or replace function public.similar_movies(p_title text, p_year integer, match_count integer default 30)
returns table (title text, start_year integer, similarity double precision)
language sql stable
set search_path = public, extensions
as $$
  select m.title, m.start_year::integer, 1 - (m.embedding <=> q.embedding)
  from public.movies m
  join (select embedding from public.movies
        where title = p_title and start_year = p_year and embedding is not null limit 1) q on true
  where m.embedding is not null and not (m.title = p_title and m.start_year = p_year)
  order by m.embedding <=> q.embedding
  limit least(greatest(match_count, 1), 100);
$$;

create or replace function public.similar_series(p_name text, p_year integer, match_count integer default 30)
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
