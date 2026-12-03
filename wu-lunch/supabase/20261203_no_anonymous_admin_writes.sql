-- WU Food: zweite Schutzschicht für alle Admin-Schreibrechte (Sicherheits-Audit 2026-12, T1-F2/T3-F2).
--
-- !!! NICHT automatisch angewendet: MUSS MANUELL im Supabase-SQL-Editor ausgeführt werden. !!!
-- Kann gefahrlos wiederholt werden. Tabellen, die es im Projekt nicht gibt, werden mit einem Hinweis übersprungen.
--
-- Hintergrund: Meet to eat meldet Besucher mit anonymen Supabase-Konten an („Anonymous sign-ins“). Auch diese Konten
-- haben die Rolle authenticated. Alle Admin-Schreibrechte hängen bisher allein an private.is_lunch_admin(), deren
-- Definition nicht im Repo liegt. Die folgenden RESTRICTIVE-Policies verbieten anonymen Konten zusätzlich jeden
-- Schreibzugriff auf die Admin-Tabellen und den Logo-Bucket – auch falls is_lunch_admin() einmal zu weit gefasst wäre.
--
-- Für alle anderen ändert sich nichts: Lesen bleibt, wie es ist; der Admin (normales Konto) schreibt weiter über die
-- bestehenden Policies; der Übersetzungsjob nutzt service_role und ist von RLS nicht betroffen. Meet-to-eat-
-- Anmeldungen (public.meet_preview_registrations) sind bewusst NICHT in der Liste und funktionieren weiter.
--
-- Test danach: im Admin einen Menütag, eine Übersetzung und ein Logo speichern (muss klappen); in einem privaten
-- Fenster bei Meet to eat anmelden und wieder abmelden (muss klappen).

do $$
declare
  t text;
  not_anonymous constant text := 'coalesce(((select auth.jwt()) ->> ''is_anonymous'')::boolean, false) = false';
begin
  foreach t in array array['restaurant_overrides', 'menu_day_overrides', 'lunch_announcement', 'lunch_settings',
                           'lunch_ui_texts', 'lunch_translations', 'menu_history', 'admin_users'] loop
    if to_regclass('public.' || t) is null then
      raise notice 'public.% gibt es nicht – übersprungen', t;
      continue;
    end if;
    execute format('drop policy if exists "no anonymous insert" on public.%I', t);
    execute format('create policy "no anonymous insert" on public.%I as restrictive for insert to authenticated with check (%s)', t, not_anonymous);
    execute format('drop policy if exists "no anonymous update" on public.%I', t);
    execute format('create policy "no anonymous update" on public.%I as restrictive for update to authenticated using (%s) with check (%s)', t, not_anonymous, not_anonymous);
    execute format('drop policy if exists "no anonymous delete" on public.%I', t);
    execute format('create policy "no anonymous delete" on public.%I as restrictive for delete to authenticated using (%s)', t, not_anonymous);
  end loop;
end $$;

-- Logo-Bucket: gilt nur für lunch-logos; andere Buckets bleiben unberührt.
drop policy if exists "no anonymous lunch logo insert" on storage.objects;
create policy "no anonymous lunch logo insert" on storage.objects as restrictive for insert to authenticated
  with check (bucket_id <> 'lunch-logos' or coalesce(((select auth.jwt()) ->> 'is_anonymous')::boolean, false) = false);
drop policy if exists "no anonymous lunch logo update" on storage.objects;
create policy "no anonymous lunch logo update" on storage.objects as restrictive for update to authenticated
  using (bucket_id <> 'lunch-logos' or coalesce(((select auth.jwt()) ->> 'is_anonymous')::boolean, false) = false)
  with check (bucket_id <> 'lunch-logos' or coalesce(((select auth.jwt()) ->> 'is_anonymous')::boolean, false) = false);
drop policy if exists "no anonymous lunch logo delete" on storage.objects;
create policy "no anonymous lunch logo delete" on storage.objects as restrictive for delete to authenticated
  using (bucket_id <> 'lunch-logos' or coalesce(((select auth.jwt()) ->> 'is_anonymous')::boolean, false) = false);
