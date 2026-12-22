# Retrospettiva: 14 novembre-22 dicembre 2026, il collaudo dell'import sui PDF di dicembre

Sesta puntata, dopo quella del [13 novembre](2026-11-13-importatore-generico.md). La richiesta del
proprietario: *«fai merge e push poi aggiorna artifact con /retrospettiva»*, alla fine del collaudo sui 133
PDF caricati dagli utenti a dicembre. La domanda a cui rispondo: il collaudo ha reso l'import migliore, di
quanto, e che cosa non ha visto.

- **Periodo git:** dal `2026-11-14 00:00` al `2026-12-23` escluso, tutti i ref. **Misura del 22/12/2026,
  dalle 20:26 (ora del PC), `main` = `f171e25`.**
- **Area:** l'importatore PDF. Il resto del repo entra solo nei conteggi.
- **Strumenti:** lo skill `/retrospettiva` (`misure.py`, `serie_punteggio.py`, driver offline della copertura,
  `analisi_sessioni.py`) e tre script di questa puntata: `confronto.py`, `verita_offline.py`, `verita_giri.py`. Output grezzi in
  `budget-corpus/superpowers/retrospettiva/2026-12-22/`, fuori da git.
- **Fonti:** i giri in `budget-corpus/corpus/2026-12-produzione/esiti/`, i giri di punteggio, git, le sessioni,
  la pagina «Collaudo import di dicembre» (artifact privato del proprietario).
- **Nessun documento è stato mandato a un servizio** per questa retrospettiva: i giri su gx10 erano già fatti,
  la copertura gira con la rete bloccata.

**Come leggere i numeri.** Ogni cifra è **misurata** oppure **inferita**, e lo dice. «Verificato» vuol dire che
il foglio quadra e coincide coi totali stampati: **non** vuol dire che ogni conto sta nella voce giusta. Le
percentuali contro le verità sono «esatte entro 1 €». I file si citano per id, senza importi.

---

## 0. Le tre risposte, in cima

**1) L'import è migliorato? Sì, sugli esiti. Sulla correttezza delle voci la prova è parziale.** Sui 133 PDF i
verificati passano da 79 a 113, gli sbilanciati da 31 a 10, i rifiutati da 20 a 7, e i 7 rimasti sono
rifiuti giusti. Dei 20 file che la produzione aveva respinto, 13 ora si importano. Su tutto il corpus i lettori senza
modello leggono 292 PDF su 442, contro 258 il 13/11. Contro le verità ho potuto misurare solo 46 documenti
letti senza modello: 15 migliorano, nessuno peggiora. L'ultimo giro completo con un punteggio contro le verità è **del 20/11**, 43 commit
sull'import fa, e dei 133 file di dicembre **uno solo** ha una verità (§2.3, §2.4).

**2) I tre problemi tornati di più.** (a) **Gli errori che quadrano**: almeno 15 dei 106 verificati di giro4
avevano un conto nella voce sbagliata, e li ha trovati il confronto delle voci, non un controllo (§3.1). (b)
**Il modello che cambia risposta**: con le stesse domande alcuni conti cambiano voce da un giro all'altro. Il
tetto chiesto a novembre non c'è (§3.2). (c) **Una regressione entrata in main senza che nessuno la
nominasse**: 1421, letto a regole a novembre, non lo è più da `c40ddfc` (22/12). È lo stesso caso di 1405, e la
raccomandazione che l'avrebbe fermata non è stata applicata (§3.3).

**3) Che cosa cambierebbe il ritmo** (§6): far girare il driver offline prima di ogni merge, rifare il punteggio
sugli 86 col codice di oggi, misurare l'instabilità con tre giri e metterle un tetto.

---

## 1. La linea del tempo

