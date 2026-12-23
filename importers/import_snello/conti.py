"""Dai percorsi di legge agli importi dei campi, con le regole contabili di sempre:
la colonna decide il lato, un fondo si sottrae al bene, nessun conto contato due volte."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import product

from calculations.ce_result import calculate_ce_result
from importers.import_snello.percorsi import (CONTROPARTE, NOMI, completa,
                                              e_fondo, e_netto, e_risultato, famiglia, lato_di)
from importers.import_snello.risultato import (control_caption, has_account_code, prior_caption,
                                               sign_by_caption)
from importers.import_snello.verifica import misura, soglia
from importers.iv_cee_hierarchy import detail_fields
from importers.lettore.sospetti import Conto, conti_sospetti
from importers.lettore.tavola import campo_di_legge, campo_imposte_anticipate_oltre
from importers.rimanenze_ce import e_conto_rimanenze, natura_rimanenze

_C = Decimal("0.01")
_IMMOBILIZZAZIONI = ("sp02", "sp03", "sp04")
# Oltre questo numero di GRUPPI ambigui (le foglie identiche - stessa didascalia, stesso
# importo - contano una volta sola: round 3), provare tutte le 2**n combinazioni non e' piu'
# proponibile (8 gruppi = 256 fogli da ricalcolare): tutti "corrente", dichiarato, mai un
# tentativo parziale che sembrerebbe piu' sicuro di quanto sia.
_MAX_AMBIGUE_COMBINATORIE = 3
# Nessuna contropartita nota: la colonna resta la verita' sul lato, e l'importo va nel secchio
# esplicito di quel lato (credito se stampato fra gli attivi, debito se fra i passivi) - mai
# lasciato a rovesciare il segno di un campo TIER0 per un voto di famiglia.
_FALLBACK = {"att": "SPA.C.II.5-quater", "pas": "SPP.D.14"}
# Una scadenza (.E/.O) o un fondo (.F) non fa di un conto il padre di un altro: e' lo stesso
# sotto-conto, solo annotato entro/oltre l'esercizio o al netto del fondo - non un totale che i
# figli spiegherebbero. "SPA.C.II.5-quater.E" non e' figlio di "SPA.C.II.5-quater" (banco,
# 2026-09-26: 14.863,84 di massa vera persi perche' il primo veniva escluso come "padre con
# figli"); "SPP.D.4" resta figlio di "SPP.D", e "SPP.D.4.E" resta figlio di "SPP.D" (la scadenza
# e' in coda al codice del FIGLIO, non subito dopo il padre).
_SUFFISSI_SCADENZA = (".E", ".O")
# Arrotondamento all'euro di entro e oltre stampati separatamente: 1 euro per gamba.
_TOLLERANZA_SCADENZA = Decimal("2")


def _e_discendente_vero(p: str, q: str) -> bool:
    if q == p or not q.startswith(p + "."):
        return False
    if e_fondo(q):
        return False
    return q[len(p):] not in _SUFFISSI_SCADENZA


def _lato_passivo(foglie) -> str | None:
    """La colonna fisica (L/R) del passivo in un prospetto a sezioni contrapposte: quella dove
    il modello ha messo la maggioranza delle voci di passivo. None se non si vede.

    I risultati (VIII portati a nuovo, IX dell'esercizio) non votano: e' proprio il loro segno
    che questa colonna deve decidere, e una perdita sta per natura nell'altra colonna (budget_623:
    perdita pregressa e corrente in Dare contro il solo capitale in Avere, 2 voti a 1)."""
    voti = Counter(f.lato for f in foglie
                   if f.percorso and f.percorso.startswith("SPP.") and f.lato in ("L", "R")
                   and not f.percorso.startswith(("SPP.A.VIII", "SPP.A.IX")))
    if not voti or (len(voti) == 2 and voti["L"] == voti["R"]):
        return None
    return voti.most_common(1)[0][0]


def _segno_pregresso(f, due_lati: bool, lato_passivo: str | None, didascalia: bool = True) -> Decimal:
    """Il segno di un risultato pregresso: la colonna e' la verita' sul lato, la didascalia
    decide la voce (CLAUDE.md, «Invarianti e trappole»).

    A sezioni contrapposte, con una colonna del passivo riconoscibile, decide la colonna, come
    per ogni voce: nella colonna del passivo vale l'importo stampato (un utile, o una perdita
    stampata col meno), nell'altra e' una perdita (budget_1439, «RISULT. D'ESERCIZIO PROVV.
    ANNO PRECEDENTE» stampato a pareggio fra le attivita'). Giro di dicembre 2026 (slug
    ``segno-pregresso``): prima la colonna decideva solo per una didascalia neutra, e una
    didascalia che nominava l'utile vinceva sulla colonna - «DIFFERENZA DA ESERCIZIO
    PRECEDENTE», stampata a pareggio fra le attivita' con accanto la parola UTILE del lato
    opposto, entrava come utile e il passivo si spostava di 2x l'importo.

    A colonna unica, o senza una colonna del passivo riconoscibile, la didascalia lo dice
    quando nomina UTILE o PERDITA (``sign_by_caption``); una didascalia che li nomina entrambi,
    «Utili (perdite) portati a nuovo», non dice il segno e vale l'importo stampato (slug
    ``segno-utili-perdite-portati``). ``didascalia=False``: il valore letto."""
    if due_lati and lato_passivo and f.lato in ("L", "R"):
        return f.valore if f.lato == lato_passivo else -abs(f.valore)
    return sign_by_caption(f.testo, f.valore) if didascalia else f.valore


def _corsia(f, due_lati: bool):
    return (1 if f.lato == "R" else 0) if due_lati else (f.valore >= 0)


# Fix round 2 (ruling del proprietario, 2026-09-28): il segno di un campo CE dipende dal MODO.
# In modo "conti" (da_foglie) ogni foglia porta una colonna fisica (lato L/R): la colonna
# decide, come applica_lato gia' fa per lo SP (vedi il ramo "cos"/"ric" del per_famiglia qui
# sotto - nessun campo a segno libero li', nemmeno ce10: la colonna lo governa come ogni altro).
# In modo "legge" (da_coppie) c'e' una sola colonna con un segno letterale: qui, e solo qui,
# alcuni campi restano a SEGNO LIBERO per natura - variazioni OIC che possono legittimamente
# ridurre il proprio raggruppamento - ce02 (A.2, variazioni rimanenze prodotti in corso/
# semilavorati/finiti), ce03 (A.3, variazioni lavori in corso su ordinazione - non ce03a, A.4
# incrementi di immobilizzazioni, che non e' una variazione), ce10 (B.11, variazione rimanenze
# materie prime, convenzione OIC: un aumento di giacenza riduce il costo). Nessun'altra voce
# IV-CEE e' una "variazione": ce09c/ce09d sono svalutazioni (sempre un costo, mai negative), gli
# aggregati ce18/ce19 sono gia' separati per segno (proventi/oneri straordinari), non voci nette.
# Task 27, item 6 (diagnosi budget_397): anche ce16 (17-bis, utili e perdite su cambi) e' un netto a
# segno libero - una perdita stampata (1.059) e' una perdita, non un utile: con ``abs`` il risultato
# si spostava di 2x il suo importo. ce13/ce14 (proventi da partecipazioni, altri proventi
# finanziari) restano a segno fisso: un provento non e' mai negativo.
# Giro di dicembre 2026 (slug ``ce10-segno-perso``): in modo "conti" a COLONNA UNICA non c'e' una
# colonna fisica che governi il segno, e questi campi tornano a segno libero anche li'
# (``_segno_ce_colonna_unica``); a sezioni contrapposte decide sempre la colonna.
_CE_SEGNO_LIBERO = {"ce02", "ce03", "ce10", "ce16"}

# Solo modo "legge" (da_coppie): RIMBORSO/RIMBORSI e RETTIFICA/RETTIFICHE sono state tolte dal
# giro precedente (fix round 1) - "Rimborsi" e' spesso una voce di ricavo NORMALE (TM 589: un
# leaf ce04 "Rimborsi" da 4.022,90, non una riduzione), e "rettifiche" e' un termine troppo
# generico per contare come riduzione esplicita. Restano solo le quattro didascalie che sono
# SEMPRE una riduzione del proprio campo, mai un conto a se': resi, sconti, abbuoni, storni.
_RETTIFICA_KEYWORDS = ("RESO", "RESI", "SCONTO", "SCONTI", "ABBUONO", "ABBUONI", "STORNO", "STORNI")


def _e_rettifica_esplicita(testo: str) -> bool:
    """Una didascalia di rettifica esplicita (resi, sconti, abbuoni, storni): una riduzione VERA
    del campo, dichiarata dal testo del conto - non dedotta da un voto su altre righe. Usata
    solo in modo "legge" (da_coppie), che non porta mai testo (nessuna coppia percorso/importo
    ha una didascalia libera): resta quindi sempre False li' - una precondizione strutturale
    del modo, non un difetto - documentata qui per chi estendesse ``da_coppie`` con un testo in
    futuro."""
    t = (testo or "").upper()
    return any(k in t for k in _RETTIFICA_KEYWORDS)


# ce02 (variazione rimanenze prodotti) e ce03 (A.3, lavori in corso su ordinazione) stanno nella sezione A
# (valore della produzione): seguono la convenzione di stampa dei RICAVI, mai quella dei costi.
# ce10 (OIC B.11) sta fra i costi e segue la convenzione dei costi (fix round 1 Task 24, F2:
# budget_297, ricavi positivi e costi negativi, ce02 +30.077 stampato letto -30.077, scarto 2x).
_CE_SEGNO_LIBERO_RICAVI = {"ce02", "ce03", "ce16"}

# Costi della produzione (B.6-B.14) a segno fisso: stampati contro la convenzione dei costi del
# documento sono una riduzione VERA, non un refuso da raddrizzare (budget_253: «14) Oneri diversi
# di gestione -1.239» fra costi positivi, confermato dal Totale costi della produzione stampato;
# con abs l'utile CE si spostava di 2x). Restano a valore assoluto gli oneri finanziari (la sezione
# C li stampa spesso col meno per presentazione, budget_289), le imposte e le svalutazioni B.10.c/d.
_CE_COSTI_PRODUZIONE = {"ce05", "ce06", "ce07", "ce08", "ce08a", "ce08b", "ce08c", "ce08d",
                        "ce09", "ce09a", "ce09b", "ce11", "ce11b", "ce12"}


def _segno_ce_legge(codice: str, valore: Decimal, testo: str, convenzione: int,
                    convenzione_ricavi: int = 1) -> Decimal:
    """Segno di un campo CE in modo "legge" (da_coppie): un'unica colonna, un segno letterale.
    Un campo a segno fisso prende il valore assoluto, salvo una didascalia di rettifica
    esplicita (``_e_rettifica_esplicita``, mai vera qui: da_coppie non porta testo). Un campo a
    segno libero (``_CE_SEGNO_LIBERO``) prende il segno letto MOLTIPLICATO per la convenzione di
    stampa del documento (``convenzione``, +1 o -1: vedi ``_convenzione_costi`` in da_coppie) -
    la stessa convenzione di stampa che riguarda ogni altro costo della sezione riguarda anche
    lui (budget_115/297: costi stampati negativi, quindi ce10 letto -30.517 diventa +30.517 -
    fix round 1 lo lasciava invariato, ignorando la convenzione)."""
    if codice in _CE_SEGNO_LIBERO_RICAVI:
        return valore * convenzione_ricavi
    if codice in _CE_SEGNO_LIBERO or codice in _CE_COSTI_PRODUZIONE:
        return valore * convenzione
    if _e_rettifica_esplicita(testo):
        return -abs(valore)
    return abs(valore)


def _campo_di_conto(percorso: str, testo: str = "") -> str | None:
    """Il campo del percorso di legge (``campo_di_legge``), con la regola D14 del proprietario (2026-10-28, estesa a
    ogni lettore il 2026-12-22): le imposte anticipate senza scadenza stampata vanno oltre 12 mesi (``sp07f``), come
    nel lettore (``classifica.imposte_anticipate_oltre``). Restano a breve solo con un «entro» stampato, nel percorso
    («SPA.C.II.5-ter.E») o nel conto. Il percorso «5-ter» da solo non dice la scadenza."""
    codice = campo_imposte_anticipate_oltre(percorso)
    if codice == "sp07f" and campo_di_legge(percorso) == "sp06f":
        from importers.lettore.classifica import scadenza_stampata   # import tardivo: niente cicli
        if scadenza_stampata(testo or "") == "E":
            return "sp06f"
    return codice


def debiti_a_breve_senza_prova(foglie, righe) -> list:
    """«Debito senza scadenza dichiarata -> a breve» anche nella lettura a conti del modello: un percorso «.O» fra i
    debiti (SPP.D) resta oltre l'esercizio solo se il documento lo stampa. Decide la scadenza scritta sul conto, poi sui
    mastri dal piu' vicino; senza, se nessuna riga del documento dice «oltre» il modello non ha potuto leggerla e il
    debito va a breve. Se una riga lo dice ma non e' fra i mastri del conto, non si sa e la scelta resta. Prima
    (58b083a0, dicembre 2026) lo stesso file dava i fornitori «entro es.succ.» una volta a breve e una volta a lungo:
    sp16 e sp17 stanno entrambi nel passivo e nessun controllo lo vedeva. Corregge ``percorso`` in posto e ritorna le
    foglie toccate ``[id, percorso, prova]``."""
    from importers.lettore.classifica import scadenza_stampata   # import tardivo: niente cicli
    mastro_di = {r.testo: r.mastro for r in righe if r.mastro and r.mastro != r.testo}
    oltre_nel_documento = any(scadenza_stampata(r.testo) == "O" for r in righe)
    toccate = []
    for f in foglie:
        p = f.percorso or ""
        if not p.startswith("SPP.D") or not p.endswith(".O"):
            continue
        prova, titolo, visti = None, f.testo, set()
        while titolo and titolo not in visti and prova is None:
            visti.add(titolo)
            prova = scadenza_stampata(titolo)
            titolo = f.mastro if titolo == f.testo else mastro_di.get(titolo)
        if prova == "O" or (prova is None and oltre_nel_documento):
            continue
        toccate.append([f.id, p, "entro stampato" if prova else "nessuna scadenza stampata"])
        f.percorso = p[:-2] + ".E"
    return toccate


def _dettagli_negativi(importi: dict, aggregato: str) -> list[str]:
    """I codici brevi dei dettagli di un'immobilizzazione (sp02/sp03/sp04) negativi dopo il fondo."""
    pieno = NOMI.get(aggregato)
    if not pieno:
        return []
    codici = [d.split("_")[0] for d in detail_fields(pieno)]
    return [c for c in codici if importi.get(c) is not None and importi[c] < 0]


