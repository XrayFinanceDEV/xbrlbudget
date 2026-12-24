"""Righe di un elenco di conti: saldo, segno, totali esclusi perche' somma di righe vicine.

La struttura fisica delle righe viene dal lettore del repo (collect_source_rows: rotazione,
righe fisiche, sezioni contrapposte, colonne SAP). Qui si sceglie il saldo e si tolgono i
totali: il totale stampato decide, mai il prefisso del codice di conto.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace

from importers.lettore.importi import intero_con_valuta

_AMT = re.compile(r"^\(?-?(\d{1,3}(\.\d{3})+|\d+),\d{2}\)?-?$")
_MIGLIAIA = re.compile(r"^\(?-?\d{1,3}(\.\d{3})+\)?-?$")
_AMT_TESTO = re.compile(r"\s+\(?-?[\d.]+,\d{2}\)?-?(\s+[DA](?=\s|$))?")


@dataclass
class Riga:
    id: str
    pagina: int
    lato: str
    testo: str
    valore: Decimal | None
    sezione: str = ""
    mastro: str | None = None
    totale: bool = False
    percorso: str | None = None
    # riga di un partitario che ripete un conto gia' letto nel prospetto (escludi_partitari)
    ripetuta: bool = False
    # subtotale ad asterischi accanto ai suoi conti (escludi_subtotali) o riga dei conti d'ordine (escludi_conti_d_ordine)
    esclusa: bool = False


def _dec(t: str) -> Decimal:
    # la parentesi e' un segno solo se si chiude: "(5.367,37" aperta e' una nota della
    # descrizione (budget_1450), non un negativo
    negativo = t.startswith("-") or t.endswith("-") or (t.startswith("(") and t.endswith(")"))
    v = Decimal(t.strip("()-").replace(".", "").replace(",", "."))
    return -v if negativo else v


def importi(testo: str) -> list[tuple[Decimal, str]]:
    toks = testo.replace("_", "").split()
    out = []
    for i, t in enumerate(toks):
        if _e_importo(t) or intero_con_valuta(toks, i):
            dopo = toks[i + 1] if i + 1 < len(toks) else ""
            out.append((_dec(t), dopo if dopo in ("D", "A") else ""))
    return out


def etichetta(testo: str) -> str:
    return re.sub(r"\s+", " ", _AMT_TESTO.sub("", " " + testo.replace("_", ""))).strip()


def regola_colonna(ruoli: list[str]) -> dict:
    for ruolo in ("saldo_corrente", "saldo_finale"):
        if ruolo in ruoli:
            return {"n": len(ruoli), "k": ruoli.index(ruolo)}
    return {}


def regola_colonna_certa(ruoli: list[str]) -> dict:
    """Come ``regola_colonna``, ma solo quando il ruolo del saldo compare una volta sola: quattro colonne tutte
    «saldo_finale» non dicono quale delle quattro lo sia, e la prima (il saldo iniziale, dicembre 2026) non e' una
    risposta."""
    regola = regola_colonna(ruoli)
    return regola if regola and ruoli.count(ruoli[regola["k"]]) == 1 else {}


_TRATTINI = {"-", "–", "—"}


def _e_importo(t: str) -> bool:
    return bool(_AMT.match(t) or _MIGLIAIA.match(t))


def celle_in_coda(testo: str, meno_staccato: bool = False) -> list[tuple[Decimal, str] | None]:
    """Le celle stampate in coda alla riga, nell'ordine di stampa: un importo (valore, marcatore D/A) o None per un
    trattino («-», la cella vuota di un prospetto). Ci si ferma alla prima parola che non e' un importo, un trattino,
    un marcatore o una valuta: la descrizione. Con ``meno_staccato`` un trattino subito davanti a un importo senza
    segno ne e' il meno, stampato a parte («- 4.000»: una cella sola, negativa)."""
    toks = testo.replace("_", "").split()
    celle: list[tuple[Decimal, str] | None] = []
    i = len(toks) - 1
    while i >= 0:
        t = toks[i]
        prima = toks[i - 1] if i else ""
        if t in ("D", "A") and _e_importo(prima):
            celle.append((_dec(prima), t))
            i -= 2
        elif _e_importo(t) or intero_con_valuta(toks, i):
            v = _dec(t)
            if meno_staccato and i and prima in _TRATTINI and v > 0:
                celle.append((-v, ""))
                i -= 2
            else:
                celle.append((v, ""))
                i -= 1
        elif t in _TRATTINI:
            celle.append(None)
            i -= 1
        elif t.lower().strip(".:") in _VALUTA:
            i -= 1
        else:
            break
    return celle[::-1]


