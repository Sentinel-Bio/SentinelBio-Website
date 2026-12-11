-- Baseline schema for Sentinel Bio (public schema only).
--
-- Reconstructed from `remote.dump` (pg_dump of the hosted project, 2026-05-20) so a
-- fresh Supabase project — or `supabase start` locally — can be created from the
-- migrations alone. Generated with:
--   pg_restore --schema-only --no-owner --no-privileges -n public remote.dump
-- plus the two triggers on auth.users (auth schema, so excluded by `-n public`) and
-- the pg_trgm extension that species_name_idx depends on.

create extension if not exists pg_trgm with schema public;
create extension if not exists "uuid-ossp" with schema extensions;

--
-- PostgreSQL database dump
--


-- Dumped from database version 17.6
-- Dumped by pg_dump version 18.4

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: handle_new_user(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.handle_new_user() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
begin
  insert into public.profiles (id, display_name, avatar_url)
  values (
    new.id,
    coalesce(new.raw_user_meta_data->>'full_name', new.email),
    new.raw_user_meta_data->>'avatar_url'
  );
  return new;
end;
$$;


--
-- Name: project_role(uuid, uuid); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.project_role(p_project_id uuid, p_user uuid) RETURNS text
    LANGUAGE sql STABLE SECURITY DEFINER
    AS $$
  select case
    when exists (select 1 from public.projects where id = p_project_id and owner_id = p_user)
      then 'owner'
    when exists (select 1 from public.project_members where project_id = p_project_id and user_id = p_user and role = 'editor')
      then 'editor'
    when exists (select 1 from public.project_members where project_id = p_project_id and user_id = p_user and role = 'viewer')
      then 'viewer'
    else null
  end;
$$;


--
-- Name: resolve_pending_invites(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.resolve_pending_invites() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
begin
  if NEW.email is not null then
    update public.project_members
       set user_id = NEW.id,
           accepted_at = coalesce(accepted_at, now())
     where email = NEW.email
       and user_id is null;
  end if;
  return NEW;
end;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: analysis_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analysis_runs (
    id uuid DEFAULT extensions.uuid_generate_v4() NOT NULL,
    collection_id uuid NOT NULL,
    kind text NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    result jsonb,
    error text,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT analysis_runs_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'running'::text, 'done'::text, 'failed'::text])))
);


--
-- Name: deck_species; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.deck_species (
    deck_id uuid NOT NULL,
    species_id uuid NOT NULL,
    "position" integer
);


--
-- Name: decks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.decks (
    id uuid DEFAULT extensions.uuid_generate_v4() NOT NULL,
    slug text NOT NULL,
    name text NOT NULL,
    description text,
    theme text DEFAULT 'biomarine'::text,
    root_taxon text,
    root_aphia_id integer,
    created_by uuid,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs (
    id uuid DEFAULT extensions.uuid_generate_v4() NOT NULL,
    kind text NOT NULL,
    status text DEFAULT 'queued'::text NOT NULL,
    owner_id uuid,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    result jsonb,
    error text,
    progress integer DEFAULT 0,
    created_at timestamp with time zone DEFAULT now(),
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT jobs_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'done'::text, 'failed'::text])))
);


--
-- Name: profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.profiles (
    id uuid NOT NULL,
    username text,
    display_name text,
    avatar_url text,
    role text DEFAULT 'user'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT profiles_role_check CHECK ((role = ANY (ARRAY['user'::text, 'admin'::text, 'super_admin'::text])))
);


--
-- Name: project_files; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_files (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    name text NOT NULL,
    storage_path text NOT NULL,
    size bigint DEFAULT 0 NOT NULL,
    sha256 text,
    mime_hint text,
    source text NOT NULL,
    source_metadata jsonb DEFAULT '{}'::jsonb,
    tool_run_id uuid,
    species_id uuid,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT project_files_source_check CHECK ((source = ANY (ARRAY['upload'::text, 'ncbi'::text, 'tool'::text])))
);


--
-- Name: project_members; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_members (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project_id uuid NOT NULL,
    user_id uuid,
    email text,
    role text DEFAULT 'viewer'::text NOT NULL,
    invited_by uuid,
    invited_at timestamp with time zone DEFAULT now(),
    accepted_at timestamp with time zone,
    CONSTRAINT project_members_one_id CHECK (((user_id IS NOT NULL) OR (email IS NOT NULL))),
    CONSTRAINT project_members_role_check CHECK ((role = ANY (ARRAY['owner'::text, 'editor'::text, 'viewer'::text])))
);


