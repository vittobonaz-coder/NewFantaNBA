-- Formazioni e punteggi di tutte le squadre in una giornata, per la schermata della sfida aperta dal
-- Calendario Lega (dicembre 2026, al posto della tab "Altre Squadre").
-- Da eseguire una volta nello SQL Editor di Supabase. L'ordine rispetto al codice non conta:
-- aggiunge solo una funzione nuova, che il codice in produzione (web su Render, app 1.0.3, cron) non usa;
-- le app nuove senza questa funzione mostrano la giornata in corso (già nello snapshot) ma non quelle passate.
--
-- Come funziona:
-- - La RPC gameweek_lineups(p_gameweek) restituisce lo stesso oggetto della parte 'lineups' dello snapshot
--   (private.snapshot_part, sql/2026-11_fase2a_snapshot_bundle.sql), ma per la giornata richiesta:
--   {"gameweek": N, "teams": [{id, name}], "rows": [righe di lineup_players], "lineups": {team_id: modulo}}.
--   Le righe usano private.lineup_row_json, come lo snapshot: l'app le trasforma con lo stesso codice.
-- - Solo la giornata in corso e quelle passate: per le giornate successive (formazioni già salvate ma con i
--   cambi ancora aperti) restituisce null, così le scelte degli avversari restano segrete fino all'inizio.
--   Con la deroga ai cambi (edit_override) la giornata in corso è anche quella modificabile: si vede, come
--   già succede nello snapshot.
-- - Nessun token: le stesse formazioni della giornata in corso arrivano già a tutti con get_snapshot.
--
-- Dimensione: 8 squadre x 15 giocatori = 120 righe, circa 30 KB.

begin;

create or replace function public.gameweek_lineups(p_gameweek integer)
returns jsonb
language plpgsql
stable
security definer
set search_path = ''
as $$
declare
    v_current integer := (private.league_context() ->> 'current_gw')::integer;
begin
    if p_gameweek is null or v_current is null or p_gameweek > v_current then
        return null;
    end if;
    return jsonb_build_object(
        'gameweek', p_gameweek,
        'teams', coalesce((
            select jsonb_agg(jsonb_build_object('id', t.id, 'name', t.name) order by t.name)
            from public.fanta_teams t
        ), '[]'::jsonb),
        'rows', coalesce((
            select jsonb_agg(private.lineup_row_json(lp) order by lp.fanta_team_id, lp.slot)
            from public.lineup_players lp
            where lp.gameweek = p_gameweek
        ), '[]'::jsonb),
        'lineups', coalesce((
            select jsonb_object_agg(x.team_id, x.lineup)
            from (select m.home_team_id as team_id, m.home_lineup as lineup
                  from public.matchups m where m.gameweek = p_gameweek and m.home_team_id is not null
                  union all
                  select m.away_team_id, m.away_lineup
                  from public.matchups m where m.gameweek = p_gameweek and m.away_team_id is not null) x
        ), '{}'::jsonb)
    );
end;
$$;

revoke all on function public.gameweek_lineups(integer) from public;
grant execute on function public.gameweek_lineups(integer) to anon, authenticated, service_role;

commit;

notify pgrst, 'reload schema';  -- PostgREST vede subito la nuova RPC


-- =====================================================================================================
-- VERIFICA (ogni query da sola: l'editor mostra solo l'ultimo risultato)
-- =====================================================================================================
-- 1. Una giornata passata (atteso: 8 squadre, 120 righe, 8 moduli, qualche decina di KB):
-- select jsonb_array_length(r -> 'teams') as squadre, jsonb_array_length(r -> 'rows') as righe,
--        (select count(*) from jsonb_object_keys(r -> 'lineups')) as moduli,
--        pg_size_pretty(length(r::text)::bigint) as dimensione
-- from public.gameweek_lineups(7) r;
-- 2. La giornata successiva a quella in corso non si vede (atteso: null):
-- select public.gameweek_lineups((private.league_context() ->> 'current_gw')::integer + 1);
-- 3. La funzione è chiamabile dalle app (atteso: true, true):
-- select has_function_privilege('anon', 'public.gameweek_lineups(integer)', 'execute') as anon,
--        has_function_privilege('authenticated', 'public.gameweek_lineups(integer)', 'execute') as authenticated;
-- 4. Controllo dei dati (facoltativo): il totale ricalcolato dalla formazione, che l'app mostra sotto il risultato
--    ("TOTAL SCORE"), coincide con il punteggio della sfida? Atteso: nessuna riga (o solo giornate vecchie da capire).
-- with tot as (
--     select lp.gameweek, lp.fanta_team_id,
--            round(sum(lp.score * case lp.role when 'STARTER' then 1 when 'SIXTH' then 1
--                                               when 'BENCH' then 0.75 else 0 end), 1) as da_formazione
--     from public.lineup_players lp where lp.score is not null group by 1, 2
-- ), sfide as (
--     select gameweek, home_team_id as team_id, round(home_score, 1) as da_sfida from public.matchups
--     union all
--     select gameweek, away_team_id, round(away_score, 1) from public.matchups
-- )
-- select s.gameweek, t.name, s.da_sfida, x.da_formazione
-- from sfide s join tot x on x.gameweek = s.gameweek and x.fanta_team_id = s.team_id
-- join public.fanta_teams t on t.id = s.team_id
-- where s.da_sfida <> x.da_formazione
-- order by 1, 2;


-- =====================================================================================================
-- ROLLBACK (solo se serve; le app nuove mostrano allora solo la giornata in corso)
-- =====================================================================================================
-- drop function if exists public.gameweek_lineups(integer);
-- notify pgrst, 'reload schema';