def trattini_come_celle(testi: list[str], regola: dict) -> bool:
    """Il documento stampa «-» per una cella vuota: almeno una riga chiude con un trattino al posto dell'ultima cella,
    con tante celle quante colonne («Altre - -»). Un meno staccato sta sempre davanti a un importo, mai in coda: senza
    questa prova un trattino resta testo, come sempre."""
    n = regola.get("n") if regola else None
    if not n or n < 2:
        return False
    for t in testi:
        coda = celle_in_coda(t)
        if len(coda) == n and coda[-1] is None:
            return True
    return False


def meno_staccati_nel_documento(file_path: str) -> bool:
    """Il documento stampa il meno staccato dall'importo (una colonna di segni, «- 4.000»): lo decide la geometria del
    lettore (`lettore.righe.leggi_pdf`, forme «meno-staccato»/«meno-colonna»), che tiene quella forma solo se un totale
    stampato la conferma. Un trattino che chiude la descrizione («Ricavi art. 8 - 300,00») non e' un segno, e
    senza questa prova un trattino resta testo, come sempre. Un errore di lettura vale «no»."""
    try:
        from importers.lettore.righe import leggi_pdf
        return bool(leggi_pdf(file_path).profilo.negativi & {"meno-staccato", "meno-colonna"})
    except Exception:  # noqa: BLE001 - nessuna prova, nessun segno
        return False


def saldo(riga, regola: dict, trattini: bool = False, meno_staccato: bool = False) -> Decimal | None:
    """Il saldo della riga sulla colonna della ``regola``. Con ``trattini`` (il documento stampa «-» per la cella
    vuota, `trattini_come_celle`) le celle si contano per posizione, trattini compresi: «Rimanenze - 1.500,00» con
    due colonne ha la corrente vuota, e l'importo e' dell'anno precedente (prima il conteggio dei soli importi lo
    portava sulla corrente).

    Con ``meno_staccato`` (il documento stampa i segni a parte, `meno_staccati_nel_documento`) un trattino subito
    davanti all'importo («- 4.000») e' il segno della sua cella quando, letto cosi', la riga ha tante celle quante
    colonne: prima l'importo arrivava positivo. Il conteggio decide fra i due modi di leggere un trattino: «Merci -
    900,00» su due colonne sono due celle (la corrente vuota), «Utile - 4.000» su una colonna sola e' una cella
    negativa."""
    vs = importi(riga.text)
    if not vs:
        return None
    coda = celle_in_coda(riga.text, meno_staccato=True) if regola and meno_staccato else []
    if coda and len(coda) == regola["n"] and None not in coda and coda != celle_in_coda(riga.text):
        v, m = coda[regola["k"]]
        v = -abs(v) if m == "A" else v
        return v.quantize(Decimal("0.01"))
    if trattini and regola and len(vs) < regola["n"]:
        coda = celle_in_coda(riga.text)
        if len(coda) == regola["n"] and any(c is None for c in coda):
            cella = coda[regola["k"]]
            if cella is None:
                return None
            v, m = cella
            v = -abs(v) if m == "A" else v
            return v.quantize(Decimal("0.01"))
    if not regola:
        v, m = vs[-1]
    elif len(vs) == regola["n"]:
        v, m = vs[regola["k"]]
    elif regola["k"] == regola["n"] - 1:
        v, m = vs[-1]
    elif regola["k"] == 0:
        v, m = vs[0]
    else:
        return None
    v = -abs(v) if m == "A" else v
    return v.quantize(Decimal("0.01"))


def _per_lato(righe: list[Riga]) -> dict[str, list[Riga]]:
    per_lato: dict[str, list[Riga]] = defaultdict(list)
    for r in righe:
        r.totale, r.mastro = False, None
        if r.valore is not None:
            per_lato[r.lato].append(r)
    return per_lato


def _valori_per_lato(righe: list[Riga]) -> dict[str, list[Decimal]]:
    """Come _per_lato, ma solo i valori: per contare senza mai copiare le Riga."""
    per_lato: dict[str, list[Decimal]] = defaultdict(list)
    for r in righe:
        if r.valore is not None:
            per_lato[r.lato].append(r.valore)
    return per_lato


def _lista_concatenata(vivo: list[bool]) -> tuple[list[int], list[int]]:
    """nxt/prv sulle sole posizioni vive, saltando le altre: n (fuori lista) e -1 come
    sentinelle di fine e inizio."""
    n = len(vivo)
    nxt, prv = [n] * n, [-1] * n
    precedente = -1
    for i in range(n):
        if vivo[i]:
            if precedente != -1:
                nxt[precedente] = i
            prv[i] = precedente
            precedente = i
    return nxt, prv