--
-- Name: project_species; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_species (
    project_id uuid NOT NULL,
    species_id uuid NOT NULL,
    added_at timestamp with time zone DEFAULT now(),
    role text DEFAULT 'primary'::text,
    notes text,
    structure_refs jsonb DEFAULT '[]'::jsonb
);


--
-- Name: projects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.projects (
    id uuid DEFAULT extensions.uuid_generate_v4() NOT NULL,
    slug text NOT NULL,
    name text NOT NULL,
    description text,
    notes text,
    owner_id uuid NOT NULL,
    visibility text DEFAULT 'private'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    research_question text,
    hypotheses jsonb DEFAULT '[]'::jsonb,
    objectives jsonb DEFAULT '[]'::jsonb,
    status text DEFAULT 'planning'::text,
    narrative text,
    folder_label text,
    CONSTRAINT collections_visibility_check CHECK ((visibility = ANY (ARRAY['private'::text, 'unlisted'::text, 'public'::text]))),
    CONSTRAINT projects_status_check CHECK ((status = ANY (ARRAY['planning'::text, 'active'::text, 'paused'::text, 'done'::text, 'archived'::text])))
);


--
-- Name: species; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.species (
    id uuid DEFAULT extensions.uuid_generate_v4() NOT NULL,
    aphia_id integer,
    ncbi_tax_id integer,
    gbif_key integer,
    scientific_name text NOT NULL,
    common_name text,
    rank text,
    taxonomy jsonb DEFAULT '{}'::jsonb NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    image jsonb,
    needs_review boolean DEFAULT false,
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: targets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.targets (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project_id uuid NOT NULL,
    name text NOT NULL,
    kind text NOT NULL,
    gene_symbol text,
    accession text,
    region text,
    species_id uuid,
    notes text,
    sort_order integer DEFAULT 0,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT targets_kind_check CHECK ((kind = ANY (ARRAY['gene'::text, 'protein'::text, 'exon'::text, 'region'::text, 'primer'::text, 'marker'::text, 'transcript'::text, 'domain'::text, 'other'::text])))
);


--
-- Name: tool_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tool_runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    tool text NOT NULL,
    label text,
    status text DEFAULT 'queued'::text NOT NULL,
    progress integer DEFAULT 0,
    error text,
    inputs jsonb DEFAULT '{}'::jsonb NOT NULL,
    result jsonb,
    created_at timestamp with time zone DEFAULT now(),
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    updated_at timestamp with time zone DEFAULT now(),
    params jsonb DEFAULT '{}'::jsonb,
    CONSTRAINT tool_runs_status_check CHECK ((status = ANY (ARRAY['queued'::text, 'running'::text, 'done'::text, 'failed'::text, 'cancelled'::text])))
);


--
-- Name: tree_layouts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tree_layouts (
    cache_key text NOT NULL,
    data jsonb NOT NULL,
    computed_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: workflow_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_steps (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    project_id uuid NOT NULL,
    name text NOT NULL,
    description text,
    kind text NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    external_url text,
    external_tool_name text,
    backend_job_type text,
    backend_job_params jsonb,
    backend_run_id uuid,
    input_refs jsonb DEFAULT '[]'::jsonb,
    output_data jsonb DEFAULT '{}'::jsonb,
    notes text,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT workflow_steps_kind_check CHECK ((kind = ANY (ARRAY['manual'::text, 'external_tool'::text, 'backend_job'::text, 'file_upload'::text, 'review'::text]))),
    CONSTRAINT workflow_steps_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'in_progress'::text, 'blocked'::text, 'done'::text, 'skipped'::text])))
);


--
-- Name: analysis_runs analysis_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analysis_runs
    ADD CONSTRAINT analysis_runs_pkey PRIMARY KEY (id);


--
-- Name: project_species collection_species_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_species
    ADD CONSTRAINT collection_species_pkey PRIMARY KEY (project_id, species_id);


--
-- Name: projects collections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT collections_pkey PRIMARY KEY (id);