def _totale_immobilizzazione(importi: dict, aggregato: str) -> Decimal:
    """Valore diretto dell'aggregato piu' i suoi dettagli: l'immobilizzazione come la sommera' ``completa``."""
    codici = [d.split("_")[0] for d in detail_fields(NOMI[aggregato])]
    return importi.get(aggregato, Decimal(0)) + sum((importi.get(c, Decimal(0)) for c in codici), Decimal(0))


def _dettaglio_negativo_tenuto(importi: dict, aggregato: str) -> bool:
    """Un dettaglio negativo resta com'e' stampato (decisioni del proprietario 2026-12-22): in B.III sempre - un
    deposito o un credito immobilizzato a saldo avere non e' un fondo oltre il costo - e in B.I/B.II quando
    l'immobilizzazione e' negativa nel suo insieme (il fondo supera il costo e il documento stampa il netto
    negativo). Solo un dettaglio negativo dentro un aggregato positivo di B.I/B.II lascia il solo totale."""
    return aggregato == "sp04" or _totale_immobilizzazione(importi, aggregato) < 0


def _netta_fondi_negativi(importi: dict) -> dict:
    """Un fondo puo' essere piu' fine del lordo stampato: se un dettaglio di immobilizzazioni
    immateriali o materiali (sp02/sp03) resta negativo dopo la sottrazione del fondo dentro un aggregato
    positivo, l'aggregato si tiene SOLO come totale - la somma di tutti i suoi dettagli, negativo
    compreso - e i dettagli spariscono.

    Decisione del proprietario (2026-12-21, SUP-18/#68): prima spariva il solo dettaglio negativo e il suo
    importo passava sul valore diretto dell'aggregato. Il totale restava giusto, ma i dettagli rimasti
    sommavano piu' dell'aggregato: gerarchia incoerente, anno da rivedere e previsionale bloccato. Un
    dettaglio negativo non e' una voce IV-CEE valida, e ripartirlo sugli altri inventerebbe una
    ripartizione che nessuno ha letto: si rinuncia al dettaglio di quell'aggregato e lo si dichiara
    (``_immobilizzazioni_solo_totale``). Non si applica dove il negativo resta com'e' stampato
    (``_dettaglio_negativo_tenuto``, decisioni del 2026-12-22): B.III, e un'immobilizzazione negativa
    nel suo insieme."""
    importi = dict(importi)
    for aggregato in _IMMOBILIZZAZIONI:
        if not _dettagli_negativi(importi, aggregato) or _dettaglio_negativo_tenuto(importi, aggregato):
            continue
        codici = [d.split("_")[0] for d in detail_fields(NOMI[aggregato])]
        totale = importi.get(aggregato, Decimal(0))
        for c in codici:
            if c in importi:
                totale += importi.pop(c)
        importi[aggregato] = totale
    return importi


def _immobilizzazioni_solo_totale(importi: dict) -> list:
    """[[aggregato, [dettagli negativi]]] per ogni immobilizzazione che ``_netta_fondi_negativi``
    tiene solo come totale: sempre dichiarata, anche vuota."""
    out = []
    for aggregato in _IMMOBILIZZAZIONI:
        negativi = _dettagli_negativi(importi, aggregato)
        if negativi and not _dettaglio_negativo_tenuto(importi, aggregato):
            out.append([NOMI[aggregato], [NOMI.get(c, c) for c in negativi]])
    return out


def _immobilizzazioni_negative(bs: dict) -> list:
    """[[campo, importo]] per ogni immobilizzazione (sp02/sp03/sp04) negativa nel suo insieme: resta com'e'
    stampata, dettagli compresi, e si dichiara - sempre, anche vuota.

    Decisioni del proprietario (2026-12-22): le immobilizzazioni finanziarie stampate negative (depositi o
    crediti a saldo avere) e le immobilizzazioni nette negative (il fondo supera il costo e il documento stampa
    il netto negativo) si importano come sono, con l'avviso «IMMOBILIZZAZIONI NEGATIVE»
    (``verdetti.avvisi_immobilizzazioni_negative``) che cita l'importo. Prima l'aggregato si azzerava e
    l'eccedenza restava come sbilancio dichiarato: il foglio non quadrava per un importo che il documento
    stampa, e un B.III negativo di qualche centinaio di migliaia di euro faceva rifiutare la lettura."""
    out = []
    for breve in _IMMOBILIZZAZIONI:
        pieno = NOMI.get(breve)
        if pieno and bs.get(pieno, Decimal(0)) < 0:
            out.append([pieno, str(bs[pieno].quantize(_C))])
    return out


def _e_variazione_fondo(testo: str | None) -> bool:
    from importers.situazione_contabile.regole import _variazione_fondo_senza_famiglia   # import tardivo
    return _variazione_fondo_senza_famiglia(testo or "")