def _trova_totali(valori: list[Decimal], vivo: list[bool], direzione: int, kmin: int) -> list[tuple[int, list[int]]]:
    """Una sola passata, senza riavvii dopo ogni marcatura: ascendente per la direzione -1 (i
    figli sono prima; una rimozione conta solo per i candidati dopo, mai per quelli gia'
    passati), discendente per la direzione +1 (simmetrico, i figli sono dopo). Il punto fisso
    e' identico al riavvio-a-ogni-marcatura, perche' la marcatura di un candidato dipende solo
    dalle posizioni gia' visitate in quest'ordine: una lista concatenata rende O(1) la
    rimozione e il passo al vivo successivo, col tetto di 80 membri per candidato.

    Solo conteggio, usa e getta (_conta_forzata): il candidato trovato esce dalla lista viva
    per sempre, mai riabilitato come addendo - qui basta sapere QUANTO marcherebbe questa sola
    direzione, non costruire una gerarchia vera. La marcatura reale sta in ``_risolvi_totali``."""
    n = len(valori)
    nxt, prv = _lista_concatenata(vivo)
    passo = prv if direzione == -1 else nxt
    ordine = range(n) if direzione == -1 else range(n - 1, -1, -1)
    trovati: list[tuple[int, list[int]]] = []
    for i in ordine:
        if not vivo[i] or not valori[i]:
            continue
        s, j, membri = Decimal(0), passo[i], []
        while j != -1 and j != n and len(membri) < 80:
            s += valori[j]
            membri.append(j)
            if len(membri) >= kmin and s == valori[i]:
                vivo[i] = False
                a, b = prv[i], nxt[i]
                if a != -1:
                    nxt[a] = b
                if b != n:
                    prv[b] = a
                trovati.append((i, membri))
                break
            j = passo[j]
    return trovati


def _cerca_membri(valori: list[Decimal], passo: list[int], i: int, kmin: int) -> list[int] | None:
    """Cammina da ``passo[i]`` accumulando membri vivi finche' la somma non tocca
    ``valori[i]`` (con almeno ``kmin`` membri) o il cammino finisce/eccede il tetto. Non muta
    nulla: solo lettura di ``valori``/``passo``, cosi' si puo' usare sia per il candidato
    principale sia per un tentativo di risoluzione su un suo membro, senza intrecciare gli
    effetti collaterali dei due."""
    n = len(valori)
    s, j, membri = Decimal(0), passo[i], []
    while j != -1 and j != n and len(membri) < 80:
        s += valori[j]
        membri.append(j)
        if len(membri) >= kmin and s == valori[i]:
            return membri
        j = passo[j]
    return None


def _marca_come_totale(seq: list["Riga"], vivo: list[bool], candidabile: list[bool],
                       passo: list[int], i: int, membri: list[int]) -> None:
    """Applica un match gia' trovato: ``i`` resta vivo come addendo per il livello sopra, i
    suoi membri escono dalla lista viva per sempre. Isolata da ``_cerca_membri`` cosi' la
    stessa mutazione serve sia per il candidato principale di ``_risolvi_totali`` sia per la
    risoluzione on-demand di un suo membro."""
    seq[i].totale = True
    candidabile[i] = False
    for mi in membri:
        seq[mi].mastro = seq[mi].mastro or seq[i].testo
        vivo[mi] = False
    # i resta vivo (non si tocca): il suo passo salta oltre i membri appena spesi, cosi' un
    # candidato successivo nella stessa scansione che attraversa i lo trova come un unico
    # addendo, mai come i suoi vecchi membri.
    passo[i] = passo[membri[-1]]