--
-- Name: projects collections_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT collections_slug_key UNIQUE (slug);


--
-- Name: deck_species deck_species_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deck_species
    ADD CONSTRAINT deck_species_pkey PRIMARY KEY (deck_id, species_id);


--
-- Name: decks decks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.decks
    ADD CONSTRAINT decks_pkey PRIMARY KEY (id);


--
-- Name: decks decks_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.decks
    ADD CONSTRAINT decks_slug_key UNIQUE (slug);


--
-- Name: jobs jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT jobs_pkey PRIMARY KEY (id);


--
-- Name: profiles profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_pkey PRIMARY KEY (id);


--
-- Name: profiles profiles_username_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_username_key UNIQUE (username);


--
-- Name: project_files project_files_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_files
    ADD CONSTRAINT project_files_pkey PRIMARY KEY (id);


--
-- Name: project_members project_members_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_pkey PRIMARY KEY (id);


--
-- Name: project_members project_members_unique_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_unique_email UNIQUE (project_id, email);


--
-- Name: project_members project_members_unique_user; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_unique_user UNIQUE (project_id, user_id);


--
-- Name: species species_aphia_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.species
    ADD CONSTRAINT species_aphia_id_key UNIQUE (aphia_id);


--
-- Name: species species_ncbi_tax_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.species
    ADD CONSTRAINT species_ncbi_tax_id_key UNIQUE (ncbi_tax_id);


--
-- Name: species species_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.species
    ADD CONSTRAINT species_pkey PRIMARY KEY (id);


--
-- Name: targets targets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.targets
    ADD CONSTRAINT targets_pkey PRIMARY KEY (id);


--
-- Name: tool_runs tool_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_runs
    ADD CONSTRAINT tool_runs_pkey PRIMARY KEY (id);


--
-- Name: tree_layouts tree_layouts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tree_layouts
    ADD CONSTRAINT tree_layouts_pkey PRIMARY KEY (cache_key);


--
-- Name: workflow_steps workflow_steps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_steps
    ADD CONSTRAINT workflow_steps_pkey PRIMARY KEY (id);


--
-- Name: analysis_runs_collection_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX analysis_runs_collection_idx ON public.analysis_runs USING btree (collection_id);


--
-- Name: jobs_owner_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX jobs_owner_idx ON public.jobs USING btree (owner_id, created_at DESC);


--
-- Name: project_files_kind_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_files_kind_idx ON public.project_files USING btree (project_id, mime_hint);


--
-- Name: project_files_project_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_files_project_idx ON public.project_files USING btree (project_id, created_at DESC);


--
-- Name: project_files_species_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_files_species_idx ON public.project_files USING btree (species_id) WHERE (species_id IS NOT NULL);


--
-- Name: project_members_email_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_members_email_idx ON public.project_members USING btree (email) WHERE (email IS NOT NULL);


--
-- Name: project_members_project_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_members_project_idx ON public.project_members USING btree (project_id);


--
-- Name: project_members_user_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX project_members_user_idx ON public.project_members USING btree (user_id) WHERE (user_id IS NOT NULL);


--
-- Name: species_name_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX species_name_idx ON public.species USING gin (scientific_name public.gin_trgm_ops);


--
-- Name: species_rank_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX species_rank_idx ON public.species USING btree (rank);


--
-- Name: targets_project_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX targets_project_id_idx ON public.targets USING btree (project_id);


--
-- Name: tool_runs_project_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX tool_runs_project_idx ON public.tool_runs USING btree (project_id, created_at DESC);


--
-- Name: tool_runs_status_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX tool_runs_status_idx ON public.tool_runs USING btree (status) WHERE (status = ANY (ARRAY['queued'::text, 'running'::text]));


--
-- Name: workflow_steps_project_id_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX workflow_steps_project_id_idx ON public.workflow_steps USING btree (project_id, sort_order);


