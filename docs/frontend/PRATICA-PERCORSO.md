# Il percorso «Pratica» — due workflow, tre fasi, un solo punto di avanzamento

> Le regole che, violate, corrompono un dato **senza che nessun controllo se ne accorga** stanno
> in `CLAUDE.md` § «Invarianti e trappole». Qui c'è come funziona.

Una **pratica** è il lavoro su un'azienda dall'anagrafica al report: importare un bilancio,
correggerlo, confrontarlo con l'anno di riferimento, proiettarlo, e infine costruirci sopra un
previsionale. Prima esisteva una nav piatta di tab indipendenti, dove l'ordine dei passaggi era
una convenzione a memoria dell'utente; oggi è un percorso con uno **stato persistito**, uno
**stepper** che mostra dove si è, e **un solo** bottone di avanzamento.

## 1. I due workflow

Le due card di «Nuova pratica» sulla home (`app/page.tsx:228-273`):

| Card | Workflow | Dove parte |
|---|---|---|
| **Da bilancio** | `"bilancio"` | `/pratica` — bilancio ufficiale o bilancio di verifica infrannuale |
| **Startup** | `"startup"` | `/budget` in `startupMode` — business plan senza bilancio storico |

Erano tre. La terza, «Budget da bilancio ufficiale, senza rettifiche», è stata rimossa perché era
esattamente la via che lasciava un bilancio di verifica **saltare le Rettifiche** e propagare i
suoi errori in Confronto, Proiezione, Indicatori e nei due modelli di rating. `/infrannuale`, la
vecchia rotta del wizard, è oggi un `redirect()` a `/pratica` (`app/infrannuale/page.tsx`).

Per un'azienda esistente `app/page.tsx` offre anche `nuovaPratica` (nuovo bilancio),
`riprendi` (scenario già creato; vedi §4 per il caso «scenario budget legacy») e l'ingresso
da bilancio esistente (`scegliBilancioEsistente` / `creaDaBilancioEsistente`). Quest'ultimo usa
`GET /companies/{company_id}/existing-balances` e propone i `FinancialYear` annuali con SP e CE
presenti. La rotta non filtra la provenienza: può restituire anche una proiezione promossa.
La schermata li presenta come «bilanci annuali esistenti».

Spec: `docs/superpowers/specs/2026-08-08-percorso-unico-pratica-design.md`. Piano:
`docs/superpowers/plans/2026-08-08-percorso-unico-pratica.md`. Registro di esecuzione, con ogni
deviazione dal piano — quasi tutte trovate provando in browser, non in review:
`.superpowers/sdd/2026-08-08-percorso-unico-pratica/progress.md`.

## 2. Lo stato della pratica

`contexts/PraticaContext.tsx` tiene la pratica attiva, persistita in `localStorage` sotto
`xbrl_pratica`:

| Campo | Che cos'è |
|---|---|
| `workflow` | `"bilancio"` \| `"startup"` |
| `companyId` | l'azienda; `null` finché non la si sceglie o crea in Anagrafiche |
| `fiscalYear`, `periodMonths` | l'anno importato e il suo periodo (12 = annuale) |
| `infrannualeScenarioId` | lo scenario infrannuale, creato al primo import e **riusato** quando il bilancio si ricarica (sotto) |
| `budgetScenarioId` | lo scenario budget, creato dal ponte verso il previsionale |
| `analysisStep` | la tab attiva dentro `/pratica` |
| `rettificheConfirmed` | `{ storico, verifica }` — **una cache**, vedi sotto |

**Ricaricare il bilancio nella stessa pratica** (2026-12-21). La scheda Import resta raggiungibile
dopo l'import (stepper, o «Ricarica il bilancio» in Rettifiche) e, se la pratica ha già un bilancio,
lo dichiara e avvisa che un altro file lo sostituisce. Il backend sostituisce l'anno in place, quindi
`createScenarioAndAdvance` **riusa** lo scenario infrannuale della pratica quando azienda, anno e
periodo coincidono (`lib/pratica-reimport.ts`); prima ne creava uno a ogni import, e l'azienda si
riempiva di pratiche gemelle sullo stesso `FinancialYear`. Con anno o periodo diversi nasce uno
scenario nuovo e `budgetScenarioId` torna `null`: un budget costruito su un altro anno non è più di
questa pratica. A ogni import `rettificheConfirmed` torna `false`, perché l'anno nuovo non ha
conferme; l'effetto sulle schede lo riallinea poi dal server (un anno precedente non sostituito
tiene la sua conferma). L'anno precedente letto dalla seconda colonna sostituisce quello salvato
se la nuova lettura passa il controllo, oppure se quello salvato non quadrava nemmeno lui e non ha
rettifiche dell'utente (`_should_import_prior`, `_prior_esistente_sostituibile`; regola in
`docs/import/REGOLE-IMPORT-06-PERSISTENZA.md`).
Il pulsante di caricamento della scheda Import è **sempre** reso: riaprendo una pratica la
riidratazione ripristina `importResult`, e finché il riquadro verde «Importazione completata» era un
ramo alternativo al pulsante una pratica già importata non si poteva ricaricare (staging,
2026-12-21). Con un bilancio già nella pratica il pulsante dice «Ricarica e Continua».

**Eliminare una pratica** (2026-12-21). Ogni riga della home ha un cestino accanto a «Riprendi»:
`DELETE /companies/{id}/scenarios/{scenario_id}` toglie lo scenario con ipotesi e proiezioni in
cascata, mentre i bilanci restano sotto l'azienda e servono alle altre pratiche. Se lo scenario è
quello della pratica aperta (infrannuale o budget), la home chiama `exitPratica()`, altrimenti il
percorso riprenderebbe uno scenario che il server non ha più. Prima l'unica cancellazione possibile
era quella dell'intera azienda.

Tre proprietà da non perdere di vista:

- **Si legge dopo il mount, in un `useEffect`.** Leggere `localStorage` nell'inizializzatore di
  `useState` fa renderizzare a server e client due markup diversi, e Next sbaglia l'idratazione.
- **Si scrive in un `useEffect` su `[pratica]`**, non dentro un updater di `setState`
  (`reactStrictMode` invoca gli updater due volte in sviluppo). Quell'effetto è **autoritativo per
  entrambi i casi**: scrive quando la pratica c'è, **rimuove** quando è `null`. Se la rimozione
  stesse altrove, un effetto in un componente figlio — `AppContext` è montato più in basso — che
  chiama `exitPratica()` nello stesso commit vedrebbe questo effetto rieseguirsi ancora chiuso sul
  vecchio valore e riscriverebbe la entry appena cancellata.