| quando | che cosa | prove |
|---|---|---|
| 14-17/11 | **Zero commit** | `git log --all` |
| 18/11 | 1405 torna letto a regole (la regressione di novembre) | `2ac54ea`, merge `0951351` |
| 19/11 | Settimane 46-47 degli utenti: rifiuti col motivo, sbilancio oltre metà rifiutato, SAL fra i ricavi | merge `28b7691`, `80378b8`, `d9c49c0` |
| 20/11 | Giro su 284 PDF × 3; il giornale delle rettifiche a 30 voci; riallineamento della documentazione | giro `corpus-89dba8d`, `ee68348` |
| 21-23/11 | Rifiuti sul segno e sui movimenti senza saldo; 102 PDF degli utenti delle settimane 46-48 | `3bd5be4`, `3ac1f44`, giro `utenti-wk46-48-12f0455` |
| 24-25/11 | I tre file grandi dell'import divisi in pacchetti; via la pagina Indici; guida aggiornata | `651017c`, `f2e301d`, `9d222f8`, `9feb3a3` |
| 26/11-9/12 | **Zero commit** | `git log --all` |
| 10-21/12 | Segnalazioni degli utenti: crescite senza tetto, pareggio del dossier, previsionale superato, rimanenze, ricarica del bilancio | `85a2261`, `3c79969`, `640980d`, `4428cf1`, `b20245c` |
| 21/12 21:36 | **giro1**: 133 PDF di dicembre sulla rotta reale | `esiti/giro1` |
| 22/12 01:16-03:50 | Primo lotto (6 commit), **giro2** | `594890b`…`a553a08` |
| 22/12 04:03-06:20 | Secondo lotto (4 commit), **giro3** | `37559c1`…`c40ddfc` |
| 22/12 06:26-09:27 | Otto decisioni del proprietario, lotti E e F, **giro4**, merge | `cd2ad90`, `1b023af`, merge `07e31b2` |
| 22/12 14:48-15:57 | I sospesi, tre prove parziali | `51959cd`…`8ba6813` |
| 22/12 16:21-18:21 | **giro5** completo; due errori trovati e corretti; 20 file riprovati | `67fb49a`, `esiti/giro5`, `esiti/giro5g` |
| 22/12 20:26 | Merge e push | `f171e25` |

Dal primo giro all'ultima riprova passano 20 ore e 45 minuti. **Misurato.**

---

## 2. I numeri

### 2.1 Churn per area

`misure.py --da 2026-11-14 --a 2026-12-23`, senza spazi (`-w`).

| area | +righe | −righe | commit |
|---|---|---|---|
| `importers/` (fuori dal lettore) | 18.472 | 15.291 | 49 |
| `tests/` (fuori da `tests/corpus/`) | 5.297 | 141 | 72 |
| `frontend/` | 3.478 | 4.698 | 12 |
| `docs/` | 2.404 | 529 | 59 |
| `importers/lettore/` | 1.780 | 212 | 34 |
| `tests/corpus/` | 871 | 10 | 3 |
| `backend/app/` | 226 | 50 | 11 |
| `CLAUDE.md` | 84 | 29 | 16 |
| **tutto il repo** | **32.653** | **20.969** | **107** |

Il grosso di `importers/` è la divisione in pacchetti del 24/11, non codice nuovo (**inferito** dai soggetti dei
quattro commit di refactor). Il collaudo di dicembre, da solo (`5c964cd..f171e25`), è 26 commit: +3.669/−332 in
`importers/` e +3.277/−61 nei test. Vivo su `main` il 98,6% delle righe aggiunte.

### 2.2 I file più riscritti

| file | commit | righe (+/−) |
|---|---|---|
| `docs/import/REGOLE-IMPORT-02-ESTRAZIONE.md` | 28 | +610/−71 |
| `importers/pdf_importer.py` | 16 | +711/−1.820 |
| `CLAUDE.md` | 16 | +84/−29 |
| `importers/import_snello/conti.py` | 11 | +334/−55 |
| `importers/import_pdf/verdetti.py`, `importers/lettore/foglie.py`, `importers/lettore/classifica.py` | 10 ciascuno | +971/−24, +371/−19, +131/−14 |

### 2.3 Gli esiti sui 133 PDF di dicembre

