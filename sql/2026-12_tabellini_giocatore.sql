-- Tabellini di un giocatore: le statistiche di ogni partita della stagione (dicembre 2026, schermata Tabellini).
-- Da eseguire una volta nello SQL Editor di Supabase. L'ordine rispetto al codice non conta:
-- aggiunge solo una funzione nuova, che il codice in produzione (web su Render, app, cron) non usa;
-- le app nuove senza questa funzione mostrano "Tabellini non disponibili".
--
-- Come funziona:
-- - public.player_stats (chiusa alle app con RLS) ha una riga per giocatore e partita GIOCATA, collegata a
--   nba_games con game_id (giornata, data, squadre, risultato), come in game_scores.
-- - Partite non giocate (DNP): le partite finite della sua squadra senza una riga in player_stats.
--   La squadra di ogni periodo viene dalle partite giocate (player_stats.team, o la prima sigla di matchup
--   per le righe vecchie senza team): ogni cambio di squadra apre un periodo nuovo, e la vecchia squadra vale
--   fino alla prima partita giocata con la nuova. Il primo periodo parte dall'inizio della stagione; chi non
--   ha mai giocato usa la squadra attuale (nba_players.nba_team).
--   Limiti: un giocatore arrivato a stagione iniziata ha DNP anche nelle partite di prima del suo arrivo;
--   le partite tra uno scambio e la prima giocata con la nuova squadra restano alla vecchia.
-- - Data italiana: dall'orario d'inizio a Roma; senza orario, data NBA + 1 giorno (come game_scores).
-- - fpts: punteggio fanta grezzo con i pesi attuali (ricalcolato su tutta la stagione: nelle giornate 1-7 può
--   differire dal punteggio usato allora per la classifica).
-- - Dati pubblici (statistiche NBA): niente token, come game_scores e players_table.
--
-- Risposta: {"player_id": 203999, "games": [{"gw": 7, "date": "2026-12-03", "team": "DEN", "home": true,
--            "opp": "LAL", "own": 120, "opp_score": 111, "dnp": false, "min": 36, "pts": 31, ..., "fpts": 61.2},
--            {"gw": 7, "date": "2026-12-05", ..., "dnp": true}, ...]}   in ordine cronologico;
--           le chiavi nulle mancano (es. statistiche di un DNP).

begin;

