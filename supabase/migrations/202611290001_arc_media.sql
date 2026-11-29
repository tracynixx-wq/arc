create extension if not exists pgcrypto;

create table if not exists public.arc_media (
  id uuid primary key default gen_random_uuid(),
  owner_telegram_id bigint not null,
  storage_path text not null unique,
  media_type text not null check (media_type in ('photo','video','animation','document','audio','voice','video_note')),
  mime_type text,
  file_name text,
  file_size bigint,
  caption text,
  telegram_file_id text not null,
  telegram_message_id bigint not null,
  telegram_chat_id bigint not null,
  media_group_id text,
  created_at timestamptz not null default now()
);
create index if not exists arc_media_owner_created_idx on public.arc_media(owner_telegram_id, created_at desc);
create index if not exists arc_media_group_idx on public.arc_media(media_group_id);
alter table public.arc_media enable row level security;
-- Access is performed only by the server using the service-role key. No client policies are created.
\ninsert into storage.buckets (id, name, public, file_size_limit)\nvalues ('arc-media', 'arc-media', false, 20971520)\non conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit;\n
insert into storage.buckets (id, name, public, file_size_limit)
values ('arc-media', 'arc-media', false, 20971520)
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit;
