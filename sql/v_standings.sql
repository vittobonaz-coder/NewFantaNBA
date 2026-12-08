-- Classifica del campionato: definizione IN PRODUZIONE (letta il 08/12/2026 con
-- select pg_get_viewdef('public.v_standings', true);). Riferimento, non da rieseguire se non serve.
--
-- Punti classifica = vittorie + 0.2 per ogni giornata chiusa col miglior punteggio
-- (a pari miglior punteggio il bonus va a tutte le squadre a pari merito).
-- Vittorie e sconfitte includono le rettifiche manuali di public.standings_adjustments
-- (es. la sfida in parità, che la vista non assegna: vedi sql/procedura_parita.sql).
-- La vista gira con i permessi del proprietario: legge standings_adjustments anche se ha RLS senza policy.

create or replace view public.v_standings as
with team_games as (
  -- Una riga per squadra per matchup, dal punto di vista della squadra
  select m.id, m.gameweek, m.was_played,
         m.home_team_id as team_id, m.home_score as score, m.away_score as opp_score
  from public.matchups m
  union all
  select m.id, m.gameweek, m.was_played,
         m.away_team_id, m.away_score, m.home_score
  from public.matchups m
),
team_games_best as (
  select tg.id, tg.gameweek, tg.was_played, tg.team_id, tg.score, tg.opp_score,
         max(tg.score) over (partition by tg.gameweek) as gw_max_score
  from team_games tg
),
team_totals as (
  select
    ft.id as fanta_team_id,
    ft.name as team_name,
    count(g.id) filter (where g.was_played = true) as played,
    count(g.id) filter (where g.score > g.opp_score) as wins,
    count(g.id) filter (where g.score < g.opp_score) as losses,   -- parità: né vittoria né sconfitta
    coalesce(sum(g.score), 0.00) as total_score,
    coalesce(sum(g.opp_score), 0.00) as total_points_against,
    -- gw_max_score > 0 esclude le giornate non ancora iniziate (tutti a 0 = tutti "migliori")
    count(g.id) filter (where g.gw_max_score > 0::numeric and g.score = g.gw_max_score) as best_scores
  from public.fanta_teams ft
  left join team_games_best g on g.team_id = ft.id
  group by ft.id, ft.name
),
adj as (
  -- Rettifiche manuali (vittorie e sconfitte in più o in meno)
  select sa.fanta_team_id,
         sum(sa.wins_delta) as wins_delta,
         sum(sa.losses_delta) as losses_delta
  from public.standings_adjustments sa
  group by sa.fanta_team_id
)
select
  tt.fanta_team_id,
  tt.team_name,
  tt.played,
  tt.wins + coalesce(a.wins_delta, 0::bigint) as wins,
  tt.losses + coalesce(a.losses_delta, 0::bigint) as losses,
  tt.total_score,
  tt.total_points_against,
  tt.best_scores,
  (tt.wins + coalesce(a.wins_delta, 0::bigint))::numeric + 0.2 * tt.best_scores::numeric as standing_points
from team_totals tt
left join adj a on a.fanta_team_id = tt.fanta_team_id
order by standing_points desc, tt.total_score desc;