def _variazioni_fondo_alla_categoria_maggiore(elementi: list) -> list:
    """Una variazione del fondo ammortamento che non nomina il cespite («VARIAZ.FONDO AMM.TO AL 31/10») va sulla
    categoria di immobilizzazioni con l'importo lordo piu' grande della stessa lettura (decisione del proprietario
    2026-12-22; regola condivisa, ``situazione_contabile.regole._variazione_fondo_senza_famiglia``). Il modello ne
    sceglie una qualunque, di solito le materiali. Riscrive in posto il campo degli elementi dell'attivo
    (``(foglia, campo, tradotta)``) e ritorna [[id, campo]] - sempre, anche vuota."""
    lordo: dict[str, Decimal] = defaultdict(Decimal)
    variazioni = []
    for i, (f, codice, _t) in enumerate(elementi):
        if codice[:4] not in ("sp02", "sp03") or not f.percorso:
            continue
        if not e_fondo(f.percorso):
            lordo[codice] += abs(f.valore)
        elif _e_variazione_fondo(f.testo):
            variazioni.append(i)
    if not variazioni or not lordo:
        return []
    campo = max(sorted(lordo), key=lambda k: lordo[k])
    out = []
    for i in variazioni:
        f, _codice, tradotta = elementi[i]
        elementi[i] = (f, campo, tradotta)
        out.append([f.id, NOMI.get(campo, campo)])
    return out


def applica_lato(foglie, irrisolti: list | None = None) -> int:
    """Un conto il cui percorso sta dall'altra parte rispetto a dove e' stampato passa alla voce
    corrispondente del lato giusto (c/c fra le passivita' -> debiti verso banche). La colonna e' la
    verita' sul lato; la descrizione decide la voce. Senza una contropartita nota il conto resta
    comunque sul lato che la colonna dichiara: cade su un secchio esplicito (mai su un voto di
    segno che lo confonderebbe con un campo TIER0), e viene dichiarato in ``irrisolti`` se dato."""
    sp = [f for f in foglie if f.percorso and lato_di(f.percorso) in ("att", "pas") and not e_fondo(f.percorso)]
    due_lati = len({f.lato for f in sp} & {"L", "R"}) == 2
    peso = Counter()
    for f in sp:
        peso[(lato_di(f.percorso), _corsia(f, due_lati))] += abs(f.valore)
    lato_normale = {}
    for sez in ("att", "pas"):
        candidati = [(v, k) for (s, k), v in peso.items() if s == sez]
        if candidati:
            lato_normale[sez] = max(candidati)[1]
    if len(set(lato_normale.values())) < 2:
        return 0
    n = 0
    for f in sp:
        if e_netto(f.percorso):
            # capitale/riserve/risultato: contano per stabilire il lato normale delle altre
            # voci della sezione, ma non sono mai loro stessi un bersaglio di correzione - non
            # esiste una contropartita per un conto che cambia lato col proprio segno.
            continue
        if _corsia(f, due_lati) == lato_normale[lato_di(f.percorso)]:
            continue
        corretto = False
        for prefisso, destinazione in CONTROPARTE.items():
            if f.percorso == prefisso or f.percorso.startswith(prefisso + "."):
                f.percorso = destinazione
                n += 1
                corretto = True
                break
        if not corretto:
            sezione_stampata = "att" if _corsia(f, due_lati) == lato_normale["att"] else "pas"
            originale, valore = f.percorso, abs(f.valore)
            f.percorso = _FALLBACK[sezione_stampata]
            f.valore = valore
            if irrisolti is not None:
                irrisolti.append([f.id, originale, str(valore.quantize(_C))])
    return n


_CODICE_CONTO = re.compile(r"^[\d./*]+$")


def _prima_parola(testo: str) -> str:
    toks = (testo or "").split()
    return toks[0] if toks else ""


def _ha_codice_conto(testo: str) -> bool:
    """Vero se la prima parola del testo e' un codice di conto (solo cifre, punti, slash,
    asterischi): lo stesso test del vecchio parser
    (situazione_contabile_parser.py, righe 3161/3452/3521) per distinguere un mastro vero da
    una didascalia di contesto."""
    return bool(_CODICE_CONTO.match(_prima_parola(testo)))


# Le stesse parole che il vecchio parser usa per riconoscere una riga di controllo/subtotale
# (is_control in _be_collect_side_facts, situazione_contabile_parser.py ~L3120-3122: 'TOTALE',
# 'PAREGGIO'), estese a SALDO FINALE/GENERALE: un totale stampato con un pseudo-codice davanti
# ('40/99999 TOTALE DEBITI V/FORNITORI') non e' un conto, anche se il codice lo fa sembrare
# tale - riclassificarlo raddoppierebbe la massa che i conti veri gia' spiegano (review
# round 1, 2026-09-27).
_PAROLE_CONTROLLO = ("TOTALE", "PAREGGIO", "SALDO FINALE", "SALDO GENERALE")


def _e_riga_di_controllo(testo: str) -> bool:
    d = (testo or "").upper()
    return any(p in d for p in _PAROLE_CONTROLLO)


# Tag interni del vecchio classificatore CE che NON sono nomi di campo (situazione_contabile_
# parser.py ~L1199-1237, chiamante di _classify_ce_costi/_classify_ce_ricavi; l'assegnazione
# finale e' a ~L1500-1502): usarli verbatim come percorso forzato fa scartare la foglia in
# silenzio da completa() (NOMI non conosce questi nomi), mentre diag dichiarerebbe un recupero
# che non c'e' mai stato (review round 1, 2026-09-27: "55/01000 ACCANTONAMENTO TFR" 300
# spariva). Si traduce nel campo VERO che il vecchio chiamante scrive alla fine:
#   - 'ce01_return' (resa/sconto letta fra i costi) -> 'ce01' (ce01_total - ce01_returns)
#   - 'ce13_cost'   (proventi da partecip. letti fra i costi) -> 'ce13' (ce13 - entry.amount)
#   - 'ce10_close'  (rimanenze finali lette fra i ricavi) -> 'ce10' (opening - closing)
#   - 'ce02_open'   (rimanenze iniziali di PRODOTTI lette fra i costi) -> 'ce02' (finali - iniziali)
#   - 'ce08a_tfr'   (e' gia' il dettaglio vero, solo rinominato) -> 'ce08a' (ce08a_tfr_accrual)
# Fix round 2 (ruling del proprietario, 2026-09-28): non serve piu' marcare i primi tre come
# riduzione esplicita - la foglia entra nel voto di colonna di ``da_foglie`` (sotto) con la
# FAMIGLIA del campo tradotto ('ce01'/'ce13'/'ce10', non piu' il tag grezzo), e siccome questi
# tre tag esistono solo quando la foglia e' fisicamente nella colonna OPPOSTA alla propria vera
# famiglia (e' li' che classify_costi/classify_ricavi trova un ricavo fra i costi, un provento
# fra i costi, una rimanenza finale fra i ricavi), il voto di colonna la marca gia' "fuori
# colonna" da solo - lo stesso risultato di prima, senza bisogno di un marcatore apposito.
_TAG_CE_INTERNI = {"ce01_return": "ce01", "ce13_cost": "ce13", "ce10_close": "ce10",
                   "ce02_open": "ce02",
                   "ce08a_tfr": "ce08a"}


def _voto_direzione_ce(foglie) -> tuple[dict, bool]:
    """Vota, sulle sole foglie CE gia' classificate a un campo reale, quale corsia fisica e'
    normalmente 'cos' (costi), quale 'ric' (ricavi) - stesso principio del voto di lato usato
    per attivo/passivo in applica_lato: l'ordine testuale delle intestazioni non e' la verita'
    (budget_405), la maggioranza dei conti gia' letti lo e'. Serve a scegliere IL
    classificatore giusto (classify_costi o classify_ricavi) per una foglia non instradata, mai
    a provare entrambi alla cieca - una parola di ricavo letta fra i costi (RICAVI, PROVENTI+
    PARTECIP) darebbe uno specifico su entrambi i lati, e la foglia resterebbe sempre esclusa.

    Voto per CONTEGGIO (fix round 2, 2026-09-28, diagnosi budget_624): pesare in euro lascia
    un'unica riga enorme fuori posto dominare la scelta della direzione - lo stesso difetto
    del voto di segno gia' corretto in ``da_foglie`` qui sotto, sulla stessa colonna."""
    ce = [f for f in foglie if f.percorso and lato_di(f.percorso) == "ce"]
    due_lati = len({f.lato for f in ce} & {"L", "R"}) == 2
    peso = Counter()
    for f in ce:
        codice = campo_di_legge(f.percorso)
        if codice is None:
            continue
        peso[(famiglia(codice), _corsia(f, due_lati))] += 1
    normale = {}
    for sez in ("cos", "ric"):
        candidati = [(v, k) for (s, k), v in peso.items() if s == sez]
        if candidati:
            normale[sez] = max(candidati)[1]
    return normale, due_lati


def _direzione_ce(f, normale: dict, due_lati: bool) -> str | None:
    if len(normale) < 2 or len(set(normale.values())) < 2:
        return None
    corsia = _corsia(f, due_lati)
    for direzione, sezione in (("costi", "cos"), ("ricavi", "ric")):
        if normale.get(sezione) == corsia:
            return direzione
    return None


