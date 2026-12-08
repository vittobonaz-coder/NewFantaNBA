## Installare Bonkest

L'app non è sugli store: si scarica da questa pagina, dai file qui sotto ("Assets").
Stesso account e stessi dati su telefono, PC e versione web.

### Android
1. Dal telefono, tocca **bonkest.apk** e scaricalo.
2. Apri il file scaricato. Se il telefono lo chiede, consenti al browser di **installare app sconosciute**
   (Impostazioni → si apre da solo → attiva "Consenti da questa fonte"), poi torna indietro e tocca **Installa**.
3. Se compare un avviso di Play Protect ("app non riconosciuta"), tocca **Altri dettagli → Installa comunque**.

### Windows
1. Scarica **Bonkest-Setup.exe** e aprilo. Non servono diritti di amministratore.
2. Se compare "PC protetto da Windows": **Ulteriori informazioni → Esegui comunque** (l'app non è firmata da
   un'azienda, è normale).
3. Bonkest si apre dal menu Start. In alternativa c'è **bonkest-windows.zip**: estrailo dove vuoi e avvia
   `bonkest.exe`.
4. Se **Sicurezza di Windows** cancella il file dicendo che contiene un virus (es. "Trojan:Win32/Wacatac"): è un
   falso allarme, capita ai programmi nuovi e non firmati. Riprova il giorno dopo (Microsoft corregge da sola),
   oppure: *Sicurezza di Windows → Protezione da virus e minacce → Cronologia protezione* → la voce di
   Bonkest → *Azioni* → **Consenti nel dispositivo**, poi riscarica il file.

### Mac (macOS 11 Big Sur o più recente)
1. Scarica **Bonkest-macOS.zip**: Safari di solito lo estrae da solo, altrimenti doppio clic sullo zip.
2. Trascina **Bonkest** nella cartella **Applicazioni**.
3. Primo avvio: l'app non è firmata da Apple, quindi il doppio clic dà un avviso. Su macOS 11-14: clic
   **destro** (o Ctrl+clic) su Bonkest → **Apri** → **Apri**. Su macOS 15 o più recente: doppio clic, poi
   Impostazioni di Sistema → Privacy e sicurezza → in fondo **Apri comunque**. Serve solo la prima volta.
4. Se dice che l'app "è danneggiata": apri il Terminale e scrivi `xattr -cr /Applications/Bonkest.app`, poi
   riprova (toglie il segno "scaricato da internet" che macOS mette al file).

### iPhone
Nessuna app: continua a usare la versione web dal browser.

### Aggiornare
Quando esce una nuova versione, l'app mostra in alto **"Disponibile la versione …"**: tocca **Scarica** e
installa come la prima volta, **senza disinstallare** (accesso e dati restano). Se l'app dice
**"Aggiornamento necessario"**, va aggiornata per continuare; nel frattempo funziona la versione web.

`SHA256SUMS.txt` serve solo a chi vuole verificare che i file scaricati siano integri.
