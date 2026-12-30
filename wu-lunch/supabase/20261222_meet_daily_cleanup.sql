-- Meet to eat: tägliches Aufräumen, unabhängig von neuen Anmeldungen.
--
-- !!! NICHT automatisch angewendet: im Supabase-SQL-Editor ausführen. Kann gefahrlos wiederholt werden. !!!
--
-- Warum: Die Datenschutzerklärung sagt, Anmeldungen und technische Kennungen werden spätestens 30 Tage nach dem
-- Termin gelöscht. Bisher löscht nur ein Trigger bei jeder NEUEN Anmeldung (meet-preview-ohne-email.sql). Meldet
-- sich länger niemand an, etwa in den Ferien, bliebe alles liegen. Dieser Zeitplan hält die Zusage ein.
-- Die Fristen liegen bewusst einen Tag darunter, damit nie mehr als 30 Tage daraus werden.

create extension if not exists pg_cron;

select cron.schedule('meet-to-eat-aufraeumen', '20 2 * * *', $job$
  delete from public.meet_preview_registrations
    where meeting_date < (now() at time zone 'Europe/Vienna')::date - 29;
  delete from auth.users u
    where u.is_anonymous and u.created_at < now() - interval '29 days'
      and not exists (select 1 from public.meet_preview_registrations r where r.user_id = u.id);
$job$);

-- Kontrolle (nur lesen): Zeitplan vorhanden, nichts Überfälliges mehr nach dem ersten Lauf.
-- select jobname, schedule, active from cron.job;
-- select count(*) from public.meet_preview_registrations
--   where meeting_date < (now() at time zone 'Europe/Vienna')::date - 30;
