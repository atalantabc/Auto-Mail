# Auto-Mail Sender

App desktop minima. Legge tabelle Markdown `numero | attività | zona | situazione | email`, `numero | nome | email` oppure `numero | nome | email | intro`, mostra contatti, personalizza email, invia via SMTP.

## Avvio Windows

```powershell
.\.venv\Scripts\python.exe app.py
```

1. Inserisci server, porta, email, password app.
2. `Prova collegamento`.
3. `Apri lista Markdown` e scegli file `.txt`/`.md`.
4. Controlla `Anteprima`, poi `Invia tutte`.

Variabili: `$name$`, `$email$`, `$intro$`, `$zone$`, `$situation$`. Nel nuovo formato `$intro$` e `$situation$` contengono entrambi la colonna `Intro`.

Spunta `Email HTML` per inviare template HTML. Sono accettati anche HTML copiati da ChatGPT con `\<`, `&#x20;` e delimitatori ```` ``` ````. L'email include automaticamente una versione testuale per client senza HTML.

Preset comuni:

- Gmail: `smtp.gmail.com`, porta `587`, password per le app (richiede verifica in due passaggi).
- Outlook/Microsoft 365: `smtp.office365.com`, porta `587`; account deve permettere SMTP AUTH.
- Porta `465`: SSL diretto. Altre porte: STARTTLS.

`config.json` nasce premendo `Salva config`. Password cifrata tramite Windows DPAPI: leggibile solo dallo stesso utente Windows. Usa solo contatti autorizzati e rispetta privacy, consenso e diritto di opposizione.

## Verifica

```powershell
.\.venv\Scripts\python.exe app.py --self-test
```