create or replace function public.player_games(p_player_id integer)
returns jsonb
language sql
stable
security definer
set search_path = ''
as $$
    with played as (
        select ps.*, coalesce(ps.team, split_part(ps.matchup, ' ', 1)) as own_team,
               g.gameweek, g.nba_date, g.start_time, g.home_team, g.away_team, g.home_score, g.away_score
        from public.player_stats ps
        join public.nba_games g on g.game_id = ps.game_id
        where ps.player_id = p_player_id
    ),
    changes as (  -- Partite giocate in cui cambia la squadra rispetto alla precedente
        select own_team, nba_date,
               own_team is distinct from lag(own_team) over (order by nba_date, game_id) as is_change
        from played
        where own_team is not null and own_team <> ''
    ),
    periods as (
        select own_team as team,
               case when row_number() over (order by nba_date) = 1 then null else nba_date end as from_date,
               lead(nba_date) over (order by nba_date) as to_date  -- esclusa
        from changes
        where is_change
        union all
        select p.nba_team, null, null  -- Mai sceso in campo: squadra attuale, tutta la stagione
        from public.nba_players p
        where p.id = p_player_id and not exists (select 1 from changes)
    ),
    dnp as (
        select g.*, p.team as own_team
        from public.nba_games g
        join periods p on p.team in (g.home_team, g.away_team)
                      and (p.from_date is null or g.nba_date >= p.from_date)
                      and (p.to_date is null or g.nba_date < p.to_date)
        where g.status = 'final'
          and not exists (select 1 from played x where x.game_id = g.game_id)
    ),
    games as (
        select x.game_id, x.start_time, x.nba_date, x.gameweek, x.own_team, x.home_team, x.away_team,
               x.home_score, x.away_score, false as dnp,
               x.min, x.pts, x.reb, x.oreb, x.dreb, x.ast, x.stl, x.blk, x.tov, x.pf,
               x.fgm, x.fga, x.fg3m, x.fg3a, x.ftm, x.fta, x.plus_minus, x.fpts
        from played x
        union all
        select d.game_id, d.start_time, d.nba_date, d.gameweek, d.own_team, d.home_team, d.away_team,
               d.home_score, d.away_score, true,
               null, null, null, null, null, null, null, null, null, null,
               null, null, null, null, null, null, null, null
        from dnp d
    )
    select jsonb_build_object(
        'player_id', p_player_id,
        'games', coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
            'gw', g.gameweek,
            'date', coalesce((g.start_time at time zone 'Europe/Rome')::date, g.nba_date + 1),
            'team', g.own_team,
            'home', g.own_team = g.home_team,
            'opp', case when g.own_team = g.home_team then g.away_team else g.home_team end,
            'own', case when g.own_team = g.home_team then g.home_score else g.away_score end,
            'opp_score', case when g.own_team = g.home_team then g.away_score else g.home_score end,
            'dnp', g.dnp,
            'min', g.min, 'pts', g.pts, 'reb', g.reb, 'oreb', g.oreb, 'dreb', g.dreb, 'ast', g.ast,
            'stl', g.stl, 'blk', g.blk, 'tov', g.tov, 'pf', g.pf,
            'fgm', g.fgm, 'fga', g.fga, 'fg3m', g.fg3m, 'fg3a', g.fg3a, 'ftm', g.ftm, 'fta', g.fta,
            'pm', g.plus_minus, 'fpts', g.fpts
        )) order by g.nba_date, g.start_time, g.game_id), '[]'::jsonb)
    )
    from games g;
$$;

revoke all on function public.player_games(integer) from public;
grant execute on function public.player_games(integer) to anon, authenticated, service_role;

commit;

notify pgrst, 'reload schema';  -- PostgREST vede subito la nuova RPC


-- =====================================================================================================
-- VERIFICA (ogni query da sola: l'editor mostra solo l'ultimo risultato)
-- =====================================================================================================
-- 1. Partite, giocate e DNP di un giocatore e dimensione della risposta (sostituisci l'ID NBA; atteso: una
--    trentina di partite in tutto, pochi KB):
-- select jsonb_array_length(r -> 'games') as partite,
--        (select count(*) from jsonb_array_elements(r -> 'games') e where (e ->> 'dnp')::boolean) as dnp,
--        pg_size_pretty(length(r::text)::bigint) as dimensione
-- from public.player_games(203999) r;
-- 2. Le partite una per riga, per controllarle a occhio:
-- select e ->> 'gw' as giornata, e ->> 'date' as data, e ->> 'team' as squadra, e ->> 'opp' as avversario,
--        e ->> 'dnp' as dnp, e ->> 'min' as minuti, e ->> 'pts' as punti, e ->> 'fpts' as fpts
-- from jsonb_array_elements((public.player_games(203999)) -> 'games') e;
-- 3. Un giocatore scambiato in stagione (più squadre in player_stats): le partite devono seguire le squadre.
-- select player_id, array_agg(distinct team) from public.player_stats group by player_id
-- having count(distinct team) > 1;
-- 4. La funzione è chiamabile dalle app (atteso: true, true):
-- select has_function_privilege('anon', 'public.player_games(integer)', 'execute') as anon,
--        has_function_privilege('authenticated', 'public.player_games(integer)', 'execute') as authenticated;


-- =====================================================================================================
-- ROLLBACK (solo se serve; le app mostrano allora "Tabellini non disponibili")
-- =====================================================================================================
-- drop function if exists public.player_games(integer);
-- notify pgrst, 'reload schema';
