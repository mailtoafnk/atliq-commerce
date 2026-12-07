-- Ask AtliQ: a limited database login for the app (run once in Supabase -> SQL Editor).
-- The app (and the public demo) connects as ask_reader, never as the admin user "postgres".
-- ask_reader can: read gold.* and the handbook, and add feedback rows. Nothing else.
-- Before running: replace CHANGE_ME below with a new strong password, IN THE SQL EDITOR ONLY.
-- Never save the real password in this file.

-- 1) Feedback table (created here once, so the app itself never needs CREATE rights)
create schema if not exists rag;
create table if not exists rag.feedback (
    id          bigserial primary key,
    created_at  timestamptz not null default now(),
    session_id  text,
    question    text not null,
    answer      text not null,
    sql         jsonb,
    rating      smallint not null check (rating in (0, 1))   -- 1 = thumbs up, 0 = thumbs down
);

-- 2) The login
do $$
begin
    if not exists (select from pg_roles where rolname = 'ask_reader') then
        create role ask_reader login password 'CHANGE_ME';
    end if;
end $$;

-- 3) What it may do
grant usage on schema gold, rag to ask_reader;
grant select on all tables in schema gold to ask_reader;
grant select on rag.handbook_notes to ask_reader;
grant insert on rag.feedback to ask_reader;
grant usage on sequence rag.feedback_id_seq to ask_reader;

-- pgvector lives in the "extensions" schema on Supabase: let the login find the vector type
do $$
begin
    if exists (select from pg_namespace where nspname = 'extensions') then
        execute 'grant usage on schema extensions to ask_reader';
    end if;
end $$;
alter role ask_reader set search_path = "$user", public, extensions;
alter role ask_reader set statement_timeout = '15s';

-- 4) Row Level Security: if it is on for a table, allow this login (read gold/handbook, insert feedback)
do $$
declare t record;
begin
    for t in select schemaname, tablename from pg_tables
             where schemaname = 'gold' or (schemaname = 'rag' and tablename = 'handbook_notes')
    loop
        execute format('drop policy if exists ask_reader_read on %I.%I', t.schemaname, t.tablename);
        execute format('create policy ask_reader_read on %I.%I for select to ask_reader using (true)',
                       t.schemaname, t.tablename);
    end loop;
    drop policy if exists ask_reader_insert on rag.feedback;
    create policy ask_reader_insert on rag.feedback for insert to ask_reader with check (true);
end $$;

-- 5) Check: should list gold tables + rag.handbook_notes (SELECT) and rag.feedback (INSERT)
select table_schema, table_name, privilege_type
  from information_schema.role_table_grants
 where grantee = 'ask_reader'
 order by 1, 2, 3;