def riclassifica_ignote(foglie, diag: dict) -> None:
    """Una foglia marcata 'X' da Qwen, o rimasta senza percorso anche al secondo giro, il cui
    testo comincia con un codice di conto ('40/00000 DEBITI V/FORNITORI') e non e' una riga di
    controllo/subtotale, e' massa vera che il modello ha rinunciato a instradare. Si riprova
    coi classificatori a parole del vecchio importatore
    (situazione_contabile_parser.classify_attivo/classify_passivo per lo SP,
    classify_costi/classify_ricavi + _resolve_ce_field per il CE), mai reinventati qui.

    Per lo SP si prova sia l'ipotesi attivo sia quella passivo sulla stessa descrizione, e si
    usa il risultato solo quando UNA sola delle due e' specifica (non il ripiego generico del
    classificatore: sp06) - non c'e' collisione strutturale fra le due tabelle. Per il CE la
    direzione si vota sulla corsia fisica (``_voto_direzione_ce``/``_direzione_ce``: stesso
    principio del voto di lato SP) e si chiama SOLO il classificatore di quella direzione, mai
    entrambi: una parola di ricavo letta fra i costi (RICAVI, PROVENTI+PARTECIP) matcherebbe
    specificamente su tutte e due le tabelle, e "provarle entrambe" lascerebbe sempre due
    candidati. Senza un'ancora votata su entrambe le direzioni, nessuna scommessa.

    Il campo trovato passa da ``_TAG_CE_INTERNI`` quando e' un tag interno del vecchio
    classificatore CE (mai un nome di campo: ce01_return/ce13_cost/ce10_close/ce08a_tfr) e,
    in ogni caso, deve comparire in ``percorsi.NOMI`` - altrimenti resta X/non mappata (mai un
    campo inventato: catture anche gli altri tag interni non tradotti, es. 'depr_sp02',
    'deduct_crediti', che classify_passivo puo' restituire come "specifico").

    Muta ``f.percorso`` sul posto con un marcatore ``'#<campo>'`` che ``campo_di_legge`` non
    traduce: ``da_foglie`` lo riconosce all'inizio del proprio giro e la foglia entra nel voto di
    colonna (per il CE) o di lato (per lo SP) come qualunque altra foglia gia' classificata - e'
    cosi', non con un nuovo calcolo, che il netto Dare/Avere di uno stesso mastro si ottiene
    (FORMETAL, banco 2026-09-26: '40/00000 DEBITI V/FORNITORI' 13.542,00 e 348.578,85 su lati
    opposti -> sp16d netto 335.036,85). Per il CE (fix round 2, 2026-09-28), un tag interno che
    era una riduzione implicita (ce01_return/ce13_cost/ce10_close) resta tale da solo: la foglia
    e' fisicamente sulla colonna OPPOSTA alla famiglia del campo tradotto (e' per questo che
    classify_costi/classify_ricavi l'hanno trovata li'), e il voto di colonna di ``da_foglie``
    la marca "fuori colonna" - una riduzione - senza bisogno di saperlo in anticipo."""
    from importers.situazione_contabile_parser import (
        TIER0_FIELDS, _resolve_ce_field, classify_attivo, classify_costi, classify_passivo,
        classify_ricavi)

    normale_ce, due_lati_ce = _voto_direzione_ce(foglie)

    for f in foglie:
        if f.percorso not in ("X", None) or not f.testo or not _ha_codice_conto(f.testo):
            continue
        if _e_riga_di_controllo(f.testo):
            continue
        desc = " ".join(f.testo.split()[1:]).upper().strip()
        if not desc:
            continue
        if f.sezione == "ce":
            direzione = _direzione_ce(f, normale_ce, due_lati_ce)
            if direzione is None:
                continue
            classify = classify_costi if direzione == "costi" else classify_ricavi
            c, specifico = classify(desc)
            # classify_costi/classify_ricavi arriva a un campo piu' fine (es. 'ce08b'), che
            # _resolve_ce_field non conosce (la sua allowlist di direzione vede solo gli
            # aggregati: 'ce08'): tenerlo come prima fonte, l'albero solo di ripiego quando la
            # tabella a parole non e' specifica.
            campo_grezzo = c if specifico else _resolve_ce_field(desc, direzione)
            if campo_grezzo is None:
                continue
            campo = _TAG_CE_INTERNI.get(campo_grezzo, campo_grezzo)
            if campo in TIER0_FIELDS or campo not in NOMI:
                continue
            diag["riclassificati_vecchio_parser"].append(
                [f.id, f.testo[:60], campo, str(f.valore.quantize(_C))])
            f.percorso = f"#{campo}"
        else:
            candidati: set = set()
            for classify in (classify_attivo, classify_passivo):
                campo, specifico = classify(desc)
                if specifico and campo not in TIER0_FIELDS and campo in NOMI:
                    candidati.add(campo)
            if len(candidati) == 1:
                campo = candidati.pop()
                diag["riclassificati_vecchio_parser"].append(
                    [f.id, f.testo[:60], campo, str(f.valore.quantize(_C))])
                f.percorso = f"#{campo}"


def _rimanenze_per_natura(f, codice: str, diag: dict) -> str:
    """Un conto di rimanenze iniziali/finali va in A.2 (ce02, prodotti) o in B.11 (ce10,
    materie e merci), mai nel campo che il modello gli ha dato per assonanza (A.5 altri
    ricavi, B.14 oneri diversi): quel campo quadra lo stesso e gonfia valore e costi della
    produzione. La natura la dice il testo del conto, poi quello del suo mastro; quando non
    la dice si tiene ce02/ce10 se il modello ha scelto uno dei due, altrimenti ce10. Il
    segno resta quello del voto di colonna (iniziali fra i costi = riduzione di ce02). Solo
    il testo del conto decide che e' una rimanenza: sotto lo stesso mastro possono stare
    conti che non lo sono (incrementi per lavori interni). Regola in importers/rimanenze_ce."""
    if f.sezione != "ce" or not codice or not e_conto_rimanenze(f.testo):
        return codice
    natura = natura_rimanenze(f.testo, f.mastro or "")
    if natura == "ce02" and codice == "ce03":
        return codice                  # A.3, lavori in corso su ordinazione: e' gia' una A
    nuovo = natura or (codice if codice in ("ce02", "ce03", "ce10") else "ce10")
    if nuovo != codice:
        diag["rimanenze_per_natura"].append(
            [f.id, f.testo[:60], codice, nuovo, str(f.valore.quantize(_C))])
    return nuovo


# Il capo di un conto di rimanenze, dalla sua descrizione: «RIM. FINALI», «RIM.FIN», «Rimanenze iniziali»,
# «ESISTENZE INIZIALI». «Esistenze» da sola sono le iniziali; un testo che li nomina entrambi non decide.
_RIMANENZE_FINALI = re.compile(r"FINAL|\bFIN\b")
_RIMANENZE_INIZIALI = re.compile(r"INIZ")


def _capo_rimanenze(testo: str) -> str | None:
    t = (testo or "").upper()
    finali, iniziali = bool(_RIMANENZE_FINALI.search(t)), bool(_RIMANENZE_INIZIALI.search(t))
    if finali and not iniziali:
        return "finali"
    if iniziali and not finali:
        return "iniziali"
    if not finali and "ESISTENZ" in t:
        return "iniziali"
    return None


def _segno_ce_colonna_unica(f, codice: str, convenzioni: tuple[int, int]) -> Decimal:
    """Segno di un campo CE in modo "conti" a colonna unica, dove nessuna colonna fisica dice il lato.

    Un campo a segno fisso prende il valore assoluto, come sempre. Un campo a segno libero
    (``_CE_SEGNO_LIBERO``: le variazioni ce02/ce03/ce10 e i cambi ce16) no, perche' il suo segno
    e' l'informazione (giro di dicembre 2026, slug ``ce10-segno-perso``):

    - un conto di rimanenze che dice il suo capo prende il segno dal testo: le iniziali sono un
      costo, le finali lo riducono, quindi in ce10 iniziali +, finali -; in ce02/ce03 (fra i
      ricavi) il contrario. Un elenco di conti stampa iniziali e finali in lordo, senza meno;
    - ce16 col testo che nomina solo la perdita (o solo l'utile) su cambi e' una perdita (un utile);
    - altrimenti la variazione stampata (B.11 di uno schema di legge letto a conti, «-4.000»)
      tiene il segno letto, moltiplicato per la convenzione di stampa del documento (``convenzioni``:
      costi, ricavi; +1 quando li stampa positivi), come in ``_segno_ce_legge``."""
    if codice not in _CE_SEGNO_LIBERO:
        return abs(f.valore)
    v = abs(f.valore)
    capo = _capo_rimanenze(f.testo) if e_conto_rimanenze(f.testo) else None
    if capo is not None and codice in ("ce02", "ce03", "ce10"):
        riduce = (capo == "finali") if codice == "ce10" else (capo == "iniziali")
        return -v if riduce else v
    if codice == "ce16":
        testo = (f.testo or "").upper()
        if "PERDIT" in testo and "UTIL" not in testo:
            return -v
        if "UTIL" in testo and "PERDIT" not in testo:
            return v
    convenzione_costi, convenzione_ricavi = convenzioni
    return f.valore * (convenzione_ricavi if codice in _CE_SEGNO_LIBERO_RICAVI else convenzione_costi)


# la didascalia di legge della voce A del CE, col solo totale (mai «Totale valore della produzione», ne' A.1-A.5)
_VALORE_PRODUZIONE = re.compile(r"^\s*A\s*\)\s*valore\s+della\s+produzione\b", re.I)


