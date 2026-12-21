# 06 — Persistenza, round-trip e tracciabilità

> Torna all'[indice](REGOLE-IMPORT-00-INDICE.md).
> Motori: `importers/pdf_importer.py`, `database/models.py`.

## 1. Il round-trip lossless non è una promessa, è una proprietà strutturale

Il registro dei campi da salvare **non è scritto a mano**: è derivato dalle colonne del modello
dati stesso. Ogni colonna che inizia per `sp` finisce nello Stato Patrimoniale, ogni colonna che
inizia per `ce` nel Conto Economico.

La conseguenza è la ragione per cui la regola esiste:

> Un nuovo campo IV-CEE aggiunto al modello viene persistito **automaticamente**. Il registro
> non può divergere dallo schema, perché *è* lo schema.

Il costruttore precedente, scritto a mano, **perdeva silenziosamente intere famiglie di
dettaglio** — crediti verso soci, immateriali, materiali, rimanenze, fondi rischi. È il motivo
per cui i 23 esercizi nei database batch storici risultano tutti `review_required`: non per un
problema di quadratura, ma perché i dettagli erano stati persi all'epoca (`sp03` in 23 casi su
23, le riserve in 20, il personale in 18). Quei record **non sono stati riscritti
automaticamente**: una migrazione automatica inventerebbe proprio i dettagli che tutta questa
architettura vieta di inventare.

Ogni campo assente nell'estrazione vale **zero**, mai `NULL`.

### Il ponte di nomenclatura
I parser di route C usano chiavi corte (`sp03`), il database nomi pieni
(`sp03_immob_materiali`). La traduzione è esplicita, e le chiavi non mappate — i totali, i
metadati diagnostici con l'underscore iniziale — vengono **scartate**. Per questo `_plug_residual`
e simili non finiscono mai in una colonna.

## 2. I campi e la loro origine

Tutti gli importi sono `Numeric(15,2)`, default zero, non nullable (massimo circa ±10.000
miliardi).

### Attivo

| Campo | Voce | Note sull'origine |
|---|---|---|
| `sp01` | A) crediti verso soci | — |
| `sp02` / `sp03` | B.I / B.II immobilizzazioni | in route C sono il **netto** dopo il netting dei fondi |
| `sp04` | B.III finanziarie | i crediti immobilizzati **non** vanno nei crediti circolanti |
| `sp05` | C.I rimanenze | — |
| `sp06` / `sp07` | C.II crediti entro / oltre | — |
| `sp08` | C.III attività finanziarie | — |
| `sp09` | C.IV disponibilità liquide | — |
| `sp10` | D) ratei e risconti | — |

### Passivo e patrimonio netto

| Campo | Voce | Note |
|---|---|---|
| `sp11` | A.I capitale | — |
| `sp12` | riserve | **somma algebrica** dei dettagli: recupera le riserve **negative** (A.VIII utili portati a nuovo), che altrimenti gonfiano il patrimonio e si mascherano in cassa |
| `sp13` | A.IX risultato | **ancora autoritativa**: il CE viene confrontato con questo |
| `sp14` | B) fondi rischi | — |
| `sp15` | C) TFR | disambiguato dalla riga di CE "trattamento di fine rapporto" |
| `sp16` / `sp17` | D) debiti entro / oltre | **aggregati derivati**, riallineati ai dettagli in route A/B |
| `sp18` | E) ratei e risconti | — |

Le sotto-voci dei debiti tipizzano banche, altri finanziatori, obbligazioni, fornitori,
tributari, previdenza, altri.

### Conto economico
`ce01`–`ce20` secondo l'art. 2425. Da tenere presenti:

- `ce03a` (A.4 incrementi per lavori interni) e `ce11b` (B.13 altri accantonamenti) sono campi
  distinti dai rispettivi aggregati, e **non c'è deduplica automatica fra loro** (vedi pagina 04 §3);
- `ce04` (altri ricavi) e `ce12` (oneri diversi) sono le voci che *storicamente* venivano usate
  per allineare il CE allo SP — **non più**: l'allineamento è ora diagnostico;
- `ce20` (imposte): **le imposte estratte non vengono mai sovrascritte** per forzare un
  cross-check;
- `ce10` (variazione rimanenze materie): **il segno non viene mai capovolto** per forzare
  l'accordo.

### Metadati dell'anno