Rotta reale `POST /import/pdf`, un giro per file. Dove un file ha due anni vale il peggiore.

| giro | verificati | da rivedere | sbilanciati | rifiutati | meglio / peggio del giro prima | letti da Qwen | secondi mediani |
|---|---|---|---|---|---|---|---|
| giro1 | 79 | 3 | 31 | 20 | — | 36 | 42,5 |
| giro2 | 88 | 5 | 27 | 13 | 18 / **3** | 31 | 39 |
| giro3 | 96 | 3 | 21 | 13 | 9 / **1** | 24 | 39 |
| giro4 | 106 | 2 | 17 | 8 | 13 / 0 | 23 | 38 |
| **giro5** | **113** | **3** | **10** | **7** | 10 / 0 | **14** | **36** |

- **Rispetto alla produzione:** dei 20 file respinti a dicembre, 13 ora si importano e 7 restano rifiutati; dei
  112 importati allora, tutti si importano ancora. Uno era in sospeso.
- **Mai verificati in cinque giri:** 20 file. 7 sono rifiuti giudicati giusti nel collaudo (solo CE, scansioni illeggibili,
  un riepilogo, un PDF vuoto), 3 sono arrivati a «da rivedere», 10 restano sbilanciati: 8 per come è fatto il
  documento, 2 da studiare (90ab, c296).
- **Il giro5 è sul codice `8ba6813`.** Con l'ultimo commit (`67fb49a`) sono stati riprovati 20 file, e nessun
  esito cambia. **Misurato.**

### 2.4 La correttezza contro le verità

**L'ultimo punteggio sul percorso intero è del 20/11** (`corpus-89dba8d`, tre ripetizioni). Dopo quel codice sono
entrati in `main` 43 commit che toccano `importers/`, compreso tutto il collaudo: dopo ci sono solo prove
su singoli documenti, nessun giro completo col punteggio. Il giro dedicato agli 86 documenti è fermo all'11/11 (`fase5-ee2a506`).

| documenti | giro | macro | KPI | instabili |
|---|---|---|---|---|
| tutti (75) | 18/11 | 81,5% | 82,7% | 15 |
| tutti (75) | 20/11 | 82,1% | 83,7% | 18 |
| conti/colonne (6) | 18/11 | 60,0% | 62,8% | 1 |
| conti/colonne (6) | 20/11 | 59,9% | 61,9% | 2 |
| contrapposte (22) | 18/11 | 73,7% | 79,8% | 7 |
| contrapposte (22) | 20/11 | 72,7% | 78,8% | 8 |

Le verità non sono state toccate dopo l'11/11, quindi i due giri si confrontano. **Misurato.**

Quello che si può misurare senza rete sono i documenti con verità letti dai lettori a regole (`verita_offline.py`):

| documenti | punto | macro | KPI | altri dettagli |
|---|---|---|---|---|
| gli stessi 46 | `352620f` (13/11) | 80,9% | 71,8% | 65,8% |
| gli stessi 46 | `07e31b2` (dopo giro4) | **82,4%** | 71,8% | **66,8%** |
| gli stessi 46 | `f171e25` (oggi) | 82,4% | 71,8% | 66,8% |
| 4 letti a regole solo dopo | `f171e25` | 61,4% | 63,6% | 53,3% |

15 documenti su 46 guadagnano campi giusti e **nessuno ne perde**. Quasi tutto il guadagno sono le imposte
anticipate portate oltre i 12 mesi (**inferito** dai campi). I sospesi del 22/12 pomeriggio non muovono questi
46. Il livello assoluto non è quello di produzione: il driver si ferma prima della ripartizione finale dei
dettagli, quindi conta solo la differenza fra le righe. **Misurato.**

### 2.5 La copertura dei lettori a regole

Stesso metodo di ottobre e novembre. Il corpus è cresciuto a **442 PDF distinti** coi lotti degli utenti e
dicembre.