def da_foglie(foglie):
    """Percorsi di legge -> campi, con una regola in piu' per il risultato d'esercizio (modo
    "conti", Task 14 2026-09-26): il corrente non entra MAI dalle righe stampate, sp13 e'
    sempre l'utile del CE (``calculate_ce_result``). Riusa le regole del vecchio parser
    best-effort (``importers.import_snello.risultato``, adattatori di
    ``situazione_contabile_parser``) invece di reinventarle:

      1. una didascalia di ESERCIZI PRECEDENTI (qualunque percorso Qwen le abbia dato: 'IX' per
         un errore del modello conta comunque) va a sp12g, col segno della didascalia;
      2. un percorso "R" o "SPP.A.IX" con una didascalia di pareggio/controllo dichiarata
         (TOTALE A PAREGGIO, DIFFERENZA insieme ad ATTIVO/PASSIVO/DARE/AVERE, SBILANCIO da
         solo - MAI la sola frase del risultato, corrente o precedente che sia: quella e'
         esattamente il caso che il punto 4 deve risolvere, round 2) si esclude e basta, mai
         sommata - MAI su un percorso gia' risolto a un campo normale (fix round 1, review
         2026-09-26: "Differenza cambi attivi"/CE.C.17-bis e "Totale rimanenze iniziali" sono
         conti veri, non righe di pareggio, e la didascalia non deve mai scavalcare un percorso
         classificato);
      3. un percorso "R" o "SPP.A.IX" la cui didascalia comincia con un codice di conto
         (``has_account_code``, round 2, banco FORMETAL-TEST) e' SEMPRE l'anno precedente,
         deterministico: durante l'anno il risultato corrente non e' mai registrato su un
         conto, solo il pregresso puo' esserlo ("28/45/090 RISULTATO DI ESERCIZIO" e' un vero
         conto di patrimonio netto, non la riga di quadratura);
      4. un percorso "R" o "SPP.A.IX" senza codice conto e la cui didascalia non e' ne'
         precedente ne' di pareggio/controllo e' ambiguo: si prova ogni combinazione
         corrente/precedente (fino a 3 GRUPPI ambigui: oltre, tutti "corrente" e si dichiara)
         DOPO aver costruito il resto del foglio, e vince quella che fa quadrare meglio -
         owner: "a volte c'e' scritto risultato ma in realta' e' il risultato dell'anno
         precedente, mentre quello di quest'anno e' la differenza". Due foglie ambigue
         IDENTICHE (stessa didascalia, stesso importo: lo stesso risultato stampato due volte,
         budget_132, round 3) formano UN solo gruppo con un solo destino - mai una si' e una
         no, che spaccherebbe una riga sola in un conto vero e uno escluso a caso.

    ``risultato_duplicato`` dichiara le foglie ambigue oltre la prima di un gruppo identico
    (round 3): il vecchio dedup-per-valore (pre-Task 14) riguardava le righe che finivano
    sommate in sp13 direttamente, e nessuna ci finisce piu' per quella via - ma un duplicato
    letterale fra le foglie ambigue e' un problema diverso, riapparso quando quelle foglie
    vengono valutate una per una invece che in blocco (round 2)."""
    diag = {"non_mappati": [], "escluse": [], "risultato_stampato": None, "lato_corretti": 0,
            "lato_irrisolti": [], "risultato_duplicato": [], "padri_esclusi": [],
            "risultato_precedente": [], "risultato_escluso": [], "risultato_ambiguo": None,
            "riclassificati_vecchio_parser": [], "ce_segno_forzato": [], "grezzo_sp": {},
            "rimanenze_per_natura": [], "valore_produzione_non_dettagliato": [],
            "valore_produzione_da_escluso": []}
    diag["lato_corretti"] = applica_lato(foglie, diag["lato_irrisolti"])
    riclassifica_ignote(foglie, diag)
    irrisolti_ids = {r[0] for r in diag["lato_irrisolti"]}
    due_lati = len({f.lato for f in foglie} & {"L", "R"}) == 2
    # Fix round 3 (ruling del proprietario, 2026-09-28, diagnosi TM 589/590): la massa grezza
    # per lato (Task 21, "grezzo": la base di confronto per l'ancora dei totali stampati sui
    # prospetti a sezioni contrapposte) si accumula QUI, sulle SOLE foglie SP che ENTRANO
    # davvero nel risultato - mai su ``foglie(righe)`` prima di questa funzione (il difetto:
    # una riga come "Totale Attivita'" che marca_totali lascia viva come foglia, perche' i
    # suoi figli non sono nella pagina letta o non si risolvono, veniva sommata nel grezzo
    # PRIMA che da_foglie la scartasse come 'X'/escluse - un totale duplicato che raddoppia la
    # massa, TM 589: grezzo attivo 2x il vero attivo). Si aggiorna a OGNI punto del ciclo dove
    # una foglia SP (``f.sezione == "bs"``) contribuisce davvero al foglio finale - mai per le
    # foglie escluse/non mappate/pareggio/ambigue non ancora risolte (quelle ultime si sommano
    # dopo, quando la loro sorte e' decisa).
    grezzo_sp: dict[str, Decimal] = {}

    def _grezzo(f) -> None:
        if f.sezione == "bs":
            grezzo_sp[f.lato] = grezzo_sp.get(f.lato, Decimal(0)) + f.valore

    # Un percorso stampato ACCANTO a un percorso piu' specifico che lo prolunga (es. "SPP.D"
    # bare insieme a "SPP.D.4") e' lo stesso totale gia' spiegato dai figli: va escluso, mai
    # sommato di nuovo (come gia' fa da_coppie in modo "legge"). Un fondo o una scadenza da
    # sole (.F/.E/.O) non contano mai come figlio ai fini di questa regola (_e_discendente_vero).
    # Contano solo le sotto-voci che portano un importo, come in ``da_coppie`` (budget_1720): una sotto-voce a zero
    # («Svalutazioni 0» sotto «Ammortamenti», «Utili precedenti 0» accanto a «Capitale e riserve») non ricompone la
    # voce, e scartarla la faceva sparire con la sola traccia in ``padri_esclusi`` (dicembre 2026, 90ab).
    tutti_percorsi = [f.percorso for f in foglie if f.percorso and f.valore]
    per_famiglia = defaultdict(list)
    ambigue: list = []
    pregresso = Decimal(0)
    lato_passivo = _lato_passivo(foglie) if due_lati else None
    for f in foglie:
        if f.percorso and f.percorso.startswith("#"):
            # marcatore di riclassifica_ignote: gia' un campo corto valido (mai un percorso di
            # legge). Riceve un segno dal voto di colonna/lato come qualunque altra foglia, ma
            # non VOTA (terzo campo True): e' per costruzione una foglia che il classificatore
            # diretto ha rinunciato a instradare, spesso proprio perche' fisicamente fuori
            # posto (ce01_return/ce13_cost/ce10_close) - lasciarla votare la propria stessa
            # colonna falserebbe il voto con un pareggio auto-riferito (test preesistente,
            # ce10_close: un solo altro conto "cos" vero e questa foglia stessa, 1 a 1).
            codice = _rimanenze_per_natura(f, f.percorso[1:], diag)
            if famiglia(codice) in ("att", "pas"):
                _grezzo(f)
            per_famiglia[famiglia(codice)].append((f, codice, True))
            continue
        if f.percorso and e_risultato(f.percorso):
            diag["risultato_stampato"] = str(abs(f.valore).quantize(_C))
            continue
        if (f.percorso == "X" and _VALORE_PRODUZIONE.match(f.testo or "")
                and not any(q.startswith("CE.A.") for q in tutti_percorsi)):
            # budget_1772: «A) Valore della produzione 4.9xx.xxx», unica riga di A, escluso dal modello come
            # totale (sugli stessi schemi 1774/1790 lo stesso modello la chiama CE.A). La didascalia di legge
            # col suo importo e senza sotto-voci lette e' la voce A: si tratta come CE.A, e la regola qui
            # sotto la mette nei ricavi delle vendite dichiarandola.
            diag["valore_produzione_da_escluso"].append([f.id, str(f.valore.quantize(_C))])
            f.percorso = "CE.A"
        if f.percorso == "X":
            diag["escluse"].append([f.id, f.percorso, str(f.valore.quantize(_C))])
            continue
        if not f.percorso:
            # mai classificata (nemmeno al secondo giro di lettura): massa reale non
            # classificata, non una riga dichiarata non contabile - non va confusa con 'X'.
            diag["non_mappati"].append([f.id, "", str(f.valore.quantize(_C))])
            continue
        if any(_e_discendente_vero(f.percorso, q) for q in tutti_percorsi):
            diag["padri_esclusi"].append([f.id, f.percorso, str(f.valore.quantize(_C))])
            continue

        # --- risultato d'esercizio: mai dalle righe stampate (regole del vecchio parser) ---
        if prior_caption(f.testo):
            v = _segno_pregresso(f, due_lati, lato_passivo)
            pregresso += v
            _grezzo(f)
            diag["risultato_precedente"].append([f.id, f.percorso, str(v.quantize(_C))])
            continue
        if f.percorso == "SPP.A.VIII":
            # Qwen riserva VIII al portato a nuovo: una didascalia non riconosciuta (generica,
            # o mancante) non toglie fiducia al percorso esplicito, e il segno resta quello
            # letto (nessuna contropartita per un conto di netto, come applica_lato) - salvo a
            # sezioni contrapposte con una colonna del passivo riconoscibile: li' decide la
            # colonna, come per il pregresso riconosciuto dalla didascalia (giro di dicembre
            # 2026, slug ``segno-pregresso``: «DIFFERENZA DA ESERCIZIO PRECEDENTE» stampata
            # nella colonna dell'attivo e' una perdita, non un utile).
            v = _segno_pregresso(f, due_lati, lato_passivo, didascalia=False)
            pregresso += v
            _grezzo(f)
            diag["risultato_precedente"].append([f.id, f.percorso, str(v.quantize(_C))])
            continue
        if f.percorso in ("R", "SPP.A.IX"):
            # control_caption e' un test sulla didascalia: si applica SOLO qui, su un percorso
            # gia' non classificato come conto vero (fix round 1, review 2026-09-26). Non deve
            # mai girare su un percorso risolto a un campo normale, o "Differenza cambi attivi"
            # (CE.C.17-bis, un conto vero) e "Totale rimanenze iniziali" sparirebbero solo
            # perche' la didascalia somiglia a un rigo di pareggio.
            if control_caption(f.testo):
                diag["risultato_escluso"].append([f.id, f.percorso, str(f.valore.quantize(_C))])
            elif has_account_code(f.testo):
                # Round 2 (banco FORMETAL-TEST): un risultato con un codice conto davanti e' un
                # vero conto di patrimonio netto - durante l'anno il corrente non e' mai
                # registrato su un conto - quindi e' SEMPRE l'anno precedente, deterministico,
                # mai un candidato per l'ipotesi ambigua (che resta per le righe di quadratura
                # senza codice, "candidate current" per la classificazione del vecchio parser).
                pregresso += f.valore
                _grezzo(f)
                diag["risultato_precedente"].append([f.id, f.percorso, str(f.valore.quantize(_C))])
            else:
                ambigue.append(f)
            continue

        if f.percorso.startswith("SPP.") and _e_variazione_fondo(f.testo):
            # una variazione del fondo ammortamento letta fra i debiti e' un fondo delle immobilizzazioni: la
            # categoria la sceglie `_variazioni_fondo_alla_categoria_maggiore` (decisione del proprietario 2026-12-22)
            f.percorso = "SPA.B.II.F"
        codice = _campo_di_conto(f.percorso, f.testo)
        if codice is None and f.percorso == "CE.A":
            # «A) Valore della produzione» senza A.1-A.5 (un figlio letto lo avrebbe gia' escluso
            # come padre, sopra): la stessa regola di da_coppie (decisione del proprietario
            # 2026-11-19), ricavi delle vendite dichiarati. Mancava su questo percorso: uno schema
            # abbreviato letto «a conti» (budget_1774/1790) restava coi soli costi e veniva
            # rifiutato come lettura non riuscita.
            codice = "ce01"
            diag["valore_produzione_non_dettagliato"].append(str(f.valore.quantize(_C)))
        if codice is None:
            diag["non_mappati"].append([f.id, f.percorso, str(f.valore.quantize(_C))])
            continue
        codice = _rimanenze_per_natura(f, codice, diag)
        if famiglia(codice) in ("att", "pas"):
            _grezzo(f)
        per_famiglia[famiglia(codice)].append((f, codice, False))
    diag["variazioni_fondo"] = _variazioni_fondo_alla_categoria_maggiore(per_famiglia.get("att", []))
    importi = defaultdict(Decimal)
    convenzioni_colonna_unica = (
        _convenzione_costi([(None, f.valore, c) for f, c, _t in per_famiglia.get("cos", ())]),
        _convenzione_ricavi([(None, f.valore, c) for f, c, _t in per_famiglia.get("ric", ())]))
    for fam, elementi in per_famiglia.items():
        if fam in ("cos", "ric"):
            # Fix round 2 (ruling del proprietario, 2026-09-28): "la colonna decide, contro la
            # famiglia del campo" - lo stesso principio del voto di lato SP (applica_lato),
            # applicato al CE. Si vota per CONTEGGIO (mai per euro: budget_624, 5 conti veri su
            # "L" contro 1 solo fuori posto su "R" da 1.468.999,24 - pesare in euro fa vincere
            # l'unico conto sbagliato) quale corsia e' normale per "cos", quale per "ric". Una
            # foglia sulla propria colonna normale porta il segno letto COSI' COM'E' (un importo
            # gia' negativo dentro la propria colonna resta una vera contropartita, mai
            # "raddrizzato" a positivo); una foglia sulla colonna dell'ALTRA famiglia e' sempre
            # una riduzione (-abs), a prescindere dal segno letto - fisicamente fuori posto,
            # quindi il segno letto da solo non e' piu' attendibile. ce10 conta come "cos" (un
            # costo, sp05a lato materie prime), ce02/ce03 come "ric" (RICAVI): nessuna eccezione
            # "a segno libero" qui - quella esiste solo in modo "legge" (da_coppie), dove non
            # c'e' alcuna colonna fisica da cui dedurre nulla.
            if not due_lati:
                # Colonna unica: _corsia degenera al segno stesso (nessuna colonna fisica da
                # cui dedurre nulla - un "voto" qui sarebbe un voto sul segno letto, che e'
                # esattamente cio' che non ci si puo' fidare), quindi ogni campo a segno fisso
                # prende il valore assoluto (test preesistente, colonna_unica: CE.A.1 letto -60
                # e' comunque un ricavo vero, +60,00). I campi a segno libero no
                # (``_segno_ce_colonna_unica``, giro di dicembre 2026, slug ``ce10-segno-perso``):
                # una variazione stampata col meno e' una variazione negativa, e col valore
                # assoluto l'utile si spostava di 2x il suo importo.
                for f, codice, _t in elementi:
                    v = _segno_ce_colonna_unica(f, codice, convenzioni_colonna_unica)
                    if v != f.valore:
                        diag["ce_segno_forzato"].append(
                            [f.id, codice, str(f.valore.quantize(_C)), str(v.quantize(_C))])
                    importi[codice] += v
                continue
            # Il voto NON include le foglie tradotte da riclassifica_ignote (terzo campo True):
            # sono per costruzione conti che il classificatore diretto ha rinunciato a
            # instradare, spesso proprio perche' fisicamente fuori posto (ce01_return/
            # ce13_cost/ce10_close) - lasciarle votare la propria stessa colonna falserebbe il
            # voto con un pareggio auto-riferito (test preesistente, ce10_close: un solo altro
            # conto "cos" vero contro questa foglia stessa, 1 a 1 invece di una maggioranza
            # chiara). Il segno si applica comunque a TUTTE le foglie della famiglia, tradotte
            # incluse: solo il voto le esclude, non l'esito.
            voti_colonna = Counter()
            for f, codice, tradotta in elementi:
                if tradotta:
                    continue
                voti_colonna[(famiglia(codice), _corsia(f, due_lati))] += 1
            normale = {}
            for sez in ("cos", "ric"):
                candidati = [(v, k) for (s, k), v in voti_colonna.items() if s == sez]
                if candidati:
                    normale[sez] = max(candidati)[1]
            for f, codice, _t in elementi:
                corsia = _corsia(f, due_lati)
                atteso = normale.get(famiglia(codice))
                # Fuori colonna l'importo cambia segno UNA volta: una riga gia' negativa nella
                # colonna opposta (sopravvenienza attiva stampata fra i costi, budget_1429)
                # torna positiva. -abs() la ribaltava due volte: 2x l'importo sull'utile.
                v = f.valore if (atteso is None or corsia == atteso) else -f.valore
                if v != f.valore:
                    diag["ce_segno_forzato"].append(
                        [f.id, codice, str(f.valore.quantize(_C)), str(v.quantize(_C))])
                importi[codice] += v
            continue
        # SP (att/pas): voto per CONTEGGIO invariato (Task 22, G2 originale) - qui un fondo/una
        # contropartita di lato restano un voto fra conti fisicamente sullo stesso prospetto,
        # non toccato dal ruling sul segno CE.
        voti_corsia, euro_corsia = Counter(), Counter()
        voti_segno, euro_segno = Counter(), Counter()
        for f, _, _t in elementi:
            if e_fondo(f.percorso) or f.id in irrisolti_ids:
                continue
            if due_lati and e_netto(f.percorso):
                # su un prospetto Dare/Avere il capitale/riserve/risultato non deve pesare sul
                # voto delle altre voci passive: un utile grande, stampato Avere per natura,
                # sposterebbe il "lato normale" della famiglia e farebbe girare di segno un
                # debito vero. A colonna unica (senza Dare/Avere) resta nel voto come sempre.
                continue
            corsia, positivo = (_corsia(f, True) if due_lati else 0), f.valore >= 0
            voti_corsia[corsia] += 1
            euro_corsia[corsia] += abs(f.valore)
            voti_segno[positivo] += 1
            euro_segno[positivo] += abs(f.valore)
        corsia_n = (max(voti_corsia, key=lambda k: (voti_corsia[k], euro_corsia[k]))
                    if voti_corsia else 0)
        positivo_n = (max(voti_segno, key=lambda k: (voti_segno[k], euro_segno[k]))
                      if voti_segno else True)
        for f, codice, _t in elementi:
            if due_lati and e_netto(f.percorso):
                # colonna=lato NON vale per capitale/riserve/risultato: un utile e una perdita
                # hanno naturalmente lato invertito. Nessuna contropartita per ribaltarli: il
                # valore letto porta gia' il segno giusto (una perdita e' negativa).
                importi[codice] += f.valore
                continue
            v = abs(f.valore)
            if e_fondo(f.percorso):
                contro = True
            elif f.id in irrisolti_ids:
                # gia' sul lato giusto (la colonna l'ha deciso in applica_lato): il voto di
                # famiglia non lo deve piu' ribaltare.
                contro = False
            else:
                corsia = _corsia(f, True) if due_lati else 0
                contro = (corsia != corsia_n) ^ ((f.valore >= 0) != positivo_n)
            importi[codice] += -v if contro else v
    if pregresso:
        importi["sp12g"] += pregresso.quantize(_C)
    diag["conti_sospetti"] = conti_sospetti(
        Conto(f.id, f.testo or "", (), codice, abs(f.valore))
        for fam in ("att", "pas") for f, codice, _t in per_famiglia.get(fam, ()) if not e_fondo(f.percorso))
    diag["immobilizzazioni_solo_totale"] = _immobilizzazioni_solo_totale(importi)
    bs, ce = completa(_netta_fondi_negativi(dict(importi)))
    diag["immobilizzazioni_negative"] = _immobilizzazioni_negative(bs)

    # Il risultato corrente non e' mai una somma di righe stampate: e' sempre l'utile del CE
    # gia' costruito sopra (diagnose, never fabricate - la memoria/CLAUDE.md: "The RISULTATO
    # e' la balancing figure ... derive il risultato dal CE"). Una foglia ambigua (percorso "R"
    # o "SPP.A.IX", senza codice conto, didascalia che non dice ne' precedente ne' controllo)
    # puo' pero' essere in realta' un pregresso non riconosciuto come tale: si sceglie, PER
    # OGNI FOGLIA AMBIGUA INDIPENDENTEMENTE (round 2, banco FORMETAL-TEST: due righe di
    # risultato diverse - una con codice conto, gia' instradata sopra, una senza - non sono
    # la stessa ipotesi), la combinazione corrente/precedente che fa quadrare meglio il resto
    # del foglio - mai quella che quadra peggio - e se nessuna combinazione chiude entro soglia
    # si tengono tutte "corrente" (escluse) e si lascia che la verifica dichiari lo scarto vero
    # (non e' un risultato piu' grande da inventare, e' massa mancante da recuperare altrove).
    utile_ce = calculate_ce_result(ce).net_profit.quantize(_C)
    if not ambigue:
        bs["sp13_utile_perdita"] = utile_ce
        diag["grezzo_sp"] = dict(grezzo_sp)
        return bs, ce, diag

    candidati = [[f.id, f.percorso, str(f.valore.quantize(_C))] for f in ambigue]
    importo_totale = str(sum((f.valore for f in ambigue), Decimal(0)).quantize(_C))

    # Round 3: due foglie ambigue IDENTICHE (stessa didascalia normalizzata, stesso importo,
    # nessun codice conto - altrimenti sarebbero gia' finite nel ramo deterministico) sono lo
    # stesso risultato stampato due volte (budget_132), non due conti distinti: condividono UN
    # solo destino nella ricerca combinatoria, mai una si' e una no (spaccarle inventerebbe una
    # riserva che per caso quadra il foglio). Le foglie oltre la prima di un gruppo identico si
    # dichiarano in risultato_duplicato e il gruppo pesa per l'INTERA somma quando l'ipotesi e'
    # "precedente" - la stessa somma che pooling di gruppo dava prima del round 2, ma solo per i
    # duplicati veri: due foglie con importo diverso restano due candidati indipendenti.
    gruppi: dict[tuple, list] = {}
    ordine_gruppi: list[tuple] = []
    for f in ambigue:
        chiave = (f.testo.strip().upper(), f.valore.quantize(_C))
        if chiave not in gruppi:
            gruppi[chiave] = []
            ordine_gruppi.append(chiave)
        gruppi[chiave].append(f)
    for membri in gruppi.values():
        for extra in membri[1:]:
            diag["risultato_duplicato"].append([extra.id, extra.percorso, str(extra.valore.quantize(_C))])
    gruppi_ambigui = [gruppi[chiave] for chiave in ordine_gruppi]

    if len(gruppi_ambigui) > _MAX_AMBIGUE_COMBINATORIE:
        # Troppi gruppi ambigui per provare ogni combinazione (2**n esploderebbe): si tengono
        # tutti "corrente" e si dichiara il fatto, mai un tentativo parziale non verificato.
        bs["sp13_utile_perdita"] = utile_ce
        diag["risultato_ambiguo"] = {"ipotesi": "corrente", "importo": importo_totale,
                                     "candidati": candidati, "motivo": "troppe_foglie_ambigue"}
        diag["grezzo_sp"] = dict(grezzo_sp)
        return bs, ce, diag

    def _foglio_per_assegnazione(precedenti: tuple[bool, ...]) -> dict:
        somma = sum((sum((_segno_pregresso(f, due_lati, lato_passivo, didascalia=False)
                          for f in gruppo), Decimal(0))
                    for gruppo, prec in zip(gruppi_ambigui, precedenti) if prec), Decimal(0))
        candidato = dict(bs)
        if somma:
            candidato["sp12g_utili_perdite_portati"] = (
                Decimal(candidato.get("sp12g_utili_perdite_portati", 0)) + somma).quantize(_C)
            candidato["sp12_riserve"] = (
                Decimal(candidato.get("sp12_riserve", 0)) + somma).quantize(_C)
        candidato["sp13_utile_perdita"] = utile_ce
        return candidato

    tutte_corrente = (False,) * len(gruppi_ambigui)
    bs_corrente = _foglio_per_assegnazione(tutte_corrente)
    m_corrente = misura(bs_corrente, ce, None, forma="bilancio")
    scarto_corrente = abs(m_corrente["scarto_sp"])
    s = soglia(m_corrente["attivo"])

    migliore_assegnazione, migliore_bs, migliore_scarto = tutte_corrente, bs_corrente, scarto_corrente
    for precedenti in product((False, True), repeat=len(gruppi_ambigui)):
        if precedenti == tutte_corrente:
            continue
        candidato = _foglio_per_assegnazione(precedenti)
        scarto = abs(misura(candidato, ce, None, forma="bilancio")["scarto_sp"])
        if scarto < migliore_scarto:
            migliore_assegnazione, migliore_bs, migliore_scarto = precedenti, candidato, scarto

    if migliore_assegnazione != tutte_corrente and migliore_scarto <= s:
        bs = migliore_bs
    else:
        bs, migliore_assegnazione = bs_corrente, tutte_corrente

    diag["risultato_ambiguo"] = {
        "ipotesi": "precedente" if any(migliore_assegnazione) else "corrente",
        "importo": importo_totale,
        "candidati": candidati,
    }
    if len(gruppi_ambigui) > 1:
        diag["risultato_ambiguo"]["per_foglia"] = [
            "precedente" if prec else "corrente" for prec in migliore_assegnazione]
    # Un gruppo ambiguo assegnato "precedente" entra nel pregresso (sp12g, sopra): la stessa
    # massa entra ora anche nel grezzo per lato, per lo stesso motivo (e' un vero conto di
    # patrimonio netto, solo scoperto a posteriori) - un gruppo "corrente" resta escluso dal
    # grezzo come dal foglio (sp13 viene sempre dal CE).
    for gruppo, prec in zip(gruppi_ambigui, migliore_assegnazione):
        if prec:
            for f in gruppo:
                _grezzo(f)
    diag["grezzo_sp"] = dict(grezzo_sp)
    return bs, ce, diag


