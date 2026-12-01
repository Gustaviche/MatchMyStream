-- « Ma liste » : une ligne par titre ajouté par un utilisateur connecté.
-- Un titre est identifié par (type, titre, année) plutôt que par un id technique,
-- pour survivre à une réimportation du catalogue.

create table if not exists public.user_list (
  user_id     uuid        not null default auth.uid() references auth.users (id) on delete cascade,
  kind        text        not null check (kind in ('movie', 'series')),
  title       text        not null,
  start_year  integer     not null,
  added_at    timestamptz not null default now(),
  primary key (user_id, kind, title, start_year)
);

alter table public.user_list enable row level security;

-- Chaque utilisateur ne voit, n'ajoute et ne supprime que ses propres lignes.
drop policy if exists "user_list_select_own" on public.user_list;
create policy "user_list_select_own" on public.user_list
  for select to authenticated using ((select auth.uid()) = user_id);

drop policy if exists "user_list_insert_own" on public.user_list;
create policy "user_list_insert_own" on public.user_list
  for insert to authenticated with check ((select auth.uid()) = user_id);

drop policy if exists "user_list_delete_own" on public.user_list;
create policy "user_list_delete_own" on public.user_list
  for delete to authenticated using ((select auth.uid()) = user_id);

-- Rien pour le rôle anon : sans compte, la liste reste dans la session du navigateur.