| insieme | `352620f` (13/11) | `07e31b2` (dopo giro4) | `f171e25` (oggi) |
|---|---|---|---|
| corpus di novembre (210 ancora presenti) | 155 | 160 | 160 |
| lotti degli utenti, settimane 46-48 (99) | 45 | 47 | 47 |
| dicembre (133) | 58 | 78 | **85** |
| **totale (442)** | **258** | **285** | **292** |

35 guadagnati, **1 perso** (1421, §3.3). 0 chiamate di rete, 0 crash. Il valore del 13/11 torna identico a quello
scritto nella puntata precedente (155). **Misurato.**

### 2.6 Dove siamo rispetto all'obiettivo

L'obiettivo: ogni bilancio caricato da un utente si importa giusto, oppure si rifiuta col motivo.

| pezzo | stato misurato oggi | prova |
|---|---|---|
| I rifiuti sono giusti | **sì** sui 133: 7 su 7 | §2.3 |
| Il foglio quadra coi totali stampati | 113 su 133 verificati, 3 da rivedere | §2.3 |
| Si legge senza modello | 85 su 133 a dicembre, 292 su 442 nel corpus | §2.5 |
| Ogni conto è nella voce giusta | **non misurato** su dicembre: 1 verità su 133 | §2.4 |
| Lo stesso file dà sempre lo stesso risultato | **no** | §3.2 |

### 2.7 I contatori della rilavorazione

| cosa | 14/11-22/12 | 19/10-13/11 |
|---|---|---|
| commit non-merge (tutti i ref) | **107** | 221 |
| merge | 34 | 29 |
| commit `fix*` | **68 (64%)** | 106 (48%) |
| commit con parole di ritorno nel soggetto | 12 | 15 |
| revert veri | **0** | 3 |
| coppie di commit sullo stesso file entro 3 giorni (≥20 righe) | 76 | 225 |
| commit ≥50 righe la cui totalità è morta su main | 0 | 0 |
| commit del periodo non raggiungibili da main | 0 | 0 |
| commit con «decisione del proprietario» nel messaggio | 10 | 14 |
| flip dei fine-riga | 1 (`cd8b34e`, `imports.py` da CRLF a LF) | 0 |
| righe morte entro 7 giorni | 14,7% | 9,8% |

La quota di `fix` sale perché il periodo è un collaudo, non lo sviluppo di un pacchetto nuovo (**inferito**).

### 2.8 Le sessioni e il costo

4 sessioni, 22 subagenti con trascrizione, **420,65 USD** di `cost-state`. La sessione `346f476b` (23/11-22/12, 22
ore attive, 382,37 USD) contiene i giri 1-4, ma anche il lavoro di novembre e le segnalazioni: la parte del solo
collaudo non si separa. La sessione dei sospesi (`7b619b24`, 3h18m attive) non ha ancora un `cost-state` e **non
è contata**. I cinque giri completi sono costati 9 ore e 33 minuti di elaborazione dei file. **Misurato.**

---

## 3. Le cause, con esempi verificati

### 3.1 Gli errori che quadrano

Un conto nella voce sbagliata lascia identici attivo, passivo e risultato, quindi il file esce «verificato». In
giro4 almeno 15 verificati su 106 erano in questo stato: 13 con le spese bancarie negli oneri finanziari benché
stampate fra i servizi, 0160 con gli effetti all'incasso nella cassa, 25f6 con gli acconti dei clienti fra i
fornitori. 0696 era verificato in giro3 con un fondo ammortamento nel capitale. 0d16 era verificato in giro2 e
giro3 con i debiti finanziari negativi, e se n'è accorto solo il confronto delle voci di giro5.

Tutti sono stati trovati **confrontando le voci fra due giri** o contandole contro una regola, mai da un controllo
del programma. Il collaudo ha aggiunto un solo controllo di questo tipo, sui fondi finiti nel passivo.
**Misurato** il conteggio; «almeno», perché si contano solo gli errori trovati.

### 3.2 Il modello che cambia risposta

- **Una regola scritta solo nelle istruzioni non è una regola applicata.** Quella sulle spese bancarie c'era
  dall'11/11, e in 15 file su 133 il modello non la seguiva. Ora la applica il codice, e su tutti e 15 il conto
  torna.