--
-- Name: analysis_runs analysis_runs_collection_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analysis_runs
    ADD CONSTRAINT analysis_runs_collection_id_fkey FOREIGN KEY (collection_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_species collection_species_species_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_species
    ADD CONSTRAINT collection_species_species_id_fkey FOREIGN KEY (species_id) REFERENCES public.species(id) ON DELETE CASCADE;


--
-- Name: projects collections_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT collections_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: deck_species deck_species_deck_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deck_species
    ADD CONSTRAINT deck_species_deck_id_fkey FOREIGN KEY (deck_id) REFERENCES public.decks(id) ON DELETE CASCADE;


--
-- Name: deck_species deck_species_species_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deck_species
    ADD CONSTRAINT deck_species_species_id_fkey FOREIGN KEY (species_id) REFERENCES public.species(id) ON DELETE CASCADE;


--
-- Name: decks decks_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.decks
    ADD CONSTRAINT decks_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.profiles(id);


--
-- Name: jobs jobs_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT jobs_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.profiles(id);


--
-- Name: profiles profiles_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_id_fkey FOREIGN KEY (id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: project_files project_files_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_files
    ADD CONSTRAINT project_files_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES auth.users(id);


--
-- Name: project_files project_files_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_files
    ADD CONSTRAINT project_files_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_files project_files_species_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_files
    ADD CONSTRAINT project_files_species_id_fkey FOREIGN KEY (species_id) REFERENCES public.species(id) ON DELETE SET NULL;


--
-- Name: project_files project_files_tool_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_files
    ADD CONSTRAINT project_files_tool_run_id_fkey FOREIGN KEY (tool_run_id) REFERENCES public.tool_runs(id) ON DELETE SET NULL;


--
-- Name: project_members project_members_invited_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_invited_by_fkey FOREIGN KEY (invited_by) REFERENCES auth.users(id);


--
-- Name: project_members project_members_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_members project_members_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES auth.users(id) ON DELETE CASCADE;


--
-- Name: project_species project_species_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_species
    ADD CONSTRAINT project_species_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: targets targets_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.targets
    ADD CONSTRAINT targets_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: targets targets_species_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.targets
    ADD CONSTRAINT targets_species_id_fkey FOREIGN KEY (species_id) REFERENCES public.species(id) ON DELETE SET NULL;


--
-- Name: tool_runs tool_runs_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_runs
    ADD CONSTRAINT tool_runs_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES auth.users(id);


--
-- Name: tool_runs tool_runs_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tool_runs
    ADD CONSTRAINT tool_runs_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: workflow_steps workflow_steps_backend_run_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_steps
    ADD CONSTRAINT workflow_steps_backend_run_id_fkey FOREIGN KEY (backend_run_id) REFERENCES public.analysis_runs(id) ON DELETE SET NULL;


--
-- Name: workflow_steps workflow_steps_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_steps
    ADD CONSTRAINT workflow_steps_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: species Admins can modify species; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Admins can modify species" ON public.species USING ((EXISTS ( SELECT 1
   FROM public.profiles
  WHERE ((profiles.id = auth.uid()) AND (profiles.role = ANY (ARRAY['admin'::text, 'super_admin'::text]))))));


--
-- Name: deck_species Admins modify deck_species; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Admins modify deck_species" ON public.deck_species USING ((EXISTS ( SELECT 1
   FROM public.profiles
  WHERE ((profiles.id = auth.uid()) AND (profiles.role = ANY (ARRAY['admin'::text, 'super_admin'::text]))))));


--
-- Name: decks Admins modify decks; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Admins modify decks" ON public.decks USING ((EXISTS ( SELECT 1
   FROM public.profiles
  WHERE ((profiles.id = auth.uid()) AND (profiles.role = ANY (ARRAY['admin'::text, 'super_admin'::text]))))));


--
-- Name: project_species Collection_species readable if collection readable; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Collection_species readable if collection readable" ON public.project_species FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects c
  WHERE ((c.id = project_species.project_id) AND ((c.owner_id = auth.uid()) OR (c.visibility = ANY (ARRAY['unlisted'::text, 'public'::text])))))));


--
-- Name: deck_species Deck_species viewable by everyone; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Deck_species viewable by everyone" ON public.deck_species FOR SELECT USING (true);


--
-- Name: decks Decks viewable by everyone; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Decks viewable by everyone" ON public.decks FOR SELECT USING (true);


--
-- Name: tree_layouts Only service writes tree layouts; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Only service writes tree layouts" ON public.tree_layouts USING (false) WITH CHECK (false);


--
-- Name: projects Own collections readable; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Own collections readable" ON public.projects FOR SELECT USING (((owner_id = auth.uid()) OR (visibility = ANY (ARRAY['unlisted'::text, 'public'::text]))));