| Campo | Significato |
|---|---|
| `period_months` | `NULL` o `12` = anno pieno; `1`–`11` = infrannuale |
| `validation_status` | `verified` / `review_required` / `legacy` / `draft` |
| `validation_report` | JSON immutabile dei controlli contabili, più le chiavi di provenienza (sotto) |
| `source_sha256` | **SHA-256 dei byte del file** |
| `parser_version` | `semantic-v3-2026-07-20` (PDF), `xbrl-context-period-v3` (XBRL), con i suffissi di provenienza (sotto) |
| `forecastable` | `semantic_valid` **e** il verdetto sui conti critici — vedi pagina 04 §9/§9-bis |
| `original_bs_snapshot` / `original_is_snapshot` / `rettifiche_log` | stato pre-rettifiche e giornale (massimo 30 voci) |

Nel report di validazione ogni importo è serializzato **come stringa**: nessuna perdita di
precisione passando da decimale a virgola mobile.

### La durata dell'anno precedente (dal 2026-11-04)

La colonna di confronto di un infrannuale può essere lo stesso periodo dell'anno prima (giugno su
giugno) o l'anno prima intero. Se un semestre si salva come anno intero diventa un anno base falso, e
sostituisce l'anno intero già importato: le macro-voci quadrano e nessun controllo se ne accorge.
Per questo l'anno precedente estratto dallo stesso PDF si salva con la durata **stampata**
(`importers/pdf_importer.py`, blocco dell'anno precedente):

- se ha adottato il percorso del lettore, decide la colonna del lettore (`mesi_precedente`, vedi
  pagina 02 §11, punto 7), anche a periodo pieno;
- altrimenti, solo quando l'import è infrannuale (`period_months` passato), decide
  `importers/durata_comparato.mesi_del_comparato`: le date di fine mese dell'anno prima stampate nelle
  prime tre pagine. Una sola data di chiusura decide: il 31/12 vale anno intero, il 30/06 vale 6 mesi.
  Due chiusure diverse, o nessuna, lasciano la durata ignota.

Un precedente parziale si salva con `period_months` = mesi, **accanto** all'anno intero e senza
toccarlo, con l'avviso `ANNO PRECEDENTE PARZIALE`. A durata ignota la colonna si salva come anno
intero (`ANNO PRECEDENTE COME ANNO INTERO`), ma **non sostituisce** un anno intero già presente:
resta quello, con l'avviso `ANNO PRECEDENTE NON SOSTITUITO`. Il record esistente si cerca sulla stessa
durata (`period_months` = mesi, oppure `NULL`/`12`), come vuole la regola di `CLAUDE.md` su
`period_months`. `result["prior_period_months"]` riporta la durata salvata.

### Quando l'anno precedente sostituisce quello già salvato (dal 2026-12-21)

Un import che legge anche la colonna di confronto trova spesso l'anno precedente già nel DB (un
import di prima, o lo stesso PDF ricaricato). Lo sostituisce (`_should_import_prior`,
`importers/import_pdf/verdetti.py`):

- **sempre**, se la nuova lettura quadra e non chiede revisione;
- se la nuova lettura non quadra, **solo** quando il record salvato è a sua volta da rivedere
  (`validation_status` `unbalanced` o `review_required`) e l'utente non vi ha registrato rettifiche:
  le conferme non contano, ogni altra voce del giornale sì, quadratura iniziale compresa; un giornale
  illeggibile vale come rettifiche presenti (`_prior_esistente_sostituibile`). L'avviso è
  `ANNO PRECEDENTE SOSTITUITO`.