- **Con le stesse domande la risposta cambia.** Le domande mandate al modello sono state confrontate parola per
  parola fra il codice di giro4 e quello dei sospesi su 12 file: identiche. Eppure c549 ha l'unico ricavo negli altri ricavi in
  cinque giri su sette, e 0d16 ha un finanziamento ora fra i debiti finanziari, ora fra gli altri debiti: la PFN
  cambia.
- **Quanto pesa.** Dei 43 file riprovati il 22/12, 17 hanno in giro5 qualche voce diversa dall'ultima prova (il
  codice fra le due prove non è sempre lo stesso, quindi è un tetto, non una misura pura). Nei giri a tre
  ripetizioni sul corpus gli instabili erano 21 su 211 il 10/11, 25 su 211 il 18/11 e 52 su 284 il 20/11.
- **Un errore di lettura mio.** Avevo attribuito due voci cambiate a due frasi aggiunte alle istruzioni; il
  confronto delle domande ha smentito la causa per c549. La pagina del collaudo attribuiva allo stesso modo le
  differenze di giro4, ed è stata corretta. Un confronto fra due giri singoli non prova una causa.

### 3.3 La regressione di 1421

Il driver offline dà 1421 «letto a regole» su `352620f` e su ogni commit fino a `d053af3`; da **`c40ddfc`** («lo
schema di legge generico legge cinque layout in più», 22/12) il lettore risponde `non_applicabile`. Il motivo: la
riserva «VII - Riserva per operazioni di copertura…» prende un percorso senza la lettera del patrimonio netto e
non si colloca più. Il collaudo non poteva vederlo, perché provava solo i 133 file di dicembre, e 1421 non è nel
campione. Come lo legga oggi il percorso intero non è misurato. **Misurato** (Appendice A).

È la terza puntata di fila con lo stesso guasto: 1337 a ottobre, 1405 a novembre, 1421 a dicembre.

### 3.4 La rilavorazione dentro il collaudo

| che cosa | introdotto | corretto | come si è visto |
|---|---|---|---|
| 3 file peggiorati in giro2 (29590, 845c, de1f) | primo lotto | secondo lotto e `3abf51d` | esiti di giro2 |
| 5d76 da verificato a da rivedere in giro3 | secondo lotto | `3abf51d` | esiti di giro3 |
| Due frasi nelle istruzioni al modello | `51959cd` | tolte in `3762372`, 43 minuti dopo | prova parziale |
| Debito «oltre il b.t.» di 90ab mandato a breve | `6b8adc9` | `67fb49a`, 3 ore dopo | voci di giro5 |
| 1421 non più letto a regole | `c40ddfc` | **aperto** | questa retrospettiva |

Quattro casi su cinque si sono chiusi in giornata, prima del merge o del push. **Misurato.**

### 3.5 Le decisioni del proprietario

Le otto decisioni del 22/12 sono arrivate **dopo giro3 e prima del codice** dei lotti E e F: è l'ordine giusto, e
giro4 non ha peggiorato nessun file. La nona, sulle spese bancarie, ha confermato una regola che c'era già: il
difetto era nell'applicazione.

---

## 4. Le sei raccomandazioni del 13/11: applicate? (con la prova)