def _convenzione_costi(voci) -> int:
    """La convenzione di stampa dei costi in modo "legge": +1 se il documento stampa i costi a
    segno fisso positivi (il caso normale), -1 se li stampa negativi (budget_664/115/297: ogni
    voce di costo fra parentesi, una convenzione di stampa, non un segno semantico riga per
    riga). Votata per CONTEGGIO sui soli campi CE a segno FISSO della famiglia "cos" (mai i
    campi a segno libero, ce02/ce03/ce10, che non dicono nulla sulla convenzione - il loro
    stesso segno dipende dalla convenzione, non puo' votarla) - mai per euro, stesso principio
    del voto di colonna in da_foglie."""
    segni = Counter()
    for _, v, codice in voci:
        if v != 0 and codice.startswith("ce") and famiglia(codice) == "cos" and codice not in _CE_SEGNO_LIBERO:
            segni[v < 0] += 1
    return -1 if segni.get(True, 0) > segni.get(False, 0) else 1


def _convenzione_ricavi(voci) -> int:
    """+1 se il documento stampa i ricavi a segno fisso (ce01, ce04) positivi, -1 se li stampa
    negativi: voto per CONTEGGIO, come ``_convenzione_costi``. Decide il segno di ce02/ce03."""
    segni = Counter()
    for _, v, codice in voci:
        if v != 0 and codice.startswith("ce") and famiglia(codice) == "ric" and codice not in _CE_SEGNO_LIBERO:
            segni[v < 0] += 1
    return -1 if segni.get(True, 0) > segni.get(False, 0) else 1