Altrimenti resta il record di prima. Un anno `verified`, `legacy`, `draft` o promosso non lo
sostituisce mai una lettura che non quadra. Il caso che ha portato la seconda regola è SUP-18 (#68):
ricaricando il PDF dopo la correzione dell'estrattore il 2025 si rinfrescava e il 2024 no, perché il
record letto prima della correzione era da rivedere quanto la lettura nuova, e vinceva sempre il
vecchio.

### La provenienza si legge a posteriori

Un import non ordinario resta riconoscibile **dopo**, senza rieseguirlo, da due posti:

| Percorso | Nel `validation_report` | Sul `parser_version` |
|---|---|---|
| Conti critici (sempre) | `critical_accounts` — i tre verdetti e le loro motivazioni (pagina 04 §9-bis) | — |
| OCR MinerU | `ocr` — engine, versione, pagine, tabelle, `accounting_method`, `source_detail_fields`, `detail_level` | suffisso `+mineru-<ver>` |
| Riscatto vision (pagina 02 §4-bis) | `vision_rescue` — engine, sezioni accettate, sezioni tentate, e **il motivo del cancello per ogni sezione**, accettata o scartata | suffisso `+vision-<sezioni>` |

La ridondanza è voluta e asimmetrica: il `parser_version` è troncato a 50 caratteri e non può
portare i motivi, e una sezione **scartata** non lascia traccia nel suffisso. Per sapere *perché*
un riscatto non è stato tenuto si guarda il report, mai il suffisso.

**Una rettifica non cancella la provenienza** (dal 2026-12-21). `PUT /adjustments` riscrive i
controlli contabili del `validation_report`, ma le chiavi che dicono come l'anno è stato letto
(`import_snello`, `lettore`, `ocr`, `vision_rescue`, i fornitori del modello e le altre di
`_PROVENIENZA_IMPORT` in `backend/app/api/v1/financial_years.py`) restano tali e quali, senza
riportarne gli avvisi. Prima la prima conferma le cancellava: dopo le Rettifiche non si sapeva più
come l'anno era stato letto, controllo delle rimanenze stampate compreso (SUP-18).

## 3. Hash e versione: provenienza, non cache

Questo è il punto più frainteso dell'intero sottosistema, quindi vale enunciarlo chiaramente:

> **Non esiste alcuna cache di estrazione.** La coppia (hash del file, versione del parser) è
> **provenienza**, non memoization. L'import **non interroga mai** l'hash prima di estrarre.

Ricaricare lo stesso identico file **riesegue tutte le chiamate LLM** e riscrive il record. Le due
colonne servono a rispondere *a posteriori* a due domande:

- da quale file esatto vengono questi numeri?
- quale versione del parser li ha prodotti, e quindi quali righe vanno rivalidate quando la
  versione cambia?

L'anno corrente e l'anno precedente estratti dallo stesso PDF **condividono lo stesso hash**: è
l'impronta del documento sorgente, non della riga.

Il default `legacy` su `validation_status` chiude il cerchio: le righe scritte prima del
versionamento non sono dichiarate valide d'ufficio.

## 4. La cancellazione è omogenea

Un import **non** cancella "l'anno". Cancella solo i record **dello stesso tipo di periodo**:

- un import parziale rimuove solo i parziali;
- un import annuale rimuove solo gli annuali.

Parziale e annuale dello stesso anno **coesistono**, ed è voluto: un 5 mesi e il consuntivo dello
stesso esercizio sono due fatti diversi, entrambi legittimi.

## 5. Atomicità

Qualsiasi eccezione lungo la pipeline provoca il rollback completo della sessione. **Non
esistono scritture parziali.**

L'XBRL ha in più un blocco **atomico sulla quadratura**: se non quadra, rollback e HTTP 422 —
non arriva nemmeno al database. Il PDF invece salva anche un record `review_required`, perché un
bilancio di verifica leggibile ma incompleto ha comunque valore: l'utente lo corregge in
Rettifiche. La differenza è deliberata.

## 6. L'esito dell'import

Riporta il metodo di estrazione effettivamente usato — sorgente IV-CEE deterministica,
situazione contabile deterministica, CoGe-LLM, o LLM IV-CEE — la versione del parser, i warning
e un punteggio di confidenza derivato dalla confidence del router (alta 0,95 / media 0,70 / bassa
0,40).

Quel punteggio è **informativo**: nessuna decisione dipende da esso.

## 7. La baseline di regressione dell'import

`tests/fixtures/import_baseline.json` è il registro **versionato** di ciò a cui ogni file del
corpus importa: un record per file, indicizzato dall'**hash del contenuto**. Serve a rispondere
con una misura, non con un'opinione, alla sola domanda che conta dopo una modifica
all'estrazione: *ha spostato qualcosa?*

| Pezzo | Ruolo |
|---|---|
| `tests/_import_probe.py` | esegue **fedelmente il percorso di produzione** e ne registra il risultato completo |
| `scripts/refresh_import_baseline.py` | rigenera il fixture |
| `tests/test_import_baseline.py` | verifica campo per campo |

Ogni voce dichiara la propria natura: i valori sono `verified` (confrontati col documento) oppure
soltanto `observed` (registrati così com'erano). La distinzione va rispettata — un `observed` è una
fotografia del comportamento, non una prova che quel numero sia giusto.

È **questa**, e non una singola esecuzione dell'harness (pagina 03 §9), la fonte da guardare per un
prima/dopo: l'harness misura la quadratura dell'estrazione, la baseline misura i valori persistiti.
