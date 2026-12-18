# Le API del previsionale — ipotesi, override, generazione, promote

Quattro superfici scrivono su uno scenario e ne rigenerano il previsionale. Falliscono in
**tre modi diversi**, e uno dei tre non si vede: è la ragione principale per cui questa pagina
esiste.

| Chiamata | Che cosa scrive | Come fallisce |
|---|---|---|
| `PUT /companies/{id}/scenarios/{sid}/assumptions` | tutte le righe di ipotesi dello scenario | **HTTP 200 anche quando il previsionale è rifiutato**; **422** con `detail.errori` quando è l'input a essere invalido (§1.2) |
| `PATCH /companies/{id}/scenarios/{sid}/ce-override` | solo le colonne `ce*_override` indicate | 400 / 404 / 500 |
| `POST /companies/{id}/scenarios/{sid}/generate` | niente (rigenera; con `?clear_overrides=true` azzera prima) | 400 / 500 |
| `PUT .../assumptions/{year}` (per anno, «deprecata») | una riga sola — **è la via con cui `/forecast/balance` salva gli `sp_overrides`** | 4xx |

## 1. Il bulk delle ipotesi, e il suo 200 bugiardo

```jsonc
PUT /companies/{id}/scenarios/{sid}/assumptions
{
  "assumptions": [
    { "forecast_year": 2025, "revenue_growth_pct": 5.0, "...": "..." },
    { "forecast_year": 2026, "revenue_growth_pct": 4.0, "...": "..." }
  ],
  "auto_generate": true
}
```

Con `auto_generate: true` il servizio sceglie il motore dal `scenario_type`
(`IntraYearEngine` per `infrannuale`, `ForecastEngine` altrimenti) e lo esegue. Se il motore
solleva — per il gate semantico sulla fonte, per ricavi di base negativi, per qualunque
ragione — l'eccezione viene **catturata** e la risposta è ugualmente **200**
(`backend/app/services/assumptions_service.py:427-434`):

```jsonc
{ "success": true, "assumptions_saved": 2,
  "forecast_generated": false,
  "forecast_years": [2025, 2026],
  "diagnostics": [],
  "message": "Ipotesi salvate, ma il previsionale non è stato calcolato: ..." }
```

Due dettagli che si sbagliano facilmente:

- `success` resta `true`: si riferisce al **salvataggio delle ipotesi**, che è davvero
  avvenuto e committato prima del tentativo di generazione.
- `forecast_years` **non è vuoto**: è l'elenco degli anni delle ipotesi salvate, non degli
  anni previsionali prodotti. A restare vuoto è `analysis.forecast_years` della successiva
  `GET /analysis`. Chi controlla `forecast_years.length` invece di `forecast_generated`
  non si accorge di nulla.
- `diagnostics` è dichiarato sempre. Su una generazione infrannuale riuscita contiene gli
  avvisi/errori restituiti dal motore; su generazione non richiesta o fallita è `[]`. Vive
  accanto a `forecast_generated`, non lo sostituisce.

I tre chiamanti in `frontend/` controllano `forecast_generated === false` e mostrano un
`toast.warning` col `message`: `app/budget/page.tsx:991-994`, `app/pratica/page.tsx:801`
(`calculateProjectedBS`) e `:895` (`saveProjection12M`). Un quarto chiamante che se ne
dimenticasse dipingerebbe una colonna Proiezione vuota sotto un toast verde.

### 1.1 `forecast_stale` — il previsionale mostrato è più vecchio delle ipotesi o delle rettifiche

Se l'utente esce dal wizard invece di leggere il toast, o è passato dal percorso
`auto_generate=false`, le pagine successive (CE Prev., SP Prev., Riclassificato, Rendiconto,
Report) continuavano a mostrare i numeri della generazione **precedente**, senza alcun segnale.
`GET /companies/{id}/scenarios/{sid}/analysis` porta ora tre campi per questo
(`backend/app/services/forecast_freshness.py`; `analysis_service.py` lo usa senza duplicare il
confronto):