| # | Raccomandazione | Esito | Prova |
|---|---|---|---|
| 1 | Misurare il corpus prima di ogni merge dell'import | **no** | 1405 corretto (`2ac54ea`) e un giro su 284 PDF il 20/11, ma nessuna corsa del driver prima dei merge `07e31b2` e `f171e25`. Metrica «file persi senza un commit che li nomini»: novembre 1, dicembre **1** (1421). |
| 2 | Una fase per gli elenchi di conti, macro ≥ 70% | **no** | Nessun piano nuovo in `docs/superpowers/plans/`. Al 20/11 gli elenchi di conti sono al 59,9% di macro (§2.4); dopo, non misurati. |
| 3 | Un tetto a instabilità e tempo | **no** | Nessun tetto. Al 20/11 sono instabili 19 documenti del campione su 82, contro un obiettivo di 12; sul corpus 52 su 284. |
| 4 | Un verdetto sui quattro casi difficili | **no** | 161, 1426, 1445 e 1533 li legge ancora Qwen nel giro del 20/11, tre su quattro instabili; le loro verità non sono state toccate dopo l'11/11. |
| 5 | Un registro per ogni fase; ogni cifra della pagina dichiara il giro | **a metà** | La pagina del collaudo dichiara sempre il giro. Nessun `progress.md` in `sdd/` dopo il 9/11. |
| 6 | Regime della suite di test e `.gitattributes` | **no** | `tests/conftest.py` imposta ancora `IMPORT_MOTORE=classico` e `ANTHROPIC_CONSENTITO=1`; `.gitattributes` ha una regola sola. |

**Totale: 0 sì, 1 a metà, 5 no.** A novembre erano 2, 3 e 2. Sono rimaste indietro quelle che
chiedevano un passo in più prima del merge.

---

## 5. Ha funzionato / non ha funzionato

### 5.1 Ha funzionato

- **I file veri degli utenti come banco.** 129 dei 133 non erano nel corpus: i difetti trovati sono di chi usa il
  programma.
- **Il giro completo dopo ogni lotto.** Quattro peggioramenti visti e corretti nel giro dopo.
- **Le regole invece del modello.** Qwen legge 14 file invece di 36, e il tempo mediano scende da 42,5 a 36
  secondi.
- **Il confronto voce per voce di giro5.** Ha trovato due errori che gli esiti non mostravano, prima del merge.

### 5.2 Non ha funzionato

- **Il banco era solo dicembre**, e 1421 è uscito senza che nessuno lo vedesse.
- **«Verificato» è stato letto come «giusto».** Il confronto delle voci è arrivato solo dopo giro3.
- **Un giro per file non distingue una correzione dal caso**: è servito confrontare le domande per capirlo.
- **Due raccomandazioni di novembre tornano identiche** perché non sono diventate uno strumento.

---

## 6. Raccomandazioni (misurabili: la prossima retrospettiva le conta così)

1. **Il driver offline prima di ogni merge dell'import, contro un elenco salvato dei file letti.** Impiega circa
   tre minuti e nessun documento esce dal PC. → *Metrica: file persi senza un commit che li nomini; dicembre 1,
   obiettivo 0. E 1421 corretto o dichiarato.*
2. **Rifare il punteggio sugli 86 col codice di oggi, e scrivere la verità di 10 file di dicembre.** → *Metrica:
   un giro × 3 con `main` di dicembre, da confrontare col 20/11; almeno 11 verità fra i 133 (oggi 1).*
3. **Tre giri e un tetto per l'instabilità, partendo dai conti che spostano la PFN.** → *Metrica: instabili sul
   campione ≤ 12 (19 su 82 al 20/11); nessun finanziamento che cambia fra debiti finanziari e altri debiti in tre giri.*
4. **Ogni regola del proprietario ha un conteggio delle violazioni.** Come quello fatto per le spese bancarie:
   quanti file la violano, sul corpus. → *Metrica: regole con un conteggio; oggi 1.*
5. **Il confronto voce per voce fa parte del giro**, accanto agli esiti, con lo script nel banco. → *Metrica:
   ogni giro ha il suo elenco di voci cambiate; difetti trovati lì e non dagli esiti.*
6. **Un verdetto sui casi fermi**: 90ab e c296 di dicembre, 161, 1426, 1445 e 1533 di novembre. → *Metrica:
   nessun caso aperto per più di due puntate.*

---

## Appendice A: come rimisurare