def _risolvi_totali(seq: list["Riga"], valori: list[Decimal], vivo: list[bool],
                    candidabile: list[bool], direzione: int, kmin: int) -> int:
    """Come ``_trova_totali``, ma marca SUBITO ogni candidato trovato, nella stessa passata:
    il totale resta al suo posto nella lista concatenata (mai spliciato fuori) - solo i suoi
    membri escono, per sempre - cosi' un candidato piu' in la' nella stessa scansione (un
    totale di livello superiore) lo trova gia' pronto come addendo. Senza questo, un totale di
    terzo livello scansionato nella STESSA chiamata di un totale di secondo livello non ancora
    risolto poteva "scavalcarlo" sommando le sue foglie grezze rimaste vive per coincidenza
    (mai spliciate, perche' non erano mai state la CANDIDATA di un match) invece di aspettare
    che il livello intermedio si risolvesse per primo - lasciando il livello intermedio
    (``.totale`` mai marcato) a contare due volte la propria massa. ``candidabile`` impedisce
    di ri-marcare un totale gia' risolto (mai il bersaglio di un nuovo match), ma non lo
    esclude come addendo: e' li' apposta perche' resti disponibile.

    Un pericolo simmetrico e distinto (diagnosi TM 589/590, Task 20): un membro ``mi`` di un
    match k>=2 puo' essere a sua volta un mastro a figlio unico, risolvibile solo a k=1 - una
    passata che qui non e' ancora partita (parte solo dopo, e solo se ``marca_totali`` ha
    gia' visto un gruppo vero). Se lo si consuma cosi' com'e', ``mi`` non passa mai per
    ``.totale = True`` e il suo stesso figlio, mai reclamato, resta una foglia gemella con lo
    stesso importo: la massa raddoppia. Prima di accettare il match trovato per ``i``, ogni
    membro ancora ``candidabile`` (mai risolto) ha quindi diritto a un tentativo di
    risoluzione k=1 sul posto, con lo stesso ``passo``: se risolve, ``mi`` diventa esso
    stesso un totale (mastro del proprio figlio) PRIMA di essere marcato come membro di
    ``i`` - le due cose coesistono, come per ogni totale intermedio a piu' livelli. Il
    tentativo usa solo membri gia' vivi in quel momento (mai ``i`` o gli altri membri dello
    stesso match, che sono fisicamente dall'altra parte rispetto ai figli di ``mi``), e non
    scavalca nulla: se ``mi`` non risolve, resta un membro grezzo esattamente come oggi."""
    n = len(valori)
    nxt, prv = _lista_concatenata(vivo)
    passo = prv if direzione == -1 else nxt
    ordine = range(n) if direzione == -1 else range(n - 1, -1, -1)
    marcati = 0
    for i in ordine:
        if not vivo[i] or not candidabile[i] or not valori[i]:
            continue
        membri = _cerca_membri(valori, passo, i, kmin)
        if membri is None:
            continue
        for mi in membri:
            if candidabile[mi]:
                sotto = _cerca_membri(valori, passo, mi, 1)
                if sotto is not None:
                    _marca_come_totale(seq, vivo, candidabile, passo, mi, sotto)
                    marcati += 1
        _marca_come_totale(seq, vivo, candidabile, passo, i, membri)
        marcati += 1
    return marcati


def _conta_forzata(righe: list[Riga], direzione: int) -> int:
    """Su array booleani usa e getta (mai una copia delle Riga): quante righe marcherebbe
    questa sola direzione, gruppi (k>=2) e catene (k=1) insieme. Serve solo a confrontare le
    due direzioni, mai a marcare davvero."""
    marcati = 0
    for valori in _valori_per_lato(righe).values():
        vivo = [True] * len(valori)
        marcati += len(_trova_totali(valori, vivo, direzione, 2))
        marcati += len(_trova_totali(valori, vivo, direzione, 1))
    return marcati


def _voti_apprendimento(righe: list[Riga]) -> Counter:
    """Vota la direzione dai soli gruppi (k>=2), provando entrambe le direzioni riga per
    riga: usato solo per spareggiare quando le due passate forzate per intero marcano lo
    stesso numero di righe. Da solo puo' votare la direzione sbagliata quando un gruppo
    confina con l'altro (le prime righe del gruppo vicino sommano per caso al totale di
    questo) - per questo non decide mai da solo, se non a parita'."""
    per_lato = _per_lato(deepcopy(righe))
    voti: Counter = Counter()
    for seq in per_lato.values():
        cambiato = True
        while cambiato:
            cambiato = False
            vive = [r for r in seq if not r.totale]
            for i, r in enumerate(vive):
                if not r.valore:
                    continue
                for d in (1, -1):
                    s, j, membri = Decimal(0), i + d, []
                    while 0 <= j < len(vive) and len(membri) < 80:
                        s += vive[j].valore
                        membri.append(vive[j])
                        if len(membri) >= 2 and s == r.valore:
                            r.totale = cambiato = True
                            voti[d] += 1
                            for m in membri:
                                m.mastro = m.mastro or r.testo
                            break
                        j += d
                    if r.totale:
                        break
                if cambiato:
                    break
            if cambiato:
                continue
    return voti