| Campo | Valore |
|---|---|
| `forecast_stale` | `true` quando l'ultima scrittura delle `BudgetAssumptions` è **successiva** all'ultima generazione riuscita del `ForecastYear`. Dichiarato **sempre**, anche `false`: una chiave assente varrebbe zero, cioè "allineato" — tacere sarebbe dichiararsi puliti senza averlo controllato. Nessun `ForecastYear` **o** nessuna ipotesi ⇒ `false`: un controllo che manca è "non lo so", mai un verdetto negativo. |
| `assumptions_updated_at` | ISO 8601 in **UTC esplicito con la `Z`**, o `null` se non ci sono ipotesi. |
| `forecast_updated_at` | ISO 8601 in **UTC esplicito con la `Z`**, o `null` se non è mai stato generato nulla. |
| `forecast_stale_reasons` | Perché `forecast_stale` è vero: `"ipotesi"` (ipotesi salvate dopo la generazione) e/o `"rettifiche"` (SP o CE dei bilanci di partenza modificati dopo la generazione, #67). Lista vuota quando è allineato. |
| `sources_updated_at` | Ultima modifica di SP o CE dei bilanci da cui parte il previsionale (anno base; parziale e riferimento dell'infrannuale), ISO UTC con la `Z`, o `null`. |

**Rettifiche dopo il calcolo (#67, 2026-12-18).** `PUT /companies/{id}/years/{year}/adjustments` riscrive SP e
CE senza toccare scenario e ipotesi: fino a questa data il previsionale restava sui numeri di prima senza
avviso. Ora `forecast_stale` è vero anche in quel caso, il Business plan resta bloccato (`forecast_stale`,
messaggio «Forecast precedente alle rettifiche del bilancio.») e il promote rifiuta. Si confronta la data delle
righe di `BalanceSheet`/`IncomeStatement`, non del `FinancialYear`, così una conferma delle rettifiche senza
importi cambiati non dichiara nulla. Nessuna rigenerazione automatica (decisione del proprietario): le pagine
offrono «Rigenera il previsionale» (`POST /generate`) quando il motivo è solo la rettifica.

Le colonne sorgente sono `datetime.utcnow()` **ingenuo** (nessun fuso in colonna): il servizio
aggiunge la `Z` a mano dopo aver normalizzato un eventuale timestamp con fuso in UTC. Ometterla
farebbe leggere il valore come ora **locale** da `Date.parse` — misurato: `08:00` diventerebbe
`06:00Z` in Europe/Rome. Il confronto che decide `forecast_stale` è sugli **istanti** `datetime`,
non sulle stringhe: `isoformat()` omette la frazione quando i microsecondi sono zero, e l'ordine
lessicografico di `"…00Z"` rispetto a `"…00.500000Z"` è l'inverso di quello dei due istanti.

`POST /generate`, per contrasto, **non** cattura: fa 400 su `ValueError` e 500 su tutto il
resto (`backend/app/api/v1/budget_scenarios.py:1019-1028`). Lo stesso motore, lo stesso errore,
due esiti HTTP opposti a seconda della porta da cui si è entrati.

### 1.2 Input invalido: 422, e nulla si salva

Dal lotto 3A (Task 7a) il bulk distingue due rifiuti che prima uscivano dallo stesso modo, o da
nessuno dei due. Un input **malformato** — un tetto di scoperto negativo, un acconto negativo, un
driver di indicizzazione sconosciuto, un tasso al 500%, un anno fuori sequenza — non arriva più
né al motore né alle colonne: ogni riga passa lo schema tipizzato `BudgetAssumptionsBulkRow` e la
contiguità degli anni viene controllata **prima** della `DELETE` delle ipotesi esistenti
(`backend/app/services/assumptions_service.py`, `validate_assumptions_list` e
`validate_bulk_rows`). Un input **valido che il motore rifiuta**, invece, risponde ancora 200 con
`forecast_generated: false`: è il paragrafo sopra, e non è cambiato.

Il rifiuto esce come **422** con un `detail` strutturato, non una stringa
(`backend/app/api/v1/budget_scenarios.py`, `except assumptions_service.AssumptionsValidationError`):

```jsonc
{ "detail": {
    "message": "Ipotesi non valide: nulla è stato salvato",
    "errori": [
      { "forecast_year": 2027, "campo": "overdraft_limit",
        "messaggio": "deve essere maggiore o uguale a 0 (ricevuto: -100)" }
    ] } }
```

- `errori` porta **tutti** gli errori di tutte le righe in una sola risposta, nell'ordine delle
  righe: una schermata che ne mostra solo il primo starebbe mentendo sugli altri.
- `campo` è il percorso **punto** del campo: `overdraft_limit` in cima alla riga,
  `sp_indexing.sp16g` dentro il sacco dei driver, `financing_loans.0.interest_rate` dentro un
  elenco. Per un errore che non è attribuibile a una riga (il `forecast_year` che non si converte,
  l'elenco vuoto) `forecast_year` è `null` e `campo` è il nome del campo in causa.
- Gli errori di calendario non vengono da Pydantic ma da `validate_assumptions_list`, che ora li
  raccoglie insieme: `l'anno di previsione 2026 deve essere successivo all'anno base 2026`,
  `l'anno di previsione 2027 e' ripetuto`, `anni non consecutivi: dopo il 2027 viene il 2029, manca
  il 2028`. Prima le righe 2027 e 2029 senza la 2028 venivano accettate: ricavi con un passo di
  crescita, prestito con due.

**I `null` del client non sono errori.** Le schermate svuotano una cella mandando `null`, e
`build_assumption_row` li coalisce sui default di colonna: per questo `_senza_null` li toglie
**prima** dello schema — sulla riga, dentro gli elenchi di `financing_loans` e
`tax_temporary_differences`, dentro `sp_overrides` e dentro i piani di `pregresso`. Un `null` che
arrivasse a uno schema tipizzato sarebbe un `*_type` ("tipo sbagliato: serve un numero") su un
campo che l'utente ha semplicemente lasciato vuoto. Misurato il **2026-09-13** su `c907fee`:
**3761** righe passano da `validate_bulk_rows` in **1305** chiamate provenienti da **234** test,
e due sole di esse risulterebbero
rifiutate **per colpa dei `null`** — senza la pulizia si fermerebbero
`tests/test_forecast_preview.py::test_null_and_fractional_inputs_match_persisted_numbers` e il caso
omonimo di `tests/test_bulk_tipizzato.py`. Sono invece **tre** i payload dei test esistenti che
l'input-tipizzato rifiuta per un'altra ragione, e sono i tre nominati nel task: un tetto di scoperto
negativo e una differenza temporanea senza `name` li ferma lo schema `BudgetAssumptionsBulkRow`,
mentre un `forecast_year` "abc" non arriva fin lì — lo ferma la conversione a intero dentro
`validate_assumptions_list`, la stessa `AssumptionsValidationError`.

**Come si traduce un errore di Pydantic** (`messaggio_errore_campo`): il `type` decide il testo, e
il valore ricevuto si mostra sempre fra parentesi — tranne per un campo mancante, dove "ricevuto:
None" non aggiungerebbe nulla.

| `type` | `messaggio` |
|---|---|
| `missing` | `campo obbligatorio mancante` |
| `greater_than_equal` / `greater_than` | `deve essere maggiore o uguale a {ge}` / `deve essere maggiore di {gt}` |
| `less_than_equal` / `less_than` | `deve essere minore o uguale a {le}` / `deve essere minore di {lt}` |
| `literal_error` | `valore non ammesso: sono ammessi 'ricavi', 'acquisti' o 'personale'` |
| `string_pattern_mismatch` | `valore non ammesso` |
| `string_too_short` / `string_too_long` | `testo troppo corto (minimo {min_length} caratteri)` / `…lungo (massimo {max_length} caratteri)` |
| `value_error` | il testo dell'eccezione sollevata dal validatore del modello — per questo i due messaggi di `FinancingLoanInput.validate_contract` sono ora in italiano |
| `decimal_parsing` / `decimal_type` / `float_parsing` / `float_type` | `tipo sbagliato: serve un numero` |
| `int_parsing` / `int_type` / `int_from_float` | `tipo sbagliato: serve un numero intero` |
| `bool_parsing` / `bool_type` | `tipo sbagliato: serve vero o falso` |
| `dict_type` / `model_type` / `model_attributes_type` | `tipo sbagliato: serve un oggetto` |
| `list_type` / `string_type` | `tipo sbagliato: serve un elenco` / `serve un testo` |
| qualunque altro | `valore non valido` |

Una sottoclasse di `ValueError`, quindi **l'anteprima non cambia**: `AssumptionsValidationError`
passa attraverso l'`except ValueError` di `POST /preview` e risponde 400, e su un tetto negativo è
ancora il motore a dire il difetto vero (`ricevuto -1.000,00`, non "fabbisogno oltre il tetto
concesso"). Il 200 con `forecast_generated: false` vale per un input **valido** che il motore
rifiuta. Un primo anno diverso da anno base + 1 resta accettato (oggi lo è: solo gli anni ≤ anno
base sono rifiutati). L'anteprima non applica lo schema tipizzato.

Che il `detail` si legga a schermo è il **Task 7b**: oggi il wizard budget e la schermata Startup
mostrano, su questo 422 come su ogni altro errore, un solo messaggio grezzo.

## 2. Gli override: due meccanismi, non uno

Nel passo Costi del wizard, `variable_materials_growth_auto` e
`variable_services_growth_auto` indicano se lo scostamento della parte variabile rispetto ai
ricavi è automatico. Sono stato della schermata: il motore usa invece
`variable_materials_growth_pct` e `variable_services_growth_pct`, che il client scrive come
`revenue_growth_pct + scostamento` (limitato fra −100 e 100). Lo stesso principio vale per
`fixed_materials_growth_auto` e `fixed_services_growth_auto`, che seguono l'inflazione finché
la casella non viene personalizzata.

### 2.1 Conto economico — 32 colonne `ce*_override`

`BudgetAssumptions` porta **32** colonne `ce*_override` (`database/models.py`, modello `BudgetAssumptions`), non 31:
`ce01`–`ce20` meno `ce17` (sostituito dalle sue due sotto-voci), più `ce03a` (incrementi di
immobilizzazioni per lavori interni, A.4), `ce08a`–`d`, `ce09a`–`d`, `ce11b`, `ce17`, `ce17a`,
`ce17b`. Lo stesso insieme di 32 compare in `backend/app/schemas/budget.py` (due volte),
nell'allowlist `CE_OVERRIDE_FIELDS` di `backend/app/services/assumptions_service.py` e nella
mappa `FIELD_TO_OVERRIDE` di `frontend/app/forecast/income/page.tsx:72`.

Ogni colonna è un **valore assoluto in euro**. `NULL` = usa il calcolo del motore.
`ce20_override` fissa le imposte totali e scavalca `tax_rate` (`forecast_engine.py:2115-2116`,
`intra_year_engine.py:271-272`); `ce17a_override`/`ce17b_override` sono letti separatamente,
**non** come netto in `ce17_override` (`forecast_engine.py:2341-2342`).

Il batch:

```jsonc
PATCH /companies/{id}/scenarios/{sid}/ce-override
{ "overrides": [
    { "forecast_year": 2026, "field": "ce01_override", "value": 1750000 },
    { "forecast_year": 2026, "field": "ce05_override", "value": null }
] }
→ { "success": true, "applied": 2 }
```

`value: null` azzera l'override e restituisce la riga al motore. Un `field` fuori
dall'allowlist è **400**, un anno senza riga di ipotesi è **404**, e la rigenerazione avviene
una volta sola alla fine — **nella stessa transazione del salvataggio**
(`assumptions_service.apply_ce_overrides`). Se la rigenerazione fallisce, lo status **dipende dal
motivo** (`budget_scenarios.py:831-840`, `patch_ce_override`): un rigetto di dominio del motore —
`ValueError`, il caso reale nella stragrande maggioranza (`Fabbisogno finanziario scoperto`, un
override incompatibile con lo scoperto, ecc.) — risponde **400**; solo un'eccezione davvero
inattesa (un bug, non un rifiuto legittimo dell'ipotesi) risponde **500**. In ENTRAMBI i casi
**nessuno** degli override del lotto resta scritto: `db.rollback()` disfa tutto cio' che la
chiamata aveva applicato, quindi una `GET` successiva legge le ipotesi esattamente come prima
del tentativo. Prima di questa correzione gli override venivano committati **prima** di provare
a rigenerare: un fallimento li lasciava comunque scritti, e si applicavano (facendo fallire di
nuovo, con lo stesso errore) alla prima rigenerazione successiva — invisibile all'utente, perché
il client scarta la modifica rifiutata e mostra il previsionale vecchio.

Su `/forecast/income` il ciclo è: clic sulla cella previsionale → input in linea → `blur`/Enter
mette la modifica in `pendingEdits` (**sfondo giallo + sottolineatura gialla**) → compare
«Aggiorna Previsionale» → il clic manda tutto in un `PATCH` solo, invalida la cache di
`/analysis` e ricarica. Una cella svuotata manda `null`. Un override **già persistito** si
riconosce da una sottolineatura `border-b-2 border-primary` — il colore del tema, non un blu
fisso — e lo stato si legge dall'oggetto `assumptions` della risposta di `/analysis`
(`app/forecast/income/page.tsx:508-527, 546-551`).

### 2.2 Stato patrimoniale — il sacco JSON `sp_overrides`

`BudgetAssumptions.sp_overrides` è una colonna **JSON** (`database/models.py`), un dizionario
`{campo_sp: valore}`. Non è un residuo: `/forecast/balance` è **editabile** e la scrive
(`frontend/app/forecast/balance/page.tsx:153-158`), in un lotto UNICO che può toccare **più
anni in una sola chiamata**:

```jsonc
PATCH /companies/{id}/scenarios/{sid}/sp-override
{ "overrides": [
    { "forecast_year": 2026, "field": "sp16a_debiti_banche_breve", "value": 400000.55 },
    { "forecast_year": 2027, "field": "sp16a_debiti_banche_breve", "value": 350000.00 },
    { "forecast_year": 2026, "field": "sp06a_crediti_clienti_breve", "value": null }
] }
→ { "success": true, "years": 2 }
```

entrambi i motori applicano il sacco in coda al calcolo dello SP (`forecast_engine.py:3525`,
`intra_year_engine.py:572`), e il ramo a 12 mesi del wizard della pratica ne manda una versione
propria, con tutte le voci SP del periodo (`app/pratica/page.tsx:876`).

`PATCH /sp-override` (`assumptions_service.apply_sp_overrides`, `budget_scenarios.py:873-951`)
applica TUTTE le voci del lotto — anche su anni diversi — PRIMA di rigenerare, una volta sola,
nella STESSA transazione: un rifiuto (400 se il motore solleva un `ValueError`, 500 altrimenti —
stessa distinzione di §2.1) fa `db.rollback()` dell'INTERO lotto, non solo dell'ultima voce, e
`sp_overrides` resta esattamente come prima della chiamata su OGNI anno toccato. Non c'è
un'allowlist di campi come `CE_OVERRIDE_FIELDS`: una chiave che il risultato del motore non
riconosce è ignorata in silenzio (vedi sotto).

Prima di tutto questo, però, il **corpo** è validato da
`budget_schemas.SpOverrideRequest` (`backend/app/schemas/budget.py:446-465`): un `value` non
numerico, un NaN/infinito, un `forecast_year` mancante o un `overrides` che non è una lista
rispondono **422**, e nulla viene scritto né rigenerato. Fino al lotto 2 la rotta non aveva
alcuno schema (`request: Any = Body(...)`), quindi un `"abc"` giungeva intatto al
`Decimal(str(raw_value))` del motore (dentro `ForecastEngine._apply_sp_overrides`),
che solleva `decimal.InvalidOperation` — un `ArithmeticError`, non un `ValueError` — e l'unica
risposta possibile era un **500** «Forecast regeneration failed» (M2). Il rollback era già
corretto e nulla restava scritto: sbagliato era solo il codice. Un corpo valido si comporta
come prima anche nella forma salvata: `_sp_override_json_value` (`budget_scenarios.py:849-865`)
ricompone un numero della stessa specie che portava il JSON — `model_dump(mode="json")` di
Pydantic 2 girerebbe i `Decimal` in stringhe, `jsonable_encoder` in float anche dove il corpo
ne portava uno intero (`1000` → `1000.0`).

Ricaduta sul frontend: nessuna. `patchSpOverrides` (`lib/api.ts:720-730`) manda già
`value: number | null` (`OverrideBatchEntry`, `lib/forecast-balance-save.ts:50-54`), e
`getErrorMessage` sa leggere il `detail` a lista di un 422 (`lib/utils.ts:32-37`).

Sostituisce un pattern precedente (fino al giro di correzione 3 del task 10):
`PUT /assumptions/{year}` **per ogni anno modificato, in parallelo** (`Promise.all` lato
client). Dal giro di correzione 2 ciascuna di quelle chiamate rigenerava l'INTERO scenario
nella propria transazione: N rigenerazioni pesanti in corsa sullo stesso file SQLite rischiavano
`database is locked`, e un anno poteva essere validato senza ancora vedere la modifica
dell'altro (non ancora committata) — un rifiuto spurio anche quando la combinazione delle due
modifiche sarebbe stata valida. `PATCH /sp-override` applica tutto prima di rigenerare una volta
sola, eliminando sia la concorrenza sia il rifiuto spurio. `PUT /assumptions/{year}`
(`assumptions_service.update_single_year_assumptions`) resta disponibile con la stessa garanzia
transazionale del giro 2 per un aggiornamento di un singolo anno — nessun chiamante nel
frontend la usa più.

`ForecastEngine._apply_sp_overrides` e i controlli che corrono sulla stessa
scrittura hanno cinque comportamenti da conoscere:

1. una chiave che non esiste nel risultato è **ignorata in silenzio**;
2. ogni valore è **clampato a ≥ 0**, tranne `sp13_utile_perdita` e
   `sp12h_riserva_neg_azioni_proprie`: un override negativo su qualunque altro campo diventa
   uno zero, senza errore;
3. il dettaglio vince sull'aggregato, e la cassa resta la voce di pareggio a meno che non sia
   stata forzata esplicitamente;
4. un override dell'**aggregato** `sp16`/`sp17` senza override sulle sue voci mette la
   differenza su `sp16g`/`sp17g`; se quella voce è governata da un piano `altri_debiti` o da
   un'indicizzazione, l'override è **rifiutato** con un `ValueError` in italiano (§10). I debiti
   finanziari `a`/`b`/`c` non ricevono mai né questa differenza né il centesimo di
   arrotondamento (`_sp_forced_fields`, `_normalize_balance_sheet_cents`);
5. un override sul lato **oltre** di un saldo con piano di scadenziamento (`sp17d`, `sp17e`,
   `sp17f`, `sp17g`, `sp07` e le sue sotto-voci commerciali `sp07a`–`sp07d`/`sp07g`) è
   **rifiutato** con un `ValueError` in italiano, in qualunque anno del piano, l'ultimo dopo
   l'ultima rata compreso; lo stesso sul lato **breve** dei quattro debiti quando il valore
   forzato scende sotto la rata dovuta l'anno dopo — tranne i tributari in via manuale, dove il
   lato breve resta libero: lì la guardia è il rifiuto sul totale `sp16e + sp17e` (§9) — e su
   `sp17e` anche senza piano, quando l'anno che lo leggerebbe è a saldo + acconto
   (`_rifiuto_override_governati`). Sul lato breve dei **crediti commerciali** lo stesso rifiuto
   vale sulla parte commerciale di `sp06` (l'aggregato, o una sua sotto-voce `sp06a`–`sp06d`/
   `sp06g`, o `sp06e`/`sp06f` se la spostano): sotto il residuo a breve del piano il `generated`
   dichiarato diventerebbe un credito nuovo negativo, e il motore lo rifiuta — ma da
   `_realign_sp_declarations`, non da `_rifiuto_override_governati`, perché qui non c'è un unico
   campo forzato da confrontare: il residuo si misura sul persistito (`sp06 − sp06e − sp06f`),
   dopo che gli altri override dell'anno sono già stati applicati. Sul
   `PATCH /sp-override` è un 400 con
   rollback del lotto intero; sul bulk è `forecast_generated: false` con l'override salvato
   comunque.

Un `sp_overrides` su `sp05b` o `sp05d` (prodotti in corso, prodotti finiti) muove la **cassa**
nell'anno N e arriva al CE solo nell'anno N+1, via `ce02`: `ce02` di N+1 è la variazione fra la
giacenza forzata di N e la chiusura di N+1 — stesso schema di `sp05a` sotto B01 (`ce10`). Nell'anno
dell'override `ce02` non si sposta, e il foglio quadra lo stesso perché la differenza passa per la
cassa.

Dopo gli override, le scomposizioni dei `details` seguono il persistito
(`_realign_sp_declarations`): `details['imposte']`, le righe di `details['pregresso']` — i
quattro saldi di debito e, dallo stesso giro, anche `crediti_commerciali` — e il `valore` di
`details['indicizzazione'][voce]`; per la posizione tributaria il valore forzato di
`sp16e`/`sp06e` diventa lo stato d'apertura dell'anno dopo (§9). Sulla riga `crediti_commerciali`
il riallineamento non è incondizionato come sui quattro debiti: se la parte commerciale
persistita scende sotto il `residual_short` che il piano deve incassare l'anno dopo, il
`generated` dichiarato diventerebbe negativo — un credito nuovo negativo, che il motore non
modella (decisione del proprietario, 2026-09-11) — e la generazione si **rifiuta** invece di
scrivere la riga (§2.2, punto 5).

## 3. Precedenza, e che cosa sopravvive a che cosa

Un override **vince sempre** sulla percentuale di crescita della stessa riga: si può cambiare
`revenue_growth_pct` quanto si vuole, se `ce01_override` è valorizzato il ricavo previsionale
non si muove. Vince tranne sulle righe che il piano governa: sul lato oltre di un saldo con
piano di scadenziamento, e sul lato breve sotto la rata dovuta l'anno dopo, l'override non è
ammesso (§2.2).

Sulle **righe a giorni** — `sp06a`, `sp06b`, `sp06c`, `sp06d`, `sp06g` (le voci commerciali
ripartite dal DSO, `_alloc`; `sp06e` e `sp06f` non ci sono: seguono la posizione tributaria e le
imposte differite, non i giorni) e `sp16d` (DPO) — un
override vale invece **un anno solo**: la riga si ricalcola ogni anno dalla formula dei giorni,
non da `prev`, quindi dall'anno N+1 torna quella senza override e la differenza rientra come
variazione del circolante dell'anno dopo (il rendiconto la mostra come flusso operativo, non
sparisce). Era così già prima del lotto; le righe che crescono da `prev` portano invece
l'override avanti.

E gli override **sopravvivono al salvataggio**:

| Azione dell'utente | Chiamata | Effetto sugli override |
|---|---|---|
| `/budget` → «Salva e Calcola Previsionale» | `PUT /assumptions` (`auto_generate=true`), righe idratate | **conservati** |
| `/budget` → «Ricalcola» **senza** spuntare la casella | `POST /generate` | **conservati** |
| `/budget` → «Ricalcola» **con** *«Azzera le modifiche manuali del CE previsionale»* | `POST /generate?clear_overrides=true` | azzerati — ma vedi sotto |
| `/forecast/income` → svuotare una cella | `PATCH /ce-override` con `value: null` | azzerato solo quello |

`clear_overrides` scorre `assumption.__table__.columns` e mette a `None` ogni colonna il cui
nome **finisce per `_override`** (`budget_scenarios.py:1003-1007`). `sp_overrides` finisce per
`_overrides`: **non viene azzerato**. La casella dice «del CE previsionale» e in questo è
onesta, ma chi la spunta aspettandosi di tornare al previsionale puro del motore si tiene
tutti gli override di stato patrimoniale.

## 4. I giorni di rotazione derivati dall'anno base

Quando `dso_days` / `dio_days` / `dpo_days` non sono impostati nelle ipotesi, il motore li
deriva dall'anno base con `DAYS = 360` (`forecast_engine.py:2484`):

| | formula | nota |
|---|---|---|
| DSO | `(sp06a + sp07a) / ce01 × 360` | solo i crediti verso **clienti** (da #61 S03/S27, 2026-10-05; prima `sp06 − sp06e − sp06f`): le altre voci commerciali non hanno giorni e restano quelle dell'anno prima, salvo un piano `crediti_commerciali` (il DSO derivato resta allora sull'intero commerciale a breve). Dichiarato in `details['dso_clienti']` |
| DIO materie e semilavorati | `(sp05a + sp05b) / (ce05 + ce10) × 360` | il denominatore è il **consumo** di materie; `dio_days` esplicito vale per questo gruppo |
| DIO prodotti finiti e merci | `sp05d / ce01 × 360` | sui **ricavi**; `dio_pf_days` esplicito (colonna nuova, `NUMERIC(10,2)`, `migrate_db.py`) vale per questo gruppo; `details['dio_pf_applied']`. Lavori in corso e acconti (`sp05c`, `sp05e`) hanno giorni dedotti dai ricavi, senza input (`details['dio_altre_applied']`) |
| DPO | `sp16d / (ce05 + ce06) × 360` | solo i debiti **verso fornitori**, non l'aggregato `sp16` (`:2429-2442`) |

> **L'aliquota di default non è quella che l'app usa, e dal 2026-09-18 è quella che gira.** Lo
> schema Pydantic ha `tax_rate: Decimal = 24` (`backend/app/schemas/budget.py`, l'IRES da sola) e
> nessuna schermata la manda; il motore applica `tax_rate` **così com'è**
> (`ForecastEngine._tax_components`), quindi ciò che il client scrive è ciò che si paga. Chi manda
> che cosa: il wizard ipotesi e la tab Proiezione dell'infrannuale mandano l'**aliquota proposta**
> dal server (`GET /companies/{id}/years/{anno}/aliquota-proposta`: l'effettiva dell'ultimo
> consuntivo depositato, con cap al 60% e ripiego 27,9); la forma **Startup** manda il 27,9 fisso
> (`STARTUP_TAX_RATE_PCT` in `app/budget/page.tsx`), che è la sola aliquota sensata quando non
> esiste un consuntivo; un anno aggiunto allungando l'orizzonte eredita quella del piano
> (`lib/budget-horizon.ts`). Il 24% si vede solo su una chiamata che ometta il campo.

Il circolante scala quindi con i ricavi e i costi previsionali, **anche quando questi vengono
da un override CE**: `_calculate_balance_sheet` legge `forecast_inc`, cioè il conto economico
già calcolato con gli override applicati (`:2133-2134`). Più ricavi → più crediti; più acquisti
→ più debiti verso fornitori; la cassa fa da pareggio, ma **solo verso l'alto**: un fabbisogno
di cassa non diventa mai da solo debito a breve. Di default il motore solleva `Fabbisogno
finanziario scoperto di <importo>` e non produce nulla; solo con `overdraft_allowed` (per anno di
ipotesi) il fabbisogno diventa uno scoperto generato dal piano, dichiarato in `sp16a` e nei
`details` (`scoperto_generato`, `scoperto_residuo`) — vedi «Forecasting Engine» in `CLAUDE.md`.

> **Avvisi e firma (#61/#62).** Ogni anno di piano porta `details['avvisi']`, lista di frasi italiane
> sempre presente, persistita in `ForecastYear.engine_meta['avvisi']` (con `engine_version: "3"` e
> `imposte_versate`, i versamenti d'imposta che il rendiconto mostra come «imposte pagate»). Un avviso non
> cambia alcun numero. `ce02` = Δ(`sp05b + sp05d`) è derivato, `ce03` (A.3) no (zero negli anni di piano salvo override, R04), né `ce03a` (A.4: zero salvo `ce03a_override` dalla `ENGINE_VERSION` "5"), e
> l'override di `ce02` è rifiutato se porta i prodotti finiti sotto zero.

> **Per Immobiliare (5) ed Edilizia (6) la soglia sul DIO dedotto non c'è** (lotto 3A, Task 10):
> un magazzino oltre l'anno lì è il mestiere (immobili in rimanenza, lavori in corso su ordinazione),
> e i giorni dedotti scalano coi ricavi anche oltre 365. La tabella sta in un punto solo,
> `projection_common.soglia_giorni_magazzino` (`None` = nessuna soglia, altrimenti 365 giorni),
> usata da entrambi i motori. Vale **solo** per i giorni *dedotti* delle *rimanenze*: un
> `dio_days` esplicito non passa dalla guardia in nessun settore, e DSO e DPO restano a 365
> giorni ovunque. Il motore budget dichiara la soglia applicata ogni anno in
> `details['soglia_giorni_magazzino']`: `{settore, giorni_max}`, con `giorni_max: null` che vuol
> dire «nessuna soglia»; l'infrannuale aggiunge `soglia_giorni` al diagnostico
> `degenerate_turnover_ratio` (vedi §5 di `docs/import/REGOLE-IMPORT-05-INFRANNUALE.md`).

## 4-bis. Il nuovo finanziamento: che cosa sta a breve

Un prestito nuovo è la legacy `financing_amount` / `financing_duration_years` /
`financing_interest_rate` della riga d'ipotesi, oppure una riga di `financing_loans[]` con
`amount` (ed eventualmente `grace_years` e `balloon_pct`). Si rimborsa col calendario del kernel
`new_financing_schedule` (`calculations/projection_common.py`): quote capitali costanti dopo
l'eventuale preammortamento, maxirata insieme all'ultima rata, interessi in `ce15` sul residuo di
apertura. Un contratto misto (`amount` e `opening_residual` sulla stessa riga) si divide in due
contratti con le stesse condizioni (`contratti_da_riga_finanziamento` in
`calculations/projection_common.py`, chiamata da `assemble_financing`): la parte nuova segue questa
sezione, quella pregressa no.

**Capitale per anno.** Una riga di `financing_loans[]` con `opening_residual` puo' portare
`repayments` — un importo per anno di piano, indice 0 = primo anno — al posto della durata: e' il
capitale rimborsato in quell'anno, mai oltre il residuo; oltre la lista non si rimborsa nulla e il
residuo resta in bilancio a fine piano. Interessi sul residuo di apertura, come per ogni contratto.
`repayments` vale solo sul pregresso (`amount` = 0), senza preammortamento ne' maxirata; la somma
non puo' superare il residuo (422 dal bulk). Nel contratto del kernel `repayments` arriva con
`year` = primo anno di piano; `duration_years` e' allora facoltativa (spec 2026-09-15 §5.1).

Il residuo del prestito **non** sta tutto in `sp17a_debiti_banche_lungo`: la parte che il
calendario rimborsa **nell'anno dopo** sta in `sp16a_debiti_banche_breve`, il resto in `sp17a`
(`quota_breve_prestiti_nuovi` in `calculations/projection_common.py`; la separazione pregresso /
prestito nuovo di apertura è `separa_prestiti_nuovi`, stessa famiglia — lotto 3A, Task 3).

- Finché anche l'anno dopo è di preammortamento la quota a breve è zero; nell'anno prima della
  maxirata la maxirata sta a breve.
- L'ultimo anno di piano non si azzera: la rata dell'anno oltre l'orizzonte viene dal contratto.
- La quota è la differenza fra due residui al centesimo della catena persistita, non la rata
  arrotondata: 100.000,38 in 4 anni ha rata 25.000,095 e quota a breve 25.000,09.
- È una riclassifica dello stato patrimoniale, non un flusso: interessi e risultato non cambiano, e
  — **senza un `sp_overrides` su `sp16a` o `sp17a`** — nemmeno cassa e totale del debito bancario.
  Il cash sweep non la tocca mai: rimborsa solo lo scoperto e il debito bancario pregresso senza
  piano (§4-ter); il debito bancario pregresso conserva la propria ripartizione. Il rendiconto
  (`backend/app/calculations/cashflow_detailed.py`, `cashflow.py`) non la vede nemmeno lui: il
  circolante e' `sp16`/`sp17` **meno** `financial_debt_short`/`financial_debt_long` (non la somma dei
  sotto-campi operativi, che puo' scostarsi di un centesimo dall'aggregato), il finanziario e'
  `financial_debt_short`/`financial_debt_long` — mai l'aggregato grezzo
  `sp16`/`sp17` — quindi la riclassifica fra `sp16a` e `sp17a` non attraversa il confine
  operativo/finanziario del rendiconto.
- I proventi da partecipazioni (`ce13`) tolti dall'utile nel primo blocco rientrano come dividendi
  incassati, e `cash_reconciliation.third_party_funds_gap` dichiara lo scarto fra i mezzi di terzi per
  residuo e la variazione misurata del debito finanziario: zero quando il rendiconto classifica ogni
  movimento.
- `details['debito_bancario']['contratti']` dichiara ogni anno il `breve` di ogni prestito,
  riconciliato con quanto `sp16a` persiste davvero (§4-ter).

**Perché conta:** `sp16` e `sp17` stanno entrambi nel passivo, quindi il pareggio non vede dove sta
la quota; la vedono CCN, current ratio e circolante di Altman. Sulla base del kit di test (12.345,67
di breve e 23.456,79 di lungo pregresso, 100.000,38 in 4 anni al 4,35%) il current ratio 2027 è
2,0794 (0,3620 il circolante di Altman, CCN/TA); con tutto il prestito oltre l'esercizio
risultavano 2,4206 e 0,4093.

Un `sp_overrides` su `sp16a` **o su `sp17a`** cambia significato rispetto a prima di questo task, e
muove cassa e debito bancario totale della quota — in direzioni opposte, perché la riclassifica
avviene PRIMA che gli override vengano applicati:
- `sp16a` ora fissa un totale che **contiene** la quota. Se la porta sotto, il taglio cade prima sul
  breve pregresso e la quota dichiarata è ciò che ne resta: un override salvato quando il prestito
  stava tutto in `sp17a` oggi toglie anche la quota a breve dal debito (−25.000,09 di debito e di
  cassa ogni anno, sul kit di test).
- `sp17a` ora fissa solo la parte **oltre** la quota: la quota resta comunque a breve in `sp16a`,
  sopra il totale forzato. Un override salvato quando il prestito stava tutto in `sp17a` oggi
  aggiunge quindi la quota al debito (+25.000,09 di debito e di cassa ogni anno, sul kit di test).

## 4-ter. Il cash sweep e `details['debito_bancario']`

Il perimetro dello sweep, dal lotto 3A (decisione 3 del proprietario):

- Lo sweep rimborsa (1) lo scoperto, come prima — la cassa netta lo contiene gia' — e (2) il debito
  bancario pregresso **senza alcun piano**: nell'anno non ci sono contratti con residuo iniziale
  (`opening_residual`) né `existing_debt_repayment_years` > 0. Prima la quota a breve, poi la lunga.
  Nient'altro.
- `existing_debt_repayment_years` si legge dalla riga di **quell'anno** e non si porta avanti da solo
  come una percentuale di crescita: un piano a più anni che non lo ripete su ogni riga perde
  l'esenzione dallo sweep proprio dove manca, e lo sweep salda il residuo restante in un colpo solo —
  misurato: 35.802,46 di apertura, `existing_debt_repayment_years=3` dichiarato solo nel 2027
  (rimborso a piano 11.934,15), sweep che chiude i restanti 23.868,31 nel 2028, due anni prima della
  scadenza del piano (rilievo I1 della revisione del lotto 3A Task 2). Dal wizard nuovo il caso non si
  produce più: dal giro di rilievi del 15/09 il passo 5 «Patrimoniale pregresso» non scrive più questo
  campo — i finanziamenti pregressi si scadenziano per contratto, anno per anno
  (`financing_loans[].repayments`, §4-bis e §4-ter sotto); un vecchio «rimborso in N anni» lo converte la
  migrazione degli scenari salvati (`frontend/lib/budget-migrazione.ts`), che lo azzera dopo la
  conversione. Il campo resta per chi chiama l'API direttamente senza ripeterlo su ogni riga, o per uno
  scenario migrato che non ha ancora salvato.
- I contratti della griglia, il prestito nuovo della legacy `financing_amount` e il pregresso con gli
  anni di rimborso **seguono solo il proprio piano**, capitale e interessi: uno sweep che li
  spegnesse lascerebbe maturare `ce15` su un debito a zero (misurato: 7.200,00 di oneri in tre anni).
- La cassa eccedente oltre `cash_sweep_min_cash` resta in `sp09`.
- **Con i fidi separati (regime esplicito, sotto) lo sweep rimborsa solo loro**, mai un
  contratto: la presenza di contratti o di anni di rimborso non spegne più il perimetro, e il
  disponibile a lungo è zero.

**Lo sweep decide una volta sola, sulla cassa di dopo gli `sp_overrides`** (rilievo I2 della revisione
finale del lotto 2): gira in `_normalize_balance_sheet_cents`, sulla cassa gia' al centesimo, subito
prima del cancello di `_Overdraft.copri`, e non chiama `copri` lui stesso. Deciso prima degli override
e sulla cassa grezza, lo sweep fabbricava un fabbisogno: su un piano finanziabile rispondeva
«Fabbisogno finanziario scoperto di 11.053,98», e con lo scoperto concesso rimborsava 50.000 di `sp17a`
aprendo 11.053,98 di scoperto nello stesso anno. Un `sp_overrides` che fissa `sp16a`/`sp16` o
`sp17a`/`sp17` fissa anche il totale: da quel lato lo sweep non paga.

### `details['debito_bancario']`

Si dichiara **ogni anno, anche vuota** (a valle una chiave assente vale zero), e sostituisce la
vecchia chiave unica della quota a breve dei prestiti nuovi.

| Chiave | Valore |
|---|---|
| `pregresso_senza_piano` | `{apertura, rimborso_sweep, breve, lungo}` quando nell'anno non ci sono contratti con `opening_residual` né `existing_debt_repayment_years` > 0; altrimenti `null` |
| `pregresso_piano_anni` | `{apertura, rimborso, breve, lungo}` con `existing_debt_repayment_years` > 0 e nessun contratto col residuo; altrimenti `null` |
| `contratti` | una riga per contratto (misti gia' divisi, anche non ancora erogati), nell'ordine di `financing_amount` e poi della griglia: `{indice, anno, tasso, erogato, residuo_iniziale, rimborso, interessi, breve, lungo}` |
| `fidi` | nel regime esplicito (`bank_lines_amount` sulla prima riga, più sotto): `{apertura, variazione_ricavi, rimborso_sweep, tiraggio, affidamento, oltre_affidamento, residuo, regola}`; altrimenti `null` |

**Invariante:** somma dei `breve` + `scoperto_residuo` = `sp16a`, somma dei `lungo` = `sp17a`, al
centesimo, ogni anno. La scrive `_dichiara_debito_bancario` DOPO la normalizzazione, dai valori
persistiti, e la riconcilia cosi': la differenza fra le componenti grezze e il persistito (centesimi
di arrotondamento, un `sp_overrides` sul debito bancario, lo sweep) in aumento va sulla «casa del
pregresso» — `pregresso_senza_piano`, altrimenti `pregresso_piano_anni`, altrimenti l'ultimo
contratto col residuo iniziale, altrimenti l'ultimo contratto nuovo; in riduzione si toglie prima al
pregresso (le due componenti, poi i contratti col residuo dall'ultimo), poi ai contratti nuovi
dall'ultimo, mai sotto zero. Sono spostamenti di centesimi fra componenti, non debito creato: la
somma resta `sp16a`/`sp17a`.

### Fidi e anticipi (regime esplicito)

`bank_lines_amount` sta **solo sulla riga del primo anno** di previsione: è l'apertura di fidi e
anticipi su fatture. Assente = tutto come sempre (la linea di credito è debito bancario a breve
scandagliato col piano, senza distinzione); presente = **regime esplicito** (spec 2026-09-15 §5.2,
decisioni 5 e 9), con `bank_lines_rate` (%, tasso della linea in apertura d'anno).
`bank_lines_rule` resta nello schema per leggere i payload legacy, ma il servizio salva
`costante` quando c'è un importo dei fidi e il motore applica sempre quella regola.

- **Controlli, al salvataggio.** I fidi non possono superare la `sp16a` dell'anno base (tolleranza
  0,01): «Fidi e anticipi (X) superano i debiti verso banche a breve dell'anno base (Y): correggi al
  passo «Patrimoniale pregresso»»; e insieme ai residui dei contratti devono chiudere il debito
  bancario base: «Fidi e anticipi (X) più i residui dei finanziamenti (Y) devono coincidere con il
  debito bancario dell'anno base (Z)». Un `bank_lines_amount` su una riga che non è la prima è
  rifiutato. Il regime rende `use_detailed_existing_schedule` attivo anche senza contratti.
- **Uno stato per anno.** Apertura = l'importo della prima riga, poi il `residuo` dichiarato
  l'anno prima (dopo sweep e riconciliazione, come lo scoperto). La regola è sempre `costante`:
  `variazione_ricavi` è zero; non c'è un rimborso proprio oltre allo sweep.
- **Lo sweep paga solo i fidi** (`cash_sweep_enabled`): il perimetro a breve è il `fidi_residuo`
  dell'anno, `lungo_disponibile` è zero, e i contratti restano sul proprio piano intatti — misura
  in `tests/test_forecast_fidi.py`: riga `contratti` identica con e senza sweep.
- **Riclassifica di fine anno.** `sp16a` = fidi residui + Σ della rata dell'anno dopo dei contratti
  pregressi (mai oltre il residuo), il resto torna nel lungo. È una riclassifica, non un flusso:
  cassa e interessi non cambiano, e il breve dichiarato dei contratti è la quota — per questo sulla
  riga `contratti` va `quota_dopo`, non il totale che ora contiene anche i fidi. Vale SOLO nel
  regime esplicito: fuori, i numeri di prima restano al centesimo (banco di parità: 1432 divergenze
  sole chiavi dichiarate, 0 fuori dalle attese).
- **Oneri.** `fidi_apertura × bank_lines_rate` su `ce15` (`details['oneri_fidi']`, dichiarato
  sempre, 0 fuori dal regime) — sull'apertura, la stessa guardia anti-circolarità dello scoperto.
  E nel regime il **tasso dello scoperto** diventa `bank_lines_rate` (oggi `financing_interest_rate`,
  che il wizard non scrive più).
- **Due chiavi nuove di `details`.** `debito_bancario.fidi` (nella tabella sopra) e
  `regime_debito_bancario` = `'esplicito' | 'contratti' | 'anni' | 'legacy'`, dichiarata sempre:
  dice COME il debito bancario è descritto quest'anno (fidi a stato, contratti col residuo, anni di
  rimborso, nessuno di questi). Nel regime esplicito la «casa» degli aumenti della riconciliazione è
  la riga `fidi`, e in riduzione i fidi si tolgono prima di ogni altra componente.
- **Il fabbisogno tira sui fidi (§5.2-bis, decisione del proprietario 2026-09-15).** Nel regime
  esplicito il cancello unico di `_Overdraft.copri` — sempre uno solo, sulla cassa netta finale dopo
  lo sweep — al posto di aprire scoperto o sollevare calcola `tiraggio = max(0, −cassa netta)`: lo
  somma a `sp16a`/`sp16`, posa la cassa a zero, e `scoperto_generato`/`scoperto_residuo` restano
  zero; `overdraft_allowed` e `overdraft_limit` non si leggono. Il `residuo` dichiarato dei fidi
  include il tiraggio (è la formula Task 3: residuo − rimborso dello sweep + tiraggio), quindi
  l'anno dopo apre da lì e gli oneri — che restano `fidi_apertura × bank_lines_rate`, mai
  circolarmente sul tiraggio dell'anno — lo colpiscono dall'anno dopo. L'invariante Σ`breve` +
  `scoperto_residuo` = `sp16a` tiene anche col tiraggio.
- **Il tetto è l'importo di partenza, e si dichiara.** `affidamento` = `bank_lines_amount` della
  prima riga, costante per tutto il piano; `oltre_affidamento` =
  `max(0, residuo − affidamento)`. Oltre
  zero il piano si fa comunque e `details['avviso_fidi']` (chiave presente **sempre** nel regime
  esplicito, `null` a zero) dichiara: «Nel {anno} il piano usa {residuo} € di fidi e anticipi,
  {oltre} € oltre i {affidamento} € del bilancio di partenza: servono affidamenti in più.»
  `fabbisogno_picco`/`fabbisogno_picco_anno` leggono `oltre_affidamento` al posto di
  `scoperto_residuo`, nel regime.
- **Un `sp_overrides` su `sp16a`/`sp16` con un fabbisogno si rifiuta** come fuori regime (il totale
  forzato non lascia posto al tiraggio), ma col messaggio che nomina i fidi: «Fidi e anticipi
  incompatibili con {campo} forzato: servono {importo} di fidi, ma il totale della voce è fissato
  dall'override. Togli l'override o copri il fabbisogno con un finanziamento.»

### Altri finanziatori per anno (`other_lenders`)

`other_lenders` sta **solo sulla riga del primo anno di previsione**: è la fotografia di
`sp16b + sp17b` dell'anno base (spesso un finanziamento soci) scomposta in contratti
`{name, opening_residual, interest_rate, repayments}`, e vive **solo nel regime esplicito dei
fidi** — senza `bank_lines_amount` è rifiutata: «Gli altri finanziatori per anno richiedono la
divisione dei debiti bancari a breve del passo «Patrimoniale pregresso» (fidi e anticipi)». Il
kernel è quello dei contratti pregressi con `repayments` (`new_financing_schedule`): la rata
dell'anno è la voce della lista (oltre la lista nulla è rimborsato e il residuo resta aperto in
bilancio), gli interessi sono tasso × residuo di apertura.

- **Controlli, al salvataggio.** La somma dei `opening_residual` della lista deve coincidere con
  `sp16b + sp17b` dell'anno base (tolleranza 0,01): «La somma dei residui degli altri finanziatori
  (X) deve coincidere con i debiti verso altri finanziatori dell'anno base (Y)». Gli importi
  arrivano dal sacco JSON **in float** (`build_assumption_row` via `jsonable_encoder`): il motore
  legge ogni voce con `Decimal(str(...))` e lavora solo in Decimal — `calculations/` non importa
  backend — e ripete a mano i controlli dello schema `OtherLenderInput`, in italiano: residuo
  iniziale > 0 («Il residuo iniziale dell'altro finanziatore X deve essere maggiore di zero»),
  nessun rimborso negativo, somma dei rimborsi entro il residuo iniziale (+0,01). Chi chiama il
  motore fuori dalle route tipizzate (script, legacy) riceve gli stessi rifiuti.
- **Ripartizione per anno.** `sp16b` = Σ della rata dell'anno dopo di ciascun contratto (mai sopra
  il suo residuo), `sp17b` = Σ residui − `sp16b`. Con la lista, `altri_finanz_repayment_years` è
  **ignorato** e le due righe non crescono per percentuale: le rigenera il calendario ogni anno,
  come un piano rigenera il lato oltre — e **un `sp_overrides` su `sp16b`/`sp17b` in qualunque
  anno del piano si rifiuta** («L'override di sp17b_debiti_altri_finanz_lungo nell'anno 2028 non è
  ammesso: … Modifica la lista al passo «Patrimoniale pregresso», oppure svuota la cella
  (value: null)» — `_rifiuto_override_governati`, famiglia 4). Senza lista, le due righe crescono
  da `prev` come sempre e l'override resta lecito.
- **Interessi.** Σ tasso × residuo di apertura dei contratti, sommati a `ce15` nel ramo senza
  override — la stessa guardia anti-circolarità di scoperto e fidi — e dichiarati in
  `details['oneri_altri_finanziatori']`: sempre, 0 senza lista, 0 dove `ce15_override` vince sulla
  riga.
- **`details['altri_finanziatori']`, dichiarato ogni anno** anche senza lista:
  `{apertura, rimborso, interessi, breve, lungo, mode, contratti}`. `mode` = `'contratti'` (lista
  presente; `contratti` è una riga per voce: `{indice, nome, residuo_iniziale, rimborso,
  interessi, residuo, breve, lungo}`), `'anni'` (`altri_finanz_repayment_years` > 0, `contratti`
  vuoto), `'legacy'` (nulla di ciò). `apertura` è la somma delle due righe dell'anno prima.
  A differenza del debito bancario, la dichiarazione **non è riconciliata col persistito**: vale
  però solo senza lista — con la lista un override su quelle righe è rifiutato, quindi il
  dichiarato e il persistito non possono divergere.

## 5. Promote — dalla proiezione infrannuale a un anno di bilancio

```
POST /companies/{id}/scenarios/{sid}/promote
→ { "success": true, "financial_year_id": 123, "year": 2025, "company_id": 1,
    "message": "...", "verification": { "exact_match": true,
      "balance_sheet_fields": N, "income_statement_fields": M, "semantic_valid": true } }
```

Copia l'unico `ForecastYear` dello scenario in un nuovo `FinancialYear(period_months=None)`,
così l'anno proiettato può fare da anno base a uno scenario budget successivo. Solo scenari
`infrannuale`.

La sequenza, in `backend/app/services/promote_service.py`:

1. **Freschezza, prima di scrivere:** la proiezione viene rifiutata se è più vecchia delle
   ipotesi salvate. Il confronto è quello condiviso con `/analysis` in
   `services/forecast_freshness.py`; il messaggio rimanda a «Calcola Proiezione SP».
2. **Cancello semantico, prima di scrivere:** `check_quadratura(...).semantic_valid` sulla
   proiezione. Non è una soglia in euro: è pareggio **e** identità CE↔SP **e**
   non-mascheramento **e** coerenza aggregati/dettagli.
3. **Sostituzione:** un `FinancialYear` annuale già esistente per company+anno
   (`period_months` `NULL` **o** `12`) viene **cancellato** con tutto il suo BS/IS in cascata
   (`:59-67`). Un anno importato a mano per lo stesso anno viene distrutto.
4. **Copia** per intersezione di colonne fra i modelli Forecast e i modelli definitivi
   (`_copy_columns`), saltando pk/fk e timestamp.
5. **Secondo cancello semantico, dopo la scrittura e prima del commit:** confronto campo per campo fra
   sorgente e copia (`_verify_copy`) **più** una seconda `check_quadratura` sul bersaglio
   copiato. Un fallimento fa `rollback()` dell'intera transazione — quindi **anche il record
   annuale cancellato al punto 3 torna al suo posto**.

Il nuovo record nasce con `validation_status="verified"`, `forecastable=True`,
`parser_version="promoted-projection-v3-verified-copy"` e un `validation_report` che dichiara
`"source": "promoted_projection"`.

> `_forecast_bs_imbalance` (`promote_service.py:158`) è il resto del vecchio cancello a soglia
> in euro. **Non ha più alcun chiamante in produzione**: lo esercita solo
> `tests/test_quadratura_gates.py`, che continua a descriverlo come «promote_service
> quadratura gate». Non lo è più dal passaggio a `semantic_valid`.

Dopo il promote si crea normalmente uno scenario budget con `base_year` = l'anno promosso. La proiezione promossa
porta a `sp16e` il solo saldo dell'anno proiettato: il primo anno di budget lo versa come saldo
(`details['imposte']['saldo_paid']`).

## 6. Implementazione e migrazione

### File chiave

| File | Che cosa contiene |
|---|---|
| `database/models.py` | `BudgetAssumptions` — le 32 colonne `ce*_override`, `sp_overrides`, `pregresso`, `overdraft_allowed`/`overdraft_limit`, `dio_pf_days` (giorni di prodotti finiti e merci, #62) e `compensa_crediti_tributari` (booleano, falso di default: compensa il credito tributario residuo con le imposte da versare; vale su tutte le righe dello scenario, la scrive il wizard al passo 5) |
| `backend/app/schemas/budget.py` | gli stessi campi lato Pydantic (`PregressoInput` e le sue due sotto-classi comprese) |
| `backend/app/services/assumptions_service.py` | il bulk, e il `try/except` che produce il 200 con `forecast_generated: false` |
| `backend/app/services/forecast_freshness.py` | unica misura condivisa di freschezza — `forecast_stale`, `assumptions_updated_at`, `forecast_updated_at` (§1.1) |
| `backend/app/services/analysis_service.py` | compone `/analysis` e vi aggiunge lo stato di freschezza condiviso |
| `backend/app/api/v1/budget_scenarios.py` | `PATCH /ce-override` (l'allowlist `CE_OVERRIDE_FIELDS` è definita in `backend/app/services/assumptions_service.py`), `POST /generate?clear_overrides`, i 3 endpoint dei commenti AI, `POST /promote` |
| `backend/app/services/promote_service.py` | precondizione di freschezza, due cancelli semantici, sostituzione e copia verificata |
| `calculations/forecast_engine.py` | override nel CE, `_apply_sp_overrides`, DSO/DIO/DPO derivati, `validate_pregresso`, la classe `_Overdraft` |
| `calculations/projection_common.py` | i kernel puri condivisi: `runoff_schedule`, `tax_settlement_saldo_acconto`, `pregresso_opening_masses`, e le regole del debito bancario (`e_contratto_pregresso`, `contratti_da_riga_finanziamento`, `residuo_prestiti_nuovi`, `quota_breve_prestiti_nuovi`, `separa_prestiti_nuovi`) |
| `calculations/intra_year_engine.py` | gli stessi override sul percorso infrannuale — **non** tocca lo scadenziamento del pregresso né l'overdraft |
| `frontend/app/forecast/income/page.tsx` | `FIELD_TO_OVERRIDE`, `EditableCell`, `pendingEdits`, salvataggio batch |
| `frontend/app/forecast/balance/page.tsx` | l'editor dello SP previsionale che scrive `sp_overrides` |
| `frontend/lib/pratica-codes.ts` | `CE_OVERRIDE_FIELD_BY_CODE`, `buildCeOverridePayload` |
| `frontend/lib/api.ts` | `bulkUpsertAssumptions`, `patchCeOverrides`, `generateForecast(clearOverrides)`, `promoteProjection`, `previewForecast` |
| `backend/app/services/forecast_preview_service.py` | il servizio dell'anteprima: `load_forecast_source` + `compute_forecast(stop_on_error=False)`, nessuna sessione toccata |

### Migrazione del database

I database SQLite già esistenti richiedono la colonna
`budget_scenarios.ai_comments_infrannuale_updated_at`, usata per datare i commenti della Stampa.
Dopo un backup, dalla root del repository:

```bash
python migrate_db.py /percorso/al/financial_analysis.db
```

Lo script è additivo e idempotente. Nel deployment Docker viene eseguito automaticamente
dall'entrypoint del backend sul database configurato; `init_db()` crea già la colonna nei database
nuovi.

## 7. Anteprima — stesso motore, nessuna scrittura

```
POST /companies/{id}/scenarios/{sid}/preview
{ "assumptions": [ { "forecast_year": 2026, "revenue_growth_pct": 5.0, "...": "..." } ] }
```

Stesso corpo del bulk (`{"assumptions": [...]}`); bulk e anteprima condividono
`build_assumption_row` (`backend/app/services/assumptions_service.py:194`) e
`validate_assumptions_list`, così un campo aggiunto a un percorso non può mancare all'altro (lo
schema tipizzato di §1.2 sta invece solo nel bulk, e qui non gira). Le
righe costruite sono transitorie — **mai `db.add`, mai `commit`** — e il motore le legge con
`getattr` come farebbe con righe persistite. Rifiuta con **400** uno scenario
`scenario_type == "infrannuale"` prima di leggere qualunque cosa: quel percorso ha il proprio
motore (`IntraYearEngine`) e le proprie tab (Confronto, Proiezione).

Risposta, sempre **200**, anche a calcolo interrotto:

```json
{
  "scenario_id": 12,
  "base_year": 2025,
  "forecast_years": [
    {
      "year": 2026,
      "income_statement": { "ce01_ricavi_vendite": 2597000.0, "...": "..." },
      "balance_sheet": { "sp09_disponibilita_liquide": 131240.0, "...": "..." },
      "details": {
        "ce05_fixed": 349860.0, "ce05_variable": 675220.0,
        "ce06_fixed": 257040.0, "ce06_variable": 178080.0,
        "dso_applied": 62.0, "dio_applied": 45.0, "dpo_applied": 78.0
      }
    }
  ],
  "error": null
}
```

`error` è `null` oppure `{"year": 2027, "message": "..."}`: in quel caso `forecast_years`
contiene solo gli anni calcolati **prima** dell'errore. Gli errori di ingresso (anno ≤ base,
anni duplicati, corpo vuoto, scenario infrannuale) restano **400** come nel bulk, perché sono
errori del chiamante, non del piano.

`details` porta sempre le chiavi dichiarate da `ForecastEngine.compute_forecast`:
`ce05_fixed`, `ce05_variable`, `ce06_fixed`, `ce06_variable` (i due addendi di materie prime e
servizi — `null` quando `ce05_override`/`ce06_override` è valorizzato, perché la scomposizione
non è definita su un importo forzato) e `dso_applied`, `dio_applied`, `dpo_applied` (i giorni di
rotazione effettivamente usati, forzati o derivati che siano).

`degenerate_turnover_ratio` è una **lista** — presente ogni anno, vuota quando non scatta nulla —
dei giorni **dedotti** che il motore ha scartato: `'dso'`, `'dio'`, `'dpo'`. Un giorno dedotto è
degenere quando il denominatore dell'anno base non è positivo, o quando il rapporto supera i 365
giorni: oltre un anno di giacenza smette di descrivere l'azienda e descrive il proprio
denominatore — eccetto il DIO di Immobiliare (5) ed Edilizia (6), dove la soglia non c'è (§4
sopra). Su un giorno degenere il motore **riporta il saldo dell'anno base** invece di
scalarlo, e `dso_applied`/`dio_applied`/`dpo_applied` dichiarano il giorno che quel saldo vale
davvero sul flusso proiettato (zero se il flusso è nullo), mai quello degenere. Un giorno
**esplicito** dell'ipotesi non passa dalla guardia: è una scelta, non una derivazione. Se il
saldo ha un piano di pregresso è il piano a governarlo e il riporto vale zero, o la stessa massa
sarebbe contata due volte.

`details` porta anche, sempre (ogni anno, anche a zero/vuoto): `pregresso`, `imposte`,
`pregresso_ignored`, `pregresso_writeoff_ignored` (§8), `oneri_scoperto`, `scoperto_generato`,
`scoperto_residuo`, `cassa_assorbita`, `fabbisogno_picco`, `fabbisogno_picco_anno`,
`cassa_sotto_minimo` (§10), `indicizzazione`, `indicizzazione_ignorata` (§11),
`residuo_quadratura` — il bulk e l'anteprima condividono lo stesso motore e lo stesso dict,
quindi nessuna di queste manca da una delle due porte.

`residuo_quadratura` è la lista `{campo, importo, campo_dichiarato}` delle posature del residuo
di arrotondamento della normalizzazione al centesimo dello SP (`_normalize_balance_sheet_cents`):
`importo` è quanto è stato sommato a `campo`. `campo` viene sempre da
`ForecastEngine._CAMPI_NEUTRI_RESIDUO[aggregato]`, la tabella per gruppo dei soli campi **neutri**
rispetto ai confini di KPI (mai un debito/credito finanziario, un fondo o un credito fiscale, una
riserva a segno proprio) — il primo elemento non già scritto di proposito da un piano attivo, da
un'indicizzazione, dalla ripartizione `sp16a`/`sp17a`, o dal kernel tributario in modo
`saldo_acconto` (l'insieme **STRETTO**, `ForecastEngine._sp_target_forced_fields` — lotto 3A, Task
12, giro di correzione 1). `campo_dichiarato` è `true` solo quando **nessun** campo neutro del
gruppo era libero secondo QUESTO insieme stretto: il residuo va comunque sul primo di essi (mai
sull'aggregato, che di quelle righe resta la somma) e la cella diverge per costruzione dalla sua
dichiarazione altrove nei `details` — a meno che quella stessa dichiarazione non venga poi
riallineata al persistito (pregresso in modo `legacy`, o `_realign_sp_declarations` per gli altri
casi), nel qual caso torna a coincidere. Un totale forzato da `sp_overrides` **senza** nessuna
voce operativa forzata si rifiuta (I-1) quando il gruppo non ha più un ripiego libero secondo un
secondo insieme, **AMPIO** (`ForecastEngine._sp_forced_fields`, che allarga la protezione a tutto
il gruppo — `d`/`e`/`f`/`g` insieme — appena il *secchio* di default lo è, anche da una sola voce:
§10 sotto ha la regola per intero, coi due insiemi e perché sono due): lì il residuo non sarebbe
un arrotondamento ma la massa dell'override, e un campo tecnicamente libero per l'insieme stretto
NON basta a farlo vincere. Mai `sp16a/b/c`, `sp17a/b/c`, `sp04b`, `sp04e`, `sp06e`,
`sp06f`, `sp07e`, `sp07f`, `sp12h`, `sp14b`, `sp14c`. Sempre presente, anche vuota.

### `details['pareggio']` — il punto di pareggio sul MOL (spec 2026-09-15 §4.3, §5.5)

Dichiarato dal motore, mai ricalcolato dal client: sette chiavi, sempre presenti.

| Chiave | Valore |
|---|---|
| `costi_variabili` | la sola parte variabile del consumo di materie (`ce05 + ce10`) e dei servizi (`ce05_variable + ce06_variable`, R07) |
| `costi_fissi` | la parte fissa di materie e servizi più godimento beni, personale e oneri diversi (`ce05_fixed + ce06_fixed + ce07 + ce08 + ce12`) |
| `costi_fissi_operativi` | `costi_fissi` + `ce11` + `ce11b` − `ce04` (comprensivo dell'eventuale plusvalenza da dismissione cespite) − `ce02` − `ce03` − `ce03a`: per costruzione `(ce01 − fatturato_pareggio) × margine_contribuzione` = MOL del CE |
| `margine_contribuzione_pct` | `(ce01 − costi_variabili) / ce01 × 100` |
| `fatturato_pareggio` | `costi_fissi_operativi / margine_contribuzione` (frazione, non percentuale) |
| `margine_sicurezza` | `ce01 − fatturato_pareggio` |
| `margine_sicurezza_pct` | `margine_sicurezza / ce01 × 100` |

Con **ricavi o margine di contribuzione non positivi** i quattro valori dal margine di
contribuzione in poi sono `null`, mai zero: `costi_variabili`/`costi_fissi`/`costi_fissi_operativi`
restano comunque dichiarati. Con un override di `ce05_override` o `ce06_override` la scomposizione
fisso/variabile di quella riga non esiste più (`ce05_fixed`/`ce05_variable` tornano `null` in
`details`, §7 sopra): in quel caso **l'intero blocco `pareggio` è `null`** su tutte e sette le
chiavi, perché il pareggio non si può ricostruire da un importo forzato.

## 8. Lo scadenziamento del pregresso

Il motore proietta il circolante con formule di **stock**: ogni formula sostituisce l'intero
saldo dell'anno prima, quindi il pregresso si presume incassato o pagato entro l'anno, sempre.
`BudgetAssumptions.pregresso` (colonna `JSON`, `database/models.py`) è il modo per dire
l'opposto: quanto del saldo al 31/12 dell'anno base si chiude in ciascun anno di piano, saldo per
saldo.

```jsonc
PUT /companies/{id}/scenarios/{sid}/assumptions
{
  "assumptions": [
    { "forecast_year": 2026, "revenue_growth_pct": 5.0,
      "pregresso": {
        "crediti_commerciali":  { "opening": 422000.00, "amounts": [380000.00, 30000.00], "writeoff": [12000.00, 0] },
        "debiti_fornitori":     { "opening": 322000.00, "amounts": [322000.00] },
        "debiti_tributari":     { "opening": 96000.00, "saldo": 61000.00, "rateizzato": 35000.00,
                                   "amounts": [11667.00, 11667.00, 11666.00], "acconto_pct": 100 },
        "debiti_previdenziali": { "opening": 41000.00, "amounts": [41000.00] },
        "altri_debiti":         { "opening": 58000.00, "amounts": [58000.00] }
      }
    },
    { "forecast_year": 2027, "revenue_growth_pct": 4.0 }
  ],
  "auto_generate": true
}
```

`PregressoInput` (`backend/app/schemas/budget.py`) contiene sette piani opzionali:
`crediti_commerciali`, `crediti_tributari_breve`, `crediti_tributari_lungo`,
`debiti_fornitori`, `debiti_tributari`, `debiti_previdenziali`, `altri_debiti`.
Una chiave di piano **assente o `null`** vale «nessun piano»: il motore usa la formula di oggi
**intera**, lato breve e lato lungo
(`mode: "legacy"`, sotto). Il centesimo di arrotondamento del gruppo debiti resta su
`sp16g`/`sp17g` come prima, ma può valere un centesimo diverso quando un'altra riga del gruppo
è cambiata (i tributari, §9). L'ottavo campo, `acconti_tributari_storici`, è uno scalare
non negativo con default zero: indica gli acconti già pagati e non accetta `null`.

- **Solo sulla riga del primo anno di piano.** `pregresso` su una riga successiva alza
  `Lo scadenziamento del pregresso (pregresso) vale solo sulla riga del primo anno di previsione`
  (`calculations/forecast_engine.py:1786-1789`). È una fotografia dell'anno base, non un'ipotesi
  per-anno.
- **`opening` deve coincidere col bilancio base**, tolleranza 0,01 €, o il motore si ferma con
  «il saldo di apertura di {voce} è cambiato ({dichiarato} → {base}): rivedi lo scadenziamento»
  (`validate_pregresso`, `calculations/forecast_engine.py:448-505`).
- **`amounts[i]`** è l'importo chiuso nell'anno di piano `i` (0 = il primo). Per
  `debiti_tributari` riguarda il **solo rateizzato**: il saldo dell'anno precedente si versa per
  intero nel primo anno di piano, per definizione (§9). Lunghezza ≤ orizzonte; importi ≥ 0; la
  somma non può superare la massa che scadenzia — `amounts + writeoff ≤ opening` per i crediti,
  `saldo + rateizzato = opening` **al centesimo** e `Σ amounts ≤ rateizzato` per i tributari
  (`validate_runoff`, `calculations/projection_common.py:297-307`). Superare la massa è un
  **errore**, non un troncamento
  silenzioso: incassare più di quanto c'è inventa cassa.
- **`writeoff[i]`** esiste solo su `crediti_commerciali`: è l'inesigibile di quell'anno, riduce
  il residuo e va in `ce09d_svalutazione_crediti` (`ce09d(N) = ce09d_base + inesigibile(N)`, salvo
  `ce09d_override` — se un override di CE forza `ce09` o `ce09d`, l'inesigibile scadenziato non
  può essere scaricato e resta a bilancio: `pregresso_writeoff_ignored`, sotto, lo dichiara).

**Scadenza per costruzione.** Alla chiusura dell'anno N, la parte del residuo dovuta in N+1 sta a
breve (`sp06`/`sp16x`); il resto sta oltre 12 mesi (`sp07`/`sp17x`). **Con un piano il lato lungo
è interamente pregresso**: il motore rigenera dalla formula di oggi solo il lato a breve
(generato + il residuo dovuto l'anno dopo), il resto del residuo ci resta per tutto il piano e la
percentuale di crescita di quella voce (`receivables_long_growth_pct`, o
`sp17d`/`sp17f`/`sp17g_growth_pct`) smette di applicarsi (`_calculate_balance_sheet` in
`calculations/forecast_engine.py`, blocco `crediti_commerciali` per i crediti e blocchi
`debiti_fornitori`/`debiti_previdenziali`/`altri_debiti` per gli altri). Nell'ultimo anno di piano tutto il residuo non scadenziato
è oltre: non c'è un «anno dopo» nel piano, e il motore non inventa scadenze.

### `details['pregresso'][chiave]` — una per ciascuna delle sette voci, ogni anno

| Chiave | Valore |
|---|---|
| `opening` | la massa che le altre chiavi della riga descrivono: la massa di apertura del bilancio base senza piano, la massa scadenziata con un piano — per i tributari è il **rateizzato**, non l'intera apertura, perché il saldo si versa a parte (§9) |
| `closed` | l'importo chiuso quest'anno (`amounts[year_index]`, o zero senza piano) |
| `writeoff` | l'inesigibile di quest'anno (solo crediti) |
| `residual_short` | il residuo dovuto l'anno **dopo** — quello che finisce a breve |
| `residual_long` | il resto del residuo, oltre l'esercizio |
| `generated` | il lato a breve **generato dalla formula di oggi**, prima di sommare `residual_short` |
| `mode` | `"runoff"` con un piano dichiarato, `"legacy"` senza (formula di oggi, intera) |
| `non_incassato` | solo sui `crediti_commerciali` (`false` sulle altre sei voci): il piano ha dichiarato `non_incassato: true` sul JSON in ingresso (spec 2026-09-15 §5.5). È **solo dichiarativo** — accettato dallo schema, persistito e riportato tale e quale, ma il motore non lo usa: un piano a zero sulla parte oltre l'esercizio lascia già il residuo aperto per costruzione, quindi «non incassare» è il comportamento che un piano così scritto produce da sé |

`pregresso_ignored` è una **lista**, sempre presente anche vuota: i saldi il cui piano è stato
scavalcato dalla via manuale (oggi il solo caso possibile è `debiti_tributari`, quando
`sp16e_growth_pct` è valorizzato nel budget — §9). `pregresso_writeoff_ignored` è
una lista di oggetti (`saldo`, `field`, `requested`, `reason`) per l'inesigibile che un override
di CE ha impedito di scaricare: senza questa chiave il piano direbbe un importo inesigibile e il
bilancio non ne mostrerebbe traccia, senza un solo avviso.

## 9. Le imposte a saldo + acconto

È l'unico dei sette saldi il cui comportamento cambia **anche senza un piano**: il vecchio
meccanismo (`precedente + imposte dell'anno − acconti`, con acconti a **zero** di default)
accumulava debito tributario che non usciva mai — un difetto che quadrava, mai visto da un
controllo. Ora ogni anno di piano paga **saldo + acconto + rate**
(`calculations.projection_common.tax_settlement_saldo_acconto`, chiamata dal motore budget; l'infrannuale
usa `posizione_tributaria_fine_anno`, con la stessa regola degli acconti (`acconti_dovuti`)):

- **saldo pagato in N** = il debito tributario **generato a fine N−1**, cioè
  `details['imposte'].generated_debt` dell'anno N−1 — il debito generato a fine N−1 oppure, se
  `sp16e` è stato forzato, `sp16e` persistito meno il rateizzato dovuto in N
  (`_realign_sp_declarations`) — al netto del credito tributario di apertura fino a capienza
  (l'eccedenza resta credito). Per N = 1 è la quota
  «saldo dell'anno precedente» che l'utente dichiara nel campo `pregresso.debiti_tributari.saldo`.
- **acconti(N)** = `tax_advances_paid` della riga N se **maggiore di zero**, altrimenti
  `imposte(N−1) × acconto_pct / 100` — `acconto_pct` di default **100**, `imposte(0)` è `ce20`
  dell'anno base (l'unico dato di imposta che il consuntivo porta). **Zero in `tax_advances_paid`
  non vuol dire «zero acconti»**: la colonna è `NOT NULL default 0`, quindi zero è il valore che
  dice «non compilata», e il motore ricade sulla percentuale. Chi vuole davvero zero acconti
  imposta `acconto_pct = 0`.
- **rate pagate in N** = l'importo del piano `pregresso.debiti_tributari.amounts` per l'anno N —
  scadenzia il **solo rateizzato**, mai il saldo.
- **debito generato a fine N** = `Q(max(0, imposte(N) − acconti(N)))`, con `Q` al centesimo
  `ROUND_HALF_UP` già nel kernel; **credito generato a fine N** =
  `max(0, acconti(N) − imposte(N))`. La quantizzazione del debito è a monte perché quel numero
  non è solo diagnostico: diventa il `saldo_due` pagato in N+1. Una coda frazionaria nascosta
  dietro la cella di bilancio muoverebbe altrimenti la cassa dell'anno dopo.
- `sp16e(N)` = debito generato + rate dovute in N+1; `sp17e(N)` = rate dovute oltre N+1;
  `sp06e(N)` = credito generato + eccedenza del credito di apertura non ancora usata; con un
  override di `sp06e`, la somma di `generated_credit` e `opening_credit_left` è il valore
  forzato, ripartito riempendo prima `opening_credit_left` e poi `generated_credit`.

Uscita di cassa dell'anno = saldo + acconti + rate, attraverso il plug come tutto il resto.

**Via manuale nel budget.** Solo `sp16e_growth_pct` valorizzato salta il calcolo automatico
della posizione tributaria: i debiti tributari si muovono per crescita percentuale, e un piano
tributario scritto insieme produce `pregresso_ignored: ["debiti_tributari"]` invece di applicarsi
a metà. `sp06e_growth_pct` non attiva la via manuale: scala la quota di credito tributario del
consuntivo dentro il calcolo automatico, senza moltiplicare il credito generato dagli acconti.
Nel motore infrannuale, invece, basta `sp06e_growth_pct` **o** `sp16e_growth_pct` per attivare
la via manuale. Un anno **manuale seguito da un anno automatico** nel budget, con un piano tributario,
non è però libero: il saldo dovuto si ricostruisce dal **totale** di debito tributario che
l'anno manuale lascia in bilancio (`sp16e + sp17e`), e se quel totale è **inferiore** al
rateizzato ancora aperto all'inizio dell'anno automatico il calendario ripartirebbe intero e la
cassa assorbirebbe la differenza senza un versamento — il motore lo rifiuta con un errore in
italiano che nomina l'anno manuale e l'anno che riparte dal piano. Tre vie d'uscita: tenere in
via manuale anche l'anno che riparte; lasciare nell'anno manuale un debito tributario
(`sp16e + sp17e`, per percentuale o per override) non inferiore al rateizzato aperto; modificare
il piano nel passo «Imposte». In un anno manuale l'override del lato breve tributario resta
comunque libero — il rifiuto (§2.2) guarda il totale che l'anno dopo legge, non il lato singolo.

### `details['imposte']` — sempre presente, ogni anno

| Chiave | Valore |
|---|---|
| `current_tax` | l'imposta corrente dell'anno (da `_tax_components`, le differite restano fuori) |
| `saldo_paid` | il saldo versato quest'anno |
| `acconti_paid` | l'acconto versato quest'anno |
| `rate_paid` | le rate del rateizzato versate quest'anno |
| `generated_debt` | il debito tributario a saldo di fine anno, già al centesimo nel kernel (→ `saldo_paid` dell'anno prossimo; `sp16e` = `generated_debt` + `residual_short`; con un override di `sp16e` vale `sp16e` − `residual_short`) |
| `generated_credit` | il credito tributario generato a fine anno — con un override di `sp06e` la loro somma è il valore forzato |
| `opening_credit_left` | il credito di apertura non ancora usato — un override di `sp06e` riempie prima questa, poi `generated_credit` |
| `mode` | `"saldo_acconto"` (il kernel governa) o `"manual"` (via manuale attiva: gli importi pagati sono dichiarati zero, perché non esistono — mai inventati) |

## 10. Scoperto di conto corrente (overdraft)

La cassa proiettata pluggia **solo verso l'alto**: un plug negativo è un fabbisogno scoperto.
`overdraft_allowed` (per anno di ipotesi, **`false` di default**) decide che cosa succede: spento,
il motore **solleva** `Fabbisogno finanziario scoperto di <importo>` e non produce nulla, come sempre;
acceso, il fabbisogno diventa uno scoperto **generato dal piano**, componente separato dal debito
bancario pregresso e dal nuovo finanziamento — anche nell'aritmetica, non solo nei `details`
(`calculations/forecast_engine.py`, classe `_Overdraft`). `overdraft_limit` (opzionale, ≥ 0) è il
tetto: oltre, il motore solleva di nuovo. Il cancello unico è `_Overdraft.copri`, chiamato una
volta sola dopo ogni rettifica compresi gli `sp_overrides`, su una cassa netta già arrotondata al
centesimo.

> **Nel regime esplicito dei fidi questa scelta non si legge più**: il fabbisogno tira sui fidi
> (`tiraggio`, §4-ter) e il piano si calcola comunque, con l'avviso oltre l'importo di partenza.
> `overdraft_allowed`/`overdraft_limit` restano il cancello solo fuori dal regime.

```jsonc
{ "forecast_year": 2027, "revenue_growth_pct": 5.0,
  "overdraft_allowed": true, "overdraft_limit": 100000.00 }
```

### `details` — sei chiavi dello scoperto, sempre presenti (anche a zero)

| Chiave | Valore |
|---|---|
| `scoperto_generato` | lo scoperto **nato** nell'anno (aumento sul saldo di apertura) |
| `scoperto_residuo` | lo scoperto **in essere a fine anno** — l'apertura dell'anno dopo |
| `cassa_assorbita` | quanto la cassa si riduce nell'anno, **anche dove resta positiva**: l'avviso arriva prima che diventi scoperto, non dopo |
| `oneri_scoperto` | l'interesse maturato al `financing_interest_rate`, sullo scoperto di **apertura** — mai su quello che l'anno stesso genera, sarebbe circolare |
| `fabbisogno_picco` | il fabbisogno di picco su **tutto il piano**, scritto su ogni anno: la domanda che si porta in banca non dipende dall'anno che si sta guardando |
| `fabbisogno_picco_anno` | l'anno in cui cade il picco — `null` quando il picco è zero |

Una settima chiave, distinta dalle sei di sopra e legata al `cash_sweep_min_cash` (Ruling 38):
`cassa_sotto_minimo`, quanto la cassa di chiusura sta sotto il minimo del cash sweep in un anno
con scoperto aperto o chiuso nell'anno — perché lo scoperto si rimborsa **per primo**, anche sotto
quel minimo (tenere liquidità pagando interessi sullo scoperto non avrebbe senso), e questo si
dichiara invece di evitarlo.

Un `sp_overrides` su `sp16a` (o sul suo aggregato `sp16`) fissa il totale: vince, e lo scoperto ne
discende — zero con cassa netta non negativa; con un fabbisogno nessuna ripartizione è coerente
(il passivo è fissato dall'override qualunque sia la divisione fra banca e scoperto), e il motore
rifiuta la combinazione con un errore esplicito invece di superare il totale.

⚠️ **Il totale `sp16`/`sp17` però non vince se il gruppo non ha più un ripiego libero.** Quando
un piano di scadenziamento o un'indicizzazione del *secchio* di default (`sp16g`/`sp17g`) — anche
da solo, su una sola voce del gruppo — lo ha già forzato, il cancello (`ForecastEngine.
_sp_forced_fields`, l'insieme AMPIO: quello che allarga la protezione a **tutto** il gruppo
operativo, `d`/`e`/`f`/`g`, quando il secchio è governato — `_SP_OPERATIVI`) considera l'intero
gruppo indisponibile: la differenza fra il totale richiesto e la somma delle righe non è un
arrotondamento, è la massa dell'override, e non c'è un campo onesto che la riceva (su una riga
governata il piano o l'indice la cancellerebbe l'anno dopo; sui debiti finanziari `a`/`b`/`c`
sarebbe un'obbligazione inventata). Non basta quindi che una sola voce del gruppo sia libera in
senso stretto — è così che si sceglie il *bersaglio* del residuo quando il cancello non scatta
(`ForecastEngine._sp_target_forced_fields`, l'insieme STRETTO, sopra), non se accettare l'override
sull'aggregato: le due domande usano deliberatamente due insiemi diversi (lotto 3A, Task 12, giro
di correzione 1 — «un totale forzato ha ancora una riga onesta su cui scaricare la SUA massa?» non
è la stessa domanda di «resta un campo neutro su cui posare un centesimo di arrotondamento?»). Il
motore risponde allora `forecast_generated: false` con «Il totale forzato di `sp16_debiti_breve`
non è ammesso» — sul `PATCH /sp-override` è un 400 con rollback, e la cella non resta scritta.
Senza alcun piano né indicizzazione sul secchio di default del gruppo, il totale forzato continua
a vincere come sempre, e un residuo eventuale si posa sul primo campo neutro libero
(`tests/test_forecast_residuo_quadratura_sp16.py`, `tests/test_forecast_residuo_neutro.py`).

## 11. Indicizzazione delle voci minori dello SP (`sp_indexing`)

Undici voci minori dello stato patrimoniale seguono, per default, la formula di sempre —
`prev × (1 + %)`, cioè restano **ferme** se la percentuale non è impostata. `sp_indexing`
(`BudgetAssumptions.sp_indexing`, colonna `JSON`) le aggancia invece a un driver di volume:
`stock dell'anno BASE × fattore del driver`. Indicizzare sulla base non accumula deriva, mentre un
`prev × (1+%)` composto per cinque anni sì. `sp16f`/`sp17f` (debiti previdenziali) sono due di
queste undici, agganciabili al driver `personale` come le altre: fino al lotto 3 fix rilievi
(A06, 2026-09-26) avevano anche un interruttore a parte (`previdenza_scales_with_personnel`) che
duplicava la stessa cosa — sparito dal wizard, e il motore lo ignora (resta nel modello/schema
solo per compatibilità con un client vecchio).

```jsonc
{ "forecast_year": 2026, "revenue_growth_pct": 5.0,
  "sp_indexing": { "sp01": "ricavi", "sp16g": "acquisti", "sp08": "personale" } }
```

- **Chiave** = uno degli **undici** codici indicizzabili (`SP_INDEXABLE_FIELDS`,
  `calculations/forecast_engine.py:56-68`): `sp01`, `sp04`, `sp08`, `sp10`, `sp14`, `sp16f`,
  `sp16g`, `sp17d`, `sp17f`, `sp17g`, `sp18`. Un codice fuori da questo elenco è ignorato e
  dichiarato con il motivo `"voce non indicizzabile"` — non applicato a una voce che il motore
  governa in un altro modo.
- **Valore** = uno dei **tre driver**, tipizzato `Literal["ricavi", "acquisti", "personale"]`
  (`backend/app/schemas/budget.py:96,207,326`): `ricavi` = `ce01` previsto / `ce01` base,
  `acquisti` = `(ce05+ce06)` previsto / base, `personale` = `ce08` previsto / base
  (`calculations/forecast_engine.py:1244-1273`, `_sp_indexing_factors`). Un nome fuori da questi tre
  **lo rifiuta la porta normale dal lotto 3A**: il bulk `PUT /scenarios/{id}/assumptions` valida
  ogni riga con lo schema tipizzato (§1.2) e risponde 422 con `campo: "sp_indexing.<codice>"`,
  mentre prima riceveva un dict che non passava da nessuno schema
  (`request: Any = Body(...)`, `backend/app/api/v1/budget_scenarios.py:699`) e il motore lo
  ignorava dichiarandolo in `indicizzazione_ignorata` con il motivo `"driver sconosciuto"`
  (`calculations/forecast_engine.py:1307-1308`). Quel motivo non è morto: lo percorre ancora chi
  arriva da una porta senza schema — l'anteprima `POST /preview` (§7), che condivide solo
  `validate_assumptions_list` — o una riga scritta a mano nel DB.
- **Per anno al motore, per scenario al wizard.** Il motore legge `sp_indexing` riga per riga
  come ogni altra ipotesi (nessun vincolo "solo primo anno", a differenza di `pregresso`); il
  passo 6 del wizard («Patrimoniale piano», dove vivono dal giro di rilievi del 15/09 — prima
  stava al passo «Capitale circolante») lo scrive però su **tutti** gli anni di piano con lo
  stesso criterio delle altre caselle "uguali per tutto il piano" — si legge la scelta del primo
  anno previsto (`spIndexingOf`, `frontend/lib/budget-circolante-step.ts:262-268`).
- **Driver degenere** (denominatore dell'anno base ≤ 0): il motore non indicizza, ricade sul
  comportamento costante/percentuale e dichiara il motivo `"driver degenere"` — mai un fattore
  inventato da un `or 1` di comodo.

### Mutuamente esclusivo con un piano del pregresso sulla stessa voce

Dichiarare un piano di scadenziamento su un saldo (§8) significa «questo saldo lo sto
estinguendo»; dichiarare un driver su una voce significa «questo saldo si rigenera col volume» —
due affermazioni contraddittorie sulla stessa voce. `SP_INDEXING_PLAN_KEY`
(`calculations/forecast_engine.py:78-84`) mappa i tre codici in comune ai saldi del pregresso —
`sp16f`/`sp17f` → `debiti_previdenziali`, `sp16g`/`sp17g` → `altri_debiti`, `sp17d` →
`debiti_fornitori` — e quando quel saldo ha un piano, l'indicizzazione sul codice mappato è
ignorata e dichiarata col motivo `"piano di scadenziamento"`. Vince sempre il piano, mai il
driver: con un piano il generato di quella voce è `base − massa scadenzata`, che
`validate_pregresso` impone uguale a zero — un fattore per zero resterebbe comunque zero, cioè
codice morto che l'utente crederebbe attivo se non fosse dichiarato ignorato.

Altre tre esclusioni, stesso pattern (`SP_INDEXING_GOVERNED`,
`calculations/forecast_engine.py:89-102`, controllato **prima** dell'elenco degli 11 indicizzabili
— per queste sette chiavi il motivo è quello specifico, non il generico "voce non indicizzabile"):
`sp06e`/`sp16e`/`sp17e` sono governate dalla posizione tributaria (§9), `sp16a`/`sp17a` dal piano
di rimborso del debito, `sp06f`/`sp07f` (imposte anticipate) dalla posizione fiscale — nessuna di
queste sette è comunque fra gli 11 codici indicizzabili, quindi l'esclusione dà solo un motivo più
preciso, non un divieto altrimenti assente. Indicizzarle darebbe comunque due padroni allo stesso
numero.

### `details` — due chiavi, sempre presenti (anche vuote)

| Chiave | Valore |
|---|---|
| `indicizzazione` | dizionario `{codice: {driver, fattore, percentuale_ignorata, valore}}` per ogni voce **davvero** indicizzata quest'anno. `percentuale_ignorata` è `true` quando la riga porta anche una `{codice}_growth_pct` non nulla sulla stessa voce — il driver vince, e la percentuale scritta non ha alcun effetto. `valore` è l'importo che l'indicizzazione ha **davvero** scritto sulla voce (non sempre ricostruibile come `base × fattore`: `sp04` sottrae le svalutazioni cumulate; le differenze temporanee non entrano piu' nel calcolo dal 2026-09-18) |
| `indicizzazione_ignorata` | lista di `{voce, driver, motivo}` per ogni chiave di `sp_indexing` che non ha avuto effetto — motivi: `"voce non indicizzabile"`, `"piano di scadenziamento"`, `"driver degenere"`, e `"driver sconosciuto"` per un nome di driver fuori dai tre. Quest'ultimo **è ancora raggiungibile, ma non più sulla porta normale**: dal lotto 3A (Task 7a) il bulk `PUT /scenarios/{id}/assumptions` (§1.2) valida ogni riga con lo schema tipizzato e risponde 422 con `campo: "sp_indexing.<codice>"`, senza salvare nulla. Lo dichiara ancora il motore quando il driver gli arriva da una porta senza quello schema — l'anteprima `POST /preview` (§7) o una riga scritta a mano nel DB — e lo rifiutano con 422 dal `Literal` le rotte tipizzate per singola riga (`POST /assumptions`, `PUT /assumptions/{year}`). Fino al lotto 3 fix rilievi (2026-09-26) c'era un quinto motivo, `"governata dall'interruttore previdenza/personale"`: sparito insieme all'interruttore (§11) |

## 12. Report finale — contratto di lettura canonico

Il report finale è un modello versionato, assemblato lato server: il caricamento della pagina usa
esclusivamente la lettura `GET /companies/{company_id}/scenarios/{scenario_id}/final-report`.
La GET non rigenera forecast, non genera prosa AI e non salva modifiche; restituisce il modello
canonico o `404` se risorsa/catena non esistono e `409` se la catena della pratica è incoerente.
Il contratto supporta esattamente `workflow_type: "bilancio"`, `"infrannuale"` e `"startup"`.
Nel caso infrannuale porta inoltre `source_scenario` e `infrannual_closing`; negli altri due non
inventa un blocco di chiusura.

`schema_version` è attualmente `1`. Il renderer deve rifiutare, dichiarare come non supportato e
non interpretare un payload che non rispetta tale schema; può invece mostrare loading, errore con
retry, oppure un modello valido con readiness `ready`, `draft` o `blocked` e diagnostica. Il
modello porta le revisioni delle fonti, qualità dei dati, rettifiche, chiusura, ipotesi e stato di
freschezza, affinché il client non deduca questi fatti da dati incompleti.

### Ordine e contenuto del renderer

Le dodici sezioni stabili sono: `scope`, `executive-summary`, `sources`, `adjustments`, `closing`,
`assumptions`, `income-forecast`, `balance-forecast`, `cashflow-sustainability`,
`indicators-risks`, `diagnostics`, `appendices`. Il modello porta sei `chart_series` canoniche:
`income_results`, `margins`, `cashflows`, `liquidity_debt`, `working_capital_days` e `coverage`;
il renderer deve offrire per ciascuna una tabella accessibile delle categorie e serie, non una
serie calcolata localmente. Le sei narrazioni hanno gli id `executive_summary`,
`adjustments_and_closing`, `budget_assumptions`, `economic_outlook`, `financial_outlook` e
`risks_and_actions`, con provenienza e freschezza dichiarate dal server.

Ogni valore monetario o quantitativo del report è `DecimalString`, quindi una stringa JSON che
corrisponde esattamente a `^-?(?:0|[1-9]\\d*)(?:\\.\\d+)?$`. Non inviare né aspettarsi un numero
JSON, notazione esponenziale, separatori locali/migliaia, `NaN` o infinito; la formattazione
italiana è responsabilità della visualizzazione, non del contratto.

### Azioni esplicite, separate dalla GET

- `POST /companies/{company_id}/scenarios/{scenario_id}/final-report/narrative/generate` genera
  esplicitamente le sei narrazioni dal modello canonico e restituisce il report aggiornato.
- `PUT /companies/{company_id}/scenarios/{scenario_id}/final-report/narrative` salva blocchi
  narrativi scritti dall'utente e restituisce il report aggiornato; non invoca il generatore.
- Quando `forecast_stale` rende il previsionale obsoleto, la UI deve eseguire la generazione del
  forecast prevista per lo scenario e poi **refetch** della GET finale. Non mascherare la
  rigenerazione come un semplice reload e non usarla per rigenerare la prosa.

La stampa browser è soltanto un'anteprima del renderer; non è il PDF ufficiale e non cambia il
modello.

## 13. Fondo TFR e liquidazioni (`tfr_payments`)

Il fondo `sp15_tfr` accanta ogni anno la quota di legge — salari / 13,5, o in fallback il 70% del
costo del personale quando i salari non sono dettagliati (`tfr_accrual_quota`,
`calculations/projection_common.py`) — e con il lotto «percorso ipotesi rilievi» (spec
`2026-09-15-percorso-ipotesi-rilievi-design.md` §5.4) può anche **svuotarsi**: `tfr_payments`
(`BudgetAssumptions.tfr_payments`, `NUMERIC(15,2) NOT NULL DEFAULT 0`, schema con `ge=0`) è la
liquidazione annua deliberata dall'utente, inserita nel passo 6 «Patrimoniale piano» del wizard.

- **La formula**: `sp15 = prev + accantonamento − tfr_payments`, dove l'accantonamento è zero se
  `tfr_accrual_suspended` è acceso (azienda che versa la quota a fondi esterni o INPS invece di
  accantonarla internamente; l'interruttore esiste già e non cambia). Il blocco sta
  in `ForecastEngine._calculate_balance_sheet`, subito dopo i fondi rischi `sp14`.
- **Oltre il fondo si rifiuta, non si clampa**: se `tfr_payments` supera `prev + accantonamento`
  (con la tolleranza del centesimo, `> 0.01`), il motore solleva in italiano —
  «Liquidazioni TFR {anno}: {X} superano il fondo disponibile ({Y}); correggi al passo
  «Patrimoniale piano»». Clamparlo a zero lascerebbe in cassa un'uscita mai avvenuta: il
  fabbisogno si misurerebbe due volte, una sul fondo e una sulla cassa. Sul bulk delle ipotesi
  l'errore arriva come sempre in `message` con `forecast_generated: false` e HTTP 200 (§1).
- **L'uscita di cassa passa dal plug**: il passivo scende, e `sp09` (il plug) la assorbe; il
  rendiconto non ha bisogno di nessuna nuova riga, perché legge le liquidazioni **dal movimento
  del fondo** (`tfr_paid`, `backend/app/calculations/cashflow_detailed.py`:
  `−(sp15_prev + accantonamento − sp15_attuale)`).
- **`details['tfr']`, dichiarato sempre** (a valle una chiave assente varrebbe zero):
  `{apertura, accantonamento, liquidazioni, chiusura, sospeso}` — importi `Decimal` al centesimo,
  `sospeso` booleano. `chiusura` coincide con l'`sp15_tfr` persistito (verificato in
  `tests/test_forecast_dichiarato_vs_persistito.py`); sotto un `sp_overrides` su `sp15_tfr` vince
  l'override, come per le altre famiglie dichiarate (§3).