def da_coppie(coppie):
    """Schema di legge: coppie (percorso, importo) come stampate. Un percorso che ha un discendente
    fra le coppie e' un totale e cade; una voce ripetuta conta una volta; un fondo si sottrae.

    A differenza di ``da_foglie`` (modo "conti"), qui non c'e' alcuna colonna fisica da cui
    dedurre un lato: il percorso e' gia' la voce di legge (non un mastro di ledger), quindi non
    c'e' mai una didascalia di rettifica da leggere (``_e_rettifica_esplicita`` non trova mai
    nulla: ``da_coppie`` non porta testo). Un campo CE a segno fisso prende il valore assoluto;
    un campo a segno libero (``_CE_SEGNO_LIBERO``: ce02, ce03, ce10, ce16) prende il segno letto
    MOLTIPLICATO per la convenzione di stampa del documento (``_convenzione_costi``, fix round 2,
    2026-09-28: il fix precedente lasciava il segno libero invariato, ignorando che la stessa
    convenzione che stampa i costi negativi riguarda anche un campo a segno libero -
    budget_115/297, ce10 letto -30.517/-7.831 con costi in convenzione negativa diventa
    +30.517/+7.831)."""
    diag = {"non_mappati": [], "escluse": [], "risultato_stampato": None, "lato_corretti": 0,
            "lato_irrisolti": [], "risultato_duplicato": [], "padri_esclusi": [],
            "ce_segno_forzato": [], "valore_produzione_non_dettagliato": [], "sezione_solo_netto": []}
    # Si scarta solo la coppia IDENTICA (la stessa voce letta due volte, es. una pagina condivisa
    # fra lettura SP e CE). Lo stesso percorso con importi diversi sono voci distinte che la
    # legenda non separa (le sotto-lettere di B.III.2: budget_597 ne perdeva 26.268) e si sommano.
    viste, uniche = set(), []
    for p, v in coppie:
        if (p, Decimal(v)) not in viste:
            viste.add((p, Decimal(v)))
            uniche.append((p, Decimal(v)))
    tutti = [p for p, _ in uniche]
    # Una scadenza (.E/.O) sostituisce la sua voce solo se entro + oltre la ricompongono: un
    # «di cui entro/oltre» stampato sotto il TOTALE della sezione e attaccato dal modello alla
    # prima voce conterrebbe anche le voci sorelle, contate due volte (budget_1427, -6.439).
    # Non ricompone: resta la voce, la scadenza si dichiara e non entra.
    # Il solo «di cui oltre» minore della voce: l'oltre si tiene e il resto, senza scadenza
    # dichiarata, va a breve (budget_1434, C.II.5-quater 163.809,01 di cui oltre 262,17).
    diag["scadenza_non_riconciliata"] = []
    diag["scadenza_completata"] = []
    scadenze_scartate = set()
    resti_a_breve: list[tuple[str, Decimal]] = []
    for p in dict.fromkeys(tutti):
        if p.endswith(_SUFFISSI_SCADENZA) or e_fondo(p):
            continue
        scadenze = [p + s for s in _SUFFISSI_SCADENZA if p + s in tutti]
        if not scadenze or any(_e_discendente_vero(p, q) for q in tutti):
            continue
        voce = sum((v for q, v in uniche if q == p), Decimal(0))
        parti = sum((v for q, v in uniche if q in scadenze), Decimal(0))
        if (voce and scadenze == [p + ".O"] and parti and (parti > 0) == (voce > 0)
                and abs(parti) < abs(voce) - _TOLLERANZA_SCADENZA):
            resti_a_breve.append((p + ".E", voce - parti))
            diag["scadenza_completata"].append(
                [p, str(voce.quantize(_C)), str(parti.quantize(_C))])
        elif voce and abs(parti - voce) > _TOLLERANZA_SCADENZA:
            scadenze_scartate.update(scadenze)
            diag["scadenza_non_riconciliata"].append(
                [p, str(voce.quantize(_C)), str(parti.quantize(_C))])
    uniche += resti_a_breve
    tutti += [p for p, _ in resti_a_breve]
    # La scadenza di un percorso NON letto come voce ma con sotto-voci lette che la ricompongono
    # (SPA.C.II.E/.O accanto a C.II.1, C.II.5-quater... con la stessa somma) e' la ripartizione del
    # totale che le sotto-voci fanno gia': contarla le raddoppierebbe (budget_1427, secondo giro:
    # +4.560.773). Si scarta e si dichiara. Se le sotto-voci non la ricompongono (budget_1435: la
    # sola C.II.5-ter a zero) la scadenza e' l'unica lettura del totale e resta.
    diag["scadenza_del_totale"] = []
    for base in dict.fromkeys(q[:-2] for q in tutti if q.endswith(_SUFFISSI_SCADENZA)):
        if "." not in base or base in tutti:
            continue        # "SPP.E" sono i ratei e risconti, una sezione: non una scadenza
        figli = {q for q in tutti if _e_discendente_vero(base, q)}
        # le foglie fra le sotto-voci: un figlio che ha a sua volta sotto-voci lette e' un totale
        foglie = [q for q in figli if not any(_e_discendente_vero(q, x) for x in figli)]
        scadenze = [base + s for s in _SUFFISSI_SCADENZA if base + s in tutti]
        parti = sum((v for q, v in uniche if q in scadenze), Decimal(0))
        somma_figli = sum((v for q, v in uniche if q in foglie), Decimal(0))
        if not foglie or abs(somma_figli - parti) > _TOLLERANZA_SCADENZA:
            continue
        scadenze_scartate.update(scadenze)
        diag["scadenza_del_totale"].append([base, str(parti.quantize(_C))])
    voci: list[tuple[str, Decimal, str]] = []
    for p, v in uniche:
        if e_risultato(p):
            diag["risultato_stampato"] = str(v.quantize(_C))
            continue
        if p in scadenze_scartate:
            continue
        # Il padre cade per le sue sotto-voci lette, ma solo se almeno una porta un importo: sotto-voci tutte a zero
        # («di cui» vuoti, scadenze a zero) non lo ricompongono, e scartarlo faceva sparire la voce senza dirlo
        # (budget_1720: «D) Debiti» letto con le sotto-voci a zero, sp16 = 0).
        if any(q != p and q.startswith(p + ".") and not e_fondo(q) and q not in scadenze_scartate
               and any(v2 for q2, v2 in uniche if q2 == q)
               for q in tutti):
            continue
        codice = _campo_di_conto(p)
        if codice is None and p == "CE.A":
            # «A) Valore della produzione» stampato senza A.1-A.5 (nessuna sotto-voce letta: altrimenti
            # il padre e' gia' caduto sopra). Decisione del proprietario 2026-11-19: va nei ricavi delle
            # vendite, dichiarato; l'utente lo ripartisce in Rettifiche. Prima finiva in non_mappati e
            # il CE restava coi soli costi (budget_1772/1774: milioni di sbilancio).
            codice = "ce01"
            diag["valore_produzione_non_dettagliato"].append(str(v.quantize(_C)))
        if codice is None and p in ("CE.C", "CE.D") and v:
            # «C) Proventi e oneri finanziari -40» (o la D) stampata col solo netto, senza le voci
            # 15-17 (18-19): il CE micro e abbreviato. Nessun campo per la sezione intera: il netto va
            # sulla voce del suo verso - proventi (ce14) o oneri (ce15), rivalutazioni (ce17a) o
            # svalutazioni (ce17b) - e si dichiara. E' massa letta a cui si da' un nome, non un tappo;
            # prima finiva in non_mappati e l'utile del CE si spostava di tanto.
            codice = {("CE.C", True): "ce14", ("CE.C", False): "ce15",
                      ("CE.D", True): "ce17a", ("CE.D", False): "ce17b"}[(p, v > 0)]
            diag["sezione_solo_netto"].append([p, codice, str(v.quantize(_C))])
        if codice is None:
            diag["non_mappati" if p not in ("X", "R") else "escluse"].append([p, p, str(v.quantize(_C))])
            continue
        voci.append((p, v, codice))

    convenzione = _convenzione_costi(voci)
    convenzione_ricavi = _convenzione_ricavi(voci)

    importi = defaultdict(Decimal)
    for p, v, codice in voci:
        if e_fondo(p):
            importi[codice] += -abs(v)
            continue
        if famiglia(codice) in ("cos", "ric"):
            v_applicato = _segno_ce_legge(codice, v, "", convenzione, convenzione_ricavi)
            if v_applicato != v:
                diag["ce_segno_forzato"].append(
                    [p, codice, str(v.quantize(_C)), str(v_applicato.quantize(_C))])
            importi[codice] += v_applicato
            continue
        importi[codice] += v
    diag["immobilizzazioni_solo_totale"] = _immobilizzazioni_solo_totale(importi)
    bs, ce = completa(_netta_fondi_negativi(dict(importi)))
    diag["immobilizzazioni_negative"] = _immobilizzazioni_negative(bs)
    diag["imposte_segno_dal_risultato"] = _imposte_col_segno_stampato(ce, diag)
    return bs, ce, diag