- **`rettificheConfirmed` è una cache dello stepper, non la verità.** La verità è il
  `rettifiche_log` sul server, riletto al mount del wizard; la cache serve solo a non far
  sfarfallare lo stepper al primo render.

> ⚠️ L'effetto che riallinea la cache dal server (`app/pratica/page.tsx:210-223`) porta una
> guardia da non rimuovere: **non scrivere prima che l'anno sia risolto** (`data !== null` oppure
> 404 con `exists === false`). Gli hook `useRettificheYear` caricano **solo** sulla tab Rettifiche,
> quindi su un mount qualunque — per esempio rientrando su `/pratica` dallo stepper dopo essere
> stati su `/budget` — sono ancora a `confirmed: false` mentre il context ha già un valore buono da
> `localStorage`. Senza la guardia l'effetto scriveva `false` a ogni mount e cancellava una
> conferma legittima; e da quando `blockedStep()` legge la stessa cache per il render gate (§4),
> questo diventava un **falso blocco** su Confronto/Proiezione/Indicatori/Stampa per un utente che
> aveva confermato.

### Chi altro consuma il context

`AppContext` chiama `usePratica()` — legale solo perché `PraticaProvider` sta **sopra**
`AppProvider` in `app/layout.tsx`. Tre comportamenti, tutti nati da bug osservati in browser, non
progettati a monte (`contexts/AppContext.tsx:92-162`):

1. **L'auto-selezione della prima azienda si ferma** mentre una pratica è attiva
   (`praticaActiveRef`). Senza, il `refreshCompanies()` al mount di `/pratica` disfaceva il
   `setSelectedCompanyId(null)` che la card «Da bilancio» fa apposta: `AnagraficheStep` si apriva
   in modalità EDIT su un'azienda a caso e «Salva e prosegui» la rinominava in silenzio.
2. **La selezione globale segue `pratica.companyId`**, così `/budget` raggiunto dal ponte del
   previsionale elenca gli scenari dell'azienda della pratica e non di quella che `AppContext`
   aveva selezionato prima.
3. **Una pratica che punta a un'azienda cancellata si auto-chiude** (FINDING 5, review finale
   2026-08-08), altrimenti stepper e wizard finiscono in un vicolo cieco su ogni pagina. Con due
   guardie: solo dopo il primo caricamento riuscito (`companiesLoaded`) e solo se l'ultimo
   caricamento **non è fallito** (`lastLoadSucceededRef`) — un errore di rete transitorio lascia
   `companies` stale, e senza la seconda guardia una pratica appena avviata veniva chiusa.

Tutti e tre gli effetti dipendono dallo **scalare** `pratica?.companyId`, mai dall'oggetto
`pratica`: l'oggetto cambia identità a ogni `updatePratica`, quindi un effetto che lo osserva
riparte anche quando il campo che gli interessa non si è mosso.

## 3. Le tre fasi

`lib/pratica-steps.ts` è il modulo **puro** (nessun React) che decide tutto:
`buildPraticaSteps(pratica, gates)` restituisce gli step ordinati del workflow corrente, ciascuno
con una `phase` (`"dati" | "analisi" | "previsionale"`, `PHASE_ORDER`), un `group` (`"azione"` fa
avanzare la pratica, `"vista"` è di sola lettura e si visita in qualsiasi ordine) e un `kind`
(`"tab"` = tab dentro `/pratica`, `"route"` = pagina Next a sé stante). Lo stesso modulo possiede
`praticaGates`, `currentStepId`, `nextStep`/`prevStep`, `phaseStatus`, `gateReason`, `rescueStep`
e `blockedStep`.

Workflow **bilancio**:

| Fase | Step | `kind` | `group` | Abilitato quando |
|---|---|---|---|---|
| DATI | Anagrafiche | tab | azione | sempre |
| DATI | Import | tab | azione | `companyId !== null` |
| DATI | Rettifiche | tab | azione | `gates.imported` |
| ANALISI | Confronto | tab | azione | `imported && rettificheOk` |
| ANALISI | Proiezione | tab | azione | `rettificheOk && comparisonReady` — **lo step non esiste** se `periodMonths === 12` |
| ANALISI | Indicatori | tab | vista | `rettificheOk && comparisonReady` |
| ANALISI | Stampa | tab | vista | `rettificheOk && (annuale ? comparisonReady : projectionReady)` |
| PREVISIONALE | Budget → `/budget` | route | azione | `gates.budgetScenario` |
| PREVISIONALE | CE Prev. → `/forecast/income` | route | vista | `gates.forecastReady` |
| PREVISIONALE | SP Prev. → `/forecast/balance` | route | vista | `gates.forecastReady` |
| PREVISIONALE | Rendiconto → `/cashflow` | route | vista | `gates.forecastReady` |
| PREVISIONALE | Report → `/report` | route | vista | `gates.forecastReady` |

Un bilancio già annuale non si proietta a 12 mesi: per questo la Proiezione **manca dall'elenco**
invece di comparire disabilitata, e la Stampa cambia prerequisito di conseguenza.

Gli Indicatori però leggono comunque il `ForecastYear` che il motore persiste: sui 12 mesi lo genera
`saveProjection12M`, con il periodo come anno intero. Prima lo chiamava solo «Vai agli Indicatori»
del Confronto, e chi apriva la tab dallo stepper restava su «Genera prima la proiezione nel passaggio
3», un passo che sui 12 mesi non esiste (segnalazione utente, 2026-10-20). Ora la tab lo genera da
sola, una volta per scenario (`generaAnnualeAutomatica` in `lib/pratica-indicatori-status.ts`), e
un rifiuto del motore (`forecast_generated: false`) si mostra col suo motivo e un «Riprova», non più
solo in un toast.

Workflow **startup**: nessuna fase ANALISI — non c'è nulla da importare. Un solo step DATI,
«Anagrafiche», che è il form del business plan **su `/budget`** (`kind: "route"`), poi i cinque step
PREVISIONALE, con Budget sempre abilitato.

## 4. I gate: chi sblocca cosa, e che cosa il gate non è

`praticaGates(pratica)` è l'**unica** derivazione dei gate, condivisa da stepper e barra azioni:
due derivazioni parallele divergerebbero. Legge solo lo stato persistito —

```
imported        = fiscalYear !== null
rettificheOk    = rettificheConfirmed.verifica && rettificheConfirmed.storico
comparisonReady = infrannualeScenarioId !== null
projectionReady = infrannualeScenarioId !== null
budgetScenario  = budgetScenarioId !== null
forecastReady   = budgetScenarioId !== null
```

