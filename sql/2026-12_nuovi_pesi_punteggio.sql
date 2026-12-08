-- Nuovi pesi del fanta-punteggio (decisi l'08/12/2026): rubata +2 (era +2.5), stoppata +2 (era +2.5),
-- palla persa -2 (era -1.5). Nei punteggi della lega valgono dalla giornata 8 (data NBA 2026-12-08):
-- le giornate 1-7 restano come sono (fanta_obj.weights_for sceglie i pesi in base alla data della partita).
--
-- Questa migrazione ricalcola invece TUTTO lo storico di public.player_stats.fpts con i pesi nuovi, così la
-- tabella Giocatori (medie, forma, range, FPTS/GW) e il punteggio per partita confrontano tutta la stagione con
-- le regole di oggi. Non tocca lineup_players né matchups: punteggi delle giornate giocate e classifica restano.
--
-- ORDINE: da eseguire DOPO aver pubblicato su main il codice con i pesi nuovi (statistiche.py usa
-- CURRENT_WEIGHTS). Se il cron con il codice vecchio gira dopo questa migrazione, riscrive con i pesi vecchi le
-- date che elabora: basta rieseguire questa migrazione (si può rieseguire quante volte serve).
--
-- Formula: la stessa di fanta_obj.Player.calculate_score (con CURRENT_WEIGHTS), sulle colonne salvate:
--   base   = pts + dreb + 1.25 oreb + 1.5 ast + 2 stl + 2 blk - 2 tov + (fgm - fga) + (ftm - fta) + plus_minus / 5
--   bonus  = fg3m se fg3m >= 3; pts / 10 (intero) se pts >= 30; +5 se reb >= 20; +5 se ast >= 20;
--            doppie (pts, reb, ast, stl, blk >= 10): 2 -> +5, 3 -> +10, 4 -> +40, 5 -> +100
--   totale = (base + bonus) x 1.05 se wl = 'W'; poi -5 se pf >= 6; arrotondato a 2 decimali
-- Differenze possibili con Python: 0.01 su qualche riga, per l'arrotondamento (Python lavora in virgola mobile).

begin;

create or replace function pg_temp.fpts(ps public.player_stats, w_stl numeric, w_blk numeric, w_tov numeric)
returns numeric
language sql
immutable
as $$
    select round(
        (
            ( coalesce(ps.pts, 0) + coalesce(ps.dreb, 0) + 1.25 * coalesce(ps.oreb, 0) + 1.5 * coalesce(ps.ast, 0)
            + w_stl * coalesce(ps.stl, 0) + w_blk * coalesce(ps.blk, 0) + w_tov * coalesce(ps.tov, 0)
            + (coalesce(ps.fgm, 0) - coalesce(ps.fga, 0)) + (coalesce(ps.ftm, 0) - coalesce(ps.fta, 0))
            + coalesce(ps.plus_minus, 0) / 5.0
            + case when coalesce(ps.fg3m, 0) >= 3 then ps.fg3m else 0 end
            + case when coalesce(ps.pts, 0) >= 30 then ps.pts / 10 else 0 end      -- divisione intera, come //
            + case when coalesce(ps.reb, 0) >= 20 then 5 else 0 end
            + case when coalesce(ps.ast, 0) >= 20 then 5 else 0 end
            + case ((coalesce(ps.pts, 0) >= 10)::int + (coalesce(ps.reb, 0) >= 10)::int + (coalesce(ps.ast, 0) >= 10)::int
                    + (coalesce(ps.stl, 0) >= 10)::int + (coalesce(ps.blk, 0) >= 10)::int)
                  when 2 then 5 when 3 then 10 when 4 then 40 when 5 then 100 else 0 end
            ) * case when ps.wl = 'W' then 1.05 else 1 end
            - case when coalesce(ps.pf, 0) >= 6 then 5 else 0 end
        ), 2);
$$;

-- Righe che cambiano (con i pesi nuovi: rubata +2, stoppata +2, palla persa -2)
update public.player_stats ps
set fpts = pg_temp.fpts(ps, 2, 2, -2), updated_at = now()
where ps.fpts is distinct from pg_temp.fpts(ps, 2, 2, -2);

-- Tabella Giocatori ricalcolata (le app la riscaricano perché cambia la versione)
select private.refresh_players_table();

commit;


-- =====================================================================================================
-- VERIFICA (ogni query da sola: l'editor mostra solo l'ultimo risultato)
-- =====================================================================================================
-- 1. Righe aggiornate adesso (atteso: quasi tutte; restano uguali solo le partite senza rubate, stoppate e
--    palle perse):
-- select count(*) filter (where updated_at > now() - interval '15 minutes') as aggiornate, count(*) as totali
-- from public.player_stats;
-- 2. Esempio: chi ha molte rubate e palle perse deve aver perso o guadagnato qualcosa rispetto a prima
--    (atteso: per ogni partita fpts nuovo = vecchio - 0.5 x (rubate + stoppate + palle perse), x1.05 se vinta):
-- select player_id, game_date, stl, blk, tov, wl, fpts from public.player_stats
-- order by (stl + blk + tov) desc limit 10;
-- 3. Tabella Giocatori aggiornata adesso:
-- select version, updated_at from public.players_table;


-- =====================================================================================================
-- ROLLBACK (torna ai pesi vecchi su tutto lo storico; da eseguire insieme al ritorno del codice vecchio)
-- =====================================================================================================
-- Ricrea pg_temp.fpts (sopra, nella stessa finestra) e poi:
-- update public.player_stats ps set fpts = pg_temp.fpts(ps, 2.5, 2.5, -1.5), updated_at = now()
-- where ps.fpts is distinct from pg_temp.fpts(ps, 2.5, 2.5, -1.5);
-- select private.refresh_players_table();