# Lo scarto ammesso fra l'utile del CE e il «21) Utile (Perdita)» stampato: gli schemi abbreviati stampano
# all'euro, e la somma di voci arrotondate puo' scostarsi di un euro dal risultato arrotondato.
_TOLLERANZA_RISULTATO = Decimal("1")


def _imposte_col_segno_stampato(ce: dict, diag: dict) -> list | None:
    """Le imposte stampate negative tornano negative quando e' il risultato stampato a dirlo.

    ``ce20`` sta fra i campi a segno fisso: molti documenti stampano le imposte col meno solo per
    presentazione, come gli oneri finanziari. Ma con le imposte anticipate (una perdita fiscale
    riportabile) il «20) Imposte sul reddito» e' davvero un provento, e il valore assoluto lo
    trasforma in un costo: l'utile del CE si sposta di due volte le imposte rispetto al risultato
    stampato (SUP-18, #68). Il segno letto si rimette solo se
    con lui l'utile del CE chiude sul «21) Utile (Perdita)» stampato e col valore assoluto no: e'
    il totale stampato a decidere, non la didascalia. Restituisce [letto, forzato, risultato
    stampato] quando corregge, None altrimenti.
    """
    stampato = diag.get("risultato_stampato")
    righe = [r for r in diag.get("ce_segno_forzato", []) if r[1] == "ce20"]
    if stampato is None or not righe:
        return None
    campo = NOMI["ce20"]
    forzato = ce.get(campo, Decimal(0))
    letto = forzato + sum((Decimal(r[2]) - Decimal(r[3]) for r in righe), Decimal(0))
    stampato = Decimal(stampato)
    utile_forzato = calculate_ce_result(ce).net_profit
    utile_letto = calculate_ce_result({**ce, campo: letto}).net_profit
    if (abs(utile_letto - stampato) <= _TOLLERANZA_RISULTATO
            and abs(utile_forzato - stampato) > _TOLLERANZA_RISULTATO):
        ce[campo] = letto
        return [str(letto.quantize(_C)), str(forzato.quantize(_C)), str(stampato.quantize(_C))]
    return None


# Oltre questo numero di fondi candidati le combinazioni (2**n) non si provano: nessuna
# correzione, come per le foglie ambigue (_MAX_AMBIGUE_COMBINATORIE).
_MAX_FONDI_CANDIDATI = 6


def fondi_gia_nettati(coppie, importi_stampati, totale_attivo) -> list[str]:
    """I fondi (.F) che il modello ha restituito accanto a una voce che li ha GIA' sottratti.

    Uno schema di legge con i conti sotto stampa sulla didascalia il netto e sotto i conti
    il lordo e i fondi: se il modello prende il netto della didascalia E il fondo dei conti,
    da_coppie lo sottrae due volte (budget_1443: crediti verso clienti 312.535,86 netti meno
    277.220,78 di fondi gia' dentro). Un fondo e' candidato solo quando l'importo della sua
    voce e' una cifra stampata dal documento o manca (un lordo ricostruito sommando i conti no),
    e si toglie solo se senza di lui l'attivo chiude al centesimo sul Totale Attivo stampato,
    con UNA sola combinazione di fondi che lo fa: e' massa letta che si smette di contare due
    volte, non un tappo. Nessun totale stampato, attivo che chiude gia', o piu' combinazioni
    possibili: nessuna correzione (un controllo che manca non decide)."""
    from itertools import combinations
    if totale_attivo is None:
        return []
    totale = Decimal(totale_attivo)
    stampati = {abs(Decimal(v)).quantize(_C) for v in importi_stampati}
    viste, uniche = set(), []
    for p, v in coppie:
        if (p, Decimal(v)) not in viste:
            viste.add((p, Decimal(v)))
            uniche.append((p, Decimal(v)))

    def _attivo(cs) -> Decimal:
        bs, _ce, _diag = da_coppie(cs)
        return misura(bs, {})["attivo"]

    if abs(_attivo(uniche) - totale) <= _C:
        return []
    candidati, locali = [], []
    for q in dict.fromkeys(p for p, _ in uniche if e_fondo(p) and lato_di(p) == "att"):
        # Candidato: la voce e' una cifra stampata (gia' netta), oppure manca o vale zero (il
        # fondo non ha un lordo letto da cui sottrarsi, budget_1440). Un lordo ricostruito dal
        # modello sommando i conti non e' stampato: quel fondo resta.
        voce = sum((v for p, v in uniche if p == q[:-2]), Decimal(0))
        fondo = sum((v for p, v in uniche if p == q), Decimal(0))
        if voce and abs(voce).quantize(_C) in stampati                 and (abs(voce) + abs(fondo)).quantize(_C) in stampati:
            # prova locale (budget_1433/1434): netto della voce + fondo = un lordo stampato, la
            # voce e' gia' netta; si decide senza aspettare che l'attivo chiuda, cosi' un altro
            # errore indipendente non blocca questa correzione
            locali.append(q)
        elif not voce or abs(voce).quantize(_C) in stampati:
            candidati.append(q)
    resto = [c for c in uniche if c[0] not in locali]
    if not candidati or len(candidati) > _MAX_FONDI_CANDIDATI:
        return locali
    chiudono = [list(gruppo) for n in range(1, len(candidati) + 1)
                for gruppo in combinations(candidati, n)
                if abs(_attivo([c for c in resto if c[0] not in gruppo]) - totale) <= _C]
    return locali + (chiudono[0] if len(chiudono) == 1 else [])