def marca_totali(righe: list[Riga]) -> Counter:
    """Sceglie la direzione provando le due passate forzate per intero (gruppi e catene) e
    tenendo quella che marca piu' righe: l'apprendimento a coppie da solo vota anche la
    direzione sbagliata quando un gruppo confina con l'altro (le prime righe del gruppo
    vicino sommano per caso al totale di questo - senza un confine di gruppo il voto a coppie
    non lo vede). A parita' decide l'apprendimento a coppie; se anche quello e' muto, -1
    (totale dopo i figli). Le catene di un solo figlio (k=1) contano solo se la direzione
    scelta ha trovato almeno un totale vero (k>=2) nel documento: senza un gruppo reale, due
    importi uguali in fila sono spesso una coincidenza, non un mastro (80,80 non e' il totale
    di 50).

    La marcatura vera e propria e' un punto fisso, e ogni singola passata marca gia' subito
    (``_risolvi_totali``): un totale appena trovato resta al suo posto nella lista viva come
    ADDENDO per il livello sopra, mai piu' ri-marcabile - solo i suoi figli ne escono, per
    sempre. Un totale di livello superiore scansionato piu' avanti nella STESSA passata trova
    cosi' i totali sotto di lui gia' pronti (una passata sola basta per un documento con
    livelli coerenti in una direzione: "B) Immobilizzazioni" (= I+II+III) diventa raggiungibile
    anche se I, II, III sono a loro volta totali dei propri figli, e "Totale attivo" lo e'
    rispetto a B)+C)+...). Il giro esterno (k>=2 poi k=1, ripetuto finche' non emerge piu'
    nulla) resta comunque un punto fisso vero per i casi a piu' passate (un livello k=1 che ne
    sblocca uno k>=2 sopra, o viceversa). Senza tutto questo, un totale marcato usciva dalla
    lista viva per sempre e non poteva mai fare da addendo per il livello sopra (diagnosi
    AMBIENTA 2026-09-26: B, C, D e i due totali di stato patrimoniale restavano foglie non
    riconosciute anche a pagine complete)."""
    piu, meno = _conta_forzata(righe, 1), _conta_forzata(righe, -1)
    if piu != meno:
        direzione = 1 if piu > meno else -1
    else:
        voti = _voti_apprendimento(righe)
        direzione = voti.most_common(1)[0][0] if voti else -1

    per_lato = _per_lato(righe)
    valori = {lato: [r.valore for r in seq] for lato, seq in per_lato.items()}
    vivo = {lato: [True] * len(seq) for lato, seq in per_lato.items()}
    candidabile = {lato: [True] * len(seq) for lato, seq in per_lato.items()}

    trovati_totale = 0
    gruppo_visto = False
    cambiato = True
    while cambiato:
        cambiato = False
        for lato, seq in per_lato.items():
            n2 = _risolvi_totali(seq, valori[lato], vivo[lato], candidabile[lato], direzione, 2)
            if n2:
                gruppo_visto = True
                trovati_totale += n2
                cambiato = True
        if gruppo_visto:
            for lato, seq in per_lato.items():
                n1 = _risolvi_totali(seq, valori[lato], vivo[lato], candidabile[lato], direzione, 1)
                if n1:
                    trovati_totale += n1
                    cambiato = True
    # Un blocco stampato al contrario del documento (budget_1450: mastri col totale prima dei
    # figli, poi i partitari Clienti/Fornitori col totale DOPO, su una riga senza descrizione):
    # una passata k>=2 nella direzione opposta, sulle sole righe ancora vive e solo se il
    # documento ha gia' mostrato gruppi veri nella sua. Somma al centesimo come sempre, e solo
    # una riga di totale puo' esserlo (senza descrizione o «Totale ...»): fra conti qualunque
    # una somma che torna per caso (11 + 22 = 33) non e' un totale.
    if gruppo_visto:
        for lato, seq in per_lato.items():
            di_totale = [c and (not seq[i].testo.strip()
                                or seq[i].testo.strip().upper().startswith("TOTALE"))
                         for i, c in enumerate(candidabile[lato])]
            trovati_totale += _risolvi_totali(seq, valori[lato], vivo[lato], di_totale,
                                              -direzione, 2)
    return Counter({direzione: trovati_totale}) if trovati_totale else Counter()


_VALUTA = {"euro", "eur", "€"}
_MIN_CAMPIONI_COLONNA = 8
_DISTANZA_FUORI_COLONNA = 60.0