--
-- Name: project_members Owners manage project members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Owners manage project members" ON public.project_members USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_members.project_id) AND (p.owner_id = auth.uid())))));


--
-- Name: projects Owners write projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Owners write projects" ON public.projects USING ((owner_id = auth.uid()));


--
-- Name: profiles Profiles are viewable by everyone; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Profiles are viewable by everyone" ON public.profiles FOR SELECT USING (true);


--
-- Name: project_files Project files visible to project members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project files visible to project members" ON public.project_files FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_files.project_id) AND ((p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])) OR (p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid())))))))));


--
-- Name: project_files Project files writable by editors+; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project files writable by editors+" ON public.project_files USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_files.project_id) AND ((p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid()) AND (pm.role = ANY (ARRAY['owner'::text, 'editor'::text]))))))))));


--
-- Name: project_members Project members visible to other members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project members visible to other members" ON public.project_members FOR SELECT USING (((user_id = auth.uid()) OR (EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_members.project_id) AND ((p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid()))))))))));


--
-- Name: project_species Project species readable by members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project species readable by members" ON public.project_species FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_species.project_id) AND ((p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])) OR (p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid())))))))));


--
-- Name: project_species Project species visible if project visible; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project species visible if project visible" ON public.project_species FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_species.project_id) AND ((p.owner_id = auth.uid()) OR (p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])))))));


--
-- Name: project_species Project species writable by editors+; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Project species writable by editors+" ON public.project_species USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_species.project_id) AND ((p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid()) AND (pm.role = ANY (ARRAY['owner'::text, 'editor'::text]))))))))));


--
-- Name: projects Projects readable by members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Projects readable by members" ON public.projects FOR SELECT USING (((visibility = ANY (ARRAY['public'::text, 'unlisted'::text])) OR (owner_id = auth.uid()) OR (EXISTS ( SELECT 1
   FROM public.project_members pm
  WHERE ((pm.project_id = pm.id) AND (pm.user_id = auth.uid()))))));


--
-- Name: projects Projects readable by owner or if public; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Projects readable by owner or if public" ON public.projects FOR SELECT USING (((owner_id = auth.uid()) OR (visibility = ANY (ARRAY['public'::text, 'unlisted'::text]))));


--
-- Name: projects Public collections readable by all; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Public collections readable by all" ON public.projects FOR SELECT USING ((visibility = 'public'::text));


--
-- Name: analysis_runs Runs readable if collection readable; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Runs readable if collection readable" ON public.analysis_runs FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects c
  WHERE ((c.id = analysis_runs.collection_id) AND ((c.owner_id = auth.uid()) OR (c.visibility = ANY (ARRAY['unlisted'::text, 'public'::text])))))));


--
-- Name: species Species are viewable by everyone; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Species are viewable by everyone" ON public.species FOR SELECT USING (true);


--
-- Name: targets Targets visible if project visible; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Targets visible if project visible" ON public.targets FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = targets.project_id) AND ((p.owner_id = auth.uid()) OR (p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])))))));


--
-- Name: tool_runs Tool runs readable by members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Tool runs readable by members" ON public.tool_runs FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = tool_runs.project_id) AND ((p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])) OR (p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid())))))))));


--
-- Name: tool_runs Tool runs visible to project members; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Tool runs visible to project members" ON public.tool_runs FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = tool_runs.project_id) AND ((p.owner_id = auth.uid()) OR (p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])))))));


--
-- Name: tool_runs Tool runs writable by editors+; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Tool runs writable by editors+" ON public.tool_runs USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = tool_runs.project_id) AND ((p.owner_id = auth.uid()) OR (EXISTS ( SELECT 1
           FROM public.project_members pm
          WHERE ((pm.project_id = p.id) AND (pm.user_id = auth.uid()) AND (pm.role = ANY (ARRAY['owner'::text, 'editor'::text]))))))))));


--
-- Name: tool_runs Tool runs writable by project owner; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Tool runs writable by project owner" ON public.tool_runs USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = tool_runs.project_id) AND (p.owner_id = auth.uid())))));


--
-- Name: tree_layouts Tree layouts readable by everyone; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Tree layouts readable by everyone" ON public.tree_layouts FOR SELECT USING (true);


