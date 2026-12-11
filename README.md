# Google Tasks ↔ Microsoft To Do

Sincronizzazione bidirezionale tra **Google Tasks** e **Microsoft To Do**, eseguita
da GitHub Actions ogni 5 minuti. Microsoft To Do si sincronizza poi da solo con
**Samsung Promemoria**, quindi:

```
Google Tasks  ⇄  (questo script)  ⇄  Microsoft To Do  ⇄  (Samsung)  ⇄  Samsung Promemoria
```

## Cosa viene sincronizzato

| Campo | Note |
|---|---|
| Titolo | |
| Note / descrizione | testo semplice |
| Completata sì/no | |
| Data di scadenza | solo il giorno: Google Tasks non gestisce l'ora |
| Eliminazione | se elimini da un lato, sparisce anche dall'altro |
| Sottoelementi | sottoattività di Google ⇄ "passaggi" di To Do (= sottoelementi dei memo Samsung): testo e spunta |

Non sincronizzati: orario del promemoria, ripetizioni, allegati, note e scadenze delle
sottoattività (i passaggi di To Do hanno solo testo e spunta). Se lo stesso sottoelemento
cambia su entrambi i lati tra due giri, vince Microsoft: i passaggi non hanno un orario di modifica.

Viene sincronizzata **una lista per lato**: di default "Le mie attività" su Google e "Attività" su To Do.

## Come funziona

- `state.enc` (cifrato con `STATE_KEY`, perché la repo è pubblica) collega l'ID di ogni attività su Google al suo ID su Microsoft e
  ricorda un'impronta (hash) di com'era ciascun lato all'ultima sincronizzazione.
- Se cambia un solo lato, la modifica viene copiata sull'altro. Se cambiano
  entrambi, decide `resolve_conflict()` in `engine.py`.
- Al primo avvio le attività con lo stesso titolo vengono abbinate invece che duplicate.
  Le attività già completate e mai sincronizzate vengono ignorate (niente storico).
- Freno di sicurezza: se più del 30% delle attività risultano cancellate in una
  volta sola, lo script si ferma senza cancellare nulla.

---

## Configurazione (una volta sola)

Ti serve: Python 3.10+, la CLI `gh` autenticata, circa 20 minuti.

```bash
git clone git@github.com:Piopoc/google-tasks-todo-sync.git
cd google-tasks-todo-sync
python -m venv .venv && source .venv/bin/activate
pip install -r auth/requirements.txt
```

### 1. Google Cloud (accesso a Google Tasks)

1. Vai su <https://console.cloud.google.com/> e crea un progetto (es. `tasks-sync`).
2. **API e servizi → Libreria** → cerca **Google Tasks API** → **Abilita**.
3. **API e servizi → Schermata consenso OAuth** (o "Google Auth Platform"):
   - tipo utente **Esterno**, nome app a piacere, la tua email come contatto;
   - in **Utenti di test** aggiungi il tuo account Google.
4. **Importante:** nella sezione **Pubblico / Audience** premi **Pubblica app**
   (stato "In produzione"). Se resta in "Test", Google fa scadere il refresh
   token dopo **7 giorni** e la sincronizzazione si blocca. Non serve la verifica
   di Google: al login vedrai l'avviso "app non verificata" → *Avanzate* → *Vai a …*.
5. **Credenziali → Crea credenziali → ID client OAuth** → tipo **App desktop** →
   scarica il JSON (es. `client_secret.json`, è già escluso da git).
6. Esegui:

   ```bash
   python auth/google_login.py client_secret.json --repo Piopoc/google-tasks-todo-sync
   ```

   Si apre il browser, accedi e consenti. Lo script salva `GOOGLE_CLIENT_ID`,
   `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` come secret della repo.

### 2. Microsoft (accesso a To Do)