def _importo_in_descrizione(r, riferimento: float | None) -> str | None:
    """Task 27, item 5 (diagnosi budget_243): un importo che sta DENTRO la descrizione di un conto
    («beni di valore inferiore euro 516,46») non e' un saldo. Il token e' quello che segue
    «euro»/«eur»/«€» in una riga che stampa UN SOLO importo, e che sta ben a sinistra della colonna
    degli importi della pagina (``riferimento``: il 25esimo percentile delle posizioni di tutti gli
    importi di quella pagina e lato). Una riga con piu' importi («Rettifiche per arrotondamento Euro
    393,82 1.027,37») ha la valuta come prefisso della prima colonna, e un importo allineato alle
    altre righe («Cassa Euro 239.126,40») e' una colonna con la valuta davanti: nessuno dei due si
    tocca. Senza un riferimento (pochi campioni) nessun verdetto: l'importo resta."""
    if riferimento is None or len(r.amounts) != 1 or not r.positions or len(importi(r.text)) != 1:
        # ``importi`` conta anche gli importi che il lettore fisico non vede (cifre sporche di
        # sottolineature: '703115 000 - beni inf. euro 516,46 _1_.46_1_,_8_6_', budget_615): una
        # riga che ne ha un secondo ha il saldo dopo la descrizione, mai dentro.
        return None
    toks = r.text.split()
    for i, t in enumerate(toks[1:], 1):
        if toks[i - 1].lower().strip(".:") in _VALUTA and (_AMT.match(t) or _MIGLIAIA.match(t)):
            return t if r.positions[0] < riferimento - _DISTANZA_FUORI_COLONNA else None
    return None


