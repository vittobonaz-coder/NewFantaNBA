-- Tabella Giocatori: statistiche stagionali di tutti i giocatori NBA (dicembre 2026).
-- Da eseguire una volta nello SQL Editor di Supabase, PRIMA del nuovo cron e di carica_statistiche.py.
-- Compatibile con il codice in produzione: aggiunge solo colonne facoltative, una tabella e funzioni nuove.
--
-- Come funziona:
-- - public.player_stats (finora vuota) riceve dal cron una riga per giocatore e partita GIOCATA (niente DNP),
--   con la squadra NBA della partita (team) e il fanta-punteggio della partita (fpts), calcolato in Python con
--   le stesse regole dei punteggi della lega (statistiche.py -> Player.calculate_score).
-- - private.players_table_data calcola dalla tabella medie, totali, forma, range e FPTS/GW di ogni giocatore.
-- - public.players_table (una sola riga) conserva il risultato con la sua versione (md5): il cron lo rigenera
--   una volta al giorno (RPC refresh_players_table), le app lo leggono con la RPC players_table(p_version) e lo
--   riscaricano solo se la versione è cambiata. Fuori dallo snapshot dell'accesso di proposito: le app
--   1.0.1 non conoscono questa parte e la riceverebbero a ogni accesso senza usarla.
--
-- Colonne della tabella (per giocatore):
--   gp            partite giocate (totale)
--   min ... pm    medie per partita: minuti, punti, rimbalzi, assist, rubate, stoppate, perse, tiri (FGM/FGA,
--                 3PM/3PA, FTM/FTA), plus/minus
--   dd2, td3      partite con almeno 2 / almeno 3 statistiche a doppia cifra tra PTS, REB, AST, STL, BLK (totali)
--   fpts          media del fanta-punteggio per partita giocata
--   fpts_gw       media per giornata del punteggio valido a fine giornata (la prestazione migliore della
--                 giornata, come nel calcolo della lega); le giornate senza partite giocate non contano
--   low, high     fanta-punteggio peggiore e migliore in una partita (colonna RANGE dell'app)
--   form          media del fanta-punteggio nelle partite degli ultimi 14 giorni (fino all'ultima data con
--                 tabellini); null se non ha giocato in quel periodo
--   team          squadra dell'ultima partita giocata (segue gli scambi), altrimenti nba_players.nba_team

begin;

-- 1. player_stats: squadra della partita e fanta-punteggio
alter table public.player_stats
    add column if not exists team text,
    add column if not exists fpts numeric(7, 2);

-- 2. Tabella calcolata: una sola riga (id = true)
create table if not exists public.players_table (
    id boolean primary key default true check (id),
    version text not null,                  -- md5 di data: cambia solo se i dati cambiano
    data jsonb not null,                    -- {last_date, players: [...]}
    updated_at timestamptz not null default now()
);
alter table public.players_table enable row level security;
revoke all on public.players_table from public, anon, authenticated;

-- 3. Calcolo
create or replace function private.players_table_data()
returns jsonb
language sql
stable
security definer
set search_path = ''
as $$
    with s as (
        select ps.*, g.gameweek,
               ((ps.pts >= 10)::int + (ps.reb >= 10)::int + (ps.ast >= 10)::int
                + (ps.stl >= 10)::int + (ps.blk >= 10)::int) as doubles
        from public.player_stats ps
        left join public.nba_games g on g.game_id = ps.game_id
    ),
    last_day as (
        select max(ps.game_date) as d from public.player_stats ps
    ),
    agg as (
        select s.player_id,
               count(*) as gp,
               avg(s.min) as min, avg(s.pts) as pts, avg(s.reb) as reb, avg(s.ast) as ast,
               avg(s.stl) as stl, avg(s.blk) as blk, avg(s.tov) as tov,
               avg(s.fgm) as fgm, avg(s.fga) as fga, avg(s.fg3m) as fg3m, avg(s.fg3a) as fg3a,
               avg(s.ftm) as ftm, avg(s.fta) as fta, avg(s.plus_minus) as pm,
               count(*) filter (where s.doubles >= 2) as dd2,
               count(*) filter (where s.doubles >= 3) as td3,
               avg(s.fpts) as fpts, min(s.fpts) as low, max(s.fpts) as high,
               avg(s.fpts) filter (where s.game_date > (select d from last_day) - 14) as form,
               (array_agg(s.team order by s.game_date desc, s.game_id desc))[1] as last_team
        from s
        group by s.player_id
    ),
    per_gw as (
        -- Punteggio valido a fine giornata: la migliore partita giocata della giornata
        select x.player_id, avg(x.best) as fpts_gw
        from (select s.player_id, s.gameweek, max(s.fpts) as best
              from s where s.gameweek is not null
              group by s.player_id, s.gameweek) x
        group by x.player_id
    )
    select jsonb_build_object(
        'last_date', (select d from last_day),
        'players', coalesce(jsonb_agg(jsonb_build_object(
            'id', p.id, 'name', p.full_name, 'pos', p.position,
            'team', coalesce(a.last_team, p.nba_team),
            'gp', coalesce(a.gp, 0),
            'min', round(a.min, 1), 'pts', round(a.pts, 1), 'reb', round(a.reb, 1), 'ast', round(a.ast, 1),
            'stl', round(a.stl, 1), 'blk', round(a.blk, 1), 'tov', round(a.tov, 1),
            'fgm', round(a.fgm, 1), 'fga', round(a.fga, 1), 'fg3m', round(a.fg3m, 1), 'fg3a', round(a.fg3a, 1),
            'ftm', round(a.ftm, 1), 'fta', round(a.fta, 1), 'pm', round(a.pm, 1),
            'dd2', coalesce(a.dd2, 0), 'td3', coalesce(a.td3, 0),
            'fpts', round(a.fpts, 2), 'fpts_gw', round(g.fpts_gw, 2),
            'low', a.low, 'high', a.high, 'form', round(a.form, 2)
        ) order by p.id), '[]'::jsonb)
    )
    from public.nba_players p
    left join agg a on a.player_id = p.id
    left join per_gw g on g.player_id = p.id;
$$;

-- 4. Rigenerazione (cron): scrive solo se i dati sono cambiati. Restituisce la versione.
create or replace function private.refresh_players_table()
returns text
language plpgsql
security definer
set search_path = ''
as $$
declare
    v_data jsonb := private.players_table_data();
    v_version text := md5(v_data::text);
begin
    insert into public.players_table (id, version, data) values (true, v_version, v_data)
    on conflict (id) do update
        set data = excluded.data, version = excluded.version, updated_at = now()
        where public.players_table.version is distinct from excluded.version;
    return v_version;
end;
$$;

create or replace function public.refresh_players_table()
returns text
language sql
security definer
set search_path = ''
as $$
    select private.refresh_players_table();
$$;

-- 5. Lettura per l'app: {version} se l'app ha già questa versione, altrimenti {version, data, updated_at}.
--    null se la tabella non è ancora stata calcolata. Dati pubblici (statistiche NBA): niente token.
create or replace function public.players_table(p_version text default null)
returns jsonb
language sql
stable
security definer
set search_path = ''
as $$
    select case when t.version is not distinct from p_version
                then jsonb_build_object('version', t.version)
                else jsonb_build_object('version', t.version, 'data', t.data, 'updated_at', t.updated_at)
           end
    from public.players_table t;
$$;

-- 6. Permessi
revoke all on function public.refresh_players_table() from public;
revoke all on function public.players_table(text) from public;
grant execute on function public.refresh_players_table() to service_role;
grant execute on function public.players_table(text) to anon, authenticated, service_role;

-- 7. Primo calcolo (con player_stats vuota: tutti i giocatori con gp = 0)
select private.refresh_players_table();

commit;

notify pgrst, 'reload schema';  -- PostgREST vede subito le nuove RPC


-- =====================================================================================================
-- VERIFICA (dopo carica_statistiche.py; ogni query da sola, l'editor mostra solo l'ultimo risultato)
-- =====================================================================================================
-- 1. Righe e date caricate (atteso: migliaia di righe, dal 2026-10-20 a ieri):
-- select count(*) as righe, min(game_date) as dal, max(game_date) as al, count(*) filter (where fpts is null) as senza_fpts
-- from public.player_stats;
-- 2. I 10 migliori per FPTS con almeno 5 partite:
-- select x ->> 'name' as nome, x ->> 'team' as squadra, (x ->> 'gp')::int as gp, x ->> 'fpts' as fpts,
--        x ->> 'fpts_gw' as fpts_gw, x ->> 'low' as low, x ->> 'high' as high, x ->> 'form' as forma
-- from public.players_table t, jsonb_array_elements(t.data -> 'players') x
-- where (x ->> 'gp')::int >= 5 order by (x ->> 'fpts')::numeric desc limit 10;
-- 3. Dimensione della risposta (atteso: qualche centinaio di KB prima della compressione):
-- select pg_size_pretty(length(data::text)::bigint) as dimensione, version, updated_at from public.players_table;


-- =====================================================================================================
-- ROLLBACK
-- =====================================================================================================
-- drop function if exists public.players_table(text), public.refresh_players_table(),
--     private.refresh_players_table(), private.players_table_data();
-- drop table if exists public.players_table;
-- alter table public.player_stats drop column if exists fpts, drop column if exists team;