1. Vai su <https://entra.microsoft.com/> (o <https://portal.azure.com/>) con il tuo
   account Microsoft personale → **Registrazioni app → Nuova registrazione**.
   (Se ti chiede di creare un tenant/directory o un account Azure gratuito, fallo:
   è gratis e serve solo per registrare l'app.)
   - Nome: `tasks-sync`
   - Tipi di account: **Solo account Microsoft personali**
     (oppure "account in qualsiasi directory e account personali")
   - URI di reindirizzamento: lascia vuoto → **Registra**.
2. **Autenticazione** → in fondo, **Consenti flussi client pubblici** = **Sì** → Salva.
3. **Autorizzazioni API → Aggiungi → Microsoft Graph → Autorizzazioni delegate** →
   `Tasks.ReadWrite` (e `offline_access`) → Aggiungi.
4. Copia l'**ID applicazione (client)** dalla pagina Panoramica ed esegui:

   ```bash
   python auth/microsoft_login.py <ID-applicazione> --repo Piopoc/google-tasks-todo-sync
   ```

   Apri il link mostrato, inserisci il codice, accedi con l'account Microsoft
   collegato a Samsung Promemoria. Lo script salva `MS_CLIENT_ID` e `MS_REFRESH_TOKEN`.

### 3. Primo avvio

Il workflow è stato creato **disattivato** (senza secret fallirebbe a ogni giro):

```bash
gh workflow enable sync.yml --repo Piopoc/google-tasks-todo-sync
gh workflow run sync.yml --repo Piopoc/google-tasks-todo-sync
gh run watch --repo Piopoc/google-tasks-todo-sync
```

Da qui in poi parte da solo ogni 5 minuti.

### 4. Samsung Promemoria

Sul telefono: **Promemoria → ☰ → Impostazioni → Sincronizza con Microsoft To Do**
(o "Account collegati") e accedi con lo **stesso** account Microsoft.

---

## Avvio con cron-job.org

Lo scheduler di GitHub (`schedule:` nel workflow) è inaffidabile, soprattutto sulle
repo nuove: può ritardare di ore o non partire affatto. Per questo il workflow viene
avviato ogni 5 minuti da [cron-job.org](https://cron-job.org) (gratuito), che chiama
l'API di GitHub. Lo `schedule:` resta come riserva; `concurrency` evita sovrapposizioni.

1. **Token GitHub** (<https://github.com/settings/personal-access-tokens/new>, tipo
   *fine-grained*): accesso solo a questa repo, permesso **Actions: Read and write**
   e nient'altro. Quando scade va rigenerato e aggiornato su cron-job.org.
2. **Cronjob** su cron-job.org, ogni 5 minuti:
   - URL: `https://api.github.com/repos/Piopoc/google-tasks-todo-sync/actions/workflows/sync.yml/dispatches`
   - Metodo `POST`, body `{"ref":"main"}`
   - Header: `Authorization: Bearer <token>`, `Accept: application/vnd.github+json`,
     `X-GitHub-Api-Version: 2022-11-28`
   - Risposta attesa: **204**. Un 401 indica un token scaduto o errato.

## Opzioni (facoltative)

Impostabili come *Variables* della repo (Settings → Secrets and variables → Actions → Variables):

| Variabile | Default | Significato |
|---|---|---|
| `GOOGLE_LIST_ID` | `@default` | ID della lista Google da sincronizzare |
| `MS_LIST_NAME` | lista predefinita "Attività" | nome della lista To Do |
| `TIMEZONE` | `Europe/Rome` | fuso orario per interpretare le scadenze |

## Secret usati

| Secret | Chi lo imposta |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN` | `auth/google_login.py` |
| `MS_CLIENT_ID`, `MS_REFRESH_TOKEN` | `auth/microsoft_login.py` |
| `STATE_KEY` | chiave che cifra `state.enc` (mappa degli ID + token Microsoft rinnovato) |

Microsoft rinnova il refresh token a ogni accesso e lo fa scadere dopo 90 giorni:
lo script salva quello nuovo in `state.enc` circa una
volta a settimana, così non devi rifare il login.

## Costi e limiti

- La repo è **pubblica**: su GitHub i minuti di Actions per le repo pubbliche sono
  illimitati e gratuiti, quindi il workflow può girare ogni 5 minuti (il minimo).
- Cosa è pubblico: solo il codice e `state.enc`, che è cifrato. Titoli e contenuti
  delle attività non finiscono mai nella repo; i log mostrano solo dei conteggi.
  I secret non sono visibili né ai visitatori né a chi fa un fork.
- Le esecuzioni programmate di GitHub possono partire con qualche minuto di ritardo.
- Su una repo pubblica GitHub sospende i workflow programmati dopo **60 giorni senza
  commit**. Ogni modifica alle attività produce un commit di `state.enc`, quindi in
  pratica non succede; se dovesse, riattivalo da *Actions* o con `gh workflow enable sync.yml`.

## Test

```bash
python -m unittest discover tests
```

## Se qualcosa va storto

- **Errore `invalid_grant` di Google** → l'app è rimasta in modalità "Test" (punto 1.4)
  oppure hai revocato l'accesso: ripubblica e rifai `google_login.py`.
- **Errore `invalid_grant` di Microsoft** → rifai `microsoft_login.py`.
- **`MassDeleteError`** → controlla le liste; se la cancellazione è voluta, elimina
  `state.enc` dalla repo: al giro successivo le attività verranno riabbinate per titolo.
