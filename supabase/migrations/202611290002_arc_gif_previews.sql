alter table public.arc_media
  add column if not exists is_favorite boolean not null default false,
  add column if not exists preview_path text,
  add column if not exists preview_status text not null default 'skipped',
  add column if not exists preview_error text;

alter table public.arc_media
  drop constraint if exists arc_media_preview_status_check;
alter table public.arc_media
  add constraint arc_media_preview_status_check
  check (preview_status in ('pending','processing','ready','failed','skipped'));

update public.arc_media
set preview_status = 'pending'
where media_type in ('video','animation','video_note')
  and preview_path is null
  and preview_status = 'skipped';

create index if not exists arc_media_preview_queue_idx
  on public.arc_media(preview_status, created_at)
  where preview_status in ('pending','failed');