`rettificheConfirmed.storico` vale `true` anche quando la scheda storico **non esiste** (import
senza anno di raffronto): è il wizard a scriverlo così.

**Il gate delle rettifiche è in AND su tutti e quattro gli step ANALISI**, non solo sul Confronto.
Una versione precedente ne copriva solo `comparison`: uno scenario già creato all'import
(`infrannualeScenarioId` valorizzato) bastava da solo a sbloccare Proiezione, Indicatori e Stampa
anche a rettifiche non confermate, o dopo un «Ripristina originale». Corretto nel commit `71d3303`.

**Nessuno dei cinque step PREVISIONALE lo AND direttamente**: si reggono su
`budgetScenario`/`forecastReady`. Nel percorso nuovo il vincolo tiene comunque, per via transitiva
— `budgetScenarioId` viene valorizzato solo dal ponte verso il budget, raggiungibile solo oltre le
Rettifiche. Ma una pratica **ripresa da uno scenario budget legacy** (`budgetScenarioId`
valorizzato, `infrannualeScenarioId` `null`: la fase ANALISI non è mai stata percorsa) non ha
alcuno stato di rettifiche su cui gattare, e nemmeno un `rettifiche_log` da riaprire. Per quel caso
`isLegacyBudgetResume` (`lib/pratica-steps.ts:208-213`) **restituisce la sola fase PREVISIONALE**
— quindi nasconde ANALISI *e* DATI — invece di renderla abilitata-ma-morta (FINDING 4, review
finale 2026-08-08). Attenzione a non confondere quello stato con una pratica nuova fra Anagrafiche
e Import, che ha anch'essa `infrannualeScenarioId === null` ma `budgetScenarioId === null`: lì i
primi step restano raggiungibili.

### Il gate vale anche in fase di render, ma non è autorizzazione

I rami `activeTab === …` del wizard non consultano i gate, quindi l'invariante dipendeva dal fatto
che **ogni** sito di navigazione se la ricordasse. `blockedStep(pratica, stepId)` la riporta in un
posto solo, e una guardia unica in `app/pratica/page.tsx:1086` avvolge i sette rami.

Due comportamenti deliberati, da non «correggere»:

1. **Uno step sconosciuto non blocca.** `buildPraticaSteps` ne omette apposta in certi workflow
   (startup, resume legacy): bloccare sull'assenza creerebbe vicoli ciechi nuovi.
2. **Si legge la stessa cache che legge lo stepper, senza interrogare il server.** Essere più
   severi produrrebbe falsi blocchi (gli hook `useRettificheYear` caricano solo sulla tab
   Rettifiche, altrove la verità del server non è disponibile). Conseguenza dichiarata: se la cache
   dice «confermato» e il server dice il contrario, **si passa**. Non è un confine di
   autorizzazione, e non chiude alcun exploit noto — nessuna delle review del 2026-08-08 era
   riuscita a costruirne uno. Il guadagno è un altro: l'invariante non dipende più dalla memoria di
   chi aggiunge una navigazione.

`rescueStep` — dove riportare l'utente quando lo step corrente non è raggiungibile — è
condiviso apposta fra `blockedStep` e la barra azioni (FINDING 2, review finale), così le due non
possono proporre due destinazioni diverse per lo stesso step bloccato. Cerca **l'ultima tab
abilitata dell'intero percorso**, non della sola fase: un «Ripristina originale» azzera
`rettificheOk`, che è in AND su tutta la fase ANALISI, e un rescue ristretto alla fase non
troverebbe mai nulla.

## 5. Lo stepper e la barra azioni

