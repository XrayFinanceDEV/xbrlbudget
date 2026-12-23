# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**XBRL Budget** — Italian GAAP (OIC) financial analysis and credit rating: ratios, Altman Z-Score,
FGPMI rating, plus **intra-year analysis** (a partial period projected to 12 months).

Two apps share the same SQLite database and the same modules (`database/`, `calculations/`,
`importers/`, `data/`, `config.py`): **FastAPI + Next.js 15** in production, and the Streamlit app in
`legacy/` (deprecated, reference only — new work goes to the modern stack).

**Multi-tenancy:** the app runs inside a Formula Finance iframe. A Supabase JWT identifies the user;
every row hangs off `Company.user_id` (max 50 companies per user).

## Quick Reference

**Project root:** the owner works on Windows (`C:\DEV\xbrlbudget-main\xbrlbudget`,
`venv\Scripts\activate`); the POSIX commands below are the exact equivalent.

**Where things are:** `backend/` (FastAPI) · `frontend/` (Next.js 15 + TypeScript, API client only) ·
`database/` (ORM models + query helpers) · `calculations/` (ratios, Altman, FGPMI, forecast,
infrannuale) · `importers/` (XBRL/CSV/PDF) · `pdf_service/` (report PDF + EM-Score) · `data/`
(taxonomy mappings, rating tables, sectors) · `config.py` · `tests/` · `docs/` · `legacy/` ·
`financial_analysis.db` (SQLite, project root). Everything outside `backend/` and `frontend/` is
**shared** — one copy, no duplication.

**Run (dev):**
```bash
cd backend && source venv/bin/activate          # Windows: venv\Scripts\activate
DEV_USER_ID=dev-user-001 uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
cd frontend && npm run dev                      # http://localhost:3000
```

**Budget workflow:** import → `POST /companies/{id}/scenarios` → `PUT /scenarios/{id}/assumptions`
(bulk, every year at once, `auto_generate=true`) → `GET /scenarios/{id}/analysis`. Optional:
`PATCH /scenarios/{id}/ce-override` and `POST /scenarios/{id}/generate?clear_overrides=true`.
`POST /scenarios/{id}/preview` sits **beside** that chain, never inside it: it runs the same engine
on assumptions that were never saved — the wizard calls it on every edit, debounced — and writes
nothing.

**Infrannuale workflow:** import with `period_months` → rettifiche **once per year**
(`GET`/`PUT /companies/{id}/years/{year}/adjustable|adjustments` — the partial year and its
reference year each have their own journal and their own 30-entry cap (20 until 2026-11-20); `period_months` omitted =
full year) → scenario `scenario_type="infrannuale"` → `GET /scenarios/{id}/comparison` →
`PUT /scenarios/{id}/assumptions` → `GET /scenarios/{id}/analysis`. Optional: the six AI comments
(`GET|POST|PUT /scenarios/{id}/infrannuale/ai-comments`) and `POST /scenarios/{id}/promote`.

**Commands:**

```bash
# First-time setup
cd backend && python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt
cd .. && python -c "from database.db import init_db; init_db()"
cd frontend && npm install

# Backend in production mode (JWT required, no DEV_USER_ID)
SUPABASE_JWT_SECRET=<secret> uvicorn app.main:app --host 127.0.0.1 --port 8000
# API: http://localhost:8000/api/v1 · Swagger: http://localhost:8000/docs

# Tests
cd tests && python test_db.py    # also test_calculations.py, test_fgpmi.py, test_xbrl_import.py
cd frontend && npm test          # Vitest: lib/pratica-*, ivcee-catalog-parity, tailwind-content

# Reset the database (DELETES everything)
python -c "from database.db import drop_all, init_db; drop_all(); init_db()"
```

## Architecture

### API — INPUT → ASSUMPTIONS → OUTPUT

The router exposes typed routes; the live list is `GET /openapi.json`. The workflow above uses
the ones that matter; the rest are legacy or per-year detail. Two things about them are worth
knowing:

- **Import endpoints are four, not three:** `POST /api/v1/import/{xbrl|csv|pdf|pdf-ocr}`. XBRL = 6
  taxonomies; CSV = TEBE format; PDF = PyMuPDF + deterministic readers first, then the LLM on gx10 (Anthropic
  only with `ANTHROPIC_CONSENTITO=1`); **not** Docling — that path has no caller);
  `pdf-ocr` = MinerU (quello di gx10 sui VPS, acceso da `budget-env-staging`); `/import/pdf` manda
  **in automatico** a MinerU una scansione (meno di 50 caratteri di testo, oppure pagine che sono
  immagini intere con sopra un OCR), e se MinerU non risponde
  prosegue con l'OCR di prima e lo dichiara. All but `csv` take `period_months`
  (1-11 = partial year). `GET /import/capabilities` exists and is deliberately not wired to the UI.
  Admin side: `GET /admin/uploads[/{id}[/download]]`, `X-Admin-Key` header, never called by the iframe.
- **Prefer extending `/analysis` to adding an endpoint — but that intent is not a description of the
  code.** The reclassified statement and the detailed cashflow have live endpoints of their own
  (`GET /scenarios/{id}/reclassified`, `/detailed-cashflow`, called by `/forecast/reclassified` and
  `/cashflow`). The Indici page (`/analysis`, the only screen with Altman and FGPMI) was deleted on
  2026-11-24 by owner's decision — Altman and FGPMI are no longer shown anywhere; the calculators
  stay in the backend. So `GET /companies/{id}/years/{year}/calculations/complete`,
  `GET /companies/{id}/scenarios/{scenario_id}/ratios` and `GET /companies/{id}/years/{year}/calculations/{altman|fgpmi|ratios}`
  have **no frontend caller**: their wrappers still sit in `frontend/lib/api.ts`; use `/analysis`
  rather than reviving them.

### Authentication & Multi-Tenancy

The iframe parent sends a Supabase JWT by `postMessage`; the frontend puts it on every request as
`Authorization: Bearer`, the backend decodes it, takes `user_id` from `sub`, and scopes every query
by it. **Every** route depends on `get_current_user_id`, and another user's company answers **404**,
not 403. Files: `backend/app/core/auth.py` (`get_current_user_id()`, JWT or `DEV_USER_ID` fallback),
`backend/app/core/ownership.py` (`validate_company_owned_by_user`, `check_company_limit`),
`frontend/contexts/AuthContext.tsx` + `frontend/lib/api.ts` (listener, Bearer injection, 401
re-auth; in dev a 1s timeout stops the spinner so unauthenticated calls run). Env:
`SUPABASE_JWT_SECRET` (HS256, production) · `DEV_USER_ID` · `MAX_COMPANIES_PER_USER` (default 50).
Protocol and deployment: [docs/deployment/IFRAME_INTEGRATION.md](docs/deployment/IFRAME_INTEGRATION.md).

### Shared modules and calculators

`backend/app/main.py` puts the project root on `sys.path`, so backend code imports the shared modules
directly (`from database.models import Company`, `from calculations.ratios import
FinancialRatiosCalculator`, …). One copy each, used by backend, legacy Streamlit and the test
scripts. The calculators layer up inside `calculations/` — `base.py` (safe_divide, rounding) →
`ratios.py` → `altman.py` / `rating_fgpmi.py` → `forecast_engine.py` (budget) and
`intra_year_engine.py` (infrannuale) — and take ORM objects, not dicts, working in `Decimal`.

### Database schema

`financial_analysis.db` in the project root (`DATABASE_PATH` overrides the location).

- `Company` (name, tax_id, sector 1-6, `user_id`; unique on `(user_id, tax_id)`) → `FinancialYear` →
  `BalanceSheet` (sp01-sp18, art. 2424) + `IncomeStatement` (ce01-ce20, art. 2425)
- `BudgetScenario` (`scenario_type`, `base_year`, `period_months`, AI comments) → `BudgetAssumptions`
  (growth percentages + 32 `ce*_override` columns + the `sp_overrides` JSON bag) → `ForecastYear` →
  `ForecastBalanceSheet` / `ForecastIncomeStatement`
- `UploadedFile` — one row per import (see «Upload Tracking»)
- Every relationship is `cascade="all, delete-orphan"`: deleting a company deletes everything below it.

**`period_months`: `NULL` or `12` means full year**, 1-11 means partial. Several importers
historically wrote `12`, so every "full year" query must accept **both** — filtering on `IS NULL`
alone loses the base year and the Previsionale page renders empty; `pdf_importer` normalizes
`>= 12 → None` on write, and `get_fy_partial` excludes `12`. A partial record and a full-year one
**coexist on purpose** for the same company+year: pick with `database/queries.py`
(`get_fy_prefer_full`, `get_fy_partial`), and match on `period_months` before deleting or updating,
or the wrong record goes.

## Key Conventions

- **Codes:** balance sheet `sp01-sp18`, P&L `ce01-ce20`; DB columns carry the full Italian name
  (`sp03_immob_materiali`, `ce01_ricavi_vendite`). Aggregates: `TA` (total assets), `CN` (equity),
  `MOL` (EBITDA), `RO` (EBIT). Calculators return NamedTuples.
- **Money is `Decimal`, never `float`.** Divide with `BaseCalculator.safe_divide()`, round with
  `round_decimal()` (`config.DECIMAL_PLACES`). Percentages are absolute (25.5 = 25,5%), not 0.255.
- **OIC:** assets = equity + liabilities (tolerance €0.01, `config.py:235`) · CCN = current assets −
  current liabilities · MOL = RO + ammortamenti · RO is before financial items.
