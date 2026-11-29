alter table public.arc_media
  add column if not exists is_favorite boolean not null default false;

create index if not exists arc_media_owner_favorites_idx
  on public.arc_media(owner_telegram_id, is_favorite, created_at desc);
