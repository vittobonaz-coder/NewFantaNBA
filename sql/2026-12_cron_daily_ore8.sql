-- Cron dei punteggi alle 8:00 italiane, con un secondo tentativo alle 9:00 solo se serve (dicembre 2026).
-- Da eseguire una volta nello SQL Editor di Supabase, DOPO aver pubblicato su main il nuovo cron_test_script.py.
--
-- Perché l'ordine conta:
-- - codice nuovo + orario vecchio (08 UTC): il daily delle 9 italiane è il primo del giorno e lavora. Tutto ok.
-- - codice vecchio + orario nuovo: il vecchio script non sa saltare i run, quindi lavorerebbe tre volte
--   (alle 7, 8 e 9). Non fa danni, ma è lavoro inutile e avvisa le app tre volte.
--
-- Cosa cambia: il job 'fanta-daily' passa da '0 8 * * *' (una volta, 08 UTC) a '0 6-8 * * *' (06, 07 e 08 UTC).
-- Con l'ora solare sono le 7, 8 e 9 italiane, con l'ora legale le 8, 9 e 10. È lo script a decidere chi lavora
-- (cron_test_script.daily_due):
-- - prima delle 8 italiane esce subito;
-- - il primo run dalle 8 in poi lavora sempre;
-- - i successivi lavorano solo se il daily di oggi è fallito o aveva trovato partite non ancora concluse.
-- I run saltati non scrivono nulla (nemmeno cron_runs), quindi le app non riscaricano dati.
-- Il comando del job (chiamata al workflow GitHub con il token del Vault) non cambia: cambia solo l'orario.
--
-- Rollback: in fondo al file.

select cron.alter_job(
    (select jobid from cron.job where jobname = 'fanta-daily'),
    schedule := '0 6-8 * * *'
);


-- =====================================================================================================
-- VERIFICA (dopo l'esecuzione)
-- =====================================================================================================
-- Atteso: fanta-daily con schedule '0 6-8 * * *', active true, command invariato.
--
-- select jobid, jobname, schedule, active from cron.job order by jobid;
--
-- Domani mattina, in GitHub Actions: tre run "Cron punteggi · daily". Nel log del passo "Esecuzione dello
-- script Python" la seconda riga dice "Daily eseguito: ..." oppure "Daily saltato: ..." con il motivo.


-- =====================================================================================================
-- ROLLBACK (torna a un solo run alle 08 UTC)
-- =====================================================================================================
-- select cron.alter_job((select jobid from cron.job where jobname = 'fanta-daily'), schedule := '0 8 * * *');