- **Tax rate: `tax_rate` is what runs, as written** (since 2026-09-18, the accountant's rule). The
  screens **propose** the effective rate of the last **filed** annual year (`ce20` / pre-tax profit,
  never a year promoted from the infrannuale, never a partial; 27,9 = IRES + IRAP when not derivable
  or above 60%) — `GET /companies/{id}/years/{year}/aliquota-proposta`,
  `backend/app/services/aliquota_service.py` — and the user keeps or changes it. The Pydantic default
  `24` is sent by no screen. A `ce20_override` overrides the rate altogether.
- **Sectors** (`config.Sector`, 1-6): Industria · Commercio · Servizi · Autotrasporti · Immobiliare ·
  Edilizia. Sector **1** uses the 5-component Altman model, sectors **2-6** the 4-component one; the
  sector also picks the FGPMI thresholds (`data/rating_tables.json`).

## Invarianti e trappole

Le regole che, se ignorate, producono un danno **silenzioso**: il dato risulta sbagliato e
nessun controllo se ne accorge. Il resto della documentazione spiega i meccanismi; qui c'è solo
ciò che non si può non sapere. Ogni voce dice la regola e **cosa si rompe** a violarla.

> Raccolte dall'[inventario dello snellimento](docs/superpowers/2026-08-14-inventario-claude-md.md),
> che per ciascuna porta la prova nel codice. Ogni blocco del file è ormai passato al setaccio,
> sezioni generali comprese (Task 7): le regole trovate lì sono rimaste **nella loro sezione**
> — `period_months`, l'aliquota reale, il plug di cassa dell'infrannuale — perché si leggono
> insieme al resto della sezione, non da sole.

### Contabilità
- **La colonna è la verità sul lato; la descrizione decide la voce.** Mai il contrario:
  `ERARIO C/`, `DEPOSITI BANCARI`, `FORNITORI C/ANTICIPI` cambiano lato attivo/passivo per
  colonna. Ribaltare il lato per descrizione è stato tentato e revertito: regrediva file puliti.
- **Diagnose, never fabricate.** Un divario si misura e si dichiara, non si tappa.
  `enforce_ce_sp_identity`, `reconcile_ivcee_balance` e il parser best-effort **non modificano
  nulla**: espongono `_ce_sp_difference`, `_declared_assets_difference`, `_plug_residual`, e la
  correzione la fa l'utente in Rettifiche. Non cercare un bug dentro un plug che non esiste — per
  molto tempo questo file ne ha descritti di inesistenti, ed è il guasto che ha motivato lo
  snellimento.
- **Debito senza scadenza dichiarata → a breve**, per prudenza, **mutui e finanziamenti compresi** (la parola «MUTUO» o
  «FINANZIAMENTO» non è una scadenza; eccezione di 2026-11-09 alla vecchia regola gestionale «a lungo», tolta ovunque): fa eccezione
  solo una prova stampata — «oltre 12 mesi/l'esercizio», la sigla (OE), una colonna oltre, un mastro o conto «medio/lungo
  termine». Anticipare una scadenza peggiora
  gli indici di liquidità, non li abbellisce, e l'utente lo sposta in Rettifiche. Vale per ogni
  estrattore. Attenzione: `sp16` e `sp17` stanno **entrambi nel passivo**, quindi il pareggio non
  vede l'appiattimento — lo vedono CCN, current ratio e il circolante di Altman.
- **Imposte anticipate senza scadenza stampata → oltre 12 mesi, `sp07f`, in ogni lettore** (regola D14,
  estesa dalla decisione del proprietario 2026-12-22): per un credito la prudenza è l'opposto dei debiti.
  Restano in `sp06f` solo con un «entro» stampato. Un lettore nuovo traduce i percorsi con
  `tavola.campo_imposte_anticipate_oltre`, non con `campo_di_legge` nudo, che darebbe `sp06f`.
- **Un'immobilizzazione negativa si importa com'è stampata, mai azzerata** (decisione del proprietario
  2026-12-22): B.III a saldo avere, e B.I/B.II negative nel loro insieme, dettagli compresi, con l'avviso
  «IMMOBILIZZAZIONI NEGATIVE». Azzerarla lasciava uno sbilancio pari al negativo stampato, fino al rifiuto
  per «lettura non riuscita». **La correzione spetta all'utente, in Rettifiche, prima del previsionale**
  (proprietario, 2026-12-22): il motore non la gestisce, e non va adattato — un `sp02`/`sp03` negativo in
  apertura dà un ammortamento negativo, un `sp04` negativo torna a zero con la differenza in cassa. → `docs/import/REGOLE-IMPORT-03-SPACCHETTATURE-NETTING.md`
- **Un errore dentro un aggregato è accettato**: l'utente lo rifinisce in Rettifiche. Un errore
  che **attraversa** un aggregato o un confine di KPI no — cambia un numero su cui si decide.

### Estrazione e classificazione
- **Mai dedurre la parentela fra conti dal prefisso o dalla lunghezza del codice.** I piani dei
  conti sono specifici del gestionale: AGO stampa mastri a 8 cifre con figli a 9, nessuno prefisso
  dell'altro, e `c.startswith(code)` no-oppa in silenzio. La profondità genera ipotesi; il **totale
  stampato dal documento** decide. Nessun totale ⇒ scansione dichiarata non verificata, mai data
  per buona. Corollario: si sommano i mastri **oppure** le foglie, mai entrambi.
  La **classe** (attivo, passivo, costi, ricavi) dalla prima cifra è un'altra cosa, e vale solo con la prova:
  `foglie._classi_dal_codice` la accetta su un elenco senza titoli se la lettera D/A è costante in ogni classe e la
  somma di tutti i conti è zero (2026-12-23).
- **Per classificare una voce di CE usare `situazione_contabile_parser._resolve_ce_field(desc,
  direction)`, mai `iv_cee_hierarchy.resolve(side=…)`**: su un nodo CE `side` non filtra nulla
  (`Node.side` è popolato solo per lo SP), un costo può risolversi su un ricavo e il risultato si
  sposta di **2×** il suo importo.
- **Un secchio di ripiego è neutro solo dentro il proprio insieme.** `ce06` è neutro fra i costi
  della produzione, ma su una riga letta nella colonna RICAVI è un costo, e sposta il risultato di
  2× il proprio importo. Il ripiego si sceglie per direzione (a destra `ce04`).
- **Un plug inventa massa ed è vietato; un fallback etichetta massa davvero letta ed è ammesso.**
  Non sono la stessa cosa, e la differenza è tutta qui.
- **Il reintegro dal text layer resta lecito solo finché chiude al centesimo.** `close_gaps`
  ripesca dal testo la riga che spiega un divario misurato contro il totale stampato: è massa
  già letta, quindi un fallback. Concedergli una tolleranza — anche piccola, anche «come quella
  del cancello» — lo trasforma in un plug che attribuisce a un conto vero un importo che nessuno
  ha letto, e il foglio quadra lo stesso. → `docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md` §4-bis
- **Le rimanenze di un elenco di conti vanno per natura, mai nel ripiego**: prodotti (anche
  lavori in corso su ordinazione) in `ce02`, materie e merci in `ce10`, una regola sola per
  tutti i lettori (`importers/rimanenze_ce.py`); il percorso del lettore applica in più la regola
  W4 del proprietario (2026-11-04): i lavori in corso su ordinazione vanno in A.3, `ce03`
  (`voce_rimanenze`). Un mastro si legge dai suoi conti quando
  sommano al totale stampato, anche contro il nome del mastro; un conto muto prende la natura
  del capo opposto. Iniziali in `ce12` e finali in `ce04` quadrano lo stesso e gonfiano valore
  e costi della produzione; un capo in `ce02` e l'altro in `ce10` fanno lo stesso con entrambi
  gli importi. → `docs/import/REGOLE-IMPORT-03-SPACCHETTATURE-NETTING.md` §4-bis
- **Le rimanenze dello SP si verificano contro il «Totale Rimanenze» stampato** (SUP-18, #68): sugli
  schemi di legge il modello può nominare C.III un totale staccato da «I) Rimanenze» da un salto
  pagina, e il foglio quadra lo stesso. `import_snello/rimanenze_stampate.py` riporta in C.I solo
  quando le voci stampate sommano al totale e l'eccedenza di `sp08` sul C.III stampato è
  esattamente ciò che manca; altrimenti dichiara (`diag["rimanenze_stampate"]`), non sposta.
  → `docs/import/REGOLE-IMPORT-04-QUADRATURE.md` §15
- **Gli ammortamenti si ripartiscono su `ce09a`/`ce09b`, mai su `ce09c` per ripiego**: i
  motori ammortizzano `sp02`/`sp03` solo da `ce09a`/`ce09b` e il previsionale legge `ce09c` come
  svalutazione di `sp04`. La massa non ripartita va ai materiali (agli immateriali senza `sp03`),
  in `residual_finalization._ce_bucket` e in `pratica-reconcile.ts`; «AMMORTAMENTI E SVALUTAZIONI»
  non è svalutazione crediti. → `docs/import/REGOLE-IMPORT-03-SPACCHETTATURE-NETTING.md` §4-ter
- **Il personale lo ripartisce il modello, il codice decide**: un mastro di B.9 che le parole
  chiave non sanno ripartire si dichiara in `_ce_da_dettagliare` con le sue foglie (solo dove i
  figli sommano al padre), e Qwen ne nomina la voce di legge (`importers/dettaglio_dal_modello.py`).
  Si accetta solo una sotto-voce dello stesso aggregato, mai un importo: l'aggregato non cambia e
  il non spiegato resta a `residual_finalization`. Allungare l'elenco delle parole chiave al posto
  del modello è la strada scartata (2026-10-20). → `docs/import/REGOLE-IMPORT-03-SPACCHETTATURE-NETTING.md` §4-quater
- **`TIER0_FIELDS` non è mai una destinazione di ripiego** (immobilizzazioni nette, patrimonio
  netto, debiti verso banche, `ce09`): `ce09` è l'unico confine di KPI dentro i costi operativi
  (`EBITDA = EBIT + ce09`), gli altri spostano un totale e rompono PFN, ROI, indipendenza
  finanziaria e i due modelli di rating in un colpo.
- **La massa non riconosciuta va in un sotto-campo esplicito** (`ce06`, `sp16g`), mai su un
  aggregato: `projection_common.base_bank_debt` assegna alle BANCHE qualunque scarto fra
  `sp16`/`sp17` e la somma dei loro dettagli, e il residuo diventa debito bancario fantasma con
  tanto di piano di rimborso.
- **`data/iv_cee_tree.json` è solo di livello legale, per scelta.** Aggiungere alias di
  sotto-conto sembra un miglioramento ovvio e raddoppia gli importi nell'aggregazione piatta delle
  route A/B, dove padre e figlio verrebbero sommati entrambi. Nessun cancello vede quell'inflazione.
- **I parser per singolo layout di gestionale di `situazione_contabile_parser.py` sono congelati (dal 2026-11): solo
  correzioni di errori; un layout nuovo va nel lettore (`importers/lettore`), mai in un tredicesimo parser.** Sono i
  dodici di `PARSER_DI_LAYOUT` (AGO, DEPI, 8 cifre, verifica I/E, mastri, sub-mastro, SEZBIL, TeamSystem, colonna
  singola, verifica per segno, best-effort, generico). Dal 2026-11-24 il codice sta nel pacchetto
  `importers/situazione_contabile/` (un modulo per formato, le regole a parole chiave in `regole.py`) e
  `situazione_contabile_parser.py` è la facciata che ri-esporta ogni nome: si importa da lì, ma un `monkeypatch`
  va sul modulo del pacchetto dove il chiamante cerca la funzione, altrimenti non sostituisce nulla. Ogni parser in più è un altro insieme di regole di classificazione e
  di quadratura da tenere allineato a mano con le altre: diverge in silenzio, e il file che lo ha motivato quadra mentre
  quelli di un altro gestionale cambiano senza che nessun cancello se ne accorga.
  `tests/test_parser_layout_congelati.py` fallisce se ne compare uno nuovo; non si aggiunge il nome alla tupla per
  farlo tornare verde. → `docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md` §11
- **L'LLM IV-CEE è l'estrattore sbagliato per una situazione contabile.** `extract_pdf_with_llm`
  legge lo schema di legge, non un elenco di conti: su una contrapposte restituisce un'estrazione
  sbilanciata che diventa il generico «Balance sheet does not balance». È l'ultima risorsa **solo**
  quando il deterministico esce davvero vuoto. Ricablarlo come fallback di route C è una tentazione
  ricorrente; l'estrattore giusto per le liste CoGe è il pass CoGe dedicato. Dal 2026-11-24 il codice di
  `pdf_extractor_llm.py` sta nel pacchetto `importers/estrazione_llm/` (IV-CEE in `ivcee.py`, CoGe in `coge.py`,
  totali stampati in `totali_dichiarati.py`); il file resta la facciata, e come per il parser un `monkeypatch` va
  sul modulo dove il chiamante cerca la funzione.
- **L'importatore PDF** (default dal 2026-10-16, rifatto a novembre con le Fasi 0-5 del lettore universale; `IMPORT_MOTORE` assente = questo importatore, `classico` = l'importatore di prima; Anthropic vietato salvo `ANTHROPIC_CONSENTITO=1`, gx10 e MinerU ammessi). Il codice che orchestra i passi sta ancora in `importers/import_snello/` (`import_snello.importa`) e la diagnostica in `validation_report["import_snello"]`: nomi storici del primo «percorso snello», che non è più l'importatore. I passi: prima i lettori deterministici (PDF reso da XBRL
  depositato, schema di legge con o senza dettaglio conti, situazione contabile), **prima** della
  struttura: se uno quadra si adotta a zero chiamate di modello. Altrimenti il modello nomina il
  percorso di legge e, sugli schemi di legge, restituisce l'importo. Il codice chiude con un tappo
  dichiarato su `sp06g`, `sp16g`, `ce06` solo uno scarto di **al massimo 10 €** per controllo, e
  10 € è anche la tolleranza contro i totali stampati dal documento (decisioni del proprietario,
  2026-10-03: oltre, il tappo copriva righe non lette); oltre, una rilettura, poi si salva con lo
  sbilancio dichiarato (esito `"squadrato"`, nessun tappo — Task 17, 2026-09-27: «se il bilancio
  non è quadrato deve essere comunque importato con avviso, l'utente lo correggerà nella tab
  rettifiche»), salvando la lettura **più vicina** fra quella del modello e una deterministica
  vicina ma oltre i 10 € (Task 28). **Salvo uno sbilancio oltre metà del totale attivo stampato**
  (o del lato più grande letto, senza un totale credibile): è una lettura non riuscita e si rifiuta
  (`_rifiuta_lettura_non_riuscita`, decisione del proprietario 2026-11-19: «non ha senso importare
  con sbilanci così elevati»). **Eccezione** (proprietario, 2026-11-23, «per ora importiamo con eccezione»): se il
  documento stampa un totale dei costi della produzione più alto delle voci B lette e quella differenza riporta lo
  sbilancio sotto la metà, si importa con lo sbilancio dichiarato e l'avviso «COSTI DELLA PRODUZIONE NON
  DETTAGLIATI», senza tappo: i costi li inserisce l'utente in Rettifiche. Un documento che si contraddice da solo (attivo ≠ passivo
  stampati, o utile SP ≠ utile CE stampati, entrambi letti dal testo) si importa com'è con un
  avviso che cita i numeri stampati, senza rilettura (sul risultato la nota dice «bilancio
  squadrato di partenza»), **anche oltre metà del totale attivo** (decisione del proprietario 2026-12-22: la ditta
  individuale che non stampa il patrimonio netto): lo sbilancio che il documento stampa non conta per il rifiuto, conta
  solo il resto che non spiega (`verdetti._contraddizione_del_documento`, mai su scansione, OCR o testo corrotto), e una
  lettura fallita sopra un documento sbilanciato resta un rifiuto. Si importano invece mai i conti d'ordine (non sono
  partita doppia), e un subtotale ad asterischi («20/05/**») i cui conti non sommano si ignora: restano i conti
  (`importers/subtotali_stampati.py`, decisioni del proprietario 2026-12-22). Un riepilogo di poche macro-voci tipo export
  xlsx non è un bilancio e si rifiuta (`PDFImportError`). Su uno schema di legge uno squadrato è un
  difetto del lettore da correggere; resta ammesso per bilanci di verifica e sezioni contrapposte.
  Fra i lettori deterministici e il modello c'è il **percorso del lettore** (le foglie del lettore di righe, classe per id dal modello, mai un importo; si adotta solo attraverso lo stesso cancello `deterministico.esito`; interruttore `IMPORT_LETTORE=0`; sulle situazioni contabili prova **prima** di `situazione_contabile_parser`, che resta se il lettore non adotta: `IMPORT_LETTORE_PRIMA`, acceso dal 2026-11-11, `0` = parser prima; le regole del proprietario sulla natura dei conti stanno nelle istruzioni al modello, non in parole chiave — salvo tre che dal 2026-12-22 decide il codice dal testo stampato: spese bancarie sotto un mastro di servizi restano nei servizi, effetti all'incasso fra i crediti, conti del mastro «acconti» fra gli altri debiti (`classifica.py`), perché il modello non è stabile: con le stesse domande, da un giro all'altro, qualche conto cambia voce e i totali quadrano lo stesso — (`importers/lettore/regole_proprietario.py`, `IMPORT_REGOLE_NEL_PROMPT`, acceso dal 2026-11-11); → `docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md` §11, `REGOLE-IMPORT-04-QUADRATURE.md` §14). Il ripiego sull'importatore classico resta solo per un'estrazione vuota, una struttura non
  riconosciuta o un'eccezione imprevista, e si può spegnere: `IMPORT_RIPIEGO_CLASSICO=0` (acceso per
  default) fa uscire un documento che l'importatore non adotta con un `PDFImportError` che ne dice il motivo, prima di salvare qualunque cosa;
  acceso o spento, il motivo si dichiara sempre in `validation_report["import_snello"]["ripiego_classico"]`
  (`usato`, `motivo`). Il divieto di plug e il contratto "riferimenti, non
  importi" valgono per l'importatore classico.

### Quadratura, diagnostica e verdetti
- **Attivo = Passivo = 0 non è una quadratura.** Un'estrazione vuota ha sbilancio zero: senza il
  controllo `is_empty` risulterebbe il bilancio più pulito del corpus.
- **Un difetto che quadra si corregge a monte, non aggiungendo un controllo a valle.** Un bilancio
  letto dall'anno sbagliato è internamente coerente: quadra, e nessun gate lo vede.
- **Un verdetto negativo vuole una contraddizione, non un controllo assente.** Vale in
  `reliability.assess` (`UNRELIABLE` mai per assenza: un controllo mancante dà `DERIVED`), nel
  cancello del riscatto vision (`residual_measured`) e nel gate infrannuale. Un controllo che manca
  è «non lo so», e «non lo so» non blocca.
- **I totali che tornano non provano che un conto sia al suo posto.** Un fondo ammortamento letto come riserva lascia
  identici attivo, passivo e risultato stampati e usciva `verified`. `importers/lettore/sospetti.py` nomina i conti di
  netto e fondi rischi che il loro nome smentisce («CONTI DA CONTROLLARE NEL PASSIVO»): il bilancio esce
  `review_required`, nessun importo si sposta. Non copre `situazione_contabile_parser`. →
  `docs/import/REGOLE-IMPORT-04-QUADRATURE.md` §16
- **Un estrattore dichiara sempre le proprie chiavi diagnostiche, anche a zero**
  (`_unclassified_mass`, `_plug_residual`): a valle una chiave **assente vale zero**, quindi tacere
  equivale a dichiararsi pulito. Vale per chiunque scriva un estrattore nuovo.
- **Una correzione che tocca più campi si applica tutta o niente**, e in caso di errore ripristina
  lo stato di partenza. Il netting dei contro-conti lo fa: un fallimento a metà lascerebbe un foglio
  mezzo nettato **privo** dei marcatori `_contra_*`, e l'assenza di quei marcatori viene letta a
  valle come «su questa route non gira nessuna scansione» — cioè un foglio corrotto declassato in
  silenzio a foglio normale.
- **L'estrazione LLM non è deterministica** (route A/B e pass CoGe): lo stesso file può dare due
  esiti diversi a otto minuti di distanza. Un sospetto di regressione si conferma sul percorso di
  produzione e su più esecuzioni, mai su una sola.

### Indici e report

Regole del lotto 2 fix rilievi (2026-09-26). `calculations/ratios.py`
(`FinancialRatiosCalculator`, servito da
`GET /companies/{id}/scenarios/{scenario_id}/ratios` — rotta senza chiamante da quando la pagina
Indici è stata cancellata, 2026-11-24 — e da `/analysis`; **non** passa da
`report_indicators.py`) e `calculations/report_indicators.py` (Sezione 8/Allegato E del
Business plan) condividono le stesse formule: un cambio qui si vede **su ogni scenario
esistente**, storico compreso, non solo su quelli generati dopo il lotto.

- **Un solo DSO, sui crediti commerciali.** `receivables_turnover_days` legge
  `sp06a_crediti_clienti_breve + sp07a_crediti_clienti_lungo`, non gli aggregati `sp06+sp07`
  (che includono crediti tributari e diversi): su ogni azienda con crediti non commerciali
  dentro sp06/sp07 il DSO scende, sia in Indici sia nel report. **`None`, non zero, quando il
  dettaglio manca** (revisione finale, F1): sp06a+sp07a a zero mentre l'aggregato sp06+sp07 resta
  positivo (import abbreviato/riconciliato, la massa finisce in sp06g/sp07g) non è "zero crediti
  commerciali" — reason `trade_receivables_detail_unavailable`. TdC (turnover crediti) e TdCCN/
  giorni CCN seguono la stessa perimetrazione (F7): vedi la voce «Un solo current ratio» sotto.
  **Il motore governa lo stesso perimetro** (#61 S03/S27, 2026-10-05): senza piano
  `sp06a + sp07a = DSO × ricavi / 360` e `sp06b/c/d/g` restano quelle dell'anno prima, quindi
  con 90 in input il report legge 90 (`details['dso_clienti']` dichiara target, `sp06a`, `sp07a` e
  lo `scarto` quando `sp07a` da sola supera il target). Con un piano `crediti_commerciali` l'identità
  non vale: il DSO derivato resta sull'intero commerciale a breve, il generato cade su `sp06a` e
  `sp06b/c/d/g` ricevono solo la loro quota del residuo del piano.
- **DIO sul consumo di materie, `None` se non positivo.** Il denominatore di
  `inventory_turnover_days` è `ce05_materie_prime + ce10_var_rimanenze_mat_prime` (convenzione
  OIC B11), non il fatturato: comune nei servizi, senza una riga di materie prime distinta, dove
  il DMAG (e `cash_conversion_cycle`, che lo somma) è `None`, mai zero. **Nel motore i giorni di
  magazzino sono in due gruppi** (#62 nota S04): `dio_days` = materie e semilavorati
  (`sp05a + sp05b`) sul consumo, `dio_pf_days` = prodotti finiti e merci (`sp05d`) sui ricavi;
  lavori in corso e acconti (`sp05c`, `sp05e`) hanno giorni dedotti dai ricavi, senza casella. Un
  `dio_days` scritto prima di questo lotto vale ora per il solo primo gruppo: chi ritesta reinserisce il
  DIO in due gruppi (il wizard mostra accanto alla casella il DIO storico di ciascuno).
- **ROD e PFN su un solo perimetro di debito finanziario**: `financial_debt_total` (banche +
  altri finanziatori + obbligazioni, sp16a-c/sp17a-c, somma incondizionata) — prima un ramo
  tagliava fuori gli altri finanziatori quando c'erano già banche, sottostimando ROD e PFN su
  ogni azienda con debito misto. `rod` è `None` (mai zero) a perimetro zero. **ROD sul debito medio** (#61 S11, 2026-10-05): oneri / media del debito finanziario a inizio e fine anno (`FinancialRatiosCalculator(bs, inc, previous_balance_sheet=…)`, passato da `/ratios` e da `analysis_service`, quindi anche dal report); senza SP d'inizio (prima colonna) resta la fine anno, **e così pure quando l'SP d'inizio non ha il dettaglio finanziario** (sp16+sp17 > 0 con le sei sotto-voci a zero, `BalanceSheet.financial_debt_undetailed`: mediare con un'apertura non classificata dimezzerebbe il debito di chiusura e raddoppierebbe il ROD — la media vale solo con entrambi gli estremi dettagliati). La prima colonna cerca l'anno prima **solo a periodo pieno** (`get_fy_full`: un parziale non si media con un fine anno) e la formula, scritta nella colonna, dichiara la media: nessuna reason apposta. La sintesi annuale `/calculations/complete` (e il PDF legacy) resta sulla fine anno; la media vale per `/ratios` e `/analysis`. **`None`, non
  "-cassa"/zero, quando il dettaglio manca** (revisione finale, F1): sp16a/b/c e sp17a/b/c tutti a
  zero mentre l'aggregato sp16+sp17 resta positivo non vuol dire "nessun debito finanziario" —
  vuol dire che l'import non l'ha classificato. PFN, PFN/EBITDA e ROD analitico diventano `None`
  con reason `financial_debt_detail_unavailable`, in `report_indicators.py` (dossier) — dichiarare
  "PFN = -cassa" in quel caso sarebbe un dato inventato su 98% dei bilanci senza dettaglio
  finanziario (stima CLAUDE.md sull'infrannuale, stesso fenomeno).
- **Un solo current ratio, quick ratio, CCN e margine di tesoreria, simmetrici sui ratei.**
  Attivo corrente = sp05+sp06+sp08+sp09+sp10 (sp07 escluso: crediti commerciali a lungo non
  liquidabili nell'anno), passivo corrente = sp16+sp18 (ratei passivi, prima assenti) —
  `attivo_corrente`/`passivo_corrente` in `report_indicators.py`, richiamate anche da `ratios.py`.
  Il margine di tesoreria (`practice.mt`, `WorkingCapitalMetrics.mt`) usa lo stesso passivo
  corrente da revisione finale del lotto 2 (F6): prima toglieva solo `sp16`, un terzo numero
  diverso da CCN/current ratio sullo stesso bilancio. Lo stesso CCN alimenta anche giorni CCN e
  TdCCN (`working_capital_days`, `working_capital_turnover`, F7): non più `BalanceSheet.
  working_capital_net`. Come TdC (turnover crediti), ora sui soli crediti commerciali
  (sp06a+sp07a), non l'aggregato — stessa base del DSO che gli sta accanto in etichetta
  («360/TdC»). **Non toccati apposta**: l'acid test (crediti oltre 12 mesi al numeratore, solo
  `sp16` al denominatore — una definizione classica diversa, non un refuso) e Altman/FGPMI
  (`BalanceSheet.current_assets`/`.current_liabilities`/`.working_capital_net`, definizione
  propria del modello di rating).
- **Indice di indebitamento = debiti totali / patrimonio netto** (`leverage_ratio` ora uguale a
  `debt_to_equity`, un solo calcolo): prima era immobilizzazioni/PN, una leva sugli investimenti
  sotto l'etichetta "Indice di Indebitamento" dell'Allegato E. **La leva finanziaria
  (`financial_leverage_effect`) è TA/PN** (#62 S20: prima (PC+PF)/PN, cioè debiti / PN, un secondo nome dell'indice di indebitamento), «TA/CN» in Indici,
  formato rapporto.
- **Copertura delle immobilizzazioni include il TFR** nel numeratore (patrimonio netto + debiti
  oltre 12 mesi + TFR): fonte consolidata come il debito a lungo, prima ne restava fuori.
- **ROD, DIO, spread e ciclo di conversione del denaro sono `None` a denominatore non positivo,
  mai zero** — anche in Indici: i quattro campi diventano `Optional` in `ratios.py`,
  `schemas/calculations.py` e `frontend/types/api.ts`, e `calculation_service.py` non li
  riscrive più a `0.0`. A schermo: «n.d.».
- **DSCR vero, non un proxy**: `(MOL − imposte) / (oneri finanziari + quota capitale delle rate
  dei piani)`. Decisione del proprietario 2026-09-26 (F2): sugli anni di piano la quota capitale
  viene da `ForecastYear.engine_meta['rimborsi_piano']` del motore — le sole rate di uno
  scadenziamento vero (contratti bancari, pregresso bancario su piano anni, altri finanziatori),
  mai il rimborso di uno scoperto, di un fido o dello sweep di cassa: un rendiconto-derivato le
  mischiava nella stessa riga, e uno scenario con crescita −40/+80/0 e scoperto concesso faceva
  crollare il DSCR da 3,29× a 0,90× solo per il rimborso dello scoperto, senza alcuna rata
  contrattuale in più. `None` (`rimborsi_piano_non_disponibile`) senza `rimborsi_piano`
  dichiarato (nessun `engine_meta`, o un motore più vecchio di questa correzione). Sulla colonna
  base/storica la quota resta quella di prima, da `financing.third_party_funds.decreases` del
  rendiconto dettagliato — `None` (`cashflow_unavailable`) quando il periodo non ha un rendiconto
  (prima colonna storica, periodi infrannuale `observed`/`adjusted`), `None`
  (`rimborsi_non_determinabili`) quando `erogazioni_incoerenti` è vero.
- **Il rendiconto separa erogazioni e rimborsi quando l'anno le dichiara**:
  `ForecastYear.engine_meta['erogazioni']` (prestiti nuovi, altri finanziatori, tiraggio fidi e
  scoperto generato nell'anno, dal motore) pilota `DetailedCashFlowCalculator` a mostrare due
  righe invece di una netta; `erogazioni_incoerenti` (in `FinancingActivities`) segnala quando le
  erogazioni note non bastano a spiegare l'aumento di debito, e in quel caso si ripiega sulla riga
  netta di sempre. `engine_meta` `NULL` (scenari pre-lotto, anni infrannuale) = nessuna
  separazione, comportamento identico a prima. **Vale su entrambe le pagine che leggono il
  rendiconto** (revisione finale, F3): `/analysis` (`analysis_service.py`) e la pagina Rendiconto
  (`GET /scenarios/{id}/detailed-cashflow`, `calculation_service.
  calculate_detailed_cashflow_historical_and_forecast`) — questa seconda restava al netto perché
  non passava `erogazioni=` al calcolatore, mostrando un numero diverso da `/analysis` sullo
  stesso scenario.
- **Il punto di pareggio degli anni di piano viene dal motore**,
  `ForecastYear.engine_meta['pareggio']` (`costi_variabili`, `costi_fissi_operativi`,
  `fatturato_pareggio`, `margine_sicurezza_pct`), non più dalla ripartizione fissa 60/40 costi
  fissi/variabili. `None` con `engine_meta_missing` (nessun `engine_meta`, scenari pre-lotto) o
  `pareggio_non_definito` (`costi_variabili`/`costi_fissi_operativi` nulli, tipicamente ce05/ce06
  sotto override) — mai un numero ricalcolato al posto di quello dichiarato. Decisione del
  proprietario 2026-09-26 (F5): la colonna base/storica applica ORA la STESSA regola
  (`calculations.projection_common.punto_di_pareggio`, un'unica implementazione condivisa) al CE
  di base, con le quote fisso/variabile di ce05/ce06 del PRIMO anno di piano — mai più il 60/40
  spalmato anche su ce07/ce08/ce12 (che il motore tratta come interamente fissi): a crescita zero
  quella vecchia ripartizione rendeva le due colonne incomparabili, e il testo raccontava un finto
  risanamento («negativo nell'anno base ... positivo dal primo anno di piano»). Senza ipotesi di
  piano salvate: 60/40 di default, applicato solo a ce05/ce06.
- **A01-bis, un secondo avviso di previsionale vecchio**: `engine_version_stale` (severità
  `error`, come `forecast_stale`) blocca il "finale" del Business plan quando un `ForecastYear`
  porta un `engine_version` inferiore a quello corrente — mai per l'infrannuale. In intestazione
  solo la forma corta («BOZZA · da rigenerare»: la frase intera troncherebbe il nome azienda), le
  frasi intere della spec una per riga in copertina. Su un budget `engine_meta`
  `NULL` o senza `engine_version` = «da rigenerare» (decisione del proprietario, 2026-10-05: i dati vecchi
  non contano); sull'infrannuale nessun avviso.
- **C09**: la frase sugli oneri finanziari sul MOL parte dal valore della colonna base/storica
  (`of_mol`) quando la base la dichiara, non più dal primo anno di piano; senza `of_mol` in base,
  ripiega sul primo anno di piano come prima.

### Previsionale
- **Un verdetto di inaffidabilità blocca il previsionale, mai il salvataggio.** Le Rettifiche
  lavorano su un `FinancialYear` già persistito: un file non salvato sarebbe incorreggibile per
  sempre.
- **Chi chiama l'endpoint bulk delle assumptions deve leggere `forecast_generated`, non l'HTTP
  200.** Un previsionale rifiutato torna comunque 200, con `success: true` e la ragione in
  `message`. Non fidarsi nemmeno di `forecast_years`: nella risposta di fallimento contiene gli
  anni delle **ipotesi salvate**, non degli anni prodotti — a restare vuoto è
  `analysis.forecast_years` della `GET` successiva. Ignorarlo dipinge una colonna Proiezione
  vuota sotto un toast verde. `PATCH /ce-override` e `POST /generate`, sullo stesso motore e
  sullo stesso errore, rispondono invece 4xx/5xx. Un input che le rotte tipizzate rifiutano non
  arriva fin li': il bulk valida ogni riga con `BudgetAssumptionsBulkRow` e la contiguita' degli
  anni **prima** di cancellare, e risponde **422** con `detail.errori`
  (`{forecast_year, campo, messaggio}`, in italiano) senza salvare nulla.
  → `docs/import/REGOLE-IMPORT-05-INFRANNUALE.md` §6, `docs/budget/API-PREVISIONALE.md` §1
- **Un override di cella rifiutato dal motore non resta persistito** — vale per SP Prev.
  (`PATCH /sp-override`, un solo lotto per tutti gli anni toccati) e CE Prev. (`PATCH /ce-override`),
  **non** per il bulk (bullet sopra, che resta diverso di proposito). Le due chiamate salvano e
  rigenerano nella STESSA transazione (`assumptions_service.apply_sp_overrides`/`apply_ce_overrides`;
  `PUT /assumptions/{year}` fa lo stesso con `update_single_year_assumptions`, ma nessuna schermata
  la chiama piu'): una
  generazione respinta fa `db.rollback()` di tutto cio' che quella chiamata ha applicato, quindi
  una `GET` successiva legge le ipotesi esattamente come prima del tentativo. Prima di questo,
  entrambe le rotte facevano `commit()` dell'override **prima** di provare a rigenerare: un
  fallimento lasciava comunque il valore rifiutato scritto in `sp_overrides`/`ce*_override` —
  invisibile, perche' il client scarta la modifica e mostra il previsionale vecchio (lo scenario
  sembra intatto), ma ogni generazione successiva falliva con lo stesso errore finche' l'utente
  non toccava di nuovo proprio quella cella, che pero' a schermo non vedeva diversa dalle altre.
- **Un override vince sulla percentuale di crescita, e sopravvive al salvataggio.** «Salva e
  Calcola Previsionale» non ne azzera nessuno: si può cambiare `revenue_growth_pct` quanto si
  vuole e vedere il previsionale non muoversi. Solo la casella *«Azzera le modifiche manuali del
  CE previsionale»* del dialogo Ricalcola li cancella — e cancella le sole colonne il cui nome
  finisce per `_override`: `sp_overrides` (il sacco JSON scritto da `/forecast/balance`) **non
  viene toccato**. Sul previsionale a saldo + acconto un override di `sp16e` o `sp06e` si porta
  anche all'anno dopo: dopo gli override il motore riallinea al persistito `details['imposte']`
  e le righe di `details['pregresso']` (`_realign_sp_declarations`), e l'anno N+1 legge saldo e
  credito d'apertura da lì. Il credito forzato riempie prima `opening_credit_left`, poi
  `generated_credit`: la ripartizione è solo dichiarativa, perché N+1 ne legge la somma.
- **Sulle righe a giorni un override vale un anno.** `sp06a` (i crediti verso clienti, governati dal
  DSO; `sp06b/c/d/g` non sono più righe a giorni: restano quelle dell'anno prima, o seguono il
  residuo del piano; `sp06e` e `sp06f` seguono la posizione tributaria e le imposte differite)
  e `sp16d` (DPO) si ricalcolano ogni anno dalla formula dei giorni, non da `prev`: un
  `sp_overrides` nell'anno N fissa lo stock di N, e dall'anno N+1 la riga torna quella senza
  override. La differenza rientra come variazione del circolante dell'anno dopo, che il
  rendiconto mostra come flusso operativo: non sparisce. Vale con piano e senza, ed era così già
  prima del lotto. Le righe che crescono da `prev` (`sp16f`, `sp16g`, il lato oltre senza piano)
  portano invece l'override avanti. La riga di
  `details['pregresso']['crediti_commerciali']` segue il persistito anche nell'anno
  dell'override, con piano e senza (`_realign_sp_declarations`). Un override che
  porterebbe la parte commerciale sotto il residuo a breve del piano si rifiuta,
  come i quattro saldi di debito.
- **`sp_overrides` clampa a zero i valori negativi** (tranne `sp13_utile_perdita` e
  `sp12h_riserva_neg_azioni_proprie`) e **ignora in silenzio** una chiave che non esiste nel
  risultato: un override negativo, o scritto male, non dà errore — dà uno zero. Un override che
  **squilibra il foglio** invece non si chiude più con una cassa a zero: sul previsionale il
  fabbisogno si misura **una volta sola, dopo l'override**, nel ricalcolo finale della cassa
  (`_normalize_balance_sheet_cents(recompute_cash=True)` → `_Overdraft.copri`) — solleva, o diventa
  scoperto se concesso. Prima il ricalcolo scavalcava il clamp e persisteva `sp09` negativa sotto un
  `forecast_generated: True` (difetto §11.1 della spec del lotto); e un plug che accendeva scoperto
  PRIMA dell'override lasciava poi convivere cassa e scoperto. Un override di `sp16a`/`sp16` che
  lascerebbe un fabbisogno si rifiuta: nessuno scoperto ci sta senza superare il totale forzato.
  Un override dell'**aggregato** `sp16`/`sp17` senza override sulle sue voci mette la differenza
  su `sp16g`/`sp17g`, mai sui debiti finanziari; se quel secchio è governato da un piano
  `altri_debiti` o da un'indicizzazione il motore **rifiuta** l'override (400 su
  `PATCH /sp-override`, `forecast_generated: false` sul bulk; `_normalize_balance_sheet_cents`).
  Prima di questo giro la stessa massa finiva su `sp16c` — obbligazioni inventate — e per un
  commit era stata cancellata in silenzio.
- **Un override su una riga che un piano rigenera si rifiuta, in qualunque anno
  del piano** (`_LATO_OLTRE_GOVERNATO_DA_PIANO`): la cella resta salvata, l'anno
  dopo la riscrive il calendario del piano e la cassa assorbe la differenza
  senza alcun flusso — il foglio quadra e nessuna rete lo vede, perché le reti
  confrontano ciò che il piano dichiara con ciò che viene persistito, e qui le
  due cose coincidono comunque. Rigovernate: `sp17d`/`sp17f`/`sp17g` coi
  rispettivi piani, `sp17e` anche senza piano quando l'anno che lo leggerebbe è
  in `saldo_acconto` (in via manuale no: lì la riga cresce da `prev` e
  l'override sopravvive), e tutta la famiglia `sp07`+`sp07a/b/c/d/g` col piano
  dei crediti. Non `sp07e`/`sp07f`, che il calendario non tocca. Il messaggio
  nomina il saldo con l'articolo giusto (`_PREGRESSO_ARTICOLI`), il passo del wizard che lo scadenzia
  (5 «Patrimoniale pregresso», tributari compresi) e la via d'uscita
  (`value: null`), perché un override proibito avvelena ogni `PATCH` successivo
  sullo stesso scenario anche su un'altra cella. Il bulk risponde comunque **200** con
  `forecast_generated: false` e l'override lo salva lo stesso; `PATCH /sp-override` risponde 400
  e annulla il lotto. Lo stesso rifiuto colpisce il lato **breve** di un saldo con piano, ma solo
  quando il valore forzato scende sotto la rata dovuta l'anno dopo (`residual_short` del
  calendario, `_residuo_breve_piano`): sopra quella quota l'override è lecito e si porta avanti
  come stato d'apertura, sotto il calendario ripristinerebbe la quota e la stessa rata uscirebbe
  due volte. Per i tributari in via manuale il lato breve resta esente: lì la guardia è il
  rifiuto sul totale `sp16e + sp17e` (bullet «Un anno manuale non scarica il piano
  tributario», più sotto).
- **`POST /preview` non scrive nulla e risponde 200 anche a un piano che si ferma**: leggere
  `error`, non lo status. Gli anni in `forecast_years` sono quelli calcolati prima dell'errore, non
  quelli chiesti: chi guarda solo lo status disegna un'anteprima monca come se fosse completa.
- **Lo slider della quota fissa scrive tutti gli anni di piano** (`fixed_*_percentage`): il
  modello è per anno, l'interfaccia no. Uno scenario con valori diversi fra anni mostra un
  avviso e viene allineato al primo tocco.
- **`tax_rate` è l'aliquota applicata, così com'è** (commercialista, 2026-09-18). Prima
  l'effettiva dell'anno base vinceva in silenzio, e con un anno base promosso era l'aliquota della
  proiezione. Ora il wizard la **propone** dall'ultimo consuntivo depositato e l'utente la tiene o
  la cambia; uno scenario nuovo nasce con la proposta, gli anni aggiunti ereditano quella del
  piano. Gli scenari salvati prima vanno migrati una volta (`scripts/migra_imposte_commercialista.py`,
  prova per default, `--apply` per scrivere): senza, applicano il 27,9 salvato invece dell'effettiva.
- **La casella «Debiti previdenziali scalano col costo del personale» non esiste più** (A06, lotto 3
  fix rilievi, 2026-09-26, decisione del proprietario). Il doppio comando che duplicava
  `sp_indexing` è sparito dal wizard, e il motore **ignora** `previdenza_scales_with_personnel`
  (resta nel modello/schema per compatibilità, ma un client vecchio che lo manda `true` non cambia
  più nulla): l'unico modo di agganciare `sp16f`/`sp17f` al personale è la tendina, driver
  `personale`, esattamente come le altre undici voci minori indicizzabili. Gli scenari salvati col
  solo flag acceso vanno migrati una volta (`python -m scripts.migra_previdenza_tendina [db]
  --apply`, prova per default): senza, uno scenario che aveva la casella accesa perde l'aggancio al
  personale — `sp16f`/`sp17f` tornano a restare fermi (o a seguire la propria `sp*_growth_pct`),
  invece di scalare col costo del personale come facevano prima.
- **Le imposte anticipate non passano dal conto economico** (commercialista, 2026-09-18).
  `sp06f`/`sp07f` restano quelle del consuntivo per tutto il piano: la griglia delle differenze
  temporanee e `sp06f_growth_pct` non esistono più a schermo e il motore li ignora. Si cambiano
  solo con un override dello SP previsionale, che ha **la cassa** come contropartita anche negli
  anni successivi (`_apply_sp_overrides`); `sp12e` altre riserve resta alla base storica. Il fondo
  imposte differite (`sp14b`) segue `sp14` come sempre.
- **Il rendiconto ha una riga propria per la posizione tributaria**: `delta_tax` =
  Δ(`sp16e`+`sp17e`) − Δ(`sp06e`+`sp07e`), tolta da crediti, debiti e altre variazioni del
  circolante (`backend/app/calculations/cashflow_detailed.py`); il totale del circolante non cambia.
  **«Imposte sul reddito pagate» = i versamenti del motore** (#62 S13): saldo + acconti + rate −
  credito compensato − credito storico compensato, da `ForecastYear.engine_meta['imposte_versate']`
  (`None` in via manuale e sulle righe senza firma: il rendiconto resta com'era), con `delta_tax` che
  assorbe la differenza; la cassa non cambia, solo la riga in cui compare. Su entrambe le pagine
  che leggono il rendiconto, come per le erogazioni.
  Il catalogo del dossier si rigenera da `report-cashflow.tsx` con
  `node tools/final_report/export_catalog.cjs`, che legge solo righe `get: (cf) => cf.<percorso>,`.
- **Le imposte si pagano a saldo + acconto, non ad accumulo, e ogni anno debito e credito
  dell'anno prima si chiudono** (commercialista, 2026-09-18). Il debito tributario generato a fine
  anno N esce come saldo per intero nell'anno N+1; il credito da acconti di N si **compensa per
  intero** in N+1 (`credito_compensato`), anche oltre gli acconti — non resta in `sp06e` a
  trascinarsi. I crediti tributari del consuntivo (IVA, ritenute…) stanno **fuori** dal
  meccanismo: costanti per tutto il piano (`crediti_tributari_consuntivo` in `details['imposte']`),
  e un override di `sp06e` riempie prima quella quota. L'acconto di N è di default il 100% dell'imposta N−1, o l'importo esplicito di
  `tax_advances_paid` se **maggiore di zero**: zero in quella casella non vuol dire «zero
  acconti», vuol dire «non dichiarato», e ricade sulla percentuale
  (`tax_settlement_saldo_acconto`, `calculations/projection_common.py`). Il debito generato
  **Compensazione a scelta** (#62 S14/S18, `compensa_crediti_tributari`, casella «compensa il credito
  residuo con le imposte da versare» al passo 5, falsa di default): il credito tributario del
  consuntivo che il piano non incassa si scala da saldo, acconti e rate fino a capienza
  (`credito_storico_compensato`); il debito generato non cambia, calano insieme credito e imposte
  versate. Col piano `crediti_tributari_breve` la compensazione si accumula in
  `credito_storico_compensato_cumulato`, al massimo il residuo del piano; in via manuale non vale
  e lo dichiara (`compensazione_ignorata`). Un acconto inserito sotto sia all'imposta dell'anno prima
  sia a quella dell'anno è solo segnalato (`avviso_acconti`, #62 S28): nessun numero si muove. Il debito generato
  nasce già quantizzato al centesimo nel kernel: è la cifra di bilancio che N+1 usa come
  `saldo_due`, non una misura descrittiva a precisione libera. Prima di questo
  lotto le imposte si accumulavano e non uscivano mai: la cassa proiettata era gonfiata di
  un'imposta all'anno, ed era un difetto che quadrava — nessun controllo se ne accorgeva.
- **Un anno manuale non scarica il piano tributario sull'anno automatico.** Se un anno in via
  manuale è seguito da un anno automatico con piano tributario, il saldo dovuto si ricostruisce
  dal **totale** di debito tributario che l'anno manuale lascia in bilancio (`sp16e + sp17e`):
  se quel totale è **inferiore** al rateizzato ancora aperto all'inizio dell'anno automatico il
  calendario ripartirebbe intero, la stessa rata uscirebbe due volte e la cassa assorbirebbe la
  differenza senza alcun flusso — il motore lo rifiuta con un errore in italiano che nomina
  l'anno manuale e l'anno che riparte dal piano. Tre vie d'uscita: tenere in via manuale anche
  l'anno che riparte; lasciare nell'anno manuale un debito tributario (`sp16e + sp17e`, per
  percentuale o per override) non inferiore al rateizzato aperto; modificare il piano nel passo
  «Patrimoniale pregresso». In un anno manuale l'override del lato breve tributario resta comunque libero,
  come prima: il rifiuto guarda il totale che l'anno dopo legge davvero, non il lato singolo.
- **Un saldo con un piano ha il lato lungo interamente pregresso.** Il motore rigenera dalla
  formula di oggi solo il lato a breve (generato + il residuo dovuto l'anno dopo); il resto del
  residuo, oltre l'esercizio, resta lì per tutto il piano e la percentuale di crescita di quella
  voce (`receivables_long_growth_pct`, o `sp17d`/`sp17f`/`sp17g_growth_pct`) smette di applicarsi — sostituita di
  peso dal residuo lungo (`_calculate_balance_sheet` in `calculations/forecast_engine.py`, blocco
  `crediti_commerciali` per i crediti, blocchi `debiti_fornitori`/`debiti_previdenziali`/`altri_debiti`
  per fornitori/previdenziali/altri debiti). Il piano `crediti_tributari_lungo` rigenera
  `sp07e_crediti_tributari_lungo` dal residuo del calendario; quello
  `crediti_tributari_breve` scadenzia la sola componente storica di `sp06e`, che può includere
  anche credito generato dalle imposte. Un override di `sp07e` con il relativo piano attivo è
  rifiutato, perché il calendario lo cancellerebbe nell'anno successivo.
  `details['pregresso'][saldo]['mode']` vale `"runoff"`
  quando è così, `"legacy"` (formule di oggi, intere) quando il saldo non ha un piano.
- **Un previsionale mostrato può essere più vecchio delle ipotesi salvate, e si dichiara.**
  `forecast_stale` in `/analysis` è `true` quando l'ultima scrittura delle ipotesi è successiva
  all'ultima generazione riuscita — capita perché il bulk risponde 200 anche a una generazione
  respinta, e per costruzione sul percorso `auto_generate=false`
  (`backend/app/services/forecast_freshness.py`, richiamato da `analysis_service.py`). Nessun
  `ForecastYear` o nessuna ipotesi ⇒ `false`: un controllo che manca è «non lo so», mai un
  verdetto negativo. `assumptions_updated_at`/`forecast_updated_at` escono **UTC esplicito con
  la `Z`**: le colonne sono `datetime.utcnow()` ingenuo, ed emetterle senza dichiarare il fuso le
  farebbe leggere come ora locale da `Date.parse` (misurato: `08:00` diventerebbe `06:00Z` in
  Europe/Rome). **Vale anche per le rettifiche** (#67, 2026-12-18): una modifica di SP o CE dei bilanci da
  cui il motore parte (anno base del budget; parziale e riferimento dell'infrannuale, scelti come li sceglie
  il motore, `forecast_freshness.source_years`) dopo la generazione rende `forecast_stale` vero, col motivo
  in `forecast_stale_reasons` (`ipotesi`/`rettifiche`) e la data in `sources_updated_at`. Conta la data di
  `BalanceSheet`/`IncomeStatement`, **non** quella del `FinancialYear`: `PUT /adjustments` riscrive sempre i
  metadati di validazione, mentre SP e CE cambiano data solo se cambia un importo (SQLAlchemy non manda
  l'UPDATE di un valore uguale), quindi una conferma senza modifiche non dichiara nulla. Solo avviso, mai
  rigenerazione automatica (decisione del proprietario): il Business plan resta bloccato, il promote rifiuta,
  le pagine mostrano `ForecastStaleBanner` con «Rigenera» quando il motivo è solo la rettifica.
- **Promuovere una proiezione CANCELLA il `FinancialYear` annuale già esistente** per quella
  azienda e quell'anno (`period_months` `NULL` o `12`), con BS e IS in cascata: anche se era
  stato importato a mano. La cancellazione è dentro la stessa transazione della copia, quindi un
  fallimento la annulla; un promote riuscito no.
- **Il centesimo di quadratura dello SP si posa solo su un campo neutro del proprio gruppo**
  (`ForecastEngine._CAMPI_NEUTRI_RESIDUO`), mai su un debito finanziario, un credito o fondo
  fiscale, una riserva negativa: attraversare un confine di KPI cambia PFN e rendiconto di un
  centesimo senza che nessun controllo lo veda. Se ogni campo neutro è già scritto da un piano, il
  centesimo si posa sul primo e `details['residuo_quadratura']` lo dichiara con
  `campo_dichiarato: true`.
- **Una liquidazione TFR oltre il fondo disponibile si rifiuta** (`tfr_payments`,
  `details['tfr']`): clamparla lascerebbe in cassa un'uscita mai avvenuta.
- **Lotto 1 fix rilievi (2026-09-26): sette regole del motore cambiano numeri su scenari esistenti,
  e ognuna dichiara la propria diagnostica — una chiave assente non va letta come «tutto regolare».**
  TFR (`ce08a`) è sempre `ce08b/13,5`, non più capato al residuo del personale: se supera il totale,
  questo si ricompone come somma e `ce08d` va a zero (`details['personale_ricomposto']`, `None`
  quando non serve ricomporre — un `ce08_override` invece vince e limita `ce08a`,
  `tfr_limitato: true`). **Dal 2026-10-05 (#61 S06) il ramo normale è un altro**: quando l'anno prima ha
  i salari (`ce08b > 0`) e non c'è `ce08_override`, ogni componente cresce con
  `personnel_growth_pct` e `ce08` è la **somma** (TFR di legge compreso), non più «anno prima × crescita»;
  `details['personale']` dichiara `modo` (`componenti`/`aggregato`/`override`), `ce08_ipotesi`, `ce08`,
  `differenza`, `tfr_limitato`. Con la sola aggregata a bilancio resta il ramo di prima. Gli ammortamenti tengono separati il residuo dei cespiti esistenti e quello
  di ogni nuovo investimento (`details['ammortamenti']`), e un nuovo investimento entra a metà
  aliquota il primo anno: un anno con investimenti mostra quindi meno ammortamento e più utile
  imponibile di prima. `ce10_var_rimanenze_mat_prime` si deriva ora dallo stato patrimoniale delle
  sole materie (`sp05a`, `details['rimanenze_materie']`) — corretto dal rilievo M7 della revisione
  finale, 2026-09-26: **prima `ce10` restava costante al valore dell'anno base**, ed erano invece le
  rimanenze (`sp05`) a seguire i ricavi, non il contrario. Un `ce10_override` oltre
  la giacenza in apertura si rifiuta con un errore italiano, non clampa a zero. I proventi/oneri
  straordinari (`ce18`, `ce19`) valgono zero in ogni anno di piano salvo override esplicito: non si
  ripetono più dall'anno base. Un contratto scadenziato a mano (`repayments`) che nell'ultimo anno
  di piano non copre l'anno dopo ripete l'ultima rata a breve invece di lasciare l'intero residuo a
  lungo termine oltre l'orizzonte — sempre per gli `altri_finanziatori`, e per i contratti bancari
  pregressi **solo sotto il regime esplicito dei fidi**: fuori da lì il breve pregresso resta quanto
  il bilancio già porta (`sp16a`), invariato dalla lista di rimborsi, e la riga dichiara
  `rata_ripetuta: false` (restretto dal rilievo M1 della revisione finale, 2026-09-26 — dichiarare
  `true` lì suggeriva un movimento che non c'era). Un prestito bancario NUOVO non ha mai una lista
  di rimborsi scritta a mano: la validazione bulk la rifiuta (`repayments` vale solo sul residuo
  pregresso). Diagnostica in `details['debito_bancario']['contratti']` e in
  `details['altri_finanziatori']['contratti']`. Con un piano `crediti_commerciali`, l'incasso della
  massa oltre 12 mesi consuma prima `sp07a` (clienti), poi le altre sotto-voci in ordine, mai sotto
  zero — non più un riparto proporzionale che spostava la riga sbagliata quando clienti e altri
  crediti oltre 12 mesi convivono (`_consuma_in_ordine`). → sezione «Forecasting Engine (Budget)»
  sopra per i dettagli di ciascuna regola.
- **Riserva legale** (#62 S29, decisione del proprietario 2026-10-05): ogni anno di piano il 5%
  dell'utile dell'anno prima passa da `sp12g` a `sp12c` finché la riserva non raggiunge il 20% del
  capitale (`sp11`), al centesimo; una perdita non accantona. Il movimento sta dentro il PN: totale
  e cassa non cambiano, ma `sp12c`/`sp12g` sì, su ogni scenario esistente. Si dichiara in
  `details['riserva_legale']` (`utile`, `quota`, `tetto`, `raggiunto`); `sp12c` non ha un campo
  d'ipotesi, si forza solo con un override SP.
- **Gli avvisi del motore passano per `details['avvisi']`**, una lista di frasi italiane sempre
  presente (anche vuota), persistita in `ForecastYear.engine_meta['avvisi']`; il report la legge come
  diagnostica `engine_avviso` di severità `info` (non tiene il documento in bozza) e la mostra nella
  sezione 10 «Avvisi del motore» (`BusinessPlanData.avvisi_motore`). Le chiavi strutturate restano a
  fianco: `details['avviso_rimanenze']`, `details['imposte']['avviso_acconti']`,
  `details['avviso_altri_debiti_breve']`. Un avviso non cambia un numero: segnala una scelta (giorni di
  magazzino che spostano il CE, acconti sotto il minimo, altri debiti passati da oltre a entro 12
  mesi dell'anno prima annuale, `get_fy_full`) che l'utente tiene o corregge.
- **`ForecastYear.engine_meta` `NULL` su uno scenario budget vale «da rigenerare»** (decisione del
  proprietario, 2026-10-05, #61: i dati vecchi non contano; prima era «non lo so»). Sull'infrannuale
  non c'è alcun avviso. Gli avvisi del motore passano per un canale solo, `details['avvisi']`
  (lista sempre presente, anche vuota), persistito in `engine_meta['avvisi']`.

### Frontend
- **`PraticaProvider` sta SOPRA `AppProvider`** in `app/layout.tsx`. È quell'ordine a rendere
  legale la `usePratica()` che `AppContext` chiama per cedere alla pratica il possesso della
  selezione azienda; invertirlo fa lanciare il context al mount e l'app non parte.
- **Lo stato persistito si legge in un `useEffect`, mai nell'inizializzatore di `useState`** (Next
  sbaglia l'idratazione), **e si scrive in un `useEffect` su `[pratica]`**, mai dentro un updater
  di `setState` (`reactStrictMode` invoca gli updater due volte in sviluppo). Quell'effetto è
  autoritativo anche per la **rimozione**: separarla farebbe riscrivere la entry appena cancellata
  da un `exitPratica()` di un componente figlio nello stesso commit.
- **Il gate del percorso non è un confine di autorizzazione.** `blockedStep` e lo stepper leggono
  la stessa cache in `localStorage`, non il server: se la cache dice «confermato» e il server dice
  il contrario, si passa. È deliberato (essere più severi produrrebbe falsi blocchi) e va tenuto a
  mente prima di appoggiarci sopra qualcosa che debba davvero reggere.
- **`lib/pratica-*` non importa mai da `app/` o da `components/`.** È ciò che tiene quei moduli
  testabili in `environment: node` e senza cicli di import; l'unica dipendenza verso l'alto
  ammessa è un `import type`.
- **Un salvataggio che il server ha rifiutato non si applica mai localmente.**
  `useRettificheYear.save()` e `.reset()` restituiscono `false` (toast già mostrato), e ogni
  chiamante che muta giornale o stato deve uscire su `false`. Prima di questa regola un 400 del
  backend compariva nel giornale come una rettifica riuscita.
- **La guardia su `PUT /adjustments` è relativa, non assoluta**: rifiuta ciò che **peggiora**
  sbilancio, identità CE↔`sp13` o coerenza aggregati/dettagli, non ciò che è già sbagliato.
  Renderla assoluta renderebbe incorreggibile per sempre ogni import già sbilanciato — che è
  esattamente il file per cui le Rettifiche esistono.
- **`original_*_snapshot` è catturato grezzo dal server**, prima che `reconcileSubfields` giri lato
  client. Su un import per soli aggregati (abbreviato) rimandarlo tale e quale **allarga** il
  divario aggregati/dettagli e la guardia lo respinge: `reset()` deve riconciliare una **copia**
  (mai mutare `data.original_*`, riletto a ogni ripristino successivo) prima di inviare.
- **Un delta registrato su un campo aggregato viene cancellato in silenzio.** `recalcAggregates`
  ricostruisce `sp04`, `sp05`, `sp06`, `sp07`, `sp12`, `sp16`, `sp17`, `ce08`, `ce09`, `ce17` dai
  sotto-campi e `sp13` dal CE: per questo stanno in `NON_POSTABLE_FIELDS`. Toglierne uno produce
  rettifiche che spariscono senza errore.
- **Lo stato di un foglio caricato si azzera al cambio di identità** (`[companyId, year,
  periodMonths]`). Senza, si scrivono i valori di un periodo dentro il `FinancialYear` di un altro:
  il backend risolve esattamente il record che gli è stato chiesto, il foglio quadra, e nessun
  controllo se ne accorge — un record parziale e uno annuale **coesistono di proposito** per lo
  stesso anno.
- **Un hook che restituisce un oggetto letterale non va mai messo intero in un array di dipendenze
  `useEffect`**: l'identità cambia a ogni render, l'effetto si ri-innesca da solo — anche per il
  `setLoading` che lui stesso ha provocato — e raddoppia le chiamate di rete. Dipendere dai singoli
  campi (`storico.data`, `storico.load`, …); gli `eslint-disable` su quegli effetti sono deliberati.
  Vale anche per l'oggetto `pratica`: cambia identità a **ogni** `updatePratica`, quindi un effetto
  che lo osserva intero riparte pure quando il campo che gli interessa non si è mosso — si dipende
  dagli scalari (`pratica?.companyId`).
- **Un effetto non dipende mai da ciò che lui stesso scrive, nemmeno attraverso una `useMemo`.**
  Il campo «Numero di anni da prevedere» aveva `forecastYears` (una `useMemo` su `numYears`) fra le
  dipendenze dell'effetto che si chiudeva con `setNumYears(data.length || 3)`: il valore tornava
  indietro dopo ~230 ms, senza un errore, e il piano a 5 anni non era impostabile da nessuna
  schermata. Le due cose vanno separate — l'idratazione fissa l'orizzonte **una volta**, un secondo
  effetto reagisce all'orizzonte senza toccarlo, e la sua funzione pura restituisce lo stato
  **ricevuto** quando non c'è nulla da aggiungere (`lib/budget-horizon.ts`), così React esce
  dall'aggiornamento e l'effetto non riparte.
- **Accorciare l'orizzonte di un piano non basta a cancellare gli anni in più.** La generazione fa
  l'upsert dei soli anni che hanno un'ipotesi, quindi da 5 anni a 3 restano due anni fantasma coi
  numeri del salvataggio precedente, che /analysis, il rendiconto e il report continuano a mostrare.
  `prune_out_of_plan_forecast_years` li toglie, e va chiamata in **due** punti: dentro
  `generate_forecast` (per `POST /generate`) e nel servizio delle assumptions **dentro la stessa
  transazione del salvataggio**, prima del commit — perché con `auto_generate=false` il motore non
  gira affatto, e se la generazione fallisce la sua transazione viene annullata mentre le ipotesi
  restano salvate; dopo il commit, invece, una `DELETE` fallita darebbe un 500 «errore nel
  salvataggio» su ipotesi già persistite. Un elenco di anni vuoto non cancella nulla: è assenza di
  informazione, non un piano a zero anni.
- **Aggiungere una voce a SP o CE non è un'operazione a un file solo.** Serve il codice negli
  elenchi, il padre, l'etichetta e la riga del Confronto: saltarne uno produce una voce che non
  compare da nessuna parte, senza alcun errore. La tabella completa è nella sezione «Layout SP/CE»
  qui sotto — una versione precedente di questo file diceva che bastava il catalogo, ed era falsa.
- **Una sotto-voce nuova va aggiunta anche a `reconcileSubfields`.** Se entra in un aggregato
  riconciliato (`sp04`, `sp05`, `sp06`, `sp07`, `sp12`, `sp16`, `sp17`, `ce08`, `ce09`) ma non nella
  lista dei dettagli di quell'aggregato, il suo importo viene contato **due volte**: il secchio
  «altri» riassorbe il divario. Gli aggregati continuano a quadrare e il foglio pareggia; sbagliano
  solo le righe di dettaglio, cioè quelle che l'utente legge.
- **I due spazi iniziali di un'etichetta di prospetto sono comportamento, non estetica.**
  `/forecast/balance` e `report-appendices` leggono `label.startsWith("  ")` per decidere il rientro
  **e** se nascondere la riga di dettaglio; le etichette del catalogo sono `trim()`ate.
  Armonizzare i prospetti a `labelOf` farebbe sparire quelle righe senza un solo errore.
- **`aggregate()` del catalogo IV-CEE somma le FOGLIE.** Sul `BalanceSheet` che arriva da
  `/analysis`, già aggregato dal backend con le sotto-voci a zero, restituisce **0** su `sp04`,
  `sp06` e `sp07`: sostituire una somma scritta a mano con `aggregate()` azzera immobilizzazioni e
  crediti nel grafico stampato, in silenzio.
- **I commenti AI dell'infrannuale hanno un'allowlist di sei chiavi** (endpoint senza chiamante
  dal 2026-10-09: la Stampa non li mostra più). `save_infrannuale_comments`
  tiene `overall`, `ce_confronto`, `sp_confronto`, `ce_proiezione`, `sp_proiezione`, `indicatori`
  e **scarta il resto senza dirlo**, restituendo comunque `{"success": true}`: un settimo
  commento aggiunto lato client si salva «con successo» e sparisce al ricaricamento.
  La loro data vive in `ai_comments_infrannuale_updated_at`: il GET restituisce anche
  `comments_stale`, confrontato con l'ultimo `ForecastYear`. I commenti legacy senza data sono
  stantii per prudenza.
- **Gli elenchi di codici congelati in `ivcee-catalog-parity.test.ts` non si aggiornano per far
  tornare verde la suite.** Se cambiano, una vista ha perso o riordinato una riga: è quello il
  difetto. L'unica eccezione è una riga aggiunta di proposito, che si aggiorna nello stesso commit.
  Gli elenchi di **etichette** sono un'altra cosa: lì un cambiamento deliberato è legittimo, purché
  si sappia perché il testo si è mosso.
- **Un 500 non gestito porta le intestazioni CORS**, non solo le risposte previste. `unhandled_exception_handler`
  (`backend/app/main.py`) le aggiunge a mano perché la sua `JSONResponse` non attraversa più `CORSMiddleware` — è
  l'`error_handler` di `ServerErrorMiddleware`, la middleware più esterna, sopra `CORSMiddleware`. Senza, qualunque
  bug imprevisto su qualunque rotta arriva al browser come «CORS policy», mai come l'errore reale: chi guarda la
  console per diagnosticare vede la causa sbagliata (misurato nel collaudo del lotto 2, prima di questa correzione).
  `tests/test_cors_on_500.py` lo tiene fermo.
- **Lo schema di risposta di una lista non applica i vincoli dell'input.** SQLite non controlla `String(255)` né
  `String(20)`, lo schema Pydantic di risposta sì: una riga sola fuori schema fa rispondere 500 all'**intera** lista.
  Il 2026-11-19, in produzione, un nome d'azienda di quasi 600 caratteri (un paragrafo HTML preso dall'XBRL) faceva
  fallire `GET /companies`: l'utente non vedeva più nessuna azienda, le ricreava e riceveva 400 per partita IVA già
  usata. Per questo `CompanyInDB` (`backend/app/schemas/company.py`) non eredita da `CompanyBase`: i limiti restano
  su `CompanyCreate`/`CompanyUpdate`, e la riga anomala resta visibile per essere rinominata. A monte la pulisce
  `importers/nome_azienda.py` (REGOLE-IMPORT-02 §8). `tests/test_nome_azienda.py` lo tiene fermo.
- **CE Prev., SP Prev. e Report non restano mai su uno spinner senza uscita quando la lista scenari o
  `/analysis` fallisce, e non nascondono mai dati già caricati.** Le tre pagine fanno due richieste in
  sequenza — prima `useScenarios`, poi `useAnalysis` (abilitata solo dopo che uno scenario è stato
  selezionato dalla lista) — e derivano lo stato da `lib/forecast-page-status.ts`: `forecastPageState`
  combina i due `{ loading, error }` in uno stato unico (`caricamento`/`errore`/`pronto`, con
  `ANALYSIS_RETRY_COUNT`/`ANALYSIS_RETRY_DELAY_MS` espliciti su `useAnalysis`) e dice quale delle due
  richieste ha fallito (`errorSource`, la lista vince se è lei a fallire — senza scenario selezionato
  `useAnalysis` resta disabilitata e non produce mai un errore suo). Le pagine rendono l'errore con
  `components/budget/ForecastLoadError.tsx`, sempre con «Riprova» che rilancia la richiesta indicata da
  `errorSource` — la lista scenari se è lei ad aver fallito, l'analisi se è lei. **Un elenco scenari
  vuoto non è la stessa cosa di un elenco fallito**: `forecastScenariosEmpty` è vera solo quando la
  lista si è caricata davvero ed è vuota, mai mentre carica e mai su un suo errore — prima le tre pagine
  cadevano sul default `[]` di `useScenarios` e un 500 sulla lista si presentava come «Nessuno scenario
  budget trovato», senza «Riprova» (rilievo 1 del collaudo finale del lotto 3B). Lo spinner compare solo
  quando non c'è ancora nulla in cache (`caricamento` **e** nessun `analysisData`, guardia che vale anche
  per Report); un refetch in background che fallisce su una query già andata a buon fine (TanStack Query
  mantiene `data` sotto `status: "error"`) mostra l'errore **sopra** i dati già caricati, mai al posto
  loro — le tre pagine leggono `analysisData` direttamente per questo, non solo `pageStatus`. Una nuova
  pagina che legge `useScenarios`/`useAnalysis` riusa questi stessi moduli, non reinventa un `if
  (loading)` locale: è esattamente il pattern che ha lasciato per mesi le tre pagine su «Caricamento...»
  per sempre, senza alcun segnale (collaudo del lotto 2). La tab Indicatori dell'infrannuale
  (`app/pratica/page.tsx`) riusa lo stesso componente ma la propria funzione pura,
  `lib/pratica-indicatori-status.ts`, perché lì un errore di lettura e una proiezione mai generata sono due cose
  diverse — prima collassavano sullo stesso messaggio («Genera prima la proiezione nel passaggio 3.»), anche quando
  la proiezione esisteva già.

### Ambiente
- **MinerU non va mai sul VPS.** La sua immagine è `FROM vllm/vllm-openai` (gigabyte, orientata
  GPU) e sta dietro il compose profile `mineru`, che la esclude da **ogni** comando compose —
  `build` compreso — perché il `Jenkinsfile` esegue `docker compose build --no-cache --parallel`
  sullo staging. Togliere il servizio dal profile trascina vLLM sul server. Il MinerU dei VPS è
  quello di **gx10** (proxy `kpsfinanciallab:89`, header `X-Api-Key`, allowlist degli IP di staging e
  produzione), acceso dalla credenziale Jenkins `budget-env-staging` (`MINERU_OCR_ENABLED`,
  `MINERU_BASE_URL`, `MINERU_API_KEY`, `MINERU_EXPECTED_VERSION`). **Il compose non dichiara più
  alcuna `MINERU_*` in `environment:`**: lì scavalcherebbe `.env.docker`, ed era così che
  `MINERU_BASE_URL` restava inchiodato a `http://mineru:8000`. Senza variabili l'OCR è spento
  (default `False` in `config.py`, anche per un `uvicorn` avviato a mano). → `docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md` §5-bis

## Critical Implementation Notes

### XBRL Import
Six taxonomies (2011-01-04 → 2018-11-04), values in full euros, not thousands. The parser tells
Ordinario / Abbreviato / Micro apart by row count (`config.TAXONOMY_ROW_COUNTS`);
`importers/xbrl_parser_enhanced.py` adds the hierarchical debt reconciliation.

### Import PDF (Claude LLM)

Ogni PDF è classificato da `bilancio_classifier.classify_bilancio` PRIMA di scegliere un
estrattore, e la route decide con quali regole il file viene aperto. Tre macro-aree coprono il
96% dei casi reali: **A/B** — schema di legge IV-CEE, estrattore LLM (Haiku) ancorato ai totali
di voce; **C** — situazione contabile / sezioni contrapposte, dove il CoGe-LLM e il parser
deterministico girano **entrambi** e vince il candidato più vicino al totale che il documento
stampa; **XBRL nativo / non supportato**, che esce con un errore onesto. Dall'estrazione in poi
il sistema **misura e dichiara, non corregge**: un divario diventa un avviso e una riga da
sistemare in Rettifiche, mai un importo inventato.

Gli invarianti che governano tutte e tre le rotte stanno in «Invarianti e trappole», sopra.

| Domanda | Pagina |
|---|---|
| Devi orientarti nella serie, o sapere quali disallineamenti sono già noti? | [REGOLE-IMPORT-00-INDICE](docs/import/REGOLE-IMPORT-00-INDICE.md) |
| Come si decide che cosa è un documento e a quale estrattore va? | [REGOLE-IMPORT-01-ROUTING](docs/import/REGOLE-IMPORT-01-ROUTING.md) |
| Come si estrae, quando entra l'LLM, quanto costa, come si sceglie fra due candidati? | [REGOLE-IMPORT-02-ESTRAZIONE](docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md) |
| Una riga di conto in che voce di legge va, un fondo si netta, e dove finisce ciò che non si è saputo classificare? | [REGOLE-IMPORT-03-SPACCHETTATURE-NETTING](docs/import/REGOLE-IMPORT-03-SPACCHETTATURE-NETTING.md) |
| Un bilancio non quadra o è stato rifiutato, e non capisci perché? | [REGOLE-IMPORT-04-QUADRATURE](docs/import/REGOLE-IMPORT-04-QUADRATURE.md) |
| Che cosa si può annualizzare di un periodo parziale, e che cosa blocca una proiezione? | [REGOLE-IMPORT-05-INFRANNUALE](docs/import/REGOLE-IMPORT-05-INFRANNUALE.md) |
| Che cosa finisce sul DB, con quale stato, e come si risale a chi ha prodotto un numero? | [REGOLE-IMPORT-06-PERSISTENZA](docs/import/REGOLE-IMPORT-06-PERSISTENZA.md) |
| Questo file reale in che area cade, e quale gestionale lo ha stampato? | [IMPORT-ROUTING-TAXONOMY](docs/import/IMPORT-ROUTING-TAXONOMY.md) |
| Devi correggere un import che sbaglia su un file preciso? | [FIXING-IMPORT](docs/FIXING-IMPORT.md) |

### FGPMI Rating Model
Seven indicators (`V1`-`V7`) on sector-specific thresholds, plus a revenue bonus of **+5 points**
above €500K, mapped onto **13 classes, AAA → BB-** (not B-). All of it is table-driven:
`data/rating_tables.json`.

### Forecasting Engine (Budget)
Base year + up to 5 forecast years (the scenario form takes 1-5, the Startup form offers 3 or 5),
generated by the bulk assumptions endpoint with `auto_generate=true`. Costs are split
variable/fixed — the fixed share defaults to 40% and is editable per assumption row.
**B02/E05 (lotto 1 fix rilievi, 2026-09-26): depreciation tracks existing assets and each new
investment as separate pools, and a new investment depreciates at half rate in its entry year, full
rate after.** The existing mass's charge is capped at its own residual net value
(`ammortamento_categoria` in `calculations/projection_common.py`); each new investment keeps its own
rate, fixed at entry, and its own residual — declared per category (`immateriali`/`materiali`) in
`details['ammortamenti']`. Existing scenarios move: a plan year with a new investment now shows less
depreciation expense — and so more taxable profit — than before, when the old code applied a full
year's rate from day one. **E05: extraordinary income/expense (`ce18`, `ce19`) are zero in every
plan year, unless overridden** — not recurring by definition (owner's decision, 2026-09-26); they no
longer repeat the base year's value. `ce18_override`/`ce19_override` still win outright.
**B03: TFR is unconditionally `ce08a = ce08b / 13,5`** (`tfr_accrual_quota`, fallback 70% of the
total personnel cost when salaries aren't broken out), no longer capped against what is left of
`ce08`. When `ce08a + ce08b + ce08c` alone exceeds the (ungoverned) `ce08` total, the total is
recomposed as their sum, `ce08d_altri_costi_personale` goes to zero, and the excess is declared in
`details['personale_ricomposto']` (`None` when no recomposition happened); an explicit `ce08_override`
instead wins and `ce08a` is capped to fit under it, `tfr_limitato: true`. **#61 S06 (2026-10-05): when the
prior year carries salaries, social charges or other personnel costs and there is no `ce08_override`,
every component grows with `personnel_growth_pct` and `ce08` is their sum — see `details['personale']`.** **Cash is the
plug** (`sp09_disponibilita_liquide`), and it plugs **upward only**: a negative plug is an uncovered
funding requirement. What happens then is **the user's explicit choice**, `overdraft_allowed` (per
assumption year), which is **off by default** — so every existing scenario behaves as before.
**Off:** the engine **raises**, `Fabbisogno finanziario scoperto di <importo>`, and produces nothing; the
way out is an explicit financing assumption, never a retry (an overdraft already open from an earlier
year can still be repaid, not increased). **On:** the requirement becomes an overdraft **generated by
the plan**, a component kept apart from pre-existing bank debt and from new financing **in the
arithmetic, not only in `details`**: the opening overdraft is taken out of `sp16a` *before* the
repayment schedules, so the instalments of existing debt and of new financing repay only their own
debt, and `sp16a_debiti_banche_breve` is recomposed at the end as bank share + overdraft outstanding
(`scoperto_generato`, `scoperto_residuo`). The requirement is measured **once**, in `_Overdraft.copri`
(`calculations/forecast_engine.py`), called by `_normalize_balance_sheet_cents` after every adjustment
including `sp_overrides`, on a net cash rebuilt from aggregates already rounded to the cent — a
requirement worth 0,00 does not raise, a real cent is not absorbed. **Historical defect (I2), fixed by
lotto 3A Task 2** (`_normalize_balance_sheet_cents`): the sweep used to decide on the cash before
`sp_overrides` were applied, and could manufacture a funding requirement the assumptions did not
imply, or open an overdraft to repay a loan early — see "The cash sweep repays only what has no plan"
below for the order now in force. Free cash and overdraft never
coexist: net cash repays the overdraft first, **also below `cash_sweep_min_cash`, by decision of the
owner** — keeping liquidity while paying interest on an overdraft makes no sense — and the shortfall
is declared in `details['cassa_sotto_minimo']` and shown in the wizard preview. Interest goes into
`ce15` on the **opening** overdraft (`oneri_scoperto`, at `financing_interest_rate`) — never on the
overdraft the year itself generates, which would be circular. The optional cap `overdraft_limit` is
compared with the overdraft **outstanding at year end** (the credit line as maximum usage); above it the
engine raises again. An `sp_overrides` on `sp16a` (or `sp16`) fixes the total: it wins, and the overdraft
follows from it — zero when net cash is not negative; with a requirement no split of the forced total
can be coherent (the liabilities are fixed whatever the split), so the engine refuses the combination
with an explicit Italian error instead of exceeding the total. **In the explicit credit-lines regime
(`bank_lines_amount` set, spec §5.2-bis, owner's decision 2026-09-15) the requirement does not raise
and does not open an overdraft at all — it draws on the fidi instead** (`tiraggio`, which joins the
declared `fidi.residuo` and therefore repays/opens the next year like any other state, interest
included), `overdraft_allowed`/`overdraft_limit` are never read, and everything beyond the starting
`affidamento` is declared — `details['avviso_fidi']`, with `fabbisogno_picco` reading
`oltre_affidamento` in that regime; the single gate stays one, on final net cash after the sweep.
**Why it exists:** a stressed plan is
something one wants to be able to run, to measure **how much funding those assumptions require** —
the answer is `scoperto_generato` year by year, with the peak in `fabbisogno_picco` /
`fabbisogno_picco_anno`; `cassa_assorbita` is declared every year, even while cash stays positive.
**Why the ban used to exist:** the old rule forbade `sp16a` here because it appeared **silently**,
hiding a scenario choice nobody had made. Now the choice is explicit, the amount is declared in
`details` and shown in the wizard preview — do not restore the ban in good faith: the reason for it
is gone, not forgotten.
**The cash sweep repays only what has no plan.** With `cash_sweep_enabled`, cash above
`cash_sweep_min_cash` repays the overdraft first (it is already inside net cash) and then pre-existing bank debt
**without any plan** — no contract with an opening residual and no `existing_debt_repayment_years` that year —
short side first, then long. Grid contracts, the legacy `financing_amount` loan and pre-existing debt on a years plan
follow **only their plan**, capital and interest alike, and the excess stays in `sp09` (owner's decision, lotto 3A).
The sweep decides on the cash **after** `sp_overrides`, in `_normalize_balance_sheet_cents` right before
`_Overdraft.copri`: deciding before the overrides turned a fundable plan into a funding requirement or opened an
overdraft to pay an optional early repayment. `details['debito_bancario']`, declared every year, splits bank debt
into `pregresso_senza_piano`, `pregresso_piano_anni` and one row per contract, and adds up exactly: Σ`breve` +
`scoperto_residuo` = `sp16a`, Σ`lungo` = `sp17a`.
**With `bank_lines_amount` set (explicit regime, lotto rilievi 14/09) the sweep repays only the credit lines (`details['debito_bancario']['fidi']`), never a contract; bank contracts reclassify next year's instalment into `sp16a`.**
**The share of a new loan that falls due next year sits in `sp16a`, the rest in `sp17a`**: the capital
the kernel calendar repays the following year (zero while that year is still grace, the balloon the
year before it falls due, and not zeroed in the last plan year), declared per contract in
`details['debito_bancario']['contratti']`; pre-existing bank debt keeps its own split, and P&L is
unaffected. Leaving it all in `sp17a` overstates CCN and current ratio (2,4206 instead of 2,0794 on
the test kit) and Altman's working capital (0,4093 instead of 0,3620) — the balance check never sees
it, `sp16` and `sp17` are both liabilities. It also used to move the reclassified amount from the
rendiconto's financing flow into its operating one: `cashflow_detailed.py` and `cashflow.py` now
take working capital as `sp16`/`sp17` **minus** `BalanceSheet.financial_debt_short/long` (banks, other
lenders, bonds), and financial debt is a financing flow — anchored on those aggregates, not on the sum
of the operating sub-fields, which can drift a cent from them — so the quota never crosses that
boundary either.
**An `sp_overrides` on `sp16a` or `sp17a` moves cash and total bank debt by the quota, in opposite
directions**, because the split happens *before* overrides are applied: `sp16a` now fixes
breve-pregresso-plus-quota (overriding it subtracts the quota too, −25.000,09 of debt and cash on the
test kit), while `sp17a` fixes only what is beyond the quota (the quota still lands on top in
`sp16a`, +25.000,09 of debt and cash). Without an override on either field, cash, P&L and total bank
debt do not move.
**B05 (lotto 1 fix rilievi, 2026-09-26; restricted by finding M1 of the final review, same date):
in the last plan year, a hand-scheduled loan (`repayments`) whose list stops before next year
repeats its last positive instalment into the short-term share**, instead of leaving the whole
residual long-term past the plan's horizon that no year will ever see fall due — declared per
contract as `rata_ripetuta` in `details['debito_bancario']['contratti']` and, same kernel, in
`details['altri_finanziatori']['contratti']` too (`rata_anno_dopo` in
`calculations/projection_common.py`). This only actually moves the short-term share **for
`altri_finanziatori` contracts (always) and for bank pregresso contracts under the explicit
credit-lines regime** (`bank_lines_amount` set — there the short-term pregresso total IS the sum of
every contract's `rata_anno_dopo`). **Outside that regime a bank pregresso contract's short-term
share is whatever the balance sheet already carries (`sp16a`), untouched by the repayment list**, so
`rata_ripetuta` there is always `False` — declaring `True` would describe a reclassification that
never happens (M1: `_contratti_dell_anno`'s `pregresso_riclassificato` flag). A NEW bank loan
(`amount > 0`) never has a hand-written `repayments` list at all: the bulk validation rejects it
(`repayments` is only valid on the pregresso residual, `amount == 0`). Existing scenarios move only
under the credit-lines regime or for `altri_finanziatori`, and only when a contract's own
`repayments` list ends before the plan does: their last plan year's short-term share grows by that
repeated instalment, long-term shrinks by the same amount.
DSO/DIO/DPO that are not set explicitly are derived from the base year on 360
days (from *commercial* receivables and payables, not the aggregates), and working capital scales
with projected revenue and costs, CE overrides included.
**B01 (lotto 1 fix rilievi, 2026-09-26): raw-materials stock now drives the P&L, not the other way
round.** `ce10_var_rimanenze_mat_prime` of every plan year = −(closing − opening) of raw materials
only (`sp05a_materie_prime`, OIC B11: a stock increase *reduces* the cost), and the closing stock
comes from a DIO measured on **materials consumption** (`ce05 + ce10`), not on revenue — the other
stock lines keep the revenue-based DIO. (From R07, below, the consumption itself is what grows; purchases are the balance.) An explicit `dio_days` therefore now means
days of materials on consumption, never on sales, and materials are no longer a valid target of
`_CAMPI_NEUTRI_RESIDUO['sp05_rimanenze']` (a CE↔SP boundary, like the financial rows).
**R07 (#63, owner's decision 2026-10-09, `ENGINE_VERSION` "4", now "5"): materials grow on CONSUMPTION, not on purchases — this reverses the
"stock drives the P&L" half of B01 above.** Consumption = `ce05 + ce10`; each year it grows from the previous one (variable
and fixed share with their own percentages), closing stock = consumption × days / 360, and purchases are the balancing
figure: `ce05 = consumo + RF − RI` (never below zero — then `ce05 = 0`, closing stock = opening − consumption, declared in
`details['avvisi']` and `details['rimanenze_materie']['acquisti_azzerati']`), `ce10 = RI − RF`. Consumption no longer depends
on the days. `details['ce05_fixed']`/`['ce05_variable']` are the shares of the consumption; DPO runs on the resulting
`ce05`; the break-even takes `ce10` inside the shares, not again among the fixed costs (`punto_di_pareggio` is called with
`ce10=0`, also in the dossier's base column). `ce05_override` still wins (purchases fixed, closed form
`rimanenze_gruppo_materie`); `ce10_override` keeps its rule and the consumption follows the assumption.
Semi-finished goods (`sp05b`) stay in the days group: `sp05a`/`sp05b` split the group stock (consumption × days / 360)
with the opening mix (`rimanenze_gruppo_da_consumo`), only `sp05a` goes through `ce10`/purchases, `sp05b` through `ce02`.
**#62 note S04 (2026-10-05): two groups, and the CE takes its stock lines from the SP.** `dio_days` =
raw materials + semi-finished (`sp05a + sp05b`) on consumption; the new `dio_pf_days` (column on
`BudgetAssumptions`, `migrate_db.py`) = finished goods and merchandise (`sp05d`) on revenue; `sp05c`/`sp05e`
get days derived from revenue, no input. `ce02_variazioni_rimanenze` = Δ(`sp05b + sp05d`) is derived
(`ce02_override` wins and `sp05d` follows; below zero it raises). **`ce03_lavori_interni` is NOT derived from
`sp05c`**: since the owner's decision of 2026-11-09 (Task 5-bis) `ce03` is **A.3** (change in contract work in progress) and
`ce03a_incrementi_immobilizzazioni` is **A.4** (own work capitalised) in every importer, the engine and the Rettifiche
(the column names are the truth; `ce03` is not renamed). R04 (#63, owner's decision 2026-10-09)
makes `ce03` **zero in every plan year unless `ce03_override`**, and from `ENGINE_VERSION` "5" `ce03a` is the same, **zero
unless `ce03a_override`**, like `ce18`/`ce19` (E05) — repeating the base gave revenue with
no balance-sheet counterpart, i.e. phantom cash (+10.000/year on AMBIENTA). The `sp05c` movement is cash only, declared
`details['rimanenze']['lavori_in_corso']['contropartita'] = 'nessuna'`. `_CAMPI_NEUTRI_RESIDUO['sp05_rimanenze']`
is now `sp05e` alone. Explicit days that move a group by more than 50% of its opening stock (tested only when the opening is
positive), or more than its flow, are only flagged (`details['avvisi']`, `details['avviso_rimanenze']`): the user keeps the number. A
`ce10_override` beyond the opening materials stock is **refused** (stock cannot go negative, Italian
`ValueError`); at or below it, the override wins and `sp05a` follows exactly (`details['rimanenze_materie']`).
Existing scenarios move: materials used to scale with revenue like every other stock line, so a
growing scenario absorbed cash into a growing `sp05a`; now it scales with consumption instead,
freeing that cash into `sp09` whenever revenue and materials cost diverge.
**Closing working capital is generated + pregresso residual**, for seven opening balances (trade
receivables, tax receivables within 12 months, tax receivables beyond 12 months, trade payables,
tax payables, welfare payables, other payables — `PREGRESSO_KEYS`): an optional
`pregresso` runoff plan (`BudgetAssumptions.pregresso`, JSON, valid only on the first forecast
year's row) schedules how much of the base-year opening mass is collected or paid in each plan
year; whatever the day-count/growth formula would produce is added to the still-open short-term
residual, and the entire long-term side becomes pregresso (`_calculate_balance_sheet` in
`calculations/forecast_engine.py`, the `crediti_commerciali`/`crediti_tributari_breve`
and `crediti_tributari_lungo` blocks for receivables and the
`debiti_fornitori`/`debiti_previdenziali`/`altri_debiti`/`debiti_tributari` blocks for payables,
kernel in `calculations/projection_common.runoff_schedule`). Without a plan a
balance follows the same formula as before the lotto (`mode: "legacy"` in
`details['pregresso']`), and the rounding cent of the debt group still lands on
`sp16g`/`sp17g` — though its amount can differ by a cent when another row of the group moved
(the tax payables below). The target is never picked by hand: it is the first field of
`ForecastEngine._CAMPI_NEUTRI_RESIDUO[aggregate]` not already forced (a plan, an `sp_indexing`
driver, the `sp16a`/`sp17a` split, or `sp16e` under the `saldo_acconto` tax kernel) — see
«Invarianti e trappole › Previsionale» below for the full rule. The financial rows `sp16a/b/c`,
`sp17a/b/c` never receive it.
The day-count guard added by Task 14 moves numbers too, with or without a plan: a derived
DSO/DIO/DPO whose base-year denominator is not positive, or whose implied standing exceeds 365
days, is discarded and the base-year stock is carried instead (`degenerate_turnover_ratio`,
`_derived_days`) — except `dio` in sectors 5/6, where `soglia_giorni_magazzino` lifts the 365-day
threshold (see the Working capital bullet in «Intra-Year Engine» below) — measured on the parity bench: `holding__crescita`
`sp16d` 44.772,50 → 50.000,00. Tax payables are the one balance whose behaviour changes **even without a
plan**: they now settle **saldo + acconto** instead of accumulating forever — the debt generated at
year-end N is paid in full as saldo in N+1, a tax credit from excess advances is fully
compensated in N+1 (the base year's own `sp06e` stays constant, outside the mechanism), and the advance
defaults to 100% of the prior year's tax unless an explicit `tax_advances_paid` **greater than
zero** overrides it (`tax_settlement_saldo_acconto`, `calculations/projection_common.py`).
Before this lotto tax debt never left the balance sheet and projected cash was inflated by one
year's unpaid tax — a defect that balanced, so no check ever saw it.
**A04 (lotto 1 fix rilievi, 2026-09-26): with a `crediti_commerciali` runoff plan, collecting the
long side consumes the trade sub-lines in order, not proportionally.** When the schedule set at
step 5 of the wizard collects part of the balance beyond 12 months, the reduction is taken first
from `sp07a` (clienti), then `sp07b`/`sp07c`/`sp07d`/`sp07g` in that order, never below zero
(`_consuma_in_ordine`, `calculations/forecast_engine.py`) — instead of a proportional split, which
used to move the wrong row whenever clienti and the other over-12-months receivables coexist.
Without a plan, or when the mass grows instead of shrinking, the split stays proportional as
before (falls back to `_alloc`'s behaviour). `sp07e` (crediti tributari) and `sp07f` (imposte
anticipate) are untouched — computed exactly as before, outside `_consuma_in_ordine`.
`frontend/lib/budget-pregresso-oltre.ts` (`OLTRE_NOTA.crediti_commerciali`) tells the wizard user
the order.
Every CE line (32 `ce*_override` columns, from `/forecast/income`) and every BS line (the
`sp_overrides` JSON bag, from `/forecast/balance`) can be forced to an absolute value that beats the
growth percentage — except the rows the plan calendar regenerates: the long side of a balance with
a runoff plan (`sp17d`/`sp17f`/`sp17g`, `sp07` and its trade sub-lines, `sp17e` even without a
plan once the reading year runs the saldo+acconto kernel), a planned balance's short side forced
below next year's scheduled instalment, and a forced `sp16`/`sp17` aggregate whose group has no
free operating row. Those are refused with an Italian `ValueError` (`_rifiuto_override_governati`,
`_normalize_balance_sheet_cents`) instead of being saved and silently overwritten. →
[docs/budget/API-PREVISIONALE.md](docs/budget/API-PREVISIONALE.md)
**`ForecastYear.engine_meta`** (JSON column, `migrate_db.py`) records `{"engine_version":
ENGINE_VERSION, "pareggio": details['pareggio']}` on every generation. The local DB needs that
migration run once (`python migrate_db.py financial_analysis.db`) — without it the column does not
exist and every forecast read answers 500, not just a missing signature. `ENGINE_VERSION`
(`calculations/forecast_engine.py`) is a string constant bumped whenever a lotto changes the
engine's numbers — it is now `"5"` (#63 R07 made it 4; Task 5-bis made `ce03a` zero in plan years, 5). Existing budget `ForecastYear` rows have `engine_meta =
NULL`: that means **«da rigenerare»** (owner's decision 2026-10-05, old data do not count);
infrannuale never raises the warning.

### Intra-Year Engine (Infrannuale)
Projects a partial year (say 9 months) to a full 12 months, against a reference full year
(`base_year` = the previous one). Output is a `ForecastYear`, so `/analysis` reads it unchanged.

- **Comparison** (`get_comparison`): line by line, partial vs reference. P&L annualized as
  `partial × 12 / period_months`; BS values are point-in-time and are **not** annualized.
- **Projection** (`generate_projection`): one forecast year, growth percentages applied to the
  reference year (the frontend derives them from the user's overrides). Depreciation is always
  annualized, never grown; taxes are recomputed on projected pre-tax profit, and at 31/12 only the current year's
  balance remains: tax of the year minus the advances paid in the year (`tax_advances_paid` if greater than zero,
  otherwise 100% of the reference year's `ce20`). Of what was open at the partial month, the **debt** leaves cash by
  year end, so a budget born from the promote no longer inherits it; the **credit stays on the balance sheet** and
  adds to the one the year itself generates (`sp06e` = closing credit + opening credit, owner's decision
  2026-09-16 revising decision 4 of lotto 3A: collecting it within the year inflated projected cash by an amount
  nobody had decided — 184.140,58 € on AMBIENTA 2026/6M). Part of that credit is often the year's advances already
  paid in the period: the optional `BudgetAssumptions.tax_advances_already_paid` (G, `0 <= G <= sp06e` of the partial,
  else an Italian `ValueError`; #63 R09) makes the effective advances `max(A, G)` and leaves `sp06e − G` of the
  opening credit on the balance sheet, so only `A_eff − G` leaves cash in the rest of the year; G = 0 moves nothing.
  The `posizione_tributaria_apertura` diagnostic declares
  both sides, plus G, the residual credit and the effective advances (`projection_common.posizione_tributaria_fine_anno`, `_declare_posizione_tributaria`).
  Automatic tax balances stay outside working-capital turnover: `sp06e`/`sp16e` (and governed
  deferred-tax balances) are removed from reference and partial stocks before DSO/DPO are applied,
  then receive the kernel closing balance directly. No arbitrary `sp06g`/`sp16g` capacity or tax
  reclassification residual exists. **The kernel's `cash_out` is stale on the credit side**: it still
  subtracts the opening credit, so it no longer measures this engine's tax cash outflow — the balance sheet is
  right (cash is the plug, so the BS decides), and that field has no reader in production (three tests only, same
  for the budget `TaxYear.cash_out`). Do not anchor anything on it until it is fixed or removed.
  Financial debt (`sp16a-c`/`sp17a-c`: banks, other lenders, bonds) is carried forward from the
  partial year's own split, as its own block — never rebuilt from the reference year's proportions,
  because a real loan is not driven by turnover. Only the operating residual of `sp16`/`sp17`
  (fornitori/tributari/previdenziali/altri) still rotates on the reference year's cost-turnover
  ratio. When the reference year has no financial-debt detail at all while the partial year does
  (98% of full-year balance sheets have none: positive `sp16`/`sp17` aggregate with all six
  financial sub-lines zero — 355 of 362 measured 2026-09-11, see the bullet above on `base_bank_debt`),
  the split
  used to be silently reclassified into "altri debiti"
  (`.superpowers/sdd/2026-09-11-indagine-difetti-collaudo-3a/indagine-1-debito-bancario.md`,
  2026-09-11 — a session workspace **outside the repo**, never in git);
  now it is declared, `reference_financial_debt_undetailed` (severity `warning`). Bank debt is then
  reduced only by its own instalments via the shared code
  (`projection_common.contratti_da_riga_finanziamento`, `separa_prestiti_nuovi`,
  `quota_breve_prestiti_nuovi`): pre-existing bank debt keeps its own split, a new loan amortises on
  its own with next year's instalment in `sp16a`.
  → `docs/import/REGOLE-IMPORT-05-INFRANNUALE.md` §3-§4
- **This engine is not the budget engine on two points that change the balance sheet.** Capital and
  reserves are taken from the partial year **as they are** — a prior-year result is never moved into
  reserves, because that needs a shareholders' resolution (`calculations/intra_year_engine.py`,
  the "Preserve YTD equity movements" comment in `_project_balance_sheet`; the method's docstring
  used to say "reserves + previous profit" and was wrong — corrected 2026-09-18). And both engines
  plug cash **upward only**, but they part company on what a negative residual costs you: qui è
  **clampato a zero** con una diagnostica `unfunded_financing_requirement` (il blocco "CASH PLUG"
  di `_project_balance_sheet`) e la proiezione esce lo stesso,
  mentre il motore budget **solleva** e non produce nulla — salvo che lo scoperto di c/c sia concesso
  (`overdraft_allowed`), e allora il fabbisogno diventa scoperto generato dal piano, dichiarato. Un
  fabbisogno scoperto quindi si vede in una diagnostica d'errore sull'infrannuale, e sul previsionale in un errore
  secco o, a scoperto concesso, in uno scoperto dichiarato — anche quando il fabbisogno nasce da un
  `sp_overrides` che squilibra lo SP: il controllo sta sulla cassa finale, dopo la normalizzazione
  (`generate_projection`), e mai una `sp09` negativa resta persistita.
- **Where the working-capital days come from is the user's explicit choice, not the engine's rule**
  (`BudgetAssumptions.working_capital_mode`, `Literal["storico","infrannuale","equilibrio"]`, `NULL` = `storico`
  so no saved scenario moves; read **only** by this engine, never by `ForecastEngine`). `storico` = the reference
  year's ratios — the behaviour the bullet below describes, and now one of three; `infrannuale` = the days
  observed in the period, carried forward (it falls back to `storico` when the observation is too short:
  `_MIN_TURNOVER_OBSERVATION_MONTHS` = 3, or a non-positive annualized base); `equilibrio` = **a second engine
  inside the engine** (`_cerca_equilibrio`), which reprojects the whole year at both ends of a corridor and then
  bisects it for 12 steps looking for the days that close cash at zero. The corridor's ends are the only two
  behaviours the company has actually had — observed period and last full year — because moving days freely would
  mean no company ever shows a funding requirement. Three declared outcomes: the observed days already suffice
  and nothing moves; it moves and says by how much (`circolante_di_equilibrio`); not even the consolidated days
  close it (`equilibrio_non_raggiungibile`), and the requirement stays. In `equilibrio` the
  `turnover_projection_below_observed` net is off by design. UI: `frontend/lib/pratica-circolante.ts`
  (`MODI_CIRCOLANTE`) + the select in `app/pratica/page.tsx`. →
  `docs/import/REGOLE-IMPORT-05-INFRANNUALE.md` §5-bis
- **In `storico` (the default) working capital rotates on the reference year's turnover ratios — the inventory and
  receivables aggregates and the operating-debt residual only; financial debt
  (`sp16a-c`/`sp17a-c`) never rotates, it is carried from the partial year as its own block
  (bullet above).** A ratio implying **more than a year of stock is DEGENERATE** (`_turnover_ratio` → `None`): the observed partial-year stock is
  carried instead, with a `degenerate_turnover_ratio` diagnostic — except for inventory in Real
  estate (sector 5) and Construction (6), where a stock longer than a year is the business: there the
  ratio scales (`projection_common.soglia_giorni_magazzino`, one table for both engines; the budget
  engine declares it in `details['soglia_giorni_magazzino']`) — `_safe_divide` guards a zero
  denominator, not a negligible one. The guard lives **only in the Python engines, and each one
  carries its own copy**: since 2026-09-02 the Proiezione tab renders the forecast this engine
  produced instead of recomputing it in TypeScript, so there is no second copy to keep in
  agreement with *this* one — but the budget engine is not silent on the same risk either, it has
  its own copy of the same guard (`degenerate_turnover_ratio`, `_derived_days` in
  `calculations/forecast_engine.py`, Task 14 of this lotto), not shared with the one
  here. Receivables (`sp06`/`sp07`) split into sub-categories using the **partial** year's own mix,
  never the reference's, in either regime: a reference lacking real receivables detail (98% of
  full-year balance sheets: positive `sp06` aggregate with the six non-fallback sub-lines all
  zero — 373 of 377 measured 2026-09-12, the same shape as the bank-debt precondition above) used to reclassify real
  trade receivables into "altri crediti" silently
  (`.superpowers/sdd/2026-09-11-indagine-difetti-collaudo-3a/`, 2026-09-12 — outside the repo, as
  above: 1.090.958,55 on the test company). Tax receivables (`sp06e`) and prepaid taxes
  (`sp06f`/`sp07f`, when temporary-difference lines are set) are excluded from that split *before*
  it runs **only on the reference branch, and per line only where something actually governs it**
  — `sp06e` when the tax settlement runs automatically — their
  value comes from the year-end tax settlement / deferred-tax mechanism, never a proportional
  share that gets discarded afterward, which used to leak into cash silently (39.781,69 on a real
  scenario, no diagnostic). The other two regimes read differently: in **manual** tax mode
  (`sp06e_growth_pct`/`sp16e_growth_pct` set) the kernel is skipped and `sp06e` stays a
  proportional share of the partial mix, and on the **annualized** branch there is no
  pre-exclusion at all — the deferred-tax lines and the tax position are substituted *after* the
  absorption blocks, the former by their own `if tax_lines:` block, the latter by the combined
  `sp06e, sp16e = ...` line.
  A reference
  lacking real receivables detail while the partial has some declares
  `reference_receivables_undetailed` (severity `warning`) — informational only: the split always
  comes from the partial, with or without the signal.
  → `docs/import/REGOLE-IMPORT-05-INFRANNUALE.md` §5
- **Un solo motore di proiezione, e sta in Python.** L'aritmetica che ricapitola ciò che è già a
  schermo (i sottototali delle voci di CE che l'utente digita) sta nel client; tutto ciò che
  **deriva** uno stato patrimoniale da un conto economico — rotazioni, quote residue, imposte,
  rimborso del debito, plug di cassa — sta in `calculations/intra_year_engine.py`. Il gemello
  TypeScript che girava fino al 2026-09-02 (`computeProjectedBS` in `lib/pratica-projected-bs.ts`, più
  lib/pratica-turnover.ts, cancellato) era divergito su quattro punti e faceva mostrare a Proiezione,
  Indicatori e Stampa **tre bilanci diversi della stessa azienda**. `lib/pratica-projected-bs.ts` esiste
  ancora ed è importato, ma ormai solo per **leggere** il forecast persistito
  (`projectedItemsFromForecast`); `calculateProjectedBS` in `app/pratica/page.tsx` salva le ipotesi, fa
  rigenerare il motore e rilegge — non calcola. Ogni superficie di modifica — ipotesi, CE Prev., SP Prev. — salva e fa
  rigenerare il motore; il rendiconto legge lo stesso `ForecastYear`. Un secondo motore ri-diverge
  alla prima modifica del primo.
- **Promote** (`POST /scenarios/{id}/promote`, `backend/app/services/promote_service.py`): copies the
  projection into a full-year `FinancialYear` that can then be a budget base year. A freshness
  precondition followed by two semantic gates
  (`check_quadratura(...).semantic_valid`, **not** a euro threshold) and a destructive replacement of
  the existing annual year — see «Invarianti e trappole › Previsionale» and
  [docs/budget/API-PREVISIONALE.md](docs/budget/API-PREVISIONALE.md) §5. An infrannuale whose opening
  tax debt exceeds the partial year's cash closes with the `unfunded_financing_requirement` diagnostic
  (`severity: 'error'`, not a warning) and is not promotable until the user adds an explicit financing assumption or a rettifica —
  decision of the owner, lotto 3A, 2026-09-11.
  Prima di qualunque cancellazione, il promote rifiuta anche un `ForecastYear` più vecchio delle
  ipotesi salvate: la misura è la stessa di `forecast_stale` e vive in
  `services/forecast_freshness.py`.

### Rettifiche (BS/IS Adjustments Journal)

Il giornale delle correzioni sul bilancio importato, step DATI › Rettifiche del percorso Pratica.
Una tab per anno (storico + bilancio di verifica), entrambe da confermare prima di proseguire.
Tre modi di proposta — rettifica e riclassifica in partita doppia, «Correggi Import» in partita
singola — con tetto di 30 voci (20 fino al 2026-11-20) e una guardia anti-regressione lato server.

Vive in `frontend/components/pratica/RettificheTab.tsx` e `frontend/hooks/use-rettifiche-year.ts`;
la politica di partita doppia in `frontend/lib/pratica-rettifiche-rules.ts`.

**Il giornale si comporta male, o non sai che cosa può fare da contropartita?**
→ [docs/frontend/RETTIFICHE.md](docs/frontend/RETTIFICHE.md)

### Il percorso unico "Pratica"

Due workflow: **Da bilancio** (`/pratica`) e **Startup** (`/budget` in `startupMode`);
`/infrannuale` è un `redirect()` a `/pratica`. Tre fasi: **DATI** (Anagrafiche · Import ·
Rettifiche) e **ANALISI** (Confronto · Proiezione · Indicatori · Stampa) come tab dentro
`/pratica`, **PREVISIONALE** come cinque rotte reali (Budget · CE Prev. · SP Prev. · Rendiconto ·
Report; Indici e Riclassificato tolti il 2026-09-23, la pagina Indici cancellata il 2026-11-24). Nulla oltre le Rettifiche è raggiungibile finché non sono
confermate. Fasi, step e gate vivono in `frontend/lib/pratica-steps.ts` (modulo puro, con la sua
suite); lo stato in `contexts/PraticaContext.tsx`, lo stepper in `components/PraticaStepper.tsx`,
l'unico punto di avanzamento in `components/pratica/PraticaActionBar.tsx`, il wizard in
`app/pratica/page.tsx`.

**Lo stepper blocca un passaggio, o il wizard si perde dopo un refresh?** → [docs/frontend/PRATICA-PERCORSO.md](docs/frontend/PRATICA-PERCORSO.md)

### Layout SP/CE (Rettifiche · Confronto · /forecast/balance · /forecast/income)

Nome, padre, sezione e ordine di ogni voce vengono dal catalogo `frontend/lib/ivcee-catalog.ts`; le
righe rese sono quattro elenchi distinti su sette viste. **Aggiungere una sotto-voce tocca quattro
file sempre, sei quando entra in un aggregato riconciliato o in un elenco congelato dai test** —
saltarne uno produce una voce che non compare da nessuna parte, senza alcun errore:

| File | Che cosa |
|---|---|
| `lib/pratica-rettifiche-rules.ts` | il codice in `RETTIFICHE_BS_*` / `DEBT_GROUPS` / `CE_*`: fuori di lì non è editabile e non entra in `VOCI` |
| `lib/pratica-codes.ts` | il padre in `DETAIL_PARENTS`, o il codice in `ATTIVO_CODES`/`PASSIVO_CODES` se è di primo livello |
| `lib/ivcee-catalog.ts` | l'etichetta, più la riga in `BALANCE_STATEMENT_ROWS` / `INCOME_STATEMENT_ROWS` |
| `lib/pratica-statement-rows.ts` | la riga del Confronto, che è ancora scritta a mano |
| *+ `lib/pratica-reconcile.ts`* | se la voce entra in un aggregato riconciliato, o il suo importo viene contato due volte in silenzio (poi gli elenchi congelati di `ivcee-catalog-parity.test.ts`) |

**Devi aggiungere una voce a SP o CE, o una vista rende una riga diversa dalle altre?** → [docs/frontend/LAYOUT-SP-CE.md](docs/frontend/LAYOUT-SP-CE.md)

### Tab Proiezione, tab Stampa, grafici Indicatori

La Proiezione rende le voci di CE, 21 modificabili a mano (`EDITABLE_CE_CODES`) più le due variazioni di magazzino
calcolate dal motore, e ne ricalcola i sottototali; da lì
`calculateProjectedBS` costruisce lo SP proiettato e salva le ipotesi. La Stampa non ha più i
commenti AI né «Genera commenti AI» (tolti il 2026-10-09: i testi stanno nel report PDF e Word);
gli endpoint `…/infrannuale/ai-comments` restano nel codice senza chiamante. I due grafici degli indicatori sono un componente
solo (`components/pratica/IndicatoriCharts.tsx`), reso sia dalla tab sia dalla Stampa.

**Il documento che si consegna non è la stampa del browser della tab Stampa**, che resta
un'anteprima a schermo: «Scarica PDF» chiama `POST /scenarios/{id}/infrannuale/pdf`, il **report
infrannuale** ReportLab (13 pagine: copertina con indice, sintesi, CE, costi, SP, circolante, debito,
crisi d'impresa, segnali, allegati A/B), sullo stesso motore del Business plan. Numeri da
`assemble_intermedio`, testi a regole: **non legge i commenti AI**. Il vecchio
**report intermedio** Typst (`POST …/infrannuale/report/pdf`, `intermedio_catalog.py`,
`templates/intermedio/`, che legge `dossier-base` senza modificarlo) resta nel codice ma
l'interfaccia non lo chiama più. Accanto c'è «Scarica Word» (`…/infrannuale/docx`): lo stesso report in
`.docx`, tradotto dagli stessi flowable (`renderers/docx_export.py`), per correggere i testi prima di consegnarlo.
→ [docs/budget/REPORT-INFRANNUALE-PDF.md](docs/budget/REPORT-INFRANNUALE-PDF.md)
**I 15 indicatori della crisi sono in tabella; 14 concorrono al punteggio** (`of_revenue` è
informativo). Indicatori, punteggio e classe A3→D si calcolano sul server (`calculations/crisi_impresa.py`,
`GET /scenarios/{id}/infrannuale/crisi`); il client sceglie il rating dal numero di segnali in
pagina fra quelli che il server manda per 0..7 segnali, e non ha più una copia delle bande.

**Come si comportano gli override della Proiezione, o gli endpoint dei commenti AI?**
→ [docs/frontend/PRATICA-PERCORSO.md](docs/frontend/PRATICA-PERCORSO.md) §11-§12
**Un grafico degli Indicatori è sbagliato, o la Stampa impagina male?**
→ [docs/frontend/INDICATORI-E-STAMPA.md](docs/frontend/INDICATORI-E-STAMPA.md)

### Upload Tracking

Ogni import (`/import/xbrl|csv|pdf|pdf-ocr`) salva i byte originali in
`{UPLOAD_ROOT|data/uploads}/{user_id}/{YYYY-MM}/` e ne registra l'esito nella tabella
`uploaded_files`; la ritenzione è di 90 giorni (`scripts/cleanup_uploads.py`, cron;
`UPLOAD_RETENTION_DAYS` per cambiarla). Si rileggono da `GET /api/v1/admin/uploads*`, protetti
dall'header `X-Admin-Key` che deve valere quanto la variabile d'ambiente `ADMIN_API_KEY` —
senza quella variabile l'API risponde 503, non 403.

**Un utente segnala un import sbagliato e ti serve il suo file?**
→ [docs/deployment/UPLOAD-TRACKING.md](docs/deployment/UPLOAD-TRACKING.md)

### API del previsionale (assumptions · override · generate · promote)

`PUT /scenarios/{id}/assumptions` (bulk, `auto_generate=true`) è la porta normale;
`PATCH /scenarios/{id}/ce-override` modifica le singole voci di CE già generate;
`POST /scenarios/{id}/generate` rigenera, e con `?clear_overrides=true` azzera prima le
modifiche manuali del CE; `POST /scenarios/{id}/promote` copia una proiezione infrannuale in
un `FinancialYear` annuale, che può poi fare da anno base a uno scenario budget.

⚠️ Le prime tre falliscono in modi diversi: solo il bulk risponde **200 a un previsionale
rifiutato** (vedi «Invarianti e trappole › Previsionale»).

**Corpi di richiesta, precedenze, e che cosa azzera che cosa?**
→ [docs/budget/API-PREVISIONALE.md](docs/budget/API-PREVISIONALE.md)

## Common Tasks

- **A new ratio:** method on `FinancialRatiosCalculator` (`calculations/ratios.py`) → its NamedTuple
  → `backend/app/schemas/calculations.py` → `frontend/types/api.ts`. `/analysis` then carries it.
- **A new endpoint:** don't, if it can go into `/analysis`. If it must exist, put the route in
  `backend/app/api/v1/*.py`, the logic in `backend/app/services/`, then `frontend/lib/api.ts` +
  `types/api.ts`.
- **A schema change:** `database/models.py` → a migration script (dev: `drop_all(); init_db()`) →
  the affected calculators → `backend/app/schemas/` → `frontend/types/api.ts`.
- **A new page:** file under `frontend/app/`, `useAppContext()` for the selected company/scenario,
  and the UI rules in «Technical Constraints» below.
- **A new SP/CE line:** four files, six in some cases — see «Layout SP/CE» above. Missing one gives a
  line that appears nowhere, with no error.
- **Working on shared modules** (`database/`, `calculations/`, `importers/`): one edit reaches both
  apps — and `uvicorn --reload` does **not** reload them. Restart, or the fix "doesn't work".

## Technical Constraints

- **SQLite**: single file, no concurrent writes — be careful with transactions.
- **MinerU never on the VPS**: see «Invarianti e trappole › Ambiente».
- **Decimals**: monetary columns are `Numeric(15, 2)` — max 9.999.999.999.999,99. Backend serializes
  through `DecimalJSONResponse` (Decimal → float).
- **Italian locale**: UI in Italian, European number formatting. No emojis — lucide-react icons.
- **CORS**: localhost:3000-3002 (Next.js), 8000, 8501 (Streamlit legacy), plus
  whatever `ALLOWED_ORIGINS` adds (comma-separated).
- **Frontend**: shadcn/ui (new-york, slate base) + Tailwind v3 + next-themes + Recharts. Altman and
  FGPMI status colors are explicit green/yellow/red with `dark:` variants.
- **Tailwind `content`**: a class name in a file the `content` globs do not scan is **never
  generated** — no error, just an unstyled element. `lib/`, `hooks/` and `contexts/` are in the globs
  because `lib/pratica-indicators.ts` returns class names; `lib/tailwind-content.test.ts` pins it.
  Grepping the CSS for `.bg-green-500` also matches `.bg-green-500\/10`, so check the exact rule or
  the browser. → `docs/frontend/TAILWIND-E-CLASSI.md`
- **Print/PDF**: checking a print layout means **generating the PDF** — `emulateMedia` gives the
  right measurements but does not paginate, so it never shows a bad page break. A chart needs
  `print:break-inside-avoid` on its Card: `globals.css` protects `.recharts-wrapper`, not the card
  around it. → `docs/frontend/INDICATORI-E-STAMPA.md`

## Frontend pages

`/` (home: aziende & pratiche) · `/pratica` (the whole percorso da bilancio; `/infrannuale`
and `/aziende` redirect here) · `/budget` (scenario assumptions, and the Startup workflow) ·
`/forecast/income` (**editable** P&L: cells → batch save → BS adapts) · `/forecast/balance`
(**editable**: cells write `sp_overrides`, not `*_override` columns) · `/forecast/reclassified`
(read-only, senza ingresso dalla navigazione dal 2026-09-23) · `/cashflow` (rendiconto) · `/report` (il
**Business plan** — ReportLab, anche in Word con «Scarica Word». Il dossier Typst è **staccato** dall'interfaccia
dal 2026-09-24, in attesa di tornare come prodotto più avanzato: rotte e codice restano, `REPORT_MODELS` ha il solo
Business plan e il selettore «Modello» ricompare da sé con un secondo modello. I suoi testi AI mancanti
(`narrative_missing`) sono solo informazione e non tengono più il report in bozza; →
[docs/budget/BUSINESS-PLAN-PDF.md](docs/budget/BUSINESS-PLAN-PDF.md)) · `/import`
(works, but unlinked from the nav — the pratica Import step is the normal way in) · `/guida` (la
guida illustrata, bottone «Guida» nell'intestazione, che porta con sé la pagina di partenza (`?da=`) per la barra «Torna a …» della guida: rende `docs/GUIDA-ILLUSTRATA.md` letto al build,
e `frontend/scripts/copia-guida.mjs` — predev/prebuild — copia `docs/images/guida/` in `public/guida/`, che è
gitignorata. Si aggiorna la guida in `docs/`, mai in `public/`).

---

## Mappa della documentazione

Ogni riga è la **domanda** a cui quella pagina risponde. Se la tua domanda non è qui, il posto
giusto è il codice, non `/docs`.

| Domanda | Dove |
|---|---|
| Come funziona l'API, con esempi di chiamata? | [README.md](README.md) |
| Che cosa c'è in `/docs`, e che cosa è superato? | [docs/INDEX.md](docs/INDEX.md) |
| **Import** — routing, estrazione, netting, quadrature, infrannuale, persistenza | la tabella nella sezione «Import PDF» qui sopra (9 pagine in `docs/import/` + `docs/FIXING-IMPORT.md`) |
| Una voce XBRL in che campo `sp`/`ce` va a finire? | [docs/taxonomy/XBRL_PCI_IV_CEE_Mapping.md](docs/taxonomy/XBRL_PCI_IV_CEE_Mapping.md), [TASSONOMIA.md](docs/taxonomy/TASSONOMIA.md) |
| Come si costruisce un budget e che cosa fa il motore di previsione? | [docs/budget/FORECASTING_GUIDE.md](docs/budget/FORECASTING_GUIDE.md) |
| Salvi le ipotesi e il previsionale non si muove, o non sai che cosa azzera un override? | [docs/budget/API-PREVISIONALE.md](docs/budget/API-PREVISIONALE.md) |
| Come si provano gli endpoint degli scenari? | [docs/budget/TEST_BUDGET_API.md](docs/budget/TEST_BUDGET_API.md) |
| Quali differenze storiche restano per il PDF server M2, non per il `/report` corrente? | [docs/budget/FINAL-REPORT-PDF.md](docs/budget/FINAL-REPORT-PDF.md) |
| Il PDF Business plan esce diverso dal riferimento del committente, o un testo non torna? | [docs/budget/BUSINESS-PLAN-PDF.md](docs/budget/BUSINESS-PLAN-PDF.md) |
| Il PDF infrannuale della Stampa esce diverso dal riferimento, o un testo non torna? | [docs/budget/REPORT-INFRANNUALE-PDF.md](docs/budget/REPORT-INFRANNUALE-PDF.md) |
| Il giornale delle rettifiche si comporta male, o non sai cosa può fare da contropartita? | [docs/frontend/RETTIFICHE.md](docs/frontend/RETTIFICHE.md) |
| Lo stepper della pratica blocca un passaggio, o il wizard si perde dopo un refresh? | [docs/frontend/PRATICA-PERCORSO.md](docs/frontend/PRATICA-PERCORSO.md) |
| Devi aggiungere una voce a SP o CE, o una vista rende una riga diversa dalle altre? | [docs/frontend/LAYOUT-SP-CE.md](docs/frontend/LAYOUT-SP-CE.md) |
| Un grafico degli Indicatori è sbagliato, o la Stampa impagina male? | [docs/frontend/INDICATORI-E-STAMPA.md](docs/frontend/INDICATORI-E-STAMPA.md) |
| Una classe Tailwind non produce alcuno stile e non c'è errore? | [docs/frontend/TAILWIND-E-CLASSI.md](docs/frontend/TAILWIND-E-CLASSI.md) |
| Un utente segnala un import sbagliato e ti serve il file esatto che ha caricato? | [docs/deployment/UPLOAD-TRACKING.md](docs/deployment/UPLOAD-TRACKING.md) |
| Come si incastra l'app nell'iframe di Formula Finance, JWT compreso? | [docs/deployment/IFRAME_INTEGRATION.md](docs/deployment/IFRAME_INTEGRATION.md) |
| Come si rilascia, e che cosa va configurato in produzione? | [docs/deployment/](docs/deployment/) (`DEPLOY-JENKINS-DOCKER`, `PRODUCTION_CONFIG`) |
| Perché una scelta è stata fatta così? | `docs/superpowers/specs/` (design) e `docs/superpowers/plans/` (esecuzione) |
| La documentazione dice ancora il vero? | `/riallinea` (`.claude/skills/riallinea/`), rapporti in `docs/superpowers/allineamento/` |

> Ogni blocco che doveva avere una pagina propria ce l'ha, e le sezioni generali sono state
> compresse: lo snellimento
> ([2026-08-14-claude-md-snellito](docs/superpowers/plans/2026-08-14-claude-md-snellito.md)) è
> concluso. Il file resta **sopra** le 500 righe volute dalla spec, e l'inventario spiega dove
> vanno le 568: due terzi sono la sezione invarianti, la mappa e i sette rimandi — cioè il
> prodotto del lavoro, non il residuo da tagliare.

## Agent skills

### Issue tracker

Le issue vivono su GitHub (`XrayFinanceDEV/xbrlbudget`), via `gh` CLI.
See `docs/agents/issue-tracker.md`.

### Triage labels

Le cinque label canoniche, con i nomi di default. See `docs/agents/triage-labels.md`.

### Riprodurre un artifact

Il layout è la consegna, non il contenuto: pilota di 5 pagine, contratto estratto, verifica con la
vision. See `docs/agents/riprodurre-un-artifact.md`.

### Domain docs

Single-context. See `docs/agents/domain.md`.
