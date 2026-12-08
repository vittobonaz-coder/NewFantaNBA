-- Procedura: sfida finita in parità (regola decisa il 08/12/2026).
-- Regolamento: la vittoria va alla squadra più indietro in classifica ALL'INIZIO della giornata
-- (classifica calcolata sulle giornate precedenti; a pari punti, quella con meno punti fatti).
-- La vista v_standings non assegna le parità (né vittoria né sconfitta): si corregge con una rettifica
-- manuale in public.standings_adjustments, che la vista somma a vittorie e sconfitte.
--
-- Quando: il cron, alla chiusura della giornata, scrive nel log
--   "AVVISO: GW N sfida in parità Squadra A - Squadra B 306.93: serve la rettifica manuale".
-- Da eseguire a mano nello SQL Editor, un passo alla volta (l'editor mostra solo l'ultimo risultato).
-- Sostituisci 12 con la giornata della parità in TUTTI i passi.


-- 1. Le sfide in parità della giornata (controllo: atteso almeno una riga) -----------------------------------
select m.gameweek, h.name as casa, a.name as trasferta, m.home_score, m.away_score
from public.matchups m
join public.fanta_teams h on h.id = m.home_team_id
join public.fanta_teams a on a.id = m.away_team_id
where m.gameweek = 12 and m.was_played and m.home_score = m.away_score;


-- 2. Classifica all'inizio della giornata (solo le giornate prima della 12) ------------------------------------
--    Stesse regole di v_standings: +1 per vittoria, +0.2 per miglior punteggio, rettifiche delle giornate prima.
--    La squadra più in BASSO tra le due della sfida è quella che vince.
with team_games as (
    select m.gameweek, m.home_team_id as team_id, m.home_score as score, m.away_score as opp_score
    from public.matchups m where m.gameweek < 12 and m.was_played
    union all
    select m.gameweek, m.away_team_id, m.away_score, m.home_score
    from public.matchups m where m.gameweek < 12 and m.was_played
),
best as (
    select tg.*, max(tg.score) over (partition by tg.gameweek) as gw_max from team_games tg
),
adj as (
    select fanta_team_id, sum(wins_delta) as wins_delta
    from public.standings_adjustments where gameweek < 12 group by fanta_team_id
)
select ft.name as squadra,
       count(*) filter (where b.score > b.opp_score) + coalesce(max(a.wins_delta), 0)
         + 0.2 * count(*) filter (where b.gw_max > 0 and b.score = b.gw_max) as punti,
       coalesce(sum(b.score), 0) as punti_fatti
from public.fanta_teams ft
left join best b on b.team_id = ft.id
left join adj a on a.fanta_team_id = ft.id
group by ft.id, ft.name
order by punti desc, punti_fatti desc;


-- 3. Rettifica: +1 vittoria a chi era più indietro, +1 sconfitta all'altra -------------------------------------
--    Sostituisci i nomi delle squadre (come in fanta_teams.name).
insert into public.standings_adjustments (fanta_team_id, gameweek, wins_delta, losses_delta, reason)
select id, 12, 1, 0, 'Parità GW 12: vince chi era più indietro in classifica'
from public.fanta_teams where name = 'SQUADRA PIÙ INDIETRO'
union all
select id, 12, 0, 1, 'Parità GW 12: vince chi era più indietro in classifica'
from public.fanta_teams where name = 'SQUADRA PIÙ AVANTI';


-- 4. Verifica: le due righe inserite e la classifica aggiornata -------------------------------------------------
-- select ft.name, sa.gameweek, sa.wins_delta, sa.losses_delta, sa.reason, sa.created_at
-- from public.standings_adjustments sa join public.fanta_teams ft on ft.id = sa.fanta_team_id
-- order by sa.created_at desc;
-- select team_name, wins, losses, standing_points from public.v_standings;


-- 5. Le app vedono la classifica nuova: rigenera lo snapshot (sql/2026-11_fase2a_snapshot_bundle.sql) -------
select public.refresh_snapshot();


-- ROLLBACK (rettifica sbagliata): cancella le righe della giornata
-- delete from public.standings_adjustments where gameweek = 12 and reason like 'Parità GW 12%';
