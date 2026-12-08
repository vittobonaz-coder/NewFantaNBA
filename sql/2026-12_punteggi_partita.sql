-- Punteggio fanta di ogni partita nel dettaglio del giocatore (dicembre 2026, app 1.0.3).
-- Da eseguire una volta nello SQL Editor di Supabase. L'ordine rispetto al codice non conta:
-- aggiunge solo una funzione nuova, che il codice in produzione (web su Render, app 1.0.1, cron) non usa;
-- le app nuove senza questa funzione mostrano il dettaglio senza punteggi.
--
-- Come funziona:
-- - public.player_stats (chiusa alle app con RLS) ha una riga per giocatore e partita GIOCATA, con il
--   fanta-punteggio grezzo della partita (fpts, senza moltiplicatore di ruolo), scritta dal cron del mattino.
-- - La RPC game_scores(p_gameweek) restituisce, per i giocatori nelle formazioni della giornata, il
--   punteggio di ogni partita giocata nella giornata. La partita si collega a nba_games con game_id
--   (come in private.players_table_data) e si identifica nell'app con data italiana, casa e trasferta,
--   le stesse chiavi del calendario in cache (league_cache.build_calendar).
-- - Data italiana: dall'orario d'inizio a Roma; senza orario, data NBA + 1 giorno (TimeManager).
-- - Dati pubblici (statistiche NBA): niente token, come players_table.
--
-- Risposta: {"<id NBA>": [["2026-12-09", "ATL", "BOS", 23.5], ...], ...}
--           (data italiana, squadra di casa, squadra in trasferta, fpts); {} se non ci sono partite giocate.

begin;

create or replace function public.game_scores(p_gameweek integer)
returns jsonb
language sql
stable
security definer
set search_path = ''
as $$
    select coalesce(jsonb_object_agg(x.player_id::text, x.games), '{}'::jsonb)
    from (
        select ps.player_id,
               jsonb_agg(jsonb_build_array(
                   coalesce((g.start_time at time zone 'Europe/Rome')::date, g.nba_date + 1),
                   g.home_team, g.away_team, ps.fpts
               ) order by g.start_time, g.game_id) as games
        from public.player_stats ps
        join public.nba_games g on g.game_id = ps.game_id
        where g.gameweek = p_gameweek
          and ps.fpts is not null
          and ps.player_id in (select lp.nba_player_id from public.lineup_players lp
                               where lp.gameweek = p_gameweek)
        group by ps.player_id
    ) x;
$$;

revoke all on function public.game_scores(integer) from public;
grant execute on function public.game_scores(integer) to anon, authenticated, service_role;

commit;

notify pgrst, 'reload schema';  -- PostgREST vede subito la nuova RPC


-- =====================================================================================================
-- VERIFICA (ogni query da sola: l'editor mostra solo l'ultimo risultato)
-- =====================================================================================================
-- 1. Giocatori con punteggi nella giornata 7 e dimensione della risposta (atteso: un centinaio di giocatori,
--    qualche KB):
-- select (select count(*) from jsonb_object_keys(r)) as giocatori, pg_size_pretty(length(r::text)::bigint) as dimensione
-- from public.game_scores(7) r;
-- 2. Le partite di un giocatore (sostituisci l'ID NBA):
-- select public.game_scores(7) -> '1628983' as partite;
-- 3. La funzione è chiamabile dalle app (atteso: true, true):
-- select has_function_privilege('anon', 'public.game_scores(integer)', 'execute') as anon,
--        has_function_privilege('authenticated', 'public.game_scores(integer)', 'execute') as authenticated;


-- =====================================================================================================
-- ROLLBACK (solo se serve; le app 1.0.3 mostrano allora il dettaglio senza punteggi)
-- =====================================================================================================
-- drop function if exists public.game_scores(integer);
-- notify pgrst, 'reload schema';