--
-- Name: projects Users can delete their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can delete their own projects" ON public.projects FOR DELETE USING ((owner_id = auth.uid()));


--
-- Name: projects Users can insert their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can insert their own projects" ON public.projects FOR INSERT WITH CHECK ((owner_id = auth.uid()));


--
-- Name: project_species Users can modify species in their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can modify species in their own projects" ON public.project_species USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = project_species.project_id) AND (p.owner_id = auth.uid())))));


--
-- Name: workflow_steps Users can modify steps in their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can modify steps in their own projects" ON public.workflow_steps USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = workflow_steps.project_id) AND (p.owner_id = auth.uid())))));


--
-- Name: targets Users can modify targets in their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can modify targets in their own projects" ON public.targets USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = targets.project_id) AND (p.owner_id = auth.uid())))));


--
-- Name: projects Users can update their own projects; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users can update their own projects" ON public.projects FOR UPDATE USING ((owner_id = auth.uid()));


--
-- Name: project_species Users manage own collection_species; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users manage own collection_species" ON public.project_species USING ((EXISTS ( SELECT 1
   FROM public.projects c
  WHERE ((c.id = project_species.project_id) AND (c.owner_id = auth.uid())))));


--
-- Name: projects Users manage own collections; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users manage own collections" ON public.projects USING ((owner_id = auth.uid()));


--
-- Name: analysis_runs Users manage runs of own collections; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users manage runs of own collections" ON public.analysis_runs USING ((EXISTS ( SELECT 1
   FROM public.projects c
  WHERE ((c.id = analysis_runs.collection_id) AND (c.owner_id = auth.uid())))));


--
-- Name: jobs Users see own jobs or admins see all; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users see own jobs or admins see all" ON public.jobs FOR SELECT USING (((owner_id = auth.uid()) OR (EXISTS ( SELECT 1
   FROM public.profiles
  WHERE ((profiles.id = auth.uid()) AND (profiles.role = ANY (ARRAY['admin'::text, 'super_admin'::text])))))));


--
-- Name: profiles Users update own profile; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Users update own profile" ON public.profiles FOR UPDATE USING ((auth.uid() = id));


--
-- Name: workflow_steps Workflow steps visible if project visible; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY "Workflow steps visible if project visible" ON public.workflow_steps FOR SELECT USING ((EXISTS ( SELECT 1
   FROM public.projects p
  WHERE ((p.id = workflow_steps.project_id) AND ((p.owner_id = auth.uid()) OR (p.visibility = ANY (ARRAY['public'::text, 'unlisted'::text])))))));


--
-- Name: analysis_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.analysis_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: deck_species; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.deck_species ENABLE ROW LEVEL SECURITY;

--
-- Name: decks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.decks ENABLE ROW LEVEL SECURITY;

--
-- Name: jobs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.jobs ENABLE ROW LEVEL SECURITY;

--
-- Name: profiles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;

--
-- Name: project_files; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.project_files ENABLE ROW LEVEL SECURITY;

--
-- Name: project_members; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.project_members ENABLE ROW LEVEL SECURITY;

--
-- Name: project_species; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.project_species ENABLE ROW LEVEL SECURITY;

--
-- Name: projects; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.projects ENABLE ROW LEVEL SECURITY;

--
-- Name: species; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.species ENABLE ROW LEVEL SECURITY;

--
-- Name: targets; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.targets ENABLE ROW LEVEL SECURITY;

--
-- Name: tool_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tool_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: tree_layouts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tree_layouts ENABLE ROW LEVEL SECURITY;

--
-- Name: workflow_steps; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.workflow_steps ENABLE ROW LEVEL SECURITY;

--
-- PostgreSQL database dump complete
--



-- ─── Triggers on auth.users ────────────────────────────────────────────
-- Create the profile row on sign-up, and attach pending project invites.
CREATE TRIGGER on_auth_user_created AFTER INSERT ON auth.users FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
CREATE TRIGGER resolve_invites_on_signup AFTER INSERT ON auth.users FOR EACH ROW EXECUTE FUNCTION public.resolve_pending_invites();

-- restore the default search_path the dump header cleared for this session
SELECT pg_catalog.set_config('search_path', '"$user", public, extensions', false);