**`components/PraticaStepper.tsx`** è reso da `components/Navigation.tsx` al posto della nav
piatta ogni volta che `pratica !== null` e il percorso non è `/` — **mai le due barre insieme**;
la home resta la pagina di uscita, e là comanda la nav normale. Su `/guida` non compare nessuna
delle due: la guida è una lettura a sé, con il proprio indice laterale. Al loro posto
`Navigation.tsx` rende `BarraGuida`, con «Torna a …» verso la pagina di partenza e «Aziende &
Pratiche» (2026-11-19). Senza, dentro l'iframe, dove l'indietro del browser non c'è, l'utente
restava chiuso nella guida. Il bottone «Guida» dell'intestazione porta con sé la pagina di partenza
come `?da=` (`hrefVersoGuida`), letta in un `useEffect` perché `/guida` è statica. Il ritorno accetta
solo percorsi interni (`ritornoDallaGuida`: niente `//`, `/\`, indirizzi esterni né `/guida`
stessa, altrimenti `/`), e l'etichetta dice dove si torna (`etichettaRitornoGuida`, in
`lib/guida.ts`). Lo stepper ha due righe:

1. identità della pratica (azienda e periodo), i chip di fase (`PHASE_ORDER`, stato da
   `phaseStatus`, un `Tooltip` con `gateReason` quando la fase è bloccata) e «Esci dalla pratica»;
2. **solo gli step della fase attiva**: prima gli `azione`, un separatore, poi le `vista`. È
   questo che tiene la sotto-barra corta comunque cresca il numero di viste di sola lettura.

Fuori da una pratica la nav piatta è quella di sempre — «Aziende & Pratiche», «Scenari», il menu
«Previsionale» e le tre voci di analisi — **meno la voce Importazione**: `/import` esiste ancora
come rotta, semplicemente non è più linkata.

**`components/pratica/PraticaActionBar.tsx` + `contexts/PraticaActionContext.tsx`** sono il punto
unico di avanzamento. La barra è resa sotto il contenuto della pagina, `sticky` e **non** `fixed`:
resta nel flusso, quindi non copre mai l'ultima riga di una tabella lunga.

Cosa mostra il bottone primario, in ordine di precedenza:

| # | Condizione | Bottone |
|---|---|---|
| 1 | lo step corrente non è (più) raggiungibile | «Torna a `<rescue.label>`», abilitato, col motivo accanto |
| 2 | la pagina ha registrato un'azione | l'azione registrata |
| 3 | esiste uno step successivo | «Avanti: `<next.label>`», disabilitato col `gateReason` se il prossimo è chiuso |
| 4 | si è davvero sull'ultimo step | «Chiudi la pratica» |
| 5 | rotta non mappata da `currentStepId` (es. `/import` dentro una pratica) | nessun primario |

Il caso 5 è deliberato: «Chiudi la pratica» come default accidentale su una rotta ignota sarebbe
un'azione distruttiva non richiesta.

Una pagina registra la propria azione con `usePrimaryAction({ label, onClick, disabled, reason })`.
`label: null` significa «questo step non ha un'azione propria» e la barra ricade sul caso 3.
Due dettagli del meccanismo che sembrano ornamentali e non lo sono: la registrazione è marcata da
un **token `Symbol`** (un cambio pagina può smontare il vecchio step *dopo* che il nuovo si è
registrato, e senza token la cleanup del vecchio cancellerebbe l'azione appena registrata), e
`onClick` vive in un **ref** aggiornato a ogni render invece che nelle dipendenze dell'effetto
(l'handler è una funzione nuova a ogni render: come dipendenza rifarebbe partire la registrazione
a ogni ciclo). Chi registra un `onClick` gestisce i **propri** errori: il `try/catch` +
`.catch()` nel contesto è una rete contro una unhandled rejection muta, non un posto su cui
contare per mostrare un errore all'utente.

Chi registra oggi: le tab Rettifiche / Confronto / Proiezione / Indicatori di `app/pratica/page.tsx`
(un unico `useMemo` con uno `switch` su `activeTab`), `AnagraficheStep`, `StampaContent`, e
`app/budget/page.tsx`. Le altre tab passano `label: null` e usano il fallback.

**Dei cinque step PREVISIONALE solo Budget registra un'azione**; gli altri quattro sono viste di sola
lettura. Le vecchie CTA inline per-tab sono state rimosse man mano che gli step venivano migrati;
**il pulsante «Salva e Calcola Previsionale» di `/budget` è l'unico sopravvissuto**, perché
`/budget` è raggiungibile anche **fuori** da una pratica (nav piatta, voce «Scenari») dove la barra
non viene resa affatto. Da lì la doppia registrazione:
`label: pratica ? "Salva e Calcola Previsionale" : null` (dentro una pratica comanda la barra) e un
`<Button>` proprio reso solo `{!pratica && …}` (fuori, si salva lo stesso). Il pulsante
«Ricalcola» e il suo dialogo di conferma — con la casella «azzera le modifiche manuali del CE
previsionale» — sono un'azione **secondaria** distinta e sono rimasti dov'erano.

## 6. La riidratazione dopo un refresh

Il progresso del wizard (`importResult`, `scenario`, `fiscalYear`, `periodMonths`) vive in
`useState` locale e **non** sopravvive a un F5; solo il `PraticaContext` (localStorage) sopravvive.
Senza rimedio, dopo il refresh lo stepper mostra uno step avanzato mentre gli auto-load restano
fermi al loro guard `!importResult || !scenario`: pagina bianca, nessun errore.

Un effetto in `app/pratica/page.tsx` tenta la riidratazione **esattamente una volta**
(guardia con `useRef`, non con soli scalari nel dep-array: un secondo tentativo potrebbe partire
mentre il primo è ancora in corso). Vale per il solo workflow `bilancio`, e solo se
`analysisStep` è oltre Import. Recupera azienda e scenario infrannuale dal server, ripopola i
quattro stati locali, e lascia che gli auto-load esistenti facciano il resto.

Quando il context non ha abbastanza dati (`companyId` o `infrannualeScenarioId` mancanti), o il
server risponde con un 404 vero, il ripiego è **onesto**: un `Alert` italiano «Pratica da
riaprire» e ritorno allo step Import. Un 500, timeout o errore di rete non riscrive mai
`analysisStep`: conserva lo step persistito e mostra «Riprova». La distinzione è pura e testata in
`lib/pratica-rehydration.ts`. Mai un `<main>` vuoto.

## 7. I moduli, e la regola di dipendenza

`app/pratica/page.tsx` è sceso da 6.019 a ~1.810 righe (2026-08-10). Le funzioni pure stanno in
`lib/`, i componenti in `components/pratica/`:

| Modulo | Che cosa contiene |
|---|---|
| `lib/pratica-steps.ts` | fasi, step, gate, `blockedStep`, `rescueStep` — nessun React |
| `lib/pratica-rehydration.ts` | classifica il recupero iniziale: solo `404` è contesto mancante; rete, timeout e `5xx` sono riprovabili |
| `lib/pratica-format.ts` | formattazione |
| `lib/pratica-codes.ts` | tabelle di codici IV-CEE, `DETAIL_PARENTS`, `EXTRA_ALERT_DEFS` |
| `lib/pratica-reconcile.ts` | `reconcileSubfields` |
| `lib/pratica-indicators.ts` | tipo ed etichette degli indicatori, colori, grafici e assi; calcolo, punteggio e rating sono in `calculations/crisi_impresa.py` |
| `lib/pratica-statement-rows.ts` | costruzione delle righe SP/CE |
| `lib/pratica-rettifiche-rules.ts` | la politica di partita doppia (→ `RETTIFICHE.md`) |
| `lib/pratica-projected-bs.ts` | `projectedItemsFromForecast`: legge lo SP proiettato dal forecast del motore, non lo ricalcola |

**Regola: `lib/pratica-*` non importa mai da `app/` o da `components/`.** È ciò che rende quei
moduli testabili in `environment: node` e impedisce i cicli di import. L'unica dipendenza verso
l'alto è un `import type` di `PraticaState` da `contexts/PraticaContext` in `pratica-steps.ts`:
un tipo, cancellato in compilazione.

**La decomposizione non è finita, ed è dichiarato.** Quanto estratto finora sono funzioni pure e i
componenti già a foglio (Rettifiche, Confronto, Proiezione, Indicatori, Stampa); il **corpo** del
wizard — stato, effetti di caricamento, i sette rami `activeTab` — vive ancora tutto in
`app/pratica/page.tsx`.

## 8. Quanto le suite proteggono davvero (misurato, non presunto)

`lib/pratica-steps.ts` ha la propria suite, `lib/pratica-steps.test.ts` (**29 casi** oggi; erano 19
quando fu scritta, ed era **la prima suite frontend del progetto** — ora ce ne sono dieci in
`lib/`). Si eseguono con `npm test` (Vitest) da `frontend/`.

Le suite client di `pratica-reconcile`, `pratica-indicators` e `pratica-statement-rows` verificano
le funzioni ancora presenti nel frontend. La misura con mutation harness del 2026-08-10
(11 mutazioni uccise su 61, 18%) riguardava il codice di allora: dal 2026-09-21 il calcolo
degli indicatori, il punteggio e il rating stanno in `calculations/crisi_impresa.py`.
`pratica-indicators.test.ts` verifica oggi il colore dei pallini e le 15 etichette; i casi di
calcolo sono in `tests/test_crisi_impresa.py`. Quella misura storica non descrive la copertura
attuale del calcolo sul server.

### Crediti oltre l'esercizio e totale attivo

Nel calcolo della crisi sul server, `sp07_crediti_lungo` è escluso da `current_assets` e incluso
in `total_assets` (`calculations/crisi_impresa.py`). Entrando nel denominatore di `indipendenza`
e `roi`, evita che un attivo sottostimato li sovrastimi. I due test in
`tests/test_crisi_impresa.py` verificano i valori di `indipendenza` e `roi` con `sp07` non nullo
e che `current_ratio` resti invariato. La correzione nacque nel client il 2026-08-10; dopo il
trasferimento del calcolo è questa la regola e la suite attuale.

## 9. Storia — perché alcune cose sono come sono

- **«PREVISIONALE ha SEI step, non quattro»** diceva una versione precedente di questa
  documentazione: `/analysis` (Indici) era allora irraggiungibile da dentro una pratica. Poi
  sono stati sette; dal 2026-09-23 sono cinque (Indici e Riclassificato tolti dallo stepper), e il
  2026-11-24 la pagina Indici è stata cancellata.
- **Il gate delle rettifiche copriva il solo Confronto** fino al commit `71d3303` (§4).
- **Il dialogo Riepilogo aveva una porta propria.** `handleConfirmRettifiche` è oggi l'**unico**
  percorso che porta al Confronto: lo chiamano sia il primario della barra («Conferma e vai al
  Confronto») sia il bottone del dialogo Riepilogo (`onNext`). Prima il secondo raggiungeva il
  Confronto per una strada separata che scavalcava il gate del tutto (review del Task 7, finding
  critico). Le due sotto-tab (Storico e Bilancio di verifica) vogliono **ciascuna** la propria
  conferma: `useRettificheYear` espone `confirmed` e `confirm()`, appoggiati a un marker
  `{ entry_type: "confirm" }` nello stesso `rettifiche_log` — nessuna migrazione, idempotente,
  escluso dal giornale, dal Riepilogo e dal tetto di 30 voci lato server.
- **I due comportamenti di `AppContext` (§2) sono stati trovati provando in browser**, non
  progettati: sono bug reali, non raffinamenti.
- **Lo spostamento a `/pratica` fu neutro.** Il wizard si è mosso file-per-file da
  `/infrannuale`, senza cambiamenti di comportamento *in quel movimento*; tutto ciò che è descritto
  qui è venuto dopo.

## 10. File chiave

| File | Che cosa contiene |
|---|---|
| `frontend/contexts/PraticaContext.tsx` | lo stato della pratica e la sua persistenza |
| `frontend/lib/pratica-steps.ts` | fasi, step, gate, `blockedStep`, `rescueStep`, `gateReason` |
| `frontend/lib/pratica-steps.test.ts` | 29 casi; l'unica suite che copre i gate |
| `frontend/lib/pratica-rehydration.ts` | politica pura `404`/errore transitorio usata dalla riidratazione |
| `frontend/components/PraticaStepper.tsx` | le due righe dello stepper |
| `frontend/components/Navigation.tsx` | sceglie fra stepper e nav piatta |
| `frontend/contexts/PraticaActionContext.tsx` | `usePrimaryAction`, il registro a token |
| `frontend/components/pratica/PraticaActionBar.tsx` | la barra unica di avanzamento |
| `frontend/app/pratica/page.tsx` | il wizard: stato, auto-load, riidratazione, i sette rami `activeTab` |
| `frontend/app/page.tsx` | le due card «Nuova pratica», `nuovaPratica`, `riprendi`, scelta e creazione da bilancio annuale esistente |
| `frontend/app/budget/page.tsx` | il doppio ingresso: dentro e fuori da una pratica |
| `frontend/app/layout.tsx` | l'ordine dei provider (`PraticaProvider` sopra `AppProvider`) |

## 11. La tab Proiezione: il conto economico modificabile

La Proiezione non è una tabella di sola lettura: l'utente sovrascrive a mano quasi ogni riga
del conto economico proiettato, e lo stato patrimoniale si adegua.

**Ventuno codici sono editabili** (`EDITABLE_CE_CODES`, `lib/pratica-codes.ts:13-35`) — e
sono ventuno *diversi* dai trentadue override che il backend accetta:

- ci sono tutte le voci di primo livello `ce01`–`ce20` **tranne tre**: `ce17`, sostituito dalle sue
  due sotto-voci `ce17a_rivalutazioni` e `ce17b_svalutazioni`, e le due variazioni di magazzino
  `ce02`/`ce10` (`DERIVED_CE_CODES`), che dal 2026-09-16 calcola il motore dal movimento dello stato
  patrimoniale: la riga compare, ma non si digita. Sotto ciascuna, sempre visibile, c'è la spiegazione
  (`lib/pratica-rimanenze-spiegazione.ts`, SUP-22 / #69): rimanenze iniziali e finali, segno, come nasce
  la giacenza finale (stimata o tenuta pari a quella osservata) e come si divide la variazione quando
  manca la composizione. Non ricalcola nulla: se il racconto non torna col valore del motore (valore
  forzato, bilanci cambiati dopo il calcolo) lo dice. Legge le voci **grezze** del Confronto, perché
  quelle riconciliate per la tabella riempiono le sotto-voci mancanti;
  La riga si mostra anche quando storico e periodo sono a zero (`rigaProiettataVisibile`, in
  `lib/pratica-ce-proiettato.ts`, usata dalla tab Proiezione e dalle tabelle della Proiezione in Stampa): prima restava
  nascosta e il totale del valore della produzione superava le righe sopra di lui (2026-12-23).
- le altre sotto-voci sono `ce11b_altri_accantonamenti` e, dal 2026-11-09 (Task 5-bis),
  `ce03a_incrementi_immobilizzazioni` (A.4), accanto a `ce03` che resta A.3;
- **`ce08a`–`d` e `ce09a`–`d` NON sono editabili qui**, benché il backend abbia le loro
  colonne di override e `/forecast/income` le renda modificabili. Personale e ammortamenti si
  toccano nella Proiezione solo al livello dell'aggregato.

I valori partono **annualizzati** (`partial × 12 / periodMonths`), oppure vengono ripescati
dal previsionale già salvato quando lo scenario ne ha uno: `loadComparison` rilegge
`analysis.forecast_years[0].income_statement` e ripopola gli override da lì
(`app/pratica/page.tsx:621-664`). È questo che fa sopravvivere una modifica a un cambio di tab.

### I sottototali si ricalcolano dagli override, non dal backend

`ProjectionTable` ricostruisce VP, costi, EBITDA, EBIT, gestione finanziaria, PBT e utile
netto sommando i valori correnti degli override (`ProjectionTable.tsx:75-90`). Due dettagli
tengono la colonna coerente con sé stessa:

- `PROJ_COST_CODES_ALL` include `ce11b_altri_accantonamenti`, esattamente come
  `EBITDA_COST_CODES` in `lib/pratica-codes.ts`. Se i due elenchi divergessero, EBITDA della
  tabella ed EBITDA usato per lo SP proiettato racconterebbero due storie.
- `ce17` è un **aggregato**: `projRettifiche = pv("ce17a") − pv("ce17b")`. Senza questa
  derivazione una modifica alle rivalutazioni non arriverebbe al PBT, e lo `sp13` dello stato
  patrimoniale proiettato non coinciderebbe con l'utile stampato sopra di esso.

### Da CE proiettato a SP proiettato

`calculateProjectedBS` (`app/pratica/page.tsx`) fa due cose in una:

1. **Svuota la tabella dello SP e mostra l'attesa.** Non calcola nulla: fino al 2026-09-02 qui
   c'era un secondo motore in TypeScript, tolto perché era divergito da quello Python su quattro
   punti (#22, #39, #40, #41). Toccare una cella di CE azzera già lo SP (`setProjectedBS(null)`),
   così non resta a schermo un numero che non vale più.
2. **Salva le ipotesi e genera il previsionale sul server**, convertendo ogni override in una
   percentuale di crescita rispetto all'anno di riferimento (`calcGrowth`) e allegando
   `buildCeOverridePayload(overrides)`, che manda **tutti e trentadue** i campi di override —
   quelli non editabili nella tabella partono a `null`.
3. **Rilegge ciò che il motore ha prodotto** (`GET /scenarios/{id}/analysis`) e rende
   `forecast_years[0].balance_sheet` via `projectedItemsFromForecast`: la stessa fonte che le tab
   Indicatori e Stampa leggono da sempre, quindi le tre viste non possono mostrare tre bilanci
   diversi. Se `forecast_generated` è `false` la tabella resta vuota con l'avviso — dipingere una
   proiezione che non è stata salvata era il difetto di partenza.

Il `tax_rate` inviato è la proposta di `getAliquotaProposta`, ricavata dall'ultimo consuntivo
depositato quando disponibile (altrimenti 27,9), e non deriva dalle imposte modificate nella
tabella. Le imposte proiettate arrivano al motore come `ce20_override`, che vince
sull'aliquota. Il resto — precedenza degli override, che cosa li azzera, come si legge
`forecast_generated` — è in [`docs/budget/API-PREVISIONALE.md`](../budget/API-PREVISIONALE.md).

La stessa risposta porta sempre `diagnostics`. `app/pratica/page.tsx` le conserva dopo il calcolo e
`ForecastDiagnostics` le mostra in Proiezione, Indicatori e Stampa; `warning` usa un avviso normale,
`error` la variante distruttiva. L'errore non impedisce di ispezionare i passi successivi: il blocco
della promozione resta al gate semantico server-side, che è l'unico giudice dei dati persistiti.
Quando l'utente cambia un override o invalida i dati a monte, la lista viene svuotata insieme alla
proiezione per non mostrare un rilievo riferito a numeri vecchi.

> **Trappola:** `buildBalanceItemsWithTotals` non deve **mai** sovrascrivere
> `annualized_value` quando è chiamata da `calculateProjectedBS`. La Proiezione usa quel campo
> per trasportare i valori di SP proiettati; la riconciliazione per anno tocca solo
> `partial_value`, `reference_value` e `prior_value`
> (`lib/pratica-statement-rows.ts:12-28`, e `docs/frontend/LAYOUT-SP-CE.md` §4).

## 12. I sei commenti AI dell'infrannuale (solo backend)

> **Dal 2026-10-09 la tab Stampa non li mostra più**, né il pulsante «Genera commenti AI»
> (decisione del proprietario: i commenti stanno nel report PDF e Word). Endpoint, schema e
> persistenza restano nel codice senza chiamante; quanto segue descrive come erano usati.

Sopra ogni tabella della Stampa c'è un riquadro di commento in italiano, generato da Claude
Haiku e poi **modificabile a mano**. I commenti sono **sei**: `overall` (prima della prima
tabella) più uno per ciascuna delle cinque tabelle — `ce_confronto`, `sp_confronto`,
`ce_proiezione`, `sp_proiezione`, `indicatori`.

Da non confondere con i commenti del `/report`, che sono **undici** e vivono in un'altra
colonna (`ReportComments`, `ai_comments_service.py:32-66`).

| Endpoint (scoped sullo scenario) | Che cosa fa |
|---|---|
| `GET .../infrannuale/ai-comments` | restituisce `{comments, comments_updated_at, forecast_updated_at, comments_stale}` |
| `POST .../infrannuale/ai-comments` | genera con Haiku dal `ctx` ricevuto, salva, restituisce |
| `PUT .../infrannuale/ai-comments` | salva le modifiche dell'utente, nessuna chiamata al modello |

Esempio della risposta GET (le date sono UTC con `Z`, oppure `null`):

```json
{
  "comments": { "overall": "…" },
  "comments_updated_at": "2026-09-12T08:30:00Z",
  "forecast_updated_at": "2026-09-12T09:00:00Z",
  "comments_stale": true
}
```

**Il contesto lo costruiva il client.** `buildAICtx()`, tolto con la UI, metteva insieme scenario, `income_map`,
`balance_map`, gli indicatori per colonna e i rating già calcolati, e lo mandava in POST. Il
calcolo resta sul client; al server resta solo la chiamata al modello, che è l'unica cosa che
non può stare lì. Il modello è quello condiviso con l'import PDF (`PDF_LLM_MODEL`,
`config.py:213`), invocato con un **tool** costruito dallo schema Pydantic
`InfrannualeComments`, così l'output è già validato nella forma.

Senza `ANTHROPIC_API_KEY` la generazione restituisce `{}` — nessun errore, nessun mezzo
commento — e il client mostra *«Nessun commento generato (chiave API mancante?)»*.

**Persistenza:** `BudgetScenario.ai_comments_infrannuale` contiene il dizionario serializzato
in JSON; `ai_comments_infrannuale_updated_at` data il bundle. Il salvataggio
tiene **solo le sei chiavi note** e scarta silenziosamente tutto il resto
(`ai_comments_service.py:527-530`), restituendo comunque `{"success": true}`: un settimo
commento aggiunto lato client si scriverebbe «con successo» e sparirebbe al ricaricamento.
Il GET confronta la data con l'ultimo `ForecastYear`: se la proiezione è più recente, oppure
esistono commenti legacy senza data, `comments_stale` è vero.

## 13. La vista Budget: il percorso a sette passi delle ipotesi

Lo step PREVISIONALE «Budget» (§3) non è più una lista di ipotesi con un accordion «Avanzate»:
è un percorso a **sette passi**, uno alla volta, ciascuno con la propria anteprima calcolata dal
motore (`POST /scenarios/{id}/preview`, non scrive — vedi
[`docs/budget/API-PREVISIONALE.md`](../budget/API-PREVISIONALE.md) §7). L'elenco dei passi e la
mappa campo → passo sono dati puri in `frontend/lib/budget-wizard-steps.ts`
(`WIZARD_STEPS`, `STEP_FIELDS`), senza React:

| # | Passo | Gruppo | Campi (`STEP_FIELDS`) |
|---|---|---|---|
| 1 | Scenario | Impostazione | `inflation_pct` |
| 2 | Fatturato | Conto economico | `revenue_growth_pct`, `other_revenue_growth_pct` |
| 3 | Costi | Conto economico | `fixed_materials_percentage`, `fixed_services_percentage`, `variable_materials_growth_pct`, `variable_services_growth_pct`, `fixed_materials_growth_pct`, `fixed_services_growth_pct`, `fixed_materials_growth_auto`, `fixed_services_growth_auto`, `variable_materials_growth_auto`, `variable_services_growth_auto`, `personnel_growth_pct`, `rent_growth_pct`, `other_costs_growth_pct` |
| 4 | Capitale circolante | Stato patrimoniale | `dso_days`, `dio_days`, `dpo_days`, `receivables_long_growth_pct` |
| 5 | Patrimoniale pregresso | Stato patrimoniale | `bank_lines_amount`, `bank_lines_rate`, `financing_loans`, `existing_debt_repayment_years`, `altri_finanz_repayment_years`, `sp06e_growth_pct` |
| 6 | Patrimoniale piano | Stato patrimoniale | undici `sp*_growth_pct` (sp01, sp04, sp08, sp10, sp14, sp16f, sp16g, sp17d, sp17f, sp17g, sp18), `tfr_accrual_suspended`, `tfr_payments`, `financing_amount`, `financing_duration_years`, `financing_interest_rate`, `tangible_investments`, `intangible_investments`, `depreciation_rate`, `depreciation_rate_intangible`, `asset_disposal_nbv`, `asset_disposal_proceeds`, `cash_sweep_enabled`, `cash_sweep_min_cash`, `overdraft_allowed`, `overdraft_limit` |
| 7 | Imposte | Stato patrimoniale | `tax_rate` (proposta dall'ultimo consuntivo depositato), `tax_advances_paid`, `tax_temporary_differences`, `sp16e_growth_pct`, `sp17e_growth_pct` |

Il giro di rilievi del 15/09 ha spostato i confini fra i passi (`fixed_materials_growth_auto` e
`other_costs_growth_pct` sono entrati nel 3; le quindici voci minori dello SP e i loro driver
`sp_indexing` sono usciti dal vecchio passo «Capitale circolante» — oggi il 4 — verso il 6;
`existing_debt_repayment_years`/`altri_finanz_repayment_years`/`financing_loans` sono passati dal
vecchio «Pregresso e nuovo» al 5, insieme ai due campi nuovi dei fidi separati) senza cambiare il
contratto di `STEP_FIELDS`: resta la mappa campo → passo su cui si basano `railBadges`,
`stepsUpTo` e la persistenza del progresso in `localStorage`.

`STEP_FIELDS` non porta `pregresso` (né le sue sotto-chiavi): è un campo **unico per scenario**,
scritto sempre nella riga del primo anno di piano da un setter dedicato (`p.updatePregresso`,
regola in `lib/budget-horizon.ts`), non da `updateAll`/`update` come le percentuali di crescita.
Vive tutto al passo 5 (`components/budget/wizard/steps/StepPatrimonialePregresso.tsx`), che rende
la card «Altre voci oltre 12 mesi» con `oltreRows`/`OLTRE_NOTA`/`OLTRE_STATI`
(`lib/budget-pregresso-oltre.ts`): crediti commerciali e debiti verso fornitori hanno sempre una
riga (il motore li rigenera dal driver, quindi il pregresso va chiuso esplicitamente); debiti
previdenziali e altri debiti solo se c'è massa oltre 12 mesi nel bilancio base; i debiti tributari
rateizzati (decisione del proprietario del 15/09: lasciano il vecchio passo «Imposte») hanno una
riga quando il debito tributario oltre l'esercizio dell'anno base è positivo, o quando un piano
tributario è già salvato. Il vecchio componente `PregressoTable` e il modulo
`lib/budget-pregresso-tabella.ts` — con `cellPlaceholder` e la sua regola «cella vuota = nessun
piano» — sono spariti insieme alla card unica del vecchio passo 7: ogni riga oggi porta il proprio
importo per anno in una tabella normale, e uno stato («chiuso», «resta aperto», «nessun movimento
nel piano», «oltre il saldo») che `OLTRE_STATI` rende come chip.

**Il taglio all'orizzonte resta.** Un piano più lungo dell'orizzonte di piano (scritto scorciando
gli anni dopo aver toccato un anno lontano, o idratato da ipotesi salvate con un bulk che ha
persistito un piano bloccato — il bulk salva anche a generazione fallita) non ha colonne per i
suoi anni in eccesso: `trimPregressoToHorizon`, richiamata da `withPregressoTrimmedToHorizon` sul
piano vivo del primo anno (`lib/budget-horizon.ts`), lo accorcia alla lunghezza dell'orizzonte sia
al cambio d'orizzonte sia a ogni idratazione di righe salvate — stessa funzione nei due punti,
così non possono divergere su come si taglia un piano. Gli importi tagliati non spariscono:
diventano residuo oltre l'orizzonte, perché `residualAfter` somma solo gli anni ancora presenti
nell'array. Questo meccanismo non è mai stato dentro `PregressoTable`: sopravvive tale e quale al
nuovo passo 5.

**Gli avvisi dello scoperto, a due livelli.** La colonna dell'anteprima del passo 6 «Patrimoniale
piano» legge `scopertoAvvisi` (`lib/budget-preview-rows.ts`) e mostra, quando ricorrono: un avviso
**ambra**, mite, quando il piano assorbe cassa anche restando positiva (`cassa_assorbita > 0` in
almeno un anno — arriva PRIMA che diventi scoperto, non dopo); un avviso **rosso**, forte, quando
il piano genera davvero scoperto (`scoperto_generato > 0`, col fabbisogno di picco e l'anno in cui
cade). Un terzo avviso, ambra come il primo, dichiara quando la cassa chiude sotto il minimo del
cash sweep perché lo scoperto si rimborsa per primo anche lì (`cassa_sotto_minimo > 0`; il motore
lo calcola solo in un anno con scoperto aperto o chiuso, quindi mai nel regime esplicito dei fidi
separati, dove lo scoperto non nasce) — la conferma opposta, «la cassa resta positiva in tutti gli
anni», compare solo senza errore, con anni prodotti, senza alcuno scoperto e senza alcun tiraggio
sui fidi (`confermaCassaPositiva`). Nel regime esplicito l'avviso rosso tace anche quando il motore
dichiara un fabbisogno di picco: lì il picco è quanto i fidi superano l'importo di partenza, e lo
dicono gli avvisi dei fidi.
Con i fidi separati al passo 5 questi tre avvisi non bastano più da soli: `avvisiFidi`
(`lib/budget-piano-step.ts`) legge `details['avviso_fidi']` e mostra, anno per anno, quando il
piano ha tirato sui fidi oltre l'importo di partenza — un avviso che non ferma mai il piano, a
differenza dello scoperto spento di default fuori da quel regime.

**`sp17e_growth_pct` è visibile per anno, non per scenario.** Dentro l'accordion «Posizione
tributaria manuale» del passo 7, la riga «Debiti tributari oltre %» compare solo quando almeno un
anno del piano usa la via manuale (`sp16e_growth_pct` valorizzato su quella
riga), e su un piano **misto** — alcuni anni manuali, altri no — le celle degli anni automatici
restano inerti con un titolo che lo spiega (`SP17E_NOTA_ANNO_AUTOMATICO`), invece di applicarsi a
un anno che il motore governa altrove. Quando nessun anno è manuale la riga sparisce del tutto
invece di restare a schermo spenta (`SP17E_NOTA_AUTOMATICA`, `lib/budget-imposte-step.ts`). La via
manuale resta un'alternativa al piano del passo 5 (saldo, rateizzato, acconti), non un suo
complemento: quando è attiva il motore ignora quel piano e lo dichiara.

**La casella «Acconti versati nell'anno» è in euro, e zero non vuol dire zero.** È lo stesso campo
`tax_advances_paid` di sempre, per anno; il motore lo legge come acconto esplicito **solo se
maggiore di zero** — zero è il valore con cui la colonna dice «non compilata», non «zero acconti»,
e in quel caso ricade sulla percentuale della card («Acconto sull'imposta dell'anno prima»,
default 100%, al passo 7). Chi vuole davvero versare zero acconti deve impostare quella
percentuale a zero, non svuotare la casella in euro (`ACCONTO_CHIOSA`,
`lib/budget-imposte-step.ts` — lo stesso comportamento del kernel,
`calculations/projection_common.py:346-350`).

`primaryLabel` rende «Salva e calcola previsionale» solo sul passo 7 («Avanti» altrove); gli
altri sei passi avanzano senza toccare il server. `stepForErrorMessage` rimanda al passo
«Patrimoniale pregresso» ogni messaggio del motore che lo nomina (i saldi scadenziabili col
pregresso, fidi compresi); al passo «Patrimoniale piano» un fabbisogno finanziario scoperto, un
tetto dello scoperto superato o una liquidazione TFR oltre il fondo; al passo «Imposte» il resto
— che è anche il ripiego di default. Il progresso persiste per scenario in `localStorage`
(`stepStorageKey`).

**`DEAD_FIELDS`** comprende `investments`, `receivables_short_growth_pct`,
`payables_short_growth_pct`, `interest_rate_receivables`, `interest_rate_payables`,
`bank_lines_rule`, `sp06f_growth_pct` e `working_capital_mode`: **nessun passo le mostra**.
Per le prime cinque colonne legacy, «morte» vuol dire due cose diverse:

- il giro del salvataggio le divide in due: `investments`,
  `receivables_short_growth_pct` e `payables_short_growth_pct` sono fra le chiavi che
  `hydrateAssumptions` (`lib/budget-horizon.ts`) legge dallo scenario salvato e rispedisce al
  bulk; `interest_rate_receivables` e `interest_rate_payables` **non ci sono** — esistono nel
  tipo, ma non passano da `hydrateAssumptions` e non fanno neppure il giro;
- il motore le legge o no: `investments` **lo legge ancora**. `ForecastEngine._get_total_investments`
  lo usa come totale legacy quando né `tangible_investments` né `intangible_investments` sono
  valorizzati, e `_get_split_investments` **alza `ValueError`** se è valorizzato senza split
  («Investments must be split into intangible_investments and tangible_investments») — cioè un
  valore non nullo in quella colonna non è inerte, ferma la generazione. Le altre quattro il
  motore non le legge davvero: non compaiono in `calculations/`.

`bank_lines_rule` viene normalizzato a `costante` dal servizio di salvataggio;
`working_capital_mode` appartiene al percorso infrannuale. La percentuale
`sp06f_growth_pct` può ancora arrivare da uno scenario precedente, ma il motore budget
la ignora: le imposte anticipate restano costanti salvo un override SP esplicito.

Il componente del passo 3 «Costi» (`components/budget/wizard/steps/StepCosti.tsx`) applica
l'invariante di CLAUDE.md sulla quota fissa: lo slider chiama `p.updateAll(field, v)` e scrive lo
stesso valore su **tutti** gli anni di piano. Non c'è più, in tabella, una riga «quota fissa» per
anno che corregga un singolo anno da sola — il modello resta per anno, ma l'unico modo di
scriverlo dall'interfaccia è lo slider: uno scenario con quote diverse fra anni (un'ipotesi
salvata prima di questo giro, o scritta da un'altra via) mostra l'avviso *«Valori diversi per
anno: muovendo lo slider — o digitando nella casella qui accanto — li allinei tutti a quello che
imposti»* — non un blocco, perché il componente non sa quale dei valori discordi sia quello
«giusto», e l'allineamento avviene solo al primo tocco.
