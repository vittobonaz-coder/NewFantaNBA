-- Fase 6, A5: app per Mac (novembre 2026, docs/fase6_piano.md). Aggiunge la piattaforma "macos" alla
-- configurazione degli aggiornamenti (tabella app_release, sql/2026-11_fase5_app_release.sql).
-- Da eseguire una volta nello SQL Editor di Supabase. Ordine rispetto al codice: indifferente (consigliato prima
-- di pubblicare la prima release con l'app Mac): finché la riga manca, l'app Mac salta il controllo.
--
-- SOLO AGGIUNTE: il vincolo sulla colonna platform accetta anche 'macos'; nuova riga con la stessa ultima versione
-- della riga windows (aggiornato il 12/12: la release 1.0.3, già pubblicata, contiene Bonkest-macOS.zip, quindi chi
-- ha la prova rc.11 vede subito "Disponibile la versione 1.0.3"), versione minima 0.0.0 (nessun blocco).
-- Le righe android e windows non cambiano.

begin;

alter table public.app_release drop constraint if exists app_release_platform_check;
alter table public.app_release add constraint app_release_platform_check
    check (platform in ('android', 'windows', 'macos'));

insert into public.app_release (platform, latest_version, min_version, url)
select 'macos', coalesce((select r.latest_version from public.app_release r where r.platform = 'windows'), '0.0.0'),
       '0.0.0', 'https://github.com/vittobonaz-coder/NewFantaNBA/releases/latest/download/Bonkest-macOS.zip'
on conflict (platform) do nothing;

commit;


-- =====================================================================================================
-- VERIFICHE (dopo l'esecuzione)
-- =====================================================================================================
--
-- 1. Tre righe: android, macos, windows
-- select platform, latest_version, min_version, url from public.app_release order by platform;
--
-- 2. Quello che riceve l'app Mac (atteso: jsonb con latest_version uguale a quella di windows, es. 1.0.3)
-- select public.app_release('macos');
--
-- Dalle prossime release, come per le altre piattaforme (vale per tutte e tre le righe):
-- update public.app_release set latest_version = 'X.Y.Z', updated_at = now();


-- =====================================================================================================
-- ROLLBACK
-- =====================================================================================================
--
-- begin;
-- delete from public.app_release where platform = 'macos';
-- alter table public.app_release drop constraint if exists app_release_platform_check;
-- alter table public.app_release add constraint app_release_platform_check
--     check (platform in ('android', 'windows'));
-- commit;