def _riferimenti_colonna(rows) -> dict[tuple, float]:
    """Per pagina e lato, il 25esimo percentile della posizione (x) degli importi: la colonna dei
    saldi. Solo con abbastanza campioni."""
    xs: dict[tuple, list[float]] = defaultdict(list)
    for r in rows:
        xs[(r.page, r.side)].extend(x for v, x in zip(r.amounts, r.positions) if not _intero_nudo(r, v))
    out = {}
    for chiave, v in xs.items():
        if len(v) >= _MIN_CAMPIONI_COLONNA:
            v = sorted(v)
            out[chiave] = v[len(v) // 4]
    return out


def _intero_nudo(r, v: Decimal) -> bool:
    """L'importo della riga fisica e' un intero stampato senza separatori («06001234561», il codice di un conto che il
    lettore fisico legge come numero): non e' una cella della colonna dei saldi, e non ne sposta il riferimento (con
    i codici a sinistra il 25esimo percentile cadeva sui codici, e «€ 516,46» dentro la descrizione restava un saldo:
    dicembre 2026, `saldo-per-conteggio-colonne`)."""
    return v == v.to_integral_value() and any(t.isdigit() and int(t) == abs(int(v))
                                              for t in r.text.replace("_", "").split())


def _valuta_davanti(toks: list[str], i: int) -> bool:
    """Il token ``i`` e' preceduto da una valuta: «euro», «eur», «€», oppure la «E» del capitale
    sociale in una ragione sociale («CAP. SOC. E 22.000.000,00»)."""
    prima = toks[i - 1].lower().strip(".:") if i >= 1 else ""
    if prima in _VALUTA:
        return True
    return prima == "e" and i >= 2 and toks[i - 2].lower().startswith("soc")


def _senza_importo_in_descrizione(r, riferimento: float | None) -> str:
    """Come ``_importo_in_descrizione``, sulle righe con piu' importi: un importo preceduto da una
    valuta, lontano dalla colonna della pagina, mentre un altro importo della riga sta in colonna,
    e' testo della descrizione (budget_1450, partitario: «876,48 1410000352 FIMER S.P.A. CAP. SOC.
    E 22.000.000,00», il saldo a x 57,8 sulla colonna, il capitale sociale a x 224). Restituisce il
    testo senza quel token; senza riferimento, o senza un importo in colonna, nessun verdetto."""
    if (riferimento is None or len(importi(r.text)) < 2
            or len(r.positions) != len(r.amounts)):
        return r.text
    vicino = lambda x: abs(x - riferimento) <= _DISTANZA_FUORI_COLONNA
    toks = r.text.split()
    con_valuta = [i for i, t in enumerate(toks)
                  if (_AMT.match(t.replace("_", "")) or _MIGLIAIA.match(t.replace("_", "")))
                  and _valuta_davanti(toks, i)]
    if len(con_valuta) >= len(importi(r.text)):
        return r.text       # «€ 1.229.007 € 1.095.752»: la valuta e' il prefisso di ogni colonna
    for i, t in enumerate(toks):
        t = t.replace("_", "")
        if not (_AMT.match(t) or _MIGLIAIA.match(t)) or not _valuta_davanti(toks, i):
            continue
        posizioni = [x for v, x in zip(r.amounts, r.positions) if v == _dec(t)]
        # gli altri importi veri della riga (non i codici conto), ciascuno con la sua x
        resto = " ".join(toks[:i] + toks[i + 1:])
        altre = [x for v, _ in importi(resto) for w, x in zip(r.amounts, r.positions) if w == v]
        if len(posizioni) == 1 and not vicino(posizioni[0]) and any(vicino(x) for x in altre):
            return resto
    return r.text


_RUOLI_DI_SALDO = {"saldo_corrente", "saldo_precedente", "saldo_finale", "saldo_non_rettificato"}


def _senza_colonne_di_testo(regola: dict, ruoli: list[str], testi: list[str]) -> dict:
    """I ruoli si contano solo sulle colonne di importi. Se nessuna riga letta stampa piu' di m < n importi, le prime
    n - m colonne della struttura non portano importi (la colonna «Voce» presa per una colonna di valori, dicembre
    2026): si tolgono, purche' nessuna sia un saldo e la colonna del saldo resti fra le altre. Altrimenti la regola
    resta quella di sempre."""
    if not regola:
        return regola
    n, k = regola["n"], regola["k"]
    m = max((len(importi(t)) for t in testi), default=0)
    togli = n - m
    if m == 0 or togli <= 0 or k < togli or any(r in _RUOLI_DI_SALDO for r in ruoli[:togli]):
        return regola
    return {"n": m, "k": k - togli}


def righe_da_pdf(file_path: str, pagine: set[int] | None, ruoli: list[str],
                 ocr_text: str | None = None) -> list[Riga]:
    from importers.detail_enrichment import collect_source_rows
    regola = regola_colonna(ruoli)
    out = []
    rows = collect_source_rows(file_path, ocr_text=ocr_text)
    lette = [r for r in rows if not pagine or r.page in pagine]
    regola = _senza_colonne_di_testo(regola, ruoli, [r.text for r in lette])
    trattini = trattini_come_celle([r.text for r in lette], regola)
    # la geometria del lettore si chiede solo se una riga ha un trattino subito davanti a un importo in coda
    meno = bool(regola) and not ocr_text and any(
        celle_in_coda(r.text, meno_staccato=True) != celle_in_coda(r.text) for r in lette) \
        and meno_staccati_nel_documento(file_path)
    riferimenti = _riferimenti_colonna(rows)
    for r in rows:
        if pagine and r.page not in pagine:
            continue
        in_descrizione = _importo_in_descrizione(r, riferimenti.get((r.page, r.side)))
        if in_descrizione:
            # L'importo resta nella descrizione, e il saldo della riga non c'e': ne' la
            # lettura per colonna ne' la sottrazione dell'importo dall'etichetta lo vedono.
            out.append(Riga(id=r.id, pagina=r.page, lato=r.side, testo=re.sub(r"\s+", " ", r.text).strip(),
                            valore=None, sezione=r.statement))
            continue
        in_colonna = _senza_importo_in_descrizione(r, riferimenti.get((r.page, r.side)))
        out.append(Riga(id=r.id, pagina=r.page, lato=r.side, testo=etichetta(r.text),
                        valore=saldo(SimpleNamespace(text=in_colonna), regola, trattini, meno),
                        sezione=r.statement))
    escludi_conti_d_ordine(out)
    marca_totali([r for r in out if not r.esclusa])
    escludi_partitari(out)
    escludi_subtotali(out)
    return out


def foglie(righe: list[Riga]) -> list[Riga]:
    return [r for r in righe if r.valore is not None and not r.totale and r.testo
            and not r.ripetuta and not r.esclusa]


_APRE_SEZIONE = re.compile(r"^(?:stato patrimoniale|conto economico|situazione (?:patrimoniale|economica)"
                           r"|a\W*valore della produzione)\b")


def escludi_conti_d_ordine(righe: list[Riga]) -> list[Riga]:
    """I conti d'ordine non si importano mai (decisione del proprietario 2026-12-22, n. 6): sotto il titolo «CONTI
    D'ORDINE», anche spezzato fra le due meta' di un prospetto a sezioni contrapposte («CONTI» a sinistra, «D'ORDINE»
    a destra), le righe di ciascun lato della pagina sono escluse fino a un titolo di sezione («CONTO ECONOMICO»,
    «A) VALORE DELLA PRODUZIONE») o alla fine della pagina. Un titolo con un importo («50/10/*** CONTI D'ORDINE
    5.000,00», un mastro del gestionale) non apre nulla."""
    from importers.subtotali_stampati import titolo_conti_d_ordine, titolo_spezzato

    per_lato: dict[tuple[int, str], list[Riga]] = defaultdict(list)
    for r in righe:
        per_lato[(r.pagina, r.lato)].append(r)
    escluse: list[Riga] = []
    for (pagina, lato), seq in per_lato.items():
        altri = [r for (p, l), s in per_lato.items() if p == pagina and l != lato for r in s if r.valore is None]
        inizio = None
        for k, r in enumerate(seq):
            if r.valore is not None:
                continue
            if titolo_conti_d_ordine(r.testo) or any(
                    titolo_spezzato(*((r.testo, a.testo) if lato < a.lato else (a.testo, r.testo))) for a in altri):
                inizio = k
                break
        if inizio is None:
            continue
        for r in seq[inizio + 1:]:
            if r.valore is None and _APRE_SEZIONE.match(re.sub(r"\s+", " ", r.testo.lower()).strip()):
                break
            r.esclusa = True
            escluse.append(r)
    return escluse


def escludi_subtotali(righe: list[Riga]) -> list[Riga]:
    """I subtotali col codice ad asterischi stampati accanto ai loro conti che nessun totale ha riconosciuto (i conti
    non sommano: decisione del proprietario 2026-12-22, n. 5) si ignorano e restano i conti
    (``subtotali_stampati``). Per lato e sezione, nell'ordine di stampa."""
    from importers.subtotali_stampati import codice_in_testa, subtotali_accanto_ai_conti

    per_lato: dict[tuple[str, str], list[Riga]] = defaultdict(list)
    for r in righe:
        if not r.esclusa:
            per_lato[(r.lato, r.sezione)].append(r)
    escluse: list[Riga] = []
    for seq in per_lato.values():
        for i in subtotali_accanto_ai_conti([codice_in_testa(r.testo) for r in seq]):
            if not seq[i].totale:
                seq[i].esclusa = True
                escluse.append(seq[i])
    return escluse


_MIN_VOCI_PARTITARIO = 3


def escludi_partitari(righe: list[Riga]) -> list[Riga]:
    """Un elenco di almeno ``_MIN_VOCI_PARTITARIO`` voci col suo totale stampato su una riga
    senza descrizione, su una pagina successiva, il cui totale e' al centesimo il saldo netto di UN solo conto gia' letto nel
    prospetto, e' la scomposizione di quel conto: le sue righe non si contano una seconda
    volta (budget_1450: «1410 CLIENTI ITALIA 236.663,61» e l'elenco dei clienti di pagina 7;
    «20 FORNITORI», 274.834,91 al passivo e 2.187,55 all'attivo, e l'elenco di pagina 8 che
    vale il netto 272.647,36). Il saldo netto di un conto: le sue foglie a sinistra meno quelle
    a destra. Nessun conto, o piu' d'uno, con quel saldo: l'elenco resta."""
    # un solo totale senza descrizione per pagina: i figli si riconoscono dal mastro (vuoto),
    # e due elenchi sulla stessa pagina si mescolerebbero
    senza_nome = [t for t in righe if t.totale and t.valore is not None and not t.testo.strip()]
    per_pagina = Counter(t.pagina for t in senza_nome)
    abbinati: dict[str, list[tuple[Riga, list[Riga]]]] = defaultdict(list)
    for t in senza_nome:
        if per_pagina[t.pagina] != 1:
            continue
        figli = [r for r in righe if r.mastro == t.testo and r.pagina == t.pagina and not r.totale]
        if len(figli) < _MIN_VOCI_PARTITARIO:
            continue
        netti: dict[str, Decimal] = defaultdict(Decimal)
        for r in foglie(righe):
            if r.pagina < t.pagina and r.mastro and r.mastro.strip():
                netti[r.mastro] += r.valore if r.lato != "R" else -r.valore
        uguali = [m for m, v in netti.items() if v and abs(v) == abs(t.valore)]
        if len(uguali) == 1:
            abbinati[uguali[0]].append((t, figli))
    escluse: list[Riga] = []
    for coppie in abbinati.values():
        if len(coppie) != 1:
            continue        # due elenchi per lo stesso conto: ambiguo, nessuno si esclude
        for r in coppie[0][1]:
            r.ripetuta = True
            escluse.append(r)
    return escluse
