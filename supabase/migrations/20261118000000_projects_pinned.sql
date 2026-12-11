-- Lets a project owner keep a project on their home page ("pin" it).
-- Run this in the Supabase SQL editor (hosted) or via `supabase migration up` (local).
alter table public.projects
  add column if not exists pinned boolean not null default false;
