-- Mercato: le finestre chiudono alle 20:00 di Roma invece che alle 19:00 (dicembre 2026, versione 1.0.3).
-- Da eseguire una volta nello SQL Editor di Supabase. Ordine rispetto al codice: indifferente. L'app legge
-- l'orario da market_windows.closes_at (RPC market_state), quindi mostra subito quello nuovo.
--
-- Cosa cambia:
-- - closes_at delle finestre ANCORA APERTE (closed_at null e scadenza futura) passa alle 20:00 di Roma dello
--   stesso giorno. Le finestre già eseguite non si toccano: il loro risultato resta com'è.
-- - Il job di pg_cron 'fanta-mercato' NON cambia: gira il martedì ogni ora dalle 17:00 alle 22:00 UTC, quindi
--   c'è sempre un run dopo le 20:00 di Roma (19:00 UTC con l'ora solare, 18:00 con l'ora legale) e prima
--   della scadenza dei cambi delle 23:59.
-- - "at time zone 'Europe/Rome'" calcola l'ora giusta anche con l'ora legale (stesso metodo di
--   sql/2026-11_mercato.sql).
--
-- Rollback (riporta alle 19:00 le finestre ancora aperte): in fondo al file.

begin;

update public.market_windows w
set closes_at = (((w.closes_at at time zone 'Europe/Rome')::date) + time '20:00') at time zone 'Europe/Rome'
where w.closed_at is null
  and w.closes_at > now();

commit;


-- =====================================================================================================
-- VERIFICA (dopo l'esecuzione)
-- =====================================================================================================
-- Atteso: tutte le finestre con closed_at vuoto chiudono alle 20:00 (chiude_roma ... 20:00:00);
-- quelle già eseguite restano alle 19:00.
--
-- select gameweek, closes_at at time zone 'Europe/Rome' as chiude_roma, first_gameweek, closed_at
-- from public.market_windows order by gameweek;


-- =====================================================================================================
-- ROLLBACK (solo se serve tornare alle 19:00)
-- =====================================================================================================
-- update public.market_windows w
-- set closes_at = (((w.closes_at at time zone 'Europe/Rome')::date) + time '19:00') at time zone 'Europe/Rome'
-- where w.closed_at is null and w.closes_at > now();