```bash
R=/home/claw03/workspace/DEV/budget
C=/home/claw03/workspace/DEV/budget-corpus
S=$R/.claude/skills/retrospettiva/strumenti
O=$C/superpowers/retrospettiva/2026-12-22
E=$C/corpus/2026-12-produzione/esiti

# --- churn, sopravvivenza, contatori ---
python3 $S/misure.py --da 2026-11-14 --a 2026-12-23 --out $O
# 107 commit, 34 merge, +32653/-20969 (-w), fix 68, revert 0, vive 98.6%, coppie 3gg 76, in volo 0

# --- il solo collaudo ---
git -C $R log --no-merges --format=%h 5c964cd..f171e25 | wc -l          # 26
git -C $R diff --shortstat 5c964cd f171e25 -- importers                  # +3669/-332

# --- esiti dei giri: un json per file, "anni_salvati"[].stato; http != 200 = rifiutato ---
ls $E/giro{1,2,3,4,5}/*.json ; grep -c http $E/giro5/giro.log            # 133

# --- copertura offline (rete bloccata), un worktree per punto ---
git -C $R worktree add --detach $O/wt/f171e25 f171e25
RETRO_ROOT=$O/wt/f171e25 RETRO_TEST=$C/corpus python3 $S/copertura/driver.py $O/copertura/p_f171e25.jsonl
# 352620f 258/442 · 07e31b2 285/442 · f171e25 292/442
python3 $O/confronto.py                  # per insieme, persi e guadagnati: 1 perso (1421), 35 guadagnati

# --- verita' nei giri gia' fatti sul percorso intero ---
cd $R && python3 $O/verita_giri.py ; git log --no-merges --format=%h 89dba8d..f171e25 -- importers | wc -l   # 43

# --- verita' sui soli documenti letti a regole ---
cd $R && PYTHONPATH=.:backend backend/venv/bin/python $O/verita_offline.py   # 46 comuni, 15 meglio, 0 peggio

# --- 1421: su quale commit si spegne ---
f=$(ls $C/corpus/budget-wk-43/budget_1421*)
for c in $(git -C $R rev-list --reverse --no-merges 07e31b2^1..07e31b2 -- importers); do
  git -C $O/wt/352620f checkout -q --detach $c
  RETRO_ROOT=$O/wt/352620f $R/backend/venv/bin/python -I $S/copertura/worker.py "$f" | grep '^@@JSON@@'
done                                     # adottato fino a d053af3, non_applicabile da c40ddfc

# --- serie dei punteggi, raccomandazioni, sessioni ---
python3 $S/serie_punteggio.py $C/corpus/_analisi-campione/punteggio --forme conti/colonne,contrapposte
grep -n 'IMPORT_MOTORE\|ANTHROPIC_CONSENTITO' $R/tests/conftest.py ; cat $R/.gitattributes
ls $C/superpowers/sdd | grep 2026-1[12]                                  # ultimo: 2026-11-09
python3 $R/scripts/analisi_sessioni.py --da 2026-11-14 --a 2026-12-23 \
  --projects ~/.claude/projects/-home-claw03-workspace-DEV-budget --no-pi --out $O/sessioni
```

Avvertenze per chi rimisura:

- **I denominatori cambiano**: 211 PDF a novembre, 442 oggi. Confronta dentro lo stesso insieme.
- **I giri di dicembre sono singoli**: una voce diversa fra due giri può essere il codice o il modello.
- **Il driver offline misura i soli lettori a regole**, non il percorso di produzione.
- **Gli id di dicembre** sono i primi caratteri dell'impronta del file, non numeri `budget_NNN`.

## Appendice B: le sessioni del periodo

| sessione | inizio | attive | USD (`cost-state`) | agenti | che cosa |
|---|---|---|---|---|---|
| `2fa6363b` | 19/11 | 5h18m | 38,28 | 0 | settimane 46-47, riallineamento, giro su 284 PDF |
| `346f476b` | 23/11 | 22h00m | 382,37 | 22 | utenti 46-48, pacchetti, guida, segnalazioni, giri 1-4 |
| `7b619b24` | 22/12 | 3h18m, in corso | non ancora scritto | 0 | i sospesi, giro5, merge, questa retrospettiva |
| `41951722` | 22/12 | 0 | 0 | 0 | sessione vuota |
