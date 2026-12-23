"""Schema di legge (art. 2424/2425) stampato da un gestionale qualunque, letto a regole.

Il PDF reso da XBRL (``xbrl_reso_parser``) ha un layout solo; i bilanci CEE dei gestionali ne
hanno decine: romani scritti "I)", "I.", "I" o "I -", importi coi centesimi o interi, il segno
meno in coda, il simbolo dell'euro staccato, colonne "Differenza" e "Scostamento %" accanto ai
due esercizi, i conti stampati sotto la voce. Questo lettore porta ogni variante alla stessa
forma e consegna le righe al cuore del lettore XBRL (``estrai_da_righe``): stesso albero, stessa
traduzione percorso -> campo, stessi controlli al centesimo. Si adotta solo se OGNI totale
stampato torna; una variante non capita non produce un numero sbagliato, produce un rifiuto.

Regole, tutte generali (nessuna e' scritta per un file):
- una riga e' cio' che sta alla stessa altezza; gli importi sono i token in coda alla riga che
  cadono in una colonna di importi (bordo destro allineato su molte righe del documento);
- le colonne-esercizio sono le colonne di importi da sinistra che non sono una differenza
  (valore = prima - seconda su tutte le righe) ne' una percentuale (tre decimali); due colonne
  che non sono mai piene sulla stessa riga sono un esercizio solo (parziali e totali);
- intestazioni e piedi di pagina (righe ripetute nei margini o sopra il prospetto, "Pagina N di
  M") non sono righe;
- gli enumeratori si portano alla forma "A)", "I - ", "1)", "a)"; i subtotali calcolati
  ("A-B TOTALE DIFF. TRA VALORE E COSTI") alla didascalia di legge;
- le righe che cominciano con un codice conto non sono voci di legge, e le righe senza
  enumeratore sotto una riga con importo che la riproducono sono il dettaglio dei conti: la
  riga le ha gia' contate;
- una voce che stampa il proprio totale sulla riga del titolo, seguita dalle sotto-voci, e'
  un'intestazione con il suo totale: il totale si verifica sulle sotto-voci come ogni altro;
- una riga senza enumeratore eredita la voce del padre, se il padre ne ha una.
"""
from __future__ import annotations

import itertools
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Optional

import fitz

from importers import xbrl_reso_parser as reso

_ZERO = Decimal("0")

_IMPORTO = re.compile(r"^\(?-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{1,3})?-?\)?$")
_EURO = {"€", "�", "eur", "euro"}
# L'anno di una colonna: "2025", "31/12/2025" o "31/12/25".
_DATA = re.compile(r"^(?:\d{2}[-/.]\d{2}[-/.])?(20\d{2})$|^\d{2}[-/.]\d{2}[-/.](\d{2})$")
# Una cella numerica troppo stretta per il suo valore: il gestionale stampa asterischi.
_TRABOCCATO = re.compile(r"^\*+$")
# La cella di una colonna di percentuali ("99%", "-3,5%"): sta nella coda degli importi, non e' un importo.
_PERCENTO = re.compile(r"^-?\d{1,3}(?:[.,]\d+)?%$")
_FILETTO = re.compile(r"^(?:={3,}|-{3,}|_{3,}|\*{3,}|\.{5,})$")
_CODICE_CONTO = re.compile(r"^\d{2,3}(?:[./-]\d{1,4}){1,4}$|^\d{5,}$")

# Due token sono nella stessa colonna se i loro bordi destri distano al piu' cosi' (punti).
_TOL_COLONNA = 14.0
# Una colonna di importi e' tale se il documento ne porta almeno tanti allineati.
_MIN_IMPORTI_COLONNA = 4
_TOL_RIGA = 3.0
# Fascia in testa e in fondo alla pagina (intestazione e piede ripetuti).
_FASCIA_MARGINE = 0.09
# Una riga senza importi piu' vicina di cosi' (frazione dell'interlinea della pagina) alla riga
# sopra e' la didascalia di quella andata a capo.
_A_CAPO = 0.7
# ... oppure meno di un'interlinea sopra e non oltre questa frazione della distanza dalla riga sotto.
_PIU_VICINA = 0.85

_RE_ROMANO = re.compile(r"^(VIII|VII|VI|IV|IX|III|II|V|X|I)(?:\s*[\)\.\-–:]\s*|\s+(?=[A-Za-z]))(.*)$")
_RE_CAPITALE = re.compile(r"^([A-E])\s*[\)\.]\s*(.*)$")
# "15) Proventi", "15. Proventi" e anche "15)Proventi" (la parentesi attaccata al testo): il punto
# vuole lo spazio dopo, per non leggere "1.234" come un enumeratore.
_RE_ARABO = re.compile(r"^(\d{1,2})\s*-?\s*(bis|ter|quater|quinquies)?\s*(?:[\)\.]\s+|\)(?=[A-Za-z]))(.*)$",
                       re.I)
# "4-bis crediti tributari": il suffisso basta a dire che e' un numero di voce anche senza la parentesi
_RE_ARABO_SENZA_PARENTESI = re.compile(r"^(\d{1,2})\s*-\s*(bis|ter|quater|quinquies)\s+(?=[A-Za-z])(.*)$", re.I)
_RE_LETTERA = re.compile(r"^([a-z])\s*-?\s*((?i:bis|ter))?(\d)?\s*\)\s*(.*)$")
# Un totale con davanti il codice della voce ("II TOTALE ...", "d-bis TOTALE ...", "d5 TOTALE",
# "C) TOTALE", "T - Totale passivo": la sigla col trattino) o la formula che lo calcola
# ("A-B TOTALE DIFF. ...", "15+16-17+-17b TOTALE ...").
_RE_TOTALE_CON_CODICE = re.compile(
    r"^(?:[A-Z]|[IVX]+|\d{1,2}(?:-?(?:bis|ter|quater))?|[a-z]\d?(?:-?bis)?"
    r"|[A-E\d][A-E\d+\-±/b ]*[+\-±][A-E\d+\-±/b ]*)(?:\)|\s*[\-–])?\s+(totale\b.*)$", re.I)
# La formula dello schema (art. 2425) del risultato prima delle imposte: "A-B±C±D" (dal D.Lgs.
# 139/2015) o "A-B±C±D±E" (schema precedente, con i proventi straordinari). Qualunque titolo le
# stampi accanto il gestionale ("TOTALE CONTO ECONOMICO"), il subtotale e' quello.
_RE_FORMULA_PRIMA_IMPOSTE = re.compile(r"^a-b[+\-±]+c[+\-±]+d(?:[+\-±]+e)?\)?$")
# Il codice voce di un gestionale stampato in testa alla riga ("AB010000 I) IMMOBILIZZAZIONI",
# "A 000000 A) STATO PATRIMONIALE", "PA090000a a) Utile"): da una a tre lettere e almeno quattro
# cifre, seguito da un enumeratore di legge. Il codice non e' la voce: la voce e' cio' che segue.
_RE_CODICE_VOCE = re.compile(r"^[A-Z]{1,3}\s?\d{4,}[a-z]{0,2}\d?\s+(?=[^\s)]{1,14}\)\s)")
_SCADENZA = re.compile(r"^(?:crediti\s+|debiti\s+|importi\s+)?(?:esigibil[ie]\s+)?(entro|oltre)\b", re.I)
_SCADENZA_IN_CODA = re.compile(r"\besigibil[ie]\s+(entro|oltre)\b", re.I)
# Subtotali calcolati, comunque abbreviati: alla didascalia che il cuore del lettore riconosce.
# il nome della voce ripetuto davanti alla sua scadenza, anche con la coda troncata dalla larghezza della colonna
_RE_VOCE_E_SCADENZA = re.compile(r"\S\s*[-–]\s*esigibil[ie]\s+(?:entro|oltre)\b", re.I)

_CALCOLATI = (
    (re.compile(r"^(?:totale\s+)?diff(?:erenza|er\.|\.)?\s+(?:tra\s+)?(?:i\s+)?valor[ei]\s*(?:e|-)\s*cost[oi]"),
     "Differenza tra valore e costi della produzione"),
    (re.compile(r"^(?:totale\s+)?ris(?:ultato|\.)?\s+prima\s+delle\s+imposte"),
     "Risultato prima delle imposte"),
    (re.compile(r"^totale\s+(?:diff(?:erenza|\.)?\s+)?(?:tra\s+)?proventi\s+ed?\s+oneri\s+finanziari"),
     "Totale proventi e oneri finanziari"),
    (re.compile(r"^totale\s+(?:delle\s+)?rett(?:ifiche|\.)"),
     "Totale delle rettifiche di valore di attivita' e passivita' finanziarie"),
    (re.compile(r"^totale\s+(?:2[02]\s*\)\s*)?(?:delle\s+)?imposte"),
     "Totale delle imposte sul reddito dell'esercizio"),
)
# Il totale di ogni sezione del conto economico, col nome che i controlli A - B, + C + D leggono.
_TOTALI_SEZIONE_CE = {
    "A": "Totale valore della produzione", "B": "Totale costi della produzione",
    "C": "Totale proventi e oneri finanziari",
    "D": "Totale delle rettifiche di valore di attivita' e passivita' finanziarie",
}
# Piedi e intestazioni di pagina riconoscibili dal testo: "Pagina 3 di 8", "Pag. 10 di",
# "Stampata il ... Pagina 1 di", "Utente: administrator".
_PIEDE = re.compile(r"\bpag(?:ina|\.)?\s*\d*\s*(?:di\s*\d*)?\s*$|^pagina\b|\butente\s*:")
_RADICI = ("Stato patrimoniale", "Attivo", "Passivo", "Conto economico")


def _norm(testo: str) -> str:
    testo = "".join(c for c in unicodedata.normalize("NFKD", testo) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", testo).strip().casefold()


def _importo(token: str) -> Optional[Decimal]:
    t = token.strip()
    if t == "-":
        return Decimal(0)       # la cella vuota dei prospetti Infocamere ("Imposte anticipate 59 -")
    if not _IMPORTO.match(t):
        return None
    negativo = t.startswith(("(", "-")) or t.endswith("-")
    t = t.strip("()").strip("-").replace(".", "").replace(",", ".")
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None
    return -v if negativo else v


def _anno(m: re.Match) -> int:
    return int(m.group(1)) if m.group(1) else 2000 + int(m.group(2))


def _ricompatta_spaziato(testo: str) -> str:
    """ "S T A T O P A T R I M O N I A L E" -> "STATOPATRIMONIALE"; dentro una didascalia, la sola
    parola spaziata: "T O T A L E D) DEBITI" -> "TOTALE D) DEBITI" (almeno quattro lettere sole,
    l'ultima seguita da uno spazio: la "D" di "D)" resta all'enumeratore). Una parola spaziata che
    comincia con "TOTALE" e prosegue attaccata ("TOTALEPASSIVO") riprende lo spazio dopo "TOTALE"."""
    if re.fullmatch(r"(?:\S ){3,}\S", testo):
        compatto = testo.replace(" ", "")
    else:
        compatto = re.sub(r"(?<!\S)(?:[^\W\d_] ){3,}[^\W\d_](?=\s|$)",
                          lambda m: m.group(0).replace(" ", ""), testo)
    if compatto == testo:
        return testo
    return re.sub(r"^(TOTALE|Totale|totale)(?=[^\W\d_]{3})", r"\1 ", compatto)


def _pieni(valori: list[Optional[Decimal]], n_col: int) -> list[Decimal]:
    return ([v if v is not None else _ZERO for v in valori] + [_ZERO] * n_col)[:n_col]


# --------------------------------------------------------------------------------------
# Righe fisiche e colonne
# --------------------------------------------------------------------------------------

def _righe_verticali(pagina: fitz.Page) -> list[fitz.Rect]:
    """I riquadri delle righe di testo non orizzontali: la dicitura della tipografia stampata in
    verticale sul margine ("Stampato con tecnologia di stampa ..."), che non e' del prospetto."""
    out = []
    for blocco in pagina.get_text("dict").get("blocks", []):
        for linea in blocco.get("lines", []):
            dx, dy = linea.get("dir", (1.0, 0.0))
            if abs(dy) > abs(dx):
                out.append(fitz.Rect(linea["bbox"]))
    return out


def _righe_pagina(pagina: fitz.Page) -> list[list[tuple]]:
    verticali = _righe_verticali(pagina)
    parole = [w for w in pagina.get_text("words")
              if not any(r.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for r in verticali)]
    # i filetti stampati a caratteri ("===============", "---------------") non sono testo
    parole = [w for w in parole if not _FILETTO.match(str(w[4]).strip())]
    parole = sorted(parole, key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    gruppi: list[list] = []
    for w in parole:
        c = (w[1] + w[3]) / 2
        if gruppi and abs(c - gruppi[-1][0]) <= _TOL_RIGA:
            gruppi[-1][1].append(w)
        else:
            gruppi.append([c, [w]])
    return [sorted(g, key=lambda w: w[0]) for g in _riattacca_importi([g for _, g in gruppi])]


def _solo_importi(g: list[tuple]) -> bool:
    """Riga fatta solo di importi: mai un enumeratore ("1)" e' anche un importo per _importo)."""
    return _coda_importi(g) == 0 and not any(str(w[4]).strip().endswith(")") for w in g)


def _ha_importi(g: list[tuple]) -> bool:
    return _coda_importi(sorted(g, key=lambda w: w[0])) < len(g)


def _sovrapposizione(a: list[tuple], b: list[tuple]) -> float:
    """Quota dell'altezza di ``a`` coperta verticalmente da ``b``."""
    a0, a1 = min(w[1] for w in a), max(w[3] for w in a)
    b0, b1 = min(w[1] for w in b), max(w[3] for w in b)
    altezza = a1 - a0
    return max(0.0, min(a1, b1) - max(a0, b0)) / altezza if altezza > 0 else 0.0


def _riattacca_importi(gruppi: list[list[tuple]]) -> list[list[tuple]]:
    """Un importo stampato qualche punto sopra o sotto la propria didascalia (wkhtmltopdf,
    Napolitano CEE 2026: "Totale crediti verso imprese collegate" a 750,4 e il suo "0" a 757,0;
    "2) impianti e macchinario" e "-141") diventa una riga orfana: il lettore la prende per un
    totale senza didascalia e l'albero dello schema di legge si sfasa di un livello. Una riga
    di soli importi si riattacca alla riga vicina che non ne ha, quando i due riquadri si
    sovrappongono per almeno meta' dell'altezza dell'importo; altrimenti resta com'e'."""
    out = [list(g) for g in gruppi]
    i = 0
    while i < len(out):
        g = sorted(out[i], key=lambda w: w[0])
        if _solo_importi(g):
            vicine = [j for j in (i - 1, i + 1) if 0 <= j < len(out)
                      and not _ha_importi(out[j])]
            vicine = [j for j in vicine if _sovrapposizione(g, out[j]) >= 0.5]
            if vicine:
                j = max(vicine, key=lambda k: _sovrapposizione(g, out[k]))
                out[j].extend(g)
                del out[i]
                continue
        i += 1
    return out


def _coda_importi(riga: list[tuple]) -> int:
    """Indice del primo token della coda di importi (euro e celle traboccate compresi)."""
    k = len(riga)
    while k > 0:
        t = str(riga[k - 1][4]).strip()
        if t == "-" and k > 1 and re.fullmatch(r"\(\d+", str(riga[k - 2][4]).strip()):
            break       # "(18 -" a capo di "19)": il trattino di un intervallo, non una cella vuota
        if _norm(t) in _EURO and not _euro_di_un_importo(riga, k - 1):
            break       # "all'unita' di Euro" lontano dagli importi: la parola e' della didascalia
        if _importo(t) is not None or _norm(t) in _EURO or _TRABOCCATO.match(t) or _PERCENTO.match(t):
            k -= 1
            continue
        break
    return k


def _euro_di_un_importo(riga: list[tuple], i: int) -> bool:
    """Il simbolo o la parola dell'euro in posizione i sta attaccato a un importo, prima o dopo
    ("1.000,00 €", "€ 1.000,00"): e' della cella, non della didascalia."""
    w = riga[i]
    prima = riga[i - 1] if i > 0 else None
    dopo = riga[i + 1] if i + 1 < len(riga) else None
    return bool((prima is not None and _importo(str(prima[4])) is not None
                 and float(w[0]) - float(prima[2]) <= _STACCO_CELLE)
                or (dopo is not None and _importo(str(dopo[4])) is not None
                    and float(dopo[0]) - float(w[2]) <= _STACCO_CELLE))


def _bordi(righe: list[list[tuple]]) -> list[float]:
    return sorted(float(w[2]) for r in righe for w in r[_coda_importi(r):]
                  if _importo(str(w[4])) is not None and float(w[0]) > 150)


def _colonne_pagina(righe: list[list[tuple]]) -> list[float]:
    """I bordi destri delle colonne di importi, da sinistra. Il bordo della colonna e' il piu' a
    destra del gruppo, e la colonna c'e' se almeno ``_MIN_IMPORTI_COLONNA`` importi stanno entro
    ``_TOL_COLONNA`` da quel bordo: gli stessi che la lettura le assegnera'. I numeri sparsi dentro
    le descrizioni ("ACQ. BENI N. 99", "ANNO 2024", "C/C 1234") si concatenano in un gruppo
    largo, ma non si allineano: non sono una colonna."""
    gruppi: list[list[float]] = []
    for x in _bordi(righe):
        if gruppi and x - gruppi[-1][-1] <= _TOL_COLONNA:
            gruppi[-1].append(x)
        else:
            gruppi.append([x])
    return [max(g) for g in gruppi
            if sum(1 for x in g if max(g) - x <= _TOL_COLONNA) >= _MIN_IMPORTI_COLONNA]


def _nel_margine(r: list[tuple], altezza: float) -> bool:
    y0, y1 = min(w[1] for w in r), max(w[3] for w in r)
    return y1 <= _FASCIA_MARGINE * altezza or y0 >= (1 - _FASCIA_MARGINE) * altezza


def _testate_ripetute(pagine: list[list[list[tuple]]], altezze: list[float]) -> list[set[int]]:
    """Per pagina, gli indici delle righe d'intestazione o di piede: righe che non sono del
    prospetto (ne' titolo di sezione ne' voce di legge), nella fascia di margine o prima della
    prima / dopo l'ultima voce di legge della pagina, e ripetute su un'altra pagina
    ("BILANCIO SCHEMA XBRL ALMA S.R.L.", "31 DICEMBRE 2025", "Codice fiscale 02780840993").
    Una riga senza importi si confronta a meno delle cifre ("Pag. 2" e "Pag. 3"); una che porta
    numeri deve ripetersi identica, numeri compresi: un'intestazione si ripete uguale, una riga
    del prospetto con i suoi importi no."""
    candidate: list[tuple[int, int, str]] = []
    pagine_per_chiave: dict[str, set[int]] = {}
    for numero, righe in enumerate(pagine):
        testi = [" ".join(str(w[4]) for w in r if _norm(str(w[4])) not in _EURO) for r in righe]
        voci = [_forma_strutturale(t) for t in testi]
        if any(voci):
            prima, ultima = voci.index(True), len(voci) - 1 - voci[::-1].index(True)
        else:
            # una pagina senza voci di legge (il seguito di una sezione: "Ratei passivi",
            # "Risconti passivi"): solo le righe nella fascia di margine possono essere testata
            prima, ultima = 0, len(voci) - 1
        for k, (r, testo) in enumerate(zip(righe, testi)):
            if voci[k] or _intestazione(testo) or not testo.strip():
                continue
            if not (k < prima or k > ultima or _nel_margine(r, altezze[numero])):
                continue
            # il numero di pagina in coda ("Bilancio XBRL 2", "Bilancio XBRL 3") non e' un importo
            numeri = any(_importo(str(w[4])) is not None
                         and not re.fullmatch(r"\d{1,3}", str(w[4]).strip()) for w in r)
            chiave = ("=" + _norm(testo)) if numeri else ("#" + reso._chiave_ripetuta(testo))
            candidate.append((numero, k, chiave))
            pagine_per_chiave.setdefault(chiave, set()).add(numero)
    out: list[set[int]] = [set() for _ in pagine]
    for numero, k, chiave in candidate:
        if len(pagine_per_chiave[chiave]) >= 2:
            out[numero].add(k)
    return out


def _anni_intestazione(righe: list[list[tuple]], colonne: list[float]) -> dict[int, int]:
    """Colonna -> anno, dalle intestazioni ("2025", "31/12/2025", "Esercizio 2025") che stanno
    sopra una colonna di importi."""
    out: dict[int, int] = {}
    for r in righe:
        riga: dict[int, list[int]] = {}
        frase = False
        parole = [str(w[4]).strip() for w in r]
        date = [j for j, p in enumerate(parole) if _DATA.match(p)]
        if len(date) == 1 and date[0] > 0 and parole[date[0] - 1].lower() in ("al", "del"):
            # una data sola dentro il titolo ("Bilancio di esercizio al 30/09/2026", ripetuto in testa a ogni
            # pagina): e' la data del documento, non l'intestazione di una colonna (giro 3 di dicembre)
            continue
        for w in r:
            parola = str(w[4]).strip()
            if re.match(r"^(?:\d{2}[-/.]\d{2}[-/.])?20\d{2}[,;]$", parola):
                frase = True    # "Situazione al 31/10/2026, con il bilancio al 31/12/2025"
                continue
            m = _DATA.match(parola)
            if not m or not colonne:
                continue
            centro = (float(w[0]) + float(w[2])) / 2
            i = min(range(len(colonne)), key=lambda i: abs(float(w[2]) - colonne[i]))
            if abs(float(w[2]) - colonne[i]) <= 70 or abs(centro - colonne[i]) <= 70:
                riga.setdefault(i, []).append(_anno(m))
            else:
                frase = True
        # una data lontana dalle colonne, o due date sopra la stessa colonna: e' una frase
        # ("periodo dal 01/01/2025 al 31/12/2025", "Bilancio al 31/12/2025 ..."), non
        # l'intestazione delle colonne
        if frase or any(len(v) > 1 for v in riga.values()):
            continue
        for i, v in riga.items():
            out.setdefault(i, v[0])
        if len(out) >= 2:
            break
    return out


# --------------------------------------------------------------------------------------
# Didascalie: dalla variante del gestionale alla forma del lettore di legge
# --------------------------------------------------------------------------------------

def _scadenza(testo: str) -> Optional[str]:
    m = _SCADENZA.match(testo)
    if not m:
        return None
    return "esigibili entro l'esercizio successivo" if m.group(1).lower() == "entro" \
        else "esigibili oltre l'esercizio successivo"


def _scadenza_in_coda(testo: str) -> Optional[str]:
    """ "Debiti verso banche esigibili oltre l'esercizio successivo" sotto la voce 4): la lettera
    e' la ripartizione per scadenza della voce, non una sotto-voce di legge."""
    m = _SCADENZA_IN_CODA.search(testo)
    if not m:
        return None
    return _scadenza(m.group(1) + " " + testo[m.end():])


# Il codice completo della voce stampato in testa alla riga, al posto dell'enumeratore: "B.I.3",
# "C.II.5-bis", "A.VIII", "D.4", "B.9.a", "B.III.1.d-bis". La sezione e poi le voci, dalla piu'
# alta alla piu' profonda.
_RE_CODICE_PUNTATO = re.compile(r"^([A-E])\.((?:[^\s.]+\.)*[^\s.]+)\s+(\S.*)$")
_COMPONENTI_CODICE = (("R", re.compile(r"^(?:VIII|VII|VI|IV|IX|III|II|V|X|I)$")),
                      ("N", re.compile(r"^\d{1,2}(?:-(?:bis|ter|quater))?$")),
                      ("l", re.compile(r"^[a-z](?:-(?:bis|ter))?$")))


def _codice_puntato(didascalia: str) -> Optional[tuple[list[tuple[str, str]], str]]:
    """([(tipo, chiave)] dalla sezione alla voce, testo) di "B.I.3 Diritti di brevetto", o None.
    I livelli devono scendere (sezione, romano, arabo, lettera): altrimenti non e' un codice."""
    m = _RE_CODICE_PUNTATO.match(didascalia.strip())
    if not m:
        return None
    voci = [("L", m.group(1))]
    for chiave in m.group(2).split("."):
        tipo = next((t for t, rx in _COMPONENTI_CODICE if rx.match(chiave)), None)
        if tipo is None or reso._LIVELLO[tipo] <= reso._LIVELLO[voci[-1][0]]:
            return None
        voci.append((tipo, chiave))
    return voci, m.group(3)


def _in_forma(tipo: str, chiave: str, testo: str) -> str:
    return f"{chiave} - {testo}" if tipo == "R" else f"{chiave}) {testo}"


def _codici_puntati(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "B.I.3 Diritti di brevetto" -> "3) Diritti di brevetto" sotto la "I" aperta. Le voci del
    codice che il documento non stampa come riga propria ("B.9.a Salari" senza un "9) Costi per
    il personale" sopra, "C.16.d Proventi diversi" senza il "16)") diventano un'intestazione
    senza importi, cosi' la lettera sta sotto la sua voce e non sotto la sezione: il totale
    della voce, se stampato, la verifica come ogni altro. Una voce gia' aperta non si ripete."""
    out: list[reso._Riga] = []
    aperte: dict[int, str] = {}

    def apri(tipo: str, chiave: str) -> None:
        livello = reso._LIVELLO[tipo]
        for lv in [lv for lv in aperte if lv >= livello]:
            del aperte[lv]
        aperte[livello] = chiave

    for r in righe:
        if r.didascalia in _RADICI or reso._calcolato(r.didascalia):
            aperte = {}
            out.append(r)
            continue
        codice = _codice_puntato(r.didascalia)
        if codice is None:
            e = reso._enumeratore(r.didascalia)
            if e and len(e[1]) == 1:
                apri(e[0], e[1][0])
            out.append(r)
            continue
        voci, testo = codice
        for k, (tipo, chiave) in enumerate(voci[:-1]):
            if aperte.get(reso._LIVELLO[tipo]) != chiave:
                sigla = ".".join(c for _, c in voci[:k + 1])
                out.append(reso._Riga(_in_forma(tipo, chiave, f"voce {sigla}"), [], r.pagina))
                apri(tipo, chiave)
        tipo, chiave = voci[-1]
        out.append(reso._Riga(_in_forma(tipo, chiave, testo), r.valori, r.pagina))
        apri(tipo, chiave)
    return out


def _forma(didascalia: str) -> Optional[str]:
    """La didascalia nella forma che il cuore del lettore di legge capisce; None = da saltare."""
    t = _ricompatta_spaziato(didascalia.strip())
    t = re.sub(r"^[\-–•*]+\s*", "", t)
    t = re.sub(r"\)\s*,\s*", "), ", t)          # "b) , c) da titoli" -> "b), c) da titoli"
    if re.match(r"^totali\b", t, re.I):
        t = "Totale" + t[6:]                     # "TOTALI DEBITI ( D )"
    n = _norm(t)
    if not n:
        return None
    if n.startswith("di cui"):
        return None             # memo dentro la voce sopra, gia' compreso nel suo importo
    if _codice_puntato(t):
        return t                # "B.I.3 Diritti ...": lo scioglie ``_codici_puntati``, che sa le voci aperte
    m = re.match(r"^(?i:totale)\s+(?:[A-E](?:\.[^\s.]+)+|[A-E]\))\s+(?=\S)", t)
    if m:
        # "Totale B.I Immobilizzazioni immateriali", "TOTALE C) PROVENTI E ONERI FINANZIARI": il
        # codice della voce dopo "Totale" non e' il nome; il totale si riconosce dall'importo
        t = "Totale " + t[m.end():]
        n = _norm(t)
    m = re.match(r"^(.{3,30}?)\s*totale\b", n)
    if m and _RE_FORMULA_PRIMA_IMPOSTE.match(m.group(1).replace(" ", "")):
        return "Risultato prima delle imposte"
    m = _RE_TOTALE_CON_CODICE.match(t)
    if m:
        t, n = m.group(1), _norm(m.group(1))
    for rx, forma in _CALCOLATI:
        if rx.match(n):
            return forma
    if n.startswith("totale"):
        # "Totale attivo", "TOTALE STATO PATRIMONIALE - ATTIVO"; mai "Totale attivo circolante"
        # ne' "Totale attivita' finanziarie"
        m = re.match(r"^totale (?:(?:dello )?stato patrimoniale\W*)?(attivo|attivita|passivo|passivita)\b"
                     r"(?!\s*(?:circolant|finanziar))", n)
        if m and len(n) < 50:
            return "Totale attivo" if m.group(1).startswith("attiv") else "Totale passivo"
        return "Totale" + t[6:]
    if (re.match(r"^(?:2[123]\s*[\)\.]\s*)?(?:utile|perdita|risultat[oi])\b", n) and "esercizio" in n
            and not re.match(r"^(?:utile|perdita)[^,]*(?:portat|ripianat)", n)):
        return "Utile (perdita) dell'esercizio"
    if reso._RE_GRUPPO.match(t):
        return t                # "c), d), e) trattamento ...": raggruppamento, gia' in forma
    m = _RE_CAPITALE.match(t)
    if m and m.group(2):
        return f"{m.group(1)}) {m.group(2)}"
    m = _RE_ROMANO.match(t)
    if m and m.group(2):
        return f"{m.group(1)} - {m.group(2)}"
    m = _RE_ARABO.match(t) or _RE_ARABO_SENZA_PARENTESI.match(t)
    if m:
        suff = f"-{m.group(2).lower()}" if m.group(2) else ""
        resto = m.group(3)
        if _SCADENZA.match(resto):
            return _scadenza(resto)
        numero = m.group(1)
        if numero == "22" and _norm(resto).startswith("imposte"):
            numero = "20"       # numerazione dello schema prima del D.Lgs. 139/2015
        if numero == "4" and suff in ("-bis", "-ter") and re.match(r"^(?:crediti\s+)?(?:tributari|(?:per\s+)?imposte\s+anticipate)",
                                                                  _norm(resto)):
            numero = "5"        # "4-bis crediti tributari", "4-ter imposte anticipate": oggi 5-bis e 5-ter
        return f"{numero}{suff}) {resto}"
    m = _RE_LETTERA.match(t)
    if m:
        resto = m.group(4)
        s = _scadenza(resto) or _scadenza_in_coda(resto)
        if s:
            return s
        if m.group(3) and not m.group(2):
            return resto        # "d5) da altri": dettaglio numerato della lettera d), non una lettera
        suff = f"-{m.group(2).lower()}" if m.group(2) else ""
        return f"{m.group(1)}{suff}) {resto}"
    if _SCADENZA.match(t):
        return _scadenza(t)
    if _RE_VOCE_E_SCADENZA.search(t):
        return _scadenza_in_coda(t)     # "debiti verso banche - esigibili oltre l'esercizio successivo"
    return t


_PAROLE_TESTATA = {"al", "anno", "esercizio", "esercizi", "bilancio", "periodo", "differenza",
                   "diff", "diff.", "scost", "scost.", "scostamento", "variazione", "var", "var.",
                   "%", "euro", "importi", "in", "valori", "corrente", "precedente", "consuntivo",
                   "importo", "descrizione", "comparato"}


def _e_testata_colonne(didascalia: str) -> bool:
    """Una riga d'intestazione delle colonne: solo parole di testata, date e anni."""
    parole = [p for p in _norm(didascalia).replace("/", " ").split() if p]
    return bool(parole) and all(p in _PAROLE_TESTATA or re.fullmatch(r"[\d\-./]+", p)
                                for p in parole)


def _intestazione(didascalia: str) -> list[str]:
    """Le righe di sezione ("STATO PATRIMONIALE - ATTIVO", "Passivo e netto", "CONTO ECONOMICO")
    nella forma del lettore: una lista vuota se non e' un'intestazione."""
    n = _norm(_ricompatta_spaziato(didascalia))
    # il titolo con la sua lettera ("A) STATO PATRIMONIALE - ATTIVO", "E) CONTO ECONOMICO")
    n = re.sub(r"^[a-z]\s*\)\s*(?=stato patrimoniale|conto economico)", "", n)
    # le date e gli anni delle colonne stampati sulla stessa riga del titolo
    n = re.sub(r"\b(?:\d{2}[-/.]\d{2}[-/.])?20\d{2}\b", " ", n)
    n = re.sub(r"\b(?:al|esercizio|bilancio al)\s*$", " ", n.strip())
    # "BILANCIO DI ESERCIZIO AL 31/12/2025 PASSIVO E PATRIMONIO NETTO": il titolo del documento
    # davanti al titolo di sezione
    n = re.sub(r"^bilancio\s+(?:di\s+|d'\s*)?esercizio\s+(?:al\s+)?(?=\S)", "", n.strip())
    n = re.sub(r"[\-–:]", " ", n)
    n = re.sub(r"\s+", " ", n).strip()
    if n.startswith("totale"):
        return []
    compatto = n.replace(" ", "").replace("'", "")
    if compatto.startswith("contoeconomico") and len(compatto) < 40:
        return ["Conto economico"]
    if re.fullmatch(r"bilancio .*conto economico.*", n) and len(n) < 60:
        return ["Conto economico"]
    for chiave, out in (("statopatrimonialeattiv", ["Stato patrimoniale", "Attivo"]),
                        ("statopatrimonialepassiv", ["Stato patrimoniale", "Passivo"]),
                        ("statopatrimoniale", ["Stato patrimoniale"])):
        if compatto.startswith(chiave) and len(compatto) <= len(chiave) + 14:
            return out
    if compatto in ("attivo", "attivita"):
        return ["Attivo"]
    if compatto in ("passivo", "passivita", "passivoenetto", "passivoepatrimonionetto",
                    "passivitaenetto", "passivitaepatrimonionetto"):
        return ["Passivo"]
    return []


def _e_conto(didascalia: str) -> bool:
    """Riga che comincia con un codice conto. "18-19 TOTALE RETT. ..." no: la formula del totale
    ha la forma di un codice, ma e' seguita da "totale"."""
    parole = didascalia.split()
    return bool(parole and _CODICE_CONTO.match(parole[0])
                and not (len(parole) > 1 and _norm(parole[1]) == "totale"))


# --------------------------------------------------------------------------------------
# Lettura
# --------------------------------------------------------------------------------------

def _e_differenza(valori: list[list[Optional[Decimal]]], k: int, a: int, b: int) -> bool:
    """La colonna k e' a - b (o il suo opposto) su ogni riga che le porta tutte e tre."""
    prove = [(r[a], r[b], r[k]) for r in valori if r[a] is not None and r[b] is not None
             and r[k] is not None and (r[a] != 0 or r[b] != 0)]
    if len(prove) < 3:
        return False
    return all(abs(x - y - z) <= Decimal("0.01") or abs(y - x - z) <= Decimal("0.01")
               or abs(abs(x - y) - abs(z)) <= Decimal("0.01") for x, y, z in prove)


def _leggi(documento: fitz.Document):
    """(righe, numero di colonne-esercizio, anni) oppure solleva ``reso._Rifiuto``."""
    return _righe_da_grezze(*_grezze_pdf(documento))


def _grezze_pdf(documento: fitz.Document):
    """La geometria della pagina -> righe grezze ``(pagina, didascalia, importi per colonna
    esercizio)``, numero di colonne-esercizio e ``{colonna: anno}``."""
    grezze: list[tuple[int, str, list[Optional[Decimal]]]] = []
    anni_doc: dict[int, int] = {}
    n_col = 0
    ripetute = reso._ripetute(documento)
    tutte = [_righe_pagina(p) for p in documento]
    altezze = [float(p.rect.height) for p in documento]
    testate = _testate_ripetute(tutte, altezze)
    pagine = [[r for k, r in enumerate(righe) if k not in testate[n]] for n, righe in enumerate(tutte)]
    # Le colonne del documento: un gestionale stampa ogni pagina sulla stessa griglia, e una
    # colonna che su una pagina porta pochi importi (una pagina corta, la colonna interna delle
    # sotto-voci) e' una colonna lo stesso se il documento intero ne porta abbastanza. Le righe
    # nella fascia d'intestazione e di piede non fanno colonne.
    corpo = [[r for r in righe if not _nel_margine(r, altezze[n])] for n, righe in enumerate(pagine)]
    colonne_doc = _colonne_pagina([r for righe in corpo for r in righe])
    voce_con_importo = False        # la voce aperta porta il suo importo (vedi ``_parziali``)
    x_saldo: Optional[float] = None  # bordo della colonna "Saldo finale" (vedi ``_bordo_saldo_finale``)
    for numero, righe in enumerate(pagine):
        colonne = _colonne_pagina(righe)
        bordi_pag = _bordi(corpo[numero])
        colonne = sorted(colonne + [
            c for c in colonne_doc
            if all(abs(c - x) > _TOL_COLONNA for x in colonne)
            and any(abs(c - x) <= _TOL_COLONNA for x in bordi_pag)])
        altezza = altezze[numero]
        centri = [(min(w[1] for w in r) + max(w[3] for w in r)) / 2 for r in righe]
        salti = sorted(b - a for a, b in zip(centri, centri[1:]) if b - a > 0.5)
        passo = salti[len(salti) // 2] if salti else 0.0
        # (didascalia, importi per colonna, colonne traboccate, centro verticale)
        lette: list[list] = []
        for idx, (r, centro) in enumerate(zip(righe, centri)):
            k = _coda_importi(r)
            importi = [w for w in r[k:] if _importo(str(w[4])) is not None]
            # un importo e' tale solo se sta in una colonna; altrimenti torna nella didascalia
            per_col: list[Optional[Decimal]] = [None] * len(colonne)
            fuori = []
            # una cella traboccata ("********") sta in una colonna: se e' una colonna-esercizio
            # l'importo non e' leggibile e il documento si rifiuta; altrove (scostamento %) si ignora
            traboccate = set()
            for w in r[k:]:
                if _TRABOCCATO.match(str(w[4]).strip()) and colonne:
                    i = min(range(len(colonne)), key=lambda i: abs(float(w[2]) - colonne[i]))
                    if abs(float(w[2]) - colonne[i]) <= _TOL_COLONNA:
                        traboccate.add(i)
            for w in importi:
                if not colonne:
                    fuori.append(w)
                    continue
                i = min(range(len(colonne)), key=lambda i: abs(float(w[2]) - colonne[i]))
                if abs(float(w[2]) - colonne[i]) <= _TOL_COLONNA and per_col[i] is None:
                    per_col[i] = _importo(str(w[4]))
                else:
                    fuori.append(w)
            parole = sorted(r[:k] + fuori, key=lambda w: w[0])
            m_cod = _RE_CODICE_VOCE.match(" ".join(str(w[4]) for w in parole))
            if m_cod:
                # il codice voce del gestionale (una o due parole) non fa parte della didascalia
                parole = parole[len(m_cod.group(0).split()):]
            didascalia = " ".join(str(w[4]) for w in parole if _norm(str(w[4])) not in _EURO)
            intera = _norm(" ".join(str(w[4]) for w in r))
            if (re.search(r"\bpag(?:ina|\.)?\s*\d+\s*(?:di|/)\s*\d+\s*$", intera)
                    or re.search(r"\bpag(?:ina|\.)\s*\d+\s*$", intera)):
                continue        # "Pagina 4 di 8": il numero di pagine non e' un importo
            if (importi and all(_DATA.match(str(w[4]).strip()) for w in importi)
                    and (not _norm(didascalia) or _e_testata_colonne(didascalia))):
                continue        # "ANNO 2025 2024": intestazione di colonna, non importi
            con_importi = any(v is not None for v in per_col)
            if not con_importi and _testata_movimenti(didascalia):
                continue        # "ATTIVO Saldo iniziale Dare Avere Saldo finale": testata di colonna
            if not con_importi:
                if _nel_margine(r, altezza) and not _intestazione(didascalia) \
                        and reso._chiave_ripetuta(didascalia) in ripetute:
                    continue
                if _PIEDE.search(_norm(didascalia)) or re.fullmatch(r"\d{1,3}", didascalia.strip()):
                    continue
                # una riga senza importi stretta sotto la precedente, piu' vicina dell'interlinea
                # della pagina, e' la didascalia di quella andata a capo ("A-B) TOTALE DIFFERENZA
                # TRA VALORI E COSTI" / "DELLA PRODUZIONE"), qualunque sia la maiuscola. Se la
                # riga sopra porta solo gli importi, centrati fra le due righe di una didascalia
                # spezzata ("C) TRATTAMENTO DI FINE RAPPORTO DI LAVORO" / importi /
                # "SUBORDINATO"), le tre righe sono una voce sola.
                # Anche una riga a meno di un'interlinea dalla precedente e chiaramente piu'
                # vicina a lei che alla seguente: l'interlinea di una didascalia spezzata non e'
                # sempre stretta come _A_CAPO ("C) TRATTAMENTO ... DI LAVORO" / "SUBORDINATO" a
                # tre quarti d'interlinea, poi la riga seguente a interlinea piena).
                sotto = centri[idx + 1] - centro if idx + 1 < len(centri) else None
                if (lette and passo and (centro - lette[-1][3] < _A_CAPO * passo
                                         or (sotto is not None and centro - lette[-1][3] < passo
                                             and centro - lette[-1][3] <= _PIU_VICINA * sotto))
                        and not _forma_strutturale(didascalia) and not _intestazione(didascalia)):
                    sopra = lette[-1]
                    if (not sopra[0].strip() and len(lette) >= 2
                            and not any(v is not None for v in lette[-2][1])
                            and sopra[3] - lette[-2][3] < _A_CAPO * passo):
                        lette[-2] = [lette[-2][0] + " " + didascalia, sopra[1], sopra[2], sopra[3]]
                        del lette[-1]
                    else:
                        sopra[0] = sopra[0] + " " + didascalia
                    continue
            celle = _celle(parole)
            prima = _forma(celle[0]) or "" if celle else ""
            if con_importi and len(celle) == 2 and reso._enumeratore(prima) \
                    and re.sub(r"^\S+\)\s*", "", prima).strip() \
                    and not _forma_strutturale(celle[1]):
                # voce e sotto-voce in due celle della stessa riga ("15) proventi da
                # partecipazioni ... da imprese controllate"): due righe, l'importo e' della seconda
                lette.append([celle[0], [None] * len(colonne), set(), centro])
                lette.append([celle[1], per_col, traboccate, centro])
                continue
            lette.append([didascalia, per_col, traboccate, centro])
        if not colonne:
            for riga in lette:
                grezze.append((numero, riga[0], []))
            continue
        # ruoli delle colonne della pagina: percentuale, differenza, esercizio
        valori = [riga[1] for riga in lette if any(v is not None for v in riga[1])]
        anni_pag = _anni_intestazione(tutte[numero], colonne)    # l'anno sta spesso in testata
        ruoli: list[int] = []
        for i in range(len(colonne)):
            col = [r[i] for r in valori if r[i] is not None]
            if not col:
                continue
            if sum(1 for v in col if v.as_tuple().exponent == -3) >= max(1, len(col) // 2):
                continue
            if len(ruoli) >= 2 and _e_differenza(valori, i, ruoli[0], ruoli[1]):
                continue
            ruoli.append(i)
        x_saldo = _bordo_saldo_finale(tutte[numero]) or x_saldo
        if x_saldo is not None:
            # "Saldo iniziale | Dare | Avere | Saldo finale": i movimenti e il saldo d'apertura del
            # periodo non sono esercizi; l'esercizio e' il solo saldo finale
            i = min(range(len(colonne)), key=lambda i: abs(colonne[i] - x_saldo))
            ruoli = [i] if abs(colonne[i] - x_saldo) <= 70 and i in ruoli else []
        else:
            lette, ruoli, voce_con_importo = _parziali(lette, ruoli, anni_pag, voce_con_importo)
        ruoli = _ruoli_datati(ruoli, anni_pag)[:2]
        n_col = max(n_col, len(ruoli))
        for pos, i in enumerate(ruoli):
            if i in anni_pag and pos not in anni_doc:
                anni_doc[pos] = anni_pag[i]
        for didascalia, pc, traboccate, _ in lette:
            if traboccate & set(ruoli):
                raise reso._Rifiuto("importo_illeggibile", didascalia=didascalia)
            grezze.append((numero, didascalia, [pc[i] for i in ruoli]))
    if n_col == 2 and _colonne_gemelle(grezze):
        # "Rettifiche | Importazione | Differenza": lo stesso importo stampato due volte su ogni riga
        # del documento non e' un esercizio precedente, e' una colonna sola
        grezze = [(p, d, v[:1]) for p, d, v in grezze]
        n_col = 1
        anni_doc = {k: a for k, a in anni_doc.items() if k == 0}
    return grezze, n_col, anni_doc


def _colonne_gemelle(grezze: list[tuple[int, str, list[Optional[Decimal]]]]) -> bool:
    """Le due colonne-esercizio portano lo stesso importo su ogni riga del documento che le ha
    entrambe, e almeno ``_MIN_IMPORTI_COLONNA`` di quegli importi non sono zero. Due esercizi veri
    non coincidono mai voce per voce in tutto il documento."""
    coppie = [(v[0], v[1]) for _, _, v in grezze if len(v) == 2 and v[0] is not None and v[1] is not None]
    return (sum(1 for a, _ in coppie if a != 0) >= _MIN_IMPORTI_COLONNA
            and all(a == b for a, b in coppie))


def _righe_da_grezze(grezze: list[tuple[int, str, list[Optional[Decimal]]]], n_col: int,
                     anni_doc: dict[int, int]):
    """Le regole dello schema di legge sulle righe grezze, da qualunque lettura vengano."""
    if not n_col:
        raise reso._Rifiuto("colonne_non_trovate")

    # "CONTO ECONOMICO  2025": l'anno della colonna stampato sul titolo non e' un importo; con un
    # importo il titolo non aprirebbe la sezione e il "21) Utile" resterebbe nel patrimonio netto
    anni_colonne = set(anni_doc.values())
    grezze = [(p, d, [None] * len(v)) if anni_colonne and _intestazione(d)
              and any(x is not None for x in v)
              and all(x is None or (x == x.to_integral() and int(x) in anni_colonne) for x in v)
              else (p, d, v)
              for p, d, v in grezze]
    grezze = _unisci_a_capo(grezze)
    righe_out: list[reso._Riga] = []
    radici_viste: set[str] = set()
    iniziato = finito = fuori_prospetto = False
    pendente: Optional[reso._Riga] = None     # totale di sezione stampato sul titolo
    ix_con_importi = False
    for indice, (numero, didascalia, valori) in enumerate(grezze):
        if finito:
            break
        ha_importi = any(v is not None for v in valori)
        if ha_importi and n_col == 1 and "Conto economico" in radici_viste:
            chiusura = _blocco_risultato(grezze, indice)
            if chiusura is not None:
                righe_out = _risultato_nel_netto(righe_out, *chiusura, numero)
                finito = True
                continue
        if "Passivo" in radici_viste and "Conto economico" not in radici_viste:
            apre_ce = _apre_conto_economico(didascalia)
            # i conti d'ordine (schema prima del D.Lgs. 139/2015) stanno dopo il passivo e fuori
            # dal prospetto: dal loro titolo fino al conto economico nessuna riga e' una voce
            if fuori_prospetto or (not ha_importi and _CONTI_ORDINE.match(
                    _norm(_ricompatta_spaziato(didascalia)))):
                if not apre_ce and _intestazione(didascalia) != ["Conto economico"]:
                    fuori_prospetto = True
                    continue
                fuori_prospetto = False
            if apre_ce:
                # "A) VALORE DELLA PRODUZIONE" senza il titolo del conto economico sopra (stampato
                # solo in testata di pagina, o mai): la sezione A) del conto economico lo apre
                if pendente is not None:
                    righe_out.append(pendente)
                    pendente = None
                radici_viste.add("Conto economico")
                righe_out.append(reso._Riga("Conto economico", [], numero))
        lato = _apre_lato_sp(didascalia)
        if (lato and "Conto economico" not in radici_viste and lato not in radici_viste
                and (("Stato patrimoniale" in radici_viste and lato == "Attivo"
                      and "Passivo" not in radici_viste)
                     or ("Attivo" in radici_viste and lato == "Passivo"))):
            # "STATO PATRIMONIALE" e subito "A) Crediti verso soci" (o "B) Immobilizzazioni"), poi
            # "A) Patrimonio netto" senza un titolo "Passivo": la prima voce di un lato lo apre
            if pendente is not None:
                righe_out.append(pendente)
                pendente = None
            radici_viste.add(lato)
            righe_out.append(reso._Riga(lato, [], numero))
        testate_sez = _intestazione(didascalia)
        if ha_importi and not (testate_sez and testate_sez[-1] in ("Attivo", "Passivo")):
            testate_sez = []
        if testate_sez:
            if pendente is not None:
                righe_out.append(pendente)
                pendente = None
            if ha_importi:
                # "STATO PATRIMONIALE ATTIVO 102.750": la sezione col suo totale sul titolo; il
                # totale chiude la sezione, verificato come quello stampato in fondo
                pendente = reso._Riga("Totale " + testate_sez[-1].lower(), _pieni(valori, n_col),
                                      numero)
            for t in testate_sez:
                if t in radici_viste:
                    continue
                if t == "Attivo" and "Stato patrimoniale" not in radici_viste:
                    radici_viste.add("Stato patrimoniale")
                    righe_out.append(reso._Riga("Stato patrimoniale", [], numero))
                radici_viste.add(t)
                righe_out.append(reso._Riga(t, [], numero))
            iniziato = True
            continue
        if not iniziato:
            continue
        if not ha_importi and _e_testata_colonne(didascalia):
            continue
        if not any(r.didascalia in ("Attivo", "Passivo", "Conto economico") for r in righe_out):
            if not ha_importi:
                continue        # intestazioni fra il titolo e la prima sezione
        if not didascalia.split() and ha_importi:
            # importi senza didascalia: il totale stampato di una voce intestazione, che
            # ``_totali_senza_didascalia`` collega alla sua voce. Seguiti da altre righe della
            # stessa voce ("Meno: fondo svalutazione") sono un subtotale intermedio, non il totale
            # della voce: restano fuori.
            seguente = grezze[indice + 1][1] if indice + 1 < len(grezze) else ""
            if seguente.strip() and not _intestazione(seguente) \
                    and not _forma_strutturale(seguente):
                continue
            righe_out.append(reso._Riga("", _pieni(valori, n_col), numero))
            continue
        if ha_importi and righe_out and _di_cui_scadenza(righe_out, didascalia, _pieni(valori, n_col)):
            continue
        forma = didascalia if _e_conto(didascalia) else _forma(didascalia)
        if forma is None:
            continue
        m = re.fullmatch(r"Totale\s*\(?\s*([A-D])\s*\)?", forma, re.I)
        if forma == "Totale delle imposte sul reddito dell'esercizio" and "Conto economico" not in radici_viste:
            # "TOTALE imposte anticipate" nell'attivo chiude la C.II.5-ter, non le imposte del conto economico
            forma = "Totale" + didascalia.strip()[6:]
        if m and "Conto economico" in radici_viste:
            # "TOTALE (C)": il totale della sezione del conto economico, col suo nome di legge
            forma = _TOTALI_SEZIONE_CE[m.group(1).upper()]
        if "Passivo" in radici_viste and "Conto economico" not in radici_viste:
            if reso._calcolato(forma) == "utile" and not ix_con_importi:
                # nel patrimonio netto, senza la sua "IX)", la riga del risultato e' la voce IX
                forma = "IX - " + forma
            elif reso._calcolato(forma) == "utile" and ha_importi and not any(valori):
                continue    # sotto la "IX" con i suoi importi, il risultato ripetuto a zero
            e = reso._enumeratore(forma)
            if e and e[0] == "R" and e[1] != ["VI"] and re.match(
                    r"^(?:varie\s+)?altre\s+riserve\b", _norm(re.sub(r"^[IVX]+ - ", "", forma))):
                # "VII - Altre riserve, distintamente indicate": lo schema prima del D.Lgs.
                # 139/2015 numerava le altre riserve VII; oggi sono la VI (come "22) Imposte")
                forma = "VI - " + re.sub(r"^[IVX]+ - ", "", forma)
                e = reso._enumeratore(forma)
            if e and e[0] == "R":
                ix_con_importi = e[1] == ["IX"] and ha_importi
        righe_out.append(reso._Riga(forma, _pieni(valori, n_col) if ha_importi else [], numero))
        if forma in ("Totale attivo", "Totale passivo"):
            pendente = None     # la sezione stampa anche il totale in fondo
        if ha_importi and reso._calcolato(forma) == "utile" and "Conto economico" in radici_viste:
            finito = True
    if pendente is not None:
        righe_out.append(pendente)
    righe_out = _straordinari_a_zero(righe_out)
    righe_out = _codici_puntati(righe_out)
    righe_out = _enumeratori_composti(righe_out)
    righe_out = _altri_fondi_schema_precedente(righe_out)
    righe_out = _numerazione_che_riparte(righe_out)
    righe_out = _totali_senza_didascalia(righe_out)
    righe_out = _ce_a_segno_algebrico(righe_out)
    tol = _tolleranza_dettaglio(righe_out)
    righe_out = _sottogruppi_senza_enumeratore(righe_out, tol)
    righe_out = _scadenze_con_totale(righe_out, tol)
    righe_out = _togli_scadenze_di_testa(righe_out, tol)
    righe_out = _togli_dettaglio_conti(righe_out, tol)
    righe_out = _totali_col_nome_della_voce(righe_out)
    # Due livelli di dettaglio ("7) Per servizi", "- Assicurazioni", "670201 Assicurazione automezzi"): tolti i conti,
    # le sotto-voci che ripartiscono la voce si riconoscono con la stessa prova, la loro somma.
    righe_out = _togli_dettaglio_conti(righe_out, tol)
    righe_out = _lettere_che_ripetono_la_riga(righe_out)
    righe_out = _titoli_con_totale(righe_out)
    righe_out = _utile_ripetuto_nelle_riserve(righe_out)
    righe_out = _perdite_su_cambi(righe_out)
    righe_out = _imposte_come_totale(righe_out)
    righe_out = _totali_di_sezione_ce(righe_out)
    righe_out = _sezioni_vuote(righe_out)
    righe_out = _sezioni_finanziarie_nette(righe_out)
    righe_out = _intestazioni_a_trattino(righe_out)
    righe_out = _raggruppamenti_con_dettaglio(righe_out)
    anni = [anni_doc[i] for i in range(n_col) if i in anni_doc]
    if len(anni) != n_col:
        anni = anni[:1] if anni else []
    return righe_out, n_col, anni


# il blocco finale "RISULTATO D'ESERCIZIO": ATTIVO, PASSIVO, UTILE STATO PATRIMONIALE, COSTI, RICAVI, UTILE CONTO
# ECONOMICO, SBILANCIO
_RE_RISULTATO_BLOCCO = re.compile(r"^(utile|perdita) (stato patrimoniale|conto economico)$")


def _blocco_risultato(grezze: list[tuple[int, str, list[Optional[Decimal]]]],
                      indice: int) -> Optional[tuple[Decimal, Decimal]]:
    """(risultato dello SP, risultato del CE) dal riepilogo che alcune situazioni contabili stampano in fondo al conto
    economico: "ATTIVO", "PASSIVO", "UTILE STATO PATRIMONIALE", "COSTI", "RICAVI", "UTILE CONTO ECONOMICO". E' l'unico
    posto dove questi documenti stampano il risultato, che nel passivo non c'e'. Vale solo se il blocco torna da solo
    (attivo - passivo = risultato dello SP): altrimenti None, e la lettura resta quella di prima."""
    if _norm(grezze[indice][1]) not in ("attivo", "attivita"):
        return None
    valori: dict[str, Decimal] = {}
    for _, didascalia, v in grezze[indice:indice + 8]:
        n = _norm(didascalia)
        if not v or v[0] is None:
            continue
        m = _RE_RISULTATO_BLOCCO.match(n)
        if m:
            valori[m.group(2)] = abs(v[0]) if m.group(1) == "utile" else -abs(v[0])
        elif n in ("attivo", "attivita", "passivo", "passivita"):
            valori[n[:6]] = v[0]
    if not {"attivo", "passiv", "stato patrimoniale", "conto economico"} <= {
            {"attivi": "attivo"}.get(k, k) for k in valori}:
        return None
    attivo = valori.get("attivo", valori.get("attivi"))
    if attivo - valori["passiv"] != valori["stato patrimoniale"]:
        return None
    return valori["stato patrimoniale"], valori["conto economico"]


def _risultato_nel_netto(righe: list[reso._Riga], utile_sp: Decimal, utile_ce: Decimal,
                         numero: int) -> list[reso._Riga]:
    """Le righe col risultato del riepilogo finale (``_blocco_risultato``) al suo posto nello schema: la voce IX del
    patrimonio netto, e il 21) in fondo al conto economico. I totali stampati del passivo e di "A) Patrimonio netto"
    non lo comprendono (e' il documento a dirlo: attivo - passivo = risultato), quindi crescono di tanto. Se il
    passivo stampa gia' una IX con un importo, le righe restano come sono: sarebbe contato due volte."""
    out = list(righe)
    inizio = next((k for k, r in enumerate(out) if r.didascalia == "Passivo"), None)
    fine = next((k for k, r in enumerate(out) if r.didascalia == "Conto economico"), len(out))
    if inizio is None or any(
            (reso._enumeratore(r.didascalia) == ("R", ["IX"]) or reso._calcolato(r.didascalia) == "utile")
            and any(r.valori) for r in out[inizio:fine]):
        return righe
    ix = reso._Riga("IX - Utile (perdita) dell'esercizio", [utile_sp], numero)
    posto = None
    for k in range(inizio + 1, fine):
        r = out[k]
        e = reso._enumeratore(r.didascalia)
        if r.valori and (e == ("L", ["A"]) or r.didascalia == "Totale passivo"
                         or _norm(r.didascalia).startswith("totale patrimonio netto")):
            out[k] = reso._Riga(r.didascalia, [r.valori[0] + utile_sp], r.pagina)
        if posto is None and ((e and e[0] == "L" and e[1] != ["A"]) or reso._e_totale(r.didascalia)):
            posto = k
    posto = fine if posto is None else posto
    ha_a = any(reso._enumeratore(r.didascalia) == ("L", ["A"]) for r in out[inizio:posto])
    out[posto:posto] = [ix] if ha_a else [reso._Riga("A) Patrimonio netto", [], numero), ix]
    out.append(reso._Riga("Utile (perdita) dell'esercizio", [utile_ce], numero))
    return out


def _altri_fondi_schema_precedente(righe: list[reso._Riga]) -> list[reso._Riga]:
    """"3) altri" fra i fondi per rischi e oneri: lo schema prima del D.Lgs. 139/2015, dove la B.3 erano gli altri
    fondi. Oggi sono la 4) (la 3) sono gli strumenti finanziari derivati passivi)."""
    out, lato, lettera = list(righe), None, None
    for k, r in enumerate(righe):
        if r.didascalia in _RADICI:
            lato, lettera = r.didascalia, None
        e = reso._enumeratore(r.didascalia)
        if e and e[0] == "L":
            lettera = e[1][0]
        elif (lato == "Passivo" and lettera == "B" and e == ("N", ["3"])
              and re.match(r"^altri\b", _norm(_senza_enumeratore(r.didascalia)))):
            out[k] = reso._Riga("4) " + _senza_enumeratore(r.didascalia), r.valori, r.pagina)
    return out


# "5-bis.a) Crediti tributari (entro es. successivo)", "2.d-bis.2) Crediti verso altri (oltre es. successivo)",
# "1.d-bis) Partecipazioni in altre imprese"
_RE_COMPOSTO = re.compile(r"^(\d{1,2}(?:-(?:bis|ter|quater|quinquies))?)\.([a-z](?:-(?:bis|ter))?)(\.\d)?\)\s+(\S.*)$")
_RE_SCADENZA_TRA_PARENTESI = re.compile(r"\(\s*(entro|oltre)\s+(?:l')?es\w*\.?\s+success\w*\.?\s*\)\s*$", re.I)


def _enumeratori_composti(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Il numero e la lettera della voce stampati insieme, con la scadenza fra parentesi in coda: "5-bis.a) Crediti
    tributari (entro es. successivo) 100" diventa la voce "5-bis)" con la sua scadenza, come nello schema che le stampa
    in due righe. La lettera subito dopo il numero e' solo la scadenza (a = entro, b = oltre); quando e' una vera
    sotto-voce ("2.d-bis.2)", "1.d-bis)") resta fra il numero e l'importo."""
    out: list[reso._Riga] = []
    for r in righe:
        m = _RE_COMPOSTO.match(r.didascalia)
        s = _RE_SCADENZA_TRA_PARENTESI.search(r.didascalia) if m else None
        if not m or not r.valori:
            out.append(r)
            continue
        testo = m.group(4)[:s.start() - m.start(4)].strip() if s else m.group(4)
        out.append(reso._Riga(f"{m.group(1)}) {testo}", [], r.pagina))
        if not s:
            out.append(reso._Riga(f"{m.group(2)}) {testo}", r.valori, r.pagina))
            continue
        if m.group(3):
            out.append(reso._Riga(f"{m.group(2)}) {testo}", [], r.pagina))
        out.append(reso._Riga(f"esigibili {s.group(1).lower()} l'esercizio successivo", r.valori, r.pagina))
    return out


_CONTI_ORDINE = re.compile(r"^conti d' ?ordine\b")


def _apre_lato_sp(didascalia: str) -> Optional[str]:
    """La prima voce di un lato dello stato patrimoniale: "A) Crediti verso soci" o "B)
    Immobilizzazioni" per l'attivo, "A) Patrimonio netto" per il passivo; None altrimenti."""
    n = _norm(_forma(didascalia) or "")
    if re.match(r"^a\) crediti verso soci\b|^b\) immobilizzazioni$", n):
        return "Attivo"
    if re.match(r"^a\) patrimonio netto\b", n):
        return "Passivo"
    return None


def _apre_conto_economico(didascalia: str) -> bool:
    """ "A) VALORE DELLA PRODUZIONE": la prima sezione del conto economico, che nello stato
    patrimoniale non c'e'."""
    return bool(re.match(r"^a\) valore della produzione\b", _norm(_forma(didascalia) or "")))


_DI_CUI_SCADENZA = re.compile(r"^di cui\s+(?:importi\s+)?esigibil[ie]\s+(entro|oltre)\b")


def _di_cui_scadenza(righe_out: list[reso._Riga], didascalia: str, valori: list[Decimal]) -> bool:
    """ "D.4 Debiti verso banche 1.000" seguita da "di cui esigibili oltre l'esercizio
    successivo 800": la scadenza stampata della voce. La voce diventa l'intestazione delle sue
    due scadenze, entro (1.000 - 800) e oltre (800), come nello schema che le stampa in due
    righe: senza, la quota oltre finirebbe a breve, e la scadenza e' una prova stampata. Solo
    sotto una voce con importo (non sotto un totale, dove il "di cui" resta un memo) e solo se
    la quota sta dentro la voce in ogni colonna, con lo stesso segno; altrimenti resta un memo.
    True se la riga e' stata assorbita cosi'."""
    m = _DI_CUI_SCADENZA.match(_norm(didascalia))
    voce = righe_out[-1]
    if not m or not voce.valori or reso._e_totale(voce.didascalia) or reso._calcolato(voce.didascalia) \
            or not (reso._enumeratore(voce.didascalia) or _codice_puntato(voce.didascalia)):
        return False
    if len(voce.valori) != len(valori) or any(
            abs(q) > abs(v) or (q != 0 and (q > 0) != (v > 0)) for q, v in zip(valori, voce.valori)):
        return False
    resto = [v - q for v, q in zip(voce.valori, valori)]
    entro, oltre = (valori, resto) if m.group(1) == "entro" else (resto, valori)
    righe_out[-1] = reso._Riga(voce.didascalia, [], voce.pagina)
    righe_out.append(reso._Riga("esigibili entro l'esercizio successivo", list(entro), voce.pagina))
    righe_out.append(reso._Riga("esigibili oltre l'esercizio successivo", list(oltre), voce.pagina))
    return True


def _intestazioni_a_trattino(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "17) interessi ed altri oneri finanziari - -" seguita da "altri 438 336" e dal suo totale:
    i trattini della voce sono la cella vuota di un'intestazione (i prospetti Infocamere
    stampano "-" dove non c'e' importo), non zero stampato. Una voce con enumeratore e tutti gli
    importi a zero, seguita da una riga senza enumeratore che porta importi (sua sotto-voce),
    e' un'intestazione: perde i valori, e la sotto-voce si colloca sotto di lei."""
    out = list(righe)
    for k in range(len(out) - 1):
        r, dopo = out[k], out[k + 1]
        if (r.valori and not any(r.valori) and reso._enumeratore(r.didascalia)
                and any(dopo.valori) and not _strutturale(dopo.didascalia)):
            out[k] = reso._Riga(r.didascalia, [], r.pagina)
    return out


_RE_RAGGRUPPAMENTO_SLASH = re.compile(r"^[a-e](?:/[a-e])+\)", re.I)


def _raggruppamenti_con_dettaglio(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "a/b/c) ammortamento delle immobilizzazioni immateriali e materiali, altre svalutazioni
    22.712" seguita da "a) ... 21.066" e "b) ... 1.646": la riga a barre e' la somma delle
    lettere che la seguono, stampata due volte (una compatta, una per lettera). Si toglie solo se
    le lettere sommano alla riga in ogni colonna: contarle entrambe raddoppierebbe la voce."""
    out: list[reso._Riga] = []
    for k, r in enumerate(righe):
        if r.valori and _RE_RAGGRUPPAMENTO_SLASH.match(r.didascalia.strip()):
            seguenti = []
            for f in righe[k + 1:]:
                if f.valori and re.match(r"^[a-e]\)", f.didascalia.strip()):
                    seguenti.append(f)
                else:
                    break
            if seguenti and _uguali([sum((f.valori[c] for f in seguenti), _ZERO)
                                     for c in range(len(r.valori))], r.valori, _ZERO):
                continue
        out.append(r)
    return out


def _testata_movimenti(testo: str) -> bool:
    """La testata delle colonne di una situazione contabile coi movimenti: "Dare" e "Avere" fra
    "Saldo iniziale" e "Saldo finale"."""
    parole = _norm(testo).split()
    return {"dare", "avere", "finale"} <= set(parole) and "saldo" in parole


def _bordo_saldo_finale(righe: list[list[tuple]]) -> Optional[float]:
    """Il bordo destro della parola "finale" nella testata coi movimenti, o None."""
    for r in righe:
        if _testata_movimenti(" ".join(str(w[4]) for w in r)):
            finale = [w for w in r if _norm(str(w[4])) == "finale"]
            if finale:
                return float(finale[-1][2])
    return None


def _ruoli_datati(ruoli: list[int], anni_pag: dict[int, int]) -> list[int]:
    """Quando la testata della pagina mette due anni diversi sopra due colonne-esercizio, gli
    esercizi sono quelle colonne: una colonna di importi senza anno sopra non e' un esercizio.
    Sono i numeri dentro le descrizioni dei conti ("C/C 1234", "MUTUO N. 5678") che, incolonnati
    per caso, fanno una colonna a sinistra: presa per il primo esercizio spingerebbe fuori il
    secondo. Senza due anni in testata decide l'ordine, come sempre."""
    datati = [i for i in ruoli if i in anni_pag]
    if len({anni_pag[i] for i in datati}) < 2:
        return ruoli
    return datati


def _parziali(lette: list[list], ruoli: list[int], anni_pag: dict[int, int],
              voce_con_importo: bool):
    """Colonna dei parziali: due colonne-esercizio vicine che non sono MAI piene sulla stessa
    riga, e la cui testata non dice due anni diversi, sono un esercizio solo stampato su due
    incolonnamenti (parziali a sinistra, totali a destra). Due esercizi veri condividono quasi
    ogni riga. Un parziale sotto una voce che porta gia' il suo importo nella colonna dei totali
    e' il dettaglio della voce ("Costi", "(Ammortamenti)", i conti), gia' compreso: si toglie,
    se non e' a sua volta una voce di legge. Sotto una voce senza importo (il gestionale stampa il
    totale su una riga a parte, senza didascalia) i parziali sono le sue sotto-voci: restano,
    nella colonna dei totali. La voce aperta prosegue da una pagina all'altra."""
    k = 0
    while k + 1 < len(ruoli):
        a, b = ruoli[k], ruoli[k + 1]
        na = sum(1 for riga in lette if riga[1][a] is not None)
        nb = sum(1 for riga in lette if riga[1][b] is not None)
        if ((a in anni_pag and b in anni_pag and anni_pag[a] != anni_pag[b]) or not na or not nb
                or na + nb < _MIN_IMPORTI_COLONNA
                or any(riga[1][a] is not None and riga[1][b] is not None for riga in lette)):
            k += 1
            continue
        nuove = []
        for riga in lette:
            didascalia, pc = riga[0], riga[1]
            strutturale = _forma_strutturale(didascalia)
            if pc[a] is not None:
                if voce_con_importo and not strutturale:
                    continue
                pc[b], pc[a] = pc[a], None
            elif strutturale:
                voce_con_importo = pc[b] is not None
            nuove.append(riga)
        lette = nuove
        if a in anni_pag:
            anni_pag.setdefault(b, anni_pag[a])     # la testata sopra i parziali vale per i totali
        del ruoli[k]
    return lette, ruoli, voce_con_importo


# Due gruppi di parole della stessa riga sono due celle se fra loro c'e' piu' di cosi' (punti).
_STACCO_CELLE = 24.0


def _celle(parole: list[tuple]) -> list[str]:
    """Le celle di testo di una riga: gruppi di parole separati da uno stacco largo."""
    celle: list[list[tuple]] = []
    for w in parole:
        if _norm(str(w[4])) in _EURO:
            continue
        if celle and float(w[0]) - float(celle[-1][-1][2]) <= _STACCO_CELLE:
            celle[-1].append(w)
        else:
            celle.append([w])
    return [" ".join(str(w[4]) for w in c) for c in celle]


def _unisci_a_capo(grezze: list) -> list:
    """Una didascalia andata a capo: la riga senza importi che finisce a meta' frase ("TOTALE
    RETTIFICHE DI VALORE DI") o a meta' parola ("di con-" / "sumo e di merci") e la riga sotto,
    sulla stessa pagina, che la completa e porta gli importi, o che comincia in minuscolo, sono
    una riga sola."""
    out: list = []
    for numero, didascalia, valori in grezze:
        if out:
            p_num, p_did, p_val = out[-1]
            senza = not any(v is not None for v in p_val)
            continua = didascalia[:1].islower() and not _forma_strutturale(didascalia)
            sillaba = re.search(r"[^\W\d_]-$", p_did or "")
            if (p_num == numero and senza and p_did and not _intestazione(p_did)
                    and not _intestazione(didascalia) and not _e_testata_colonne(p_did)
                    and (reso._frase_aperta(_ricompatta_spaziato(p_did)) or sillaba)
                    and not _forma_strutturale(didascalia)):
                unione = p_did[:-1] + didascalia if sillaba else p_did + " " + didascalia
                out[-1] = (numero, unione, valori)
                continue
            # il seguito, senza importi e in minuscolo, di una didascalia che li ha gia'
            # ("b) da titoli ... che non costituiscono" / "partecipazioni"); una sotto-voce
            # ("da imprese controllate") porta invece i suoi importi e resta una riga sua
            # ... o che comincia in maiuscolo sotto una didascalia rimasta a meta' frase ("C)
            # TRATTAMENTO DI FINE RAPPORTO DI 1.000" / "LAVORO SUBORDINATO")
            if (p_num == numero and not senza and not any(v is not None for v in valori) and p_did
                    and (continua or (reso._frase_aperta(_ricompatta_spaziato(p_did)) and didascalia.strip()
                                      and not didascalia.rstrip().endswith(":")
                                      and not _forma_strutturale(didascalia)
                                      and not _intestazione(didascalia)
                                      and not _e_testata_colonne(didascalia)))):
                out[-1] = (numero, p_did + " " + didascalia, p_val)
                continue
        out.append((numero, didascalia, valori))
    return out


def _forma_strutturale(didascalia: str) -> bool:
    forma = _forma(didascalia)
    return bool(forma) and _strutturale(forma)


def _strutturale(didascalia: str) -> bool:
    return bool(reso._enumeratore(didascalia) or reso._e_totale(didascalia)
                or reso._scadenza(didascalia) or reso._calcolato(didascalia)
                or didascalia in _RADICI or _codice_puntato(didascalia))


def _livello(didascalia: str) -> Optional[int]:
    e = reso._enumeratore(didascalia)
    return reso._LIVELLO[e[0]] if e else None


def _senza_enumeratore(didascalia: str) -> str:
    return re.sub(r"^\S+\)\s*", "", didascalia)


def _totale_di(didascalia: str) -> str:
    """Il totale di una voce col nome di legge, senza il suo enumeratore: "C) Proventi ed oneri
    finanziari" -> "Totale proventi e oneri finanziari", "20) Imposte sul reddito" -> "Totale
    delle imposte sul reddito dell'esercizio". Cosi' lo riconoscono i controlli."""
    testo = re.sub(r"^\S+?\)\s*|^[IVX]+ - ", "", didascalia)
    return _forma("Totale " + testo) or "Totale " + didascalia


# --------------------------------------------------------------------------------------
# Struttura: dalle righe lette all'albero dello schema
# --------------------------------------------------------------------------------------

def _straordinari_a_zero(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "E) Proventi e oneri straordinari" (lo schema prima del D.Lgs. 139/2015), con le sue "20)
    proventi" e "21) oneri" e i loro totali, tutta a zero: non porta massa, e i suoi numeri sono
    quelli che oggi hanno le imposte e il risultato. Si toglie, dal titolo fino al risultato prima
    delle imposte. Una sezione E con importi resta, e la sua lettura si rifiuta."""
    try:
        inizio = next(k for k, r in enumerate(righe)
                      if reso._enumeratore(r.didascalia) == ("L", ["E"])
                      and "straordinar" in _norm(r.didascalia)
                      and any(x.didascalia == "Conto economico" for x in righe[:k]))
    except StopIteration:
        return righe
    fine = next((k for k in range(inizio + 1, len(righe))
                 if reso._calcolato(righe[k].didascalia) == "prima_imposte"), None)
    if fine is None or any(any(r.valori) for r in righe[inizio:fine]):
        return righe
    return righe[:inizio] + righe[fine:]


def _numerazione_che_riparte(righe: list[reso._Riga]) -> list[reso._Riga]:
    """La numerazione dello schema non torna mai indietro: un numero arabo minore di quello
    della voce aperta ("1) da imprese controllate" sotto 16), "1) Imposte correnti" sotto 20))
    e' il dettaglio della voce, non una nuova voce: perde il numero e resta una sua riga. Allo
    stesso modo la stessa lettera ripetuta subito sotto la voce a lettera aperta ("d) proventi
    diversi dai precedenti:" / "d) da altri 0,58") e' il suo dettaglio, non una voce sorella."""
    out: list[reso._Riga] = []
    arabo_aperto: Optional[int] = None
    for r in righe:
        e = reso._enumeratore(r.didascalia)
        if r.didascalia in _RADICI or (e and e[0] in ("L", "R")):
            arabo_aperto = None
        elif e and e[0] == "N":
            numero = int(re.match(r"\d+", e[1][0]).group())
            if arabo_aperto is not None and numero < arabo_aperto:
                out.append(reso._Riga(_senza_enumeratore(r.didascalia), r.valori, r.pagina))
                continue
            arabo_aperto = numero
        elif e and e[0] == "l" and out and not out[-1].valori and r.valori \
                and reso._enumeratore(out[-1].didascalia) == e:
            out.append(reso._Riga(_senza_enumeratore(r.didascalia), r.valori, r.pagina))
            continue
        out.append(r)
    return out


def _padre_di_cui_e_totale(out: list[reso._Riga], valori: list[Decimal]) -> Optional[reso._Riga]:
    """L'ultima riga di ``out`` e' una voce senza importo e ha sorelle gia' stampate sotto lo
    stesso padre (anch'esso senza importo): se le sorelle con importo sommano agli ``valori``,
    quegli importi sono il totale del padre. None altrimenti."""
    ultima = out[-1]
    liv = _livello(ultima.didascalia)
    if liv is None:
        return None
    somma = [_ZERO] * len(valori)
    trovate = 0
    for r in reversed(out[:-1]):
        lr = _livello(r.didascalia)
        if lr is None:
            if r.didascalia in _RADICI or reso._calcolato(r.didascalia) or reso._e_totale(r.didascalia):
                return None
            continue
        if lr < liv:
            if r.valori or not trovate:
                return None
            return r if _uguali(somma, valori, _ZERO) else None
        if lr == liv and r.valori:
            somma = [a + b for a, b in zip(somma, r.valori)]
            trovate += 1
    return None


def _totali_senza_didascalia(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Una riga di soli importi, senza didascalia, chiude la voce intestazione aperta piu'
    interna (una voce con enumeratore stampata senza importi: "22) Imposte sul reddito" seguita
    dalle sue righe, poi gli importi del totale da soli). Diventa "Totale <voce>" e si verifica
    sulle sotto-voci come ogni totale stampato. Subito sotto la voce senza importi sono i suoi,
    stampati a capo; uguali alla riga sopra ne sono la ripetizione (il netto della voce); senza
    una voce aperta da chiudere non sono una riga."""
    out: list[reso._Riga] = []
    aperte: list[tuple[int, reso._Riga]] = []
    for r in righe:
        if r.didascalia == "":
            if out and out[-1].valori == r.valori:
                continue
            if out and out[-1].didascalia and not out[-1].valori \
                    and (_livello(out[-1].didascalia) is not None
                         or reso._scadenza(out[-1].didascalia)):
                padre = _padre_di_cui_e_totale(out, r.valori)
                if padre is not None:
                    # "a) vari 191" / "b) contributi" (senza importo) / "191": le sorelle gia'
                    # stampate sommano alla riga, che quindi chiude il padre, non e' di "b)"
                    while aperte and aperte[-1][1] is not padre:
                        aperte.pop()
                    if aperte:
                        aperte.pop()
                    out.append(reso._Riga(_totale_di(padre.didascalia), r.valori, r.pagina))
                    continue
                if aperte and aperte[-1][1] is out[-1]:
                    aperte.pop()
                out[-1] = reso._Riga(out[-1].didascalia, r.valori, out[-1].pagina)
                continue
            if aperte:
                _, titolo = aperte.pop()
                out.append(reso._Riga(_totale_di(titolo.didascalia), r.valori, r.pagina))
            continue
        if r.didascalia in _RADICI or reso._calcolato(r.didascalia) or reso._e_totale(r.didascalia):
            if not reso._e_totale(r.didascalia):
                aperte = []
            elif aperte:
                aperte.pop()        # un totale con la sua didascalia chiude la voce piu' interna
        else:
            liv = _livello(r.didascalia)
            if liv is not None:
                while aperte and aperte[-1][0] >= liv:
                    aperte.pop()
                if not r.valori:
                    aperte.append((liv, r))
        out.append(r)
    return out


def _totali_col_nome_della_voce(righe: list[reso._Riga]) -> list[reso._Riga]:
    """"22) imposte sul reddito dell'esercizio" senza importi, le sue righe, poi "imposte sul reddito dell'esercizio
    520" senza la parola «totale»: e' il totale della voce, col nome della voce. Contata come una riga in piu' la
    raddoppiava. Diventa il totale solo se le righe in mezzo lo riproducono in ogni colonna (``_scompone``) e se il
    documento non stampa subito dopo un totale suo: "Altri ricavi e proventi" puo' essere anche una riga vera sotto la
    voce omonima."""
    out = list(righe)
    aperta: Optional[int] = None
    for k, r in enumerate(righe):
        if _strutturale(r.didascalia):
            if reso._enumeratore(r.didascalia):
                aperta = None if r.valori else k
            elif reso._scadenza(r.didascalia) is None:
                aperta = None
            continue
        if aperta is None or not any(r.valori or []):
            continue
        voce, nome = _norm(_senza_enumeratore(righe[aperta].didascalia)), _norm(r.didascalia)
        if min(len(voce), len(nome)) < 15 or not (voce.startswith(nome) or nome.startswith(voce)):
            continue
        dopo = righe[k + 1] if k + 1 < len(righe) else None
        corpo = _valori_corsa(righe[aperta + 1:k])
        if (corpo and all(len(v) == len(r.valori) for v in corpo) and _scompone(list(r.valori), corpo, _ZERO)
                and not (dopo is not None and reso._e_totale(dopo.didascalia) and _stesso_nome(dopo.didascalia, nome))):
            out[k] = reso._Riga(_totale_di(righe[aperta].didascalia), r.valori, r.pagina)
            aperta = None
    return out


# Quanto puo' scostarsi dall'utile la riserva che lo ripete: gli arrotondamenti all'euro del documento.
_TOLLERANZA_UTILE_RIPETUTO = Decimal("5")


def _utile_ripetuto_nelle_riserve(righe: list[reso._Riga]) -> list[reso._Riga]:
    """L'utile dell'anno stampato due volte nel patrimonio netto: dentro le altre riserve ("Varie altre riserve
    50.003", il conto automatico che chiude lo stato patrimoniale quando il risultato non e' ancora registrato) e alla
    voce IX (50.000). E' il documento a dirlo: "TOTALE Patrimonio netto" e' la somma delle voci SENZA la IX. Il doppio
    si toglie dalla riserva, dove resta il solo arrotondamento, e i totali stampati tornano tutti. Se il totale
    comprende gia' la IX, o nessuna riserva la ripete, le righe restano come sono."""
    inizio = next((k for k, r in enumerate(righe) if r.didascalia == "Passivo"), None)
    if inizio is None:
        return righe
    a = next((k for k in range(inizio, len(righe))
              if reso._enumeratore(righe[k].didascalia) == ("L", ["A"])), None)
    if a is None or righe[a].valori:
        return righe
    ix = next((k for k in range(a, len(righe)) if reso._enumeratore(righe[k].didascalia) == ("R", ["IX"])
               and any(righe[k].valori)), None)
    fine = next((k for k in range(ix or a, len(righe)) if reso._e_totale(righe[k].didascalia)
                 and _stesso_nome(righe[k].didascalia, righe[a].didascalia)), None) if ix else None
    if fine is None or not righe[fine].valori or any(
            (reso._enumeratore(r.didascalia) or ("",))[0] == "L" for r in righe[a + 1:fine]):
        return righe
    utile, totale = righe[ix].valori, righe[fine].valori
    # le voci del netto: ogni romano una volta, col suo importo o con quello del suo totale
    somma = [_ZERO] * len(totale)
    k = a + 1
    while k < fine:
        r = righe[k]
        if (reso._enumeratore(r.didascalia) or ("",))[0] != "R":
            return righe
        valori, k = r.valori, k + 1
        while k < fine and (reso._enumeratore(righe[k].didascalia) or ("",))[0] != "R":
            if not r.valori:
                valori = righe[k].valori      # l'ultima riga del gruppo: il suo totale
            k += 1
        if valori:
            somma = [x + y for x, y in zip(somma, valori)]
    if not _uguali([s - u for s, u in zip(somma, utile)], totale, _ZERO):
        return righe
    doppie = [k for k in range(a + 1, ix) if righe[k].valori and len(righe[k].valori) == len(utile)
              and _uguali(righe[k].valori, utile, _TOLLERANZA_UTILE_RIPETUTO)]
    voci = [k for k in doppie if not reso._e_totale(righe[k].didascalia)]
    if len(voci) != 1:
        return righe
    out = list(righe)
    for k in doppie:
        out[k] = reso._Riga(righe[k].didascalia, [x - u for x, u in zip(righe[k].valori, utile)], righe[k].pagina)
    out[voci[0]]._utile_ripetuto = (righe[voci[0]].didascalia, list(righe[voci[0]].valori), list(utile))
    return out


def _sottogruppi_senza_enumeratore(righe: list[reso._Riga], tol: Decimal) -> list[reso._Riga]:
    """ "Riserve da condono fiscale:" senza importi, le sue righe, poi "TOTALE Riserve da condono
    fiscale:": un sottogruppo senza enumeratore dentro la voce, col suo subtotale. Il titolo e il
    subtotale non sono righe della voce: il subtotale, letto come totale, chiuderebbe la voce
    aperta (la "VII - Altre riserve" sopra) e le righe dopo salirebbero di un livello. Si tolgono
    i due, e restano le righe, solo se il subtotale e' la loro somma in ogni colonna."""
    via: set[int] = set()
    for i, r in enumerate(righe):
        if r.valori or _strutturale(r.didascalia) or not r.didascalia.strip():
            continue
        nome = _parole_nome(r.didascalia)
        if not nome:
            continue
        for j in range(i + 1, len(righe)):
            t = righe[j]
            if reso._e_totale(t.didascalia):
                if t.valori and _parole_nome(t.didascalia) == nome:
                    corpo = [f.valori for f in righe[i + 1:j] if f.valori]
                    somma = [sum((v[c] for v in corpo), _ZERO) for c in range(len(t.valori))]
                    if all(len(v) == len(t.valori) for v in corpo) and _uguali(somma, t.valori, tol):
                        via.update((i, j))
                break
            if _strutturale(t.didascalia) or not t.valori and not _e_conto(t.didascalia) \
                    and j > i + 1 and not righe[j - 1].valori:
                break
    return [r for k, r in enumerate(righe) if k not in via]


def _uguali(a, b, tol: Decimal) -> bool:
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def _ce_a_segno_algebrico(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Conto economico stampato col segno algebrico (i costi negativi): lo si riconosce dal
    documento stesso - il totale dei costi della produzione e' negativo e la differenza A - B
    stampata e' la SOMMA dei due totali stampati. Allora ogni riga dei costi (B, 17, 19, 20)
    cambia segno, totali compresi, e torna nella convenzione dello schema di legge; i
    risultati intermedi (differenza, C, D, risultato prima delle imposte, utile) sono gia'
    con il segno giusto e restano. Se le voci dei costi sono positive e solo il totale porta il
    meno ("Totale (B) -90.000") e' il segno della sottrazione stampato sul totale: cambia
    segno solo il totale."""
    try:
        inizio = next(k for k, r in enumerate(righe) if r.didascalia == "Conto economico")
    except StopIteration:
        return righe
    diff = next((k for k in range(inizio, len(righe))
                 if reso._calcolato(righe[k].didascalia) == "differenza" and righe[k].valori), None)
    if diff is None or diff - 1 <= inizio:
        return righe
    tot_b = righe[diff - 1]
    inizio_b = next((k for k in range(inizio, diff)
                     if reso._enumeratore(righe[k].didascalia) == ("L", ["B"])), None)
    if not reso._e_totale(tot_b.didascalia) or not tot_b.valori or inizio_b is None:
        return righe
    tot_a = next((righe[k] for k in range(inizio_b - 1, inizio, -1)
                  if reso._e_totale(righe[k].didascalia) and righe[k].valori), None)
    if tot_a is None or not tot_b.valori[0] < 0:
        return righe
    if not _uguali([a + b for a, b in zip(tot_a.valori, tot_b.valori)], righe[diff].valori, _ZERO):
        return righe
    voci_b = [r.valori[0] for r in righe[inizio_b:diff]
              if r.valori and r.valori[0] != 0 and not reso._e_totale(r.didascalia)]
    if sum(1 for v in voci_b if v < 0) * 2 <= len(voci_b):
        return [reso._Riga(r.didascalia, [-v for v in r.valori], r.pagina)
                if inizio_b <= k < diff and reso._e_totale(r.didascalia) and r.valori
                and r.valori[0] < 0 else r for k, r in enumerate(righe)]
    out = list(righe[:inizio_b])
    arabo: Optional[str] = None
    for k in range(inizio_b, len(righe)):
        r = righe[k]
        e = reso._enumeratore(r.didascalia)
        if e and e[0] == "L":
            arabo = None
        elif e and e[0] == "N":
            arabo = e[1][0]
        if reso._calcolato(r.didascalia) or r.didascalia in (
                "Totale proventi e oneri finanziari",
                "Totale delle rettifiche di valore di attivita' e passivita' finanziarie"):
            if reso._calcolato(r.didascalia) == "differenza":
                arabo = None
            out.append(r)
            continue
        costo = (k < diff) or arabo in ("17", "19", "20")
        out.append(reso._Riga(r.didascalia, [-v for v in r.valori] if costo else r.valori,
                              r.pagina))
    return out


def _tolleranza_dettaglio(righe: list[reso._Riga]) -> Decimal:
    """Lo scarto ammesso fra una riga e i conti che la compongono: quello dei totali del
    documento. In un documento che stampa le voci di legge all'euro (anche quando i conti
    portano i centesimi) la voce e' l'arrotondamento della somma dei conti, non la somma degli
    arrotondati; altrimenti zero."""
    voci = [v for r in righe if _strutturale(r.didascalia) for v in r.valori]
    if voci and all(v == v.to_integral_value() for v in voci):
        return _TOLLERANZA_INTERI
    return _ZERO


# Oltre questo numero di righe la prova coi segni liberi non e' piu' una prova.
_MAX_RIGHE_CON_SEGNO = 8


def _scompone(bersaglio: list[Decimal], valori: list[list[Decimal]], tol: Decimal) -> bool:
    """I valori (nell'ordine di stampa) sono il dettaglio del bersaglio: la loro somma lo
    riproduce, contando ogni riga una volta sola. Un conto seguito dai sottoconti che lo
    compongono esattamente (mastro e foglie) conta una volta: si sommano i mastri OPPURE le
    foglie, mai entrambi, ed e' il totale stampato - non il codice - a dire chi e' il mastro.
    Il dettaglio puo' essere stampato col segno della sezione (dare/avere): la somma vale anche
    cambiata di segno, ma con un segno solo per tutte le colonne. Infine, per poche righe, le
    componenti di segno opposto stampate positive ("17-bis) utili e perdite su cambi (97)":
    "utili su cambi 29", "perdite su cambi 126"): uno stesso segno per riga deve chiudere ogni
    colonna, e la prima riga resta additiva; come sopra, la somma vale anche cambiata di segno
    ("2) Variazione delle rimanenze 300" sopra "(Rimanenze iniziali) 500" e "Rimanenze finali
    800": la prima riga si sottrae)."""
    n = len(valori)
    if not n:
        return False
    colonne = len(bersaglio)
    prefissi = [[_ZERO] * colonne]
    for v in valori:
        prefissi.append([a + b for a, b in zip(prefissi[-1], v)])
    stati: list[set] = [set() for _ in range(n + 1)]
    stati[0].add(tuple([_ZERO] * colonne))
    for i in range(n):
        if not stati[i]:
            continue
        for s in stati[i]:
            stati[i + 1].add(tuple(a + b for a, b in zip(s, valori[i])))
        # la riga i e' un mastro: le righe i+1..j-1 sono i suoi conti
        for j in range(i + 2, n + 1):
            figli = [prefissi[j][c] - prefissi[i + 1][c] for c in range(colonne)]
            if _uguali(figli, valori[i], tol):
                for s in stati[i]:
                    stati[j].add(tuple(a + b for a, b in zip(s, valori[i])))
        for k in range(i + 1, n + 1):
            if len(stati[k]) > 4096:
                return False        # troppe letture possibili: nessuna e' una prova
    if any(_uguali(s, bersaglio, tol) or _uguali(s, [-x for x in bersaglio], tol)
           for s in stati[n]):
        return True
    # una riga a zero in ogni colonna vale lo stesso con qualunque segno: non conta fra le righe
    # della prova (lo schema stampa spesso decine di conti a zero sotto due che contano)
    valori = [v for v in valori if any(v)]
    n = len(valori)
    if n < 2 or n > _MAX_RIGHE_CON_SEGNO:
        return False
    for maschera in range(1, 1 << (n - 1)):
        segni = [1] + [-1 if maschera >> (k - 1) & 1 else 1 for k in range(1, n)]
        if any(a != b and va == vb and any(va)
               for (a, va), (b, vb) in itertools.combinations(zip(segni, valori), 2)):
            continue        # due righe uguali di segno opposto si annullano: non e' una prova
        if _gruppo_che_si_annulla(segni, valori, tol):
            continue        # una sotto-voce annullata dai suoi stessi conti: assorbita, non spiegata
        somma = [sum((s * v[c] for s, v in zip(segni, valori)), _ZERO) for c in range(colonne)]
        if _uguali(somma, bersaglio, tol) or _uguali(somma, [-x for x in bersaglio], tol):
            return True
    return False


def _gruppo_che_si_annulla(segni: list[int], valori: list[list[Decimal]], tol: Decimal) -> bool:
    """Righe consecutive che coi segni scelti sommano a zero in ogni colonna: una sotto-voce ("Altri 600") e i conti
    che la compongono ("400", "200") presi col segno opposto. Non portano nulla alla somma, quindi la prova coi segni
    liberi la chiudono sempre: la voce sorella spariva dentro il dettaglio della riga sopra (dicembre 2026). Una riga
    di un gruppo cosi' non e' spiegata da nessuno, e la combinazione non e' una prova."""
    n, colonne = len(valori), len(valori[0])
    if n < 3:
        return False
    for i in range(n - 1):
        somma = [segni[i] * v for v in valori[i]]
        for j in range(i + 1, n):
            somma = [a + segni[j] * b for a, b in zip(somma, valori[j])]
            if len({segni[k] for k in range(i, j + 1)}) == 2 and _uguali(somma, [_ZERO] * colonne, tol):
                return True
    return False


def _sorella_a_segno_opposto(bersaglio: list[Decimal], corsa: list[reso._Riga], tol: Decimal) -> int:
    """Quante righe della corsa sono il dettaglio del bersaglio, quando dopo di loro comincia una voce sorella col suo
    dettaglio stampato a segno opposto: "Imposte di esercizi precedenti 90", "- IRES 90", poi "Imposte anticipate 20",
    "- IRES -15", "- IRAP -5". La sorella e i suoi conti sommano a zero, quindi la corsa intera torna lo stesso e la
    sorella spariva col dettaglio della voce sopra. Vale anche quando ogni voce stampa i suoi conti a segno opposto
    (costi col meno, conti in dare). Zero se non e' cosi'. Una riga che comincia col codice di un conto
    non e' una voce sorella: resta nel dettaglio."""
    righe = [(k, f) for k, f in enumerate(corsa) if f.valori]
    if any(len(f.valori) != len(bersaglio) for _, f in righe):
        return 0
    somma = [_ZERO] * len(bersaglio)
    for p, (k, f) in enumerate(righe):
        if (p and (_uguali(somma, bersaglio, tol) or _uguali(somma, [-x for x in bersaglio], tol))
                and any(f.valori) and not _e_conto(f.didascalia)):
            seguito = list(f.valori)
            for _, g in righe[p + 1:]:
                seguito = [a + b for a, b in zip(seguito, g.valori)]
                if any(g.valori) and _uguali(seguito, [_ZERO] * len(seguito), tol):
                    return k
        somma = [a + b for a, b in zip(somma, f.valori)]
    return 0


def _corsa_dettaglio(righe: list[reso._Riga], i: int) -> int:
    """Fine (esclusa) della corsa di righe di dettaglio che comincia in i: righe senza
    enumeratore, con importi; una riga senza importi vi rientra solo se la corsa continua dopo
    di lei con un conto (la seconda riga di una didascalia di conto andata a capo)."""
    j = i
    while j < len(righe) and not _strutturale(righe[j].didascalia):
        if not righe[j].valori:
            k = j
            while k < len(righe) and not righe[k].valori and not _strutturale(righe[k].didascalia):
                k += 1
            if k < len(righe) and righe[k].valori and not _strutturale(righe[k].didascalia) \
                    and k > j and _e_conto(righe[k].didascalia):
                j = k
                continue
            break
        j += 1
    return j


def _valori_corsa(righe: list[reso._Riga]) -> list[list[Decimal]]:
    return [list(f.valori) for f in righe if f.valori]


def _oltre_il_totale_della_voce(righe: list[reso._Riga], i: int, voce: reso._Riga) -> int:
    """ "VI - Altre riserve 1", i suoi conti, "Totale altre riserve 1": tolti i conti, il totale
    che ripete la voce (stessi importi, stesso nome) va via con loro, altrimenti chiude il padre
    della voce e quella dopo sale di un livello. Vale comunque i conti siano stati tolti, anche
    tutti a zero."""
    if (i < len(righe) and reso._enumeratore(voce.didascalia)
            and reso._e_totale(righe[i].didascalia)
            and righe[i].valori == voce.valori
            and _stesso_nome(righe[i].didascalia, voce.didascalia)):
        return i + 1
    return i


def _togli_dettaglio_conti(righe: list[reso._Riga], tol: Decimal = _ZERO) -> list[reso._Riga]:
    """Sotto una riga con importo (voce di legge, scadenza, o sotto-voce senza enumeratore),
    le righe di dettaglio che la riproducono (vedi ``_scompone``) sono i conti che la
    compongono: la riga li ha gia' contati. Si prova l'intera corsa di dettaglio; se non torna,
    la sola testa di righe che cominciano con un codice conto (la sotto-voce "Riserva
    straordinaria" seguita dal suo conto "23010 Riserva straordinaria", e poi dalla sotto-voce
    successiva). Se nessuna delle due torna, le righe restano: decidera' il totale stampato."""
    out: list[reso._Riga] = []
    i = 0
    while i < len(righe):
        r = righe[i]
        out.append(r)
        i += 1
        if (not r.valori or reso._e_totale(r.didascalia) or reso._calcolato(r.didascalia)
                or _e_conto(r.didascalia)):
            continue        # un conto non e' una voce: i mastri li riconosce ``_scompone``
        fine = _corsa_dettaglio(righe, i)
        if fine == i:
            continue
        tagli = [fine]
        k = i
        while k < fine and (_e_conto(righe[k].didascalia) or not righe[k].valori):
            k += 1
        while k > i and not righe[k - 1].valori:
            k -= 1
        if i < k < fine:
            tagli.append(k)
        testa = _testa_che_somma(r.valori, righe[i:fine], tol)
        if testa:
            tagli.append(i + testa)
        if any(r.valori) and all(not any(f.valori) for f in righe[i:fine]):
            # sotto una riga con importo, righe tutte a zero ("Acconti su dividendi 0",
            # "Copertura parziale perdita 0" sotto la IX): dettaglio o no, non portano massa
            i = _oltre_il_totale_della_voce(righe, fine, r)
            continue
        sorella = _sorella_a_segno_opposto(r.valori, righe[i:fine], tol)
        if sorella:
            tagli.insert(0, i + sorella)
        for taglio in tagli:
            # una riga a zero toglie solo conti a zero: con i segni liberi lo zero "si compone"
            # con qualunque mastro e i suoi conti ("Contributi 0" prima di "Altri 4.800" + il
            # suo conto), e si perderebbe massa letta
            if not any(r.valori) and any(any(f.valori) for f in righe[i:taglio]):
                continue
            if (_scompone(list(r.valori), _valori_corsa(righe[i:taglio]), tol)
                    or _scompone_tra_parentesi(list(r.valori), righe[i:taglio], tol)):
                i = _oltre_il_totale_della_voce(righe, taglio, r)
                break
    return out


_TRA_PARENTESI = re.compile(r"^\(.*\)$")


def _scompone_tra_parentesi(bersaglio: list[Decimal], corsa: list[reso._Riga], tol: Decimal) -> bool:
    """Il dettaglio coi componenti da sottrarre stampati fra parentesi ("(Sconti e abbuoni su
    acquisti)", "(Rimanenze finali)", "(Ammortamenti)"): la riga fra parentesi conta col meno, le
    altre col piu', e la somma riproduce la riga in ogni colonna. Solo la somma semplice: le
    parentesi sono il segno che il documento stampa, non una prova coi segni liberi."""
    if not any(f.valori and _TRA_PARENTESI.match(f.didascalia.strip()) for f in corsa):
        return False
    firmati = [[-v for v in f.valori] if _TRA_PARENTESI.match(f.didascalia.strip()) else list(f.valori)
               for f in corsa if f.valori]
    if any(len(v) != len(bersaglio) for v in firmati):
        return False
    somma = [sum((v[c] for v in firmati), _ZERO) for c in range(len(bersaglio))]
    return _uguali(somma, bersaglio, tol) or _uguali(somma, [-x for x in bersaglio], tol)


def _testa_che_somma(valori: list[Decimal], corsa: list[reso._Riga], tol: Decimal) -> int:
    """La testa piu' lunga della corsa che somma alla riga in ogni colonna, contando almeno due
    righe diverse da zero; 0 se nessuna. "Imposte correnti 1.000" seguita da "IRES 760", "IRAP
    240" e poi dalla sorella "Imposte relative ad esercizi precedenti 50": la corsa intera non
    torna, la sua testa si'. Solo la somma semplice, senza segni liberi ne' mastri: e' una prova
    piu' stretta di ``_scompone``, e il totale stampato della voce la verifica comunque."""
    somma = [_ZERO] * len(valori)
    diverse_da_zero = 0
    migliore = 0
    for j, f in enumerate(corsa, start=1):
        if not f.valori:
            continue
        if len(f.valori) != len(valori):
            break
        somma = [a + b for a, b in zip(somma, f.valori)]
        diverse_da_zero += 1 if any(f.valori) else 0
        if diverse_da_zero >= 2 and any(valori) and _uguali(somma, valori, tol):
            migliore = j
    return migliore


def _lettere_che_ripetono_la_riga(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "Varie altre riserve 1.000" seguita da "a) altre riserve 998" e "b) Arrotondamento
    all'euro 2": una riga senza enumeratore, con importo, seguita da una corsa di lettere che
    comincia da a) e la somma al centesimo in ogni colonna. Le lettere sono la scomposizione
    della riga stampata sotto di lei (il gestionale la ripete con l'arrotondamento all'euro, o
    stampa prima il raggruppamento "a/b/c) ammortamento ..." e poi ogni lettera), non voci
    sorelle: contarle entrambe raddoppierebbe la voce. Si sommano la riga OPPURE le lettere, mai
    entrambe; restano le lettere, che portano il dettaglio di legge. Se le lettere non tornano al
    centesimo restano tutte le righe: decidera' il totale stampato."""
    out: list[reso._Riga] = []
    for i, r in enumerate(righe):
        if r.valori and any(r.valori) and not _strutturale(r.didascalia) \
                and not _e_conto(r.didascalia):
            j = i + 1
            while j < len(righe):
                e = reso._enumeratore(righe[j].didascalia)
                if not (e and e[0] == "l" and len(e[1]) == 1):
                    break
                j += 1
            if j > i + 1 and reso._enumeratore(righe[i + 1].didascalia)[1] == ["a"]:
                somma = [sum((f.valori[c] for f in righe[i + 1:j] if f.valori), _ZERO)
                         for c in range(len(r.valori))]
                if _uguali(somma, r.valori, _ZERO):
                    continue
        out.append(r)
    return out


_PAROLE_VUOTE = {"totale", "di", "da", "dei", "delle", "della", "del", "e", "ed", "nelle", "nel",
                 "in", "a", "al", "per", "i", "il", "la", "le", "gli", "lo", "l", "verso", "dell"}


def _parole_nome(didascalia: str) -> set[str]:
    testo = re.sub(r"^\S+?\)\s*|^[ivx]+ - ", "", _norm(didascalia))
    return {w for w in re.findall(r"[a-zà-ù]+", testo) if w not in _PAROLE_VUOTE}


def _stesso_nome(totale: str, voce: str) -> bool:
    """Il nome del totale e quello della voce, senza enumeratore e articoli, stanno l'uno
    nell'altro ("Totale altre riserve" / "VI - Altre riserve")."""
    a, b = _parole_nome(totale), _parole_nome(voce)
    return bool(a and b) and (a <= b or b <= a)


def _togli_scadenze_di_testa(righe: list[reso._Riga], tol: Decimal) -> list[reso._Riga]:
    """ "II - Crediti" seguito da "esigibili entro" / "esigibili oltre" con importo e POI dalle
    sotto-voci 1), 5-bis)...: le righe di scadenza in testa sono la ripartizione del totale della
    voce, stampata prima del dettaglio che la ripete voce per voce. Si tolgono solo se il totale
    stampato della voce e' la loro somma (contarle entrambe raddoppierebbe la voce)."""
    out: list[reso._Riga] = []
    i = 0
    while i < len(righe):
        r = righe[i]
        out.append(r)
        i += 1
        liv = _livello(r.didascalia)
        if liv is None or r.valori:
            continue
        j = i
        while j < len(righe) and reso._scadenza(righe[j].didascalia) and righe[j].valori:
            j += 1
        if j == i or j >= len(righe):
            continue
        dopo = _livello(righe[j].didascalia)
        if dopo is None or dopo <= liv:
            continue
        somma = [sum((f.valori[c] for f in righe[i:j]), _ZERO) for c in range(len(righe[i].valori))]
        for f in righe[j:]:
            lf = _livello(f.didascalia)
            if (lf is not None and lf <= liv) or f.didascalia in _RADICI \
                    or reso._calcolato(f.didascalia):
                break
            if reso._e_totale(f.didascalia) and f.valori and _uguali(f.valori, somma, tol):
                i = j
                break
    return out


def _scadenze_con_totale(righe: list[reso._Riga], tol: Decimal) -> list[reso._Riga]:
    """ "esigibili entro l'esercizio successivo" senza importo, i conti, poi "Totale esigibili
    entro l'esercizio successivo" con l'importo: la scadenza e' la riga, il suo importo e' il
    totale stampato, i conti sono il suo dettaglio. Si fonde solo se i conti sommano al
    totale (``_scompone``); altrimenti le righe restano come sono e il controllo le rifiuta."""
    out: list[reso._Riga] = []
    i = 0
    while i < len(righe):
        r = righe[i]
        scad = reso._scadenza(r.didascalia)
        if scad and not r.valori:
            fine = _corsa_dettaglio(righe, i + 1)
            if i + 1 < fine < len(righe):
                t = righe[fine]
                n = _norm(t.didascalia)
                if (reso._e_totale(t.didascalia) and t.valori and "esigibil" in n
                        and (("entro" in n) == (scad == "E"))
                        and _scompone(list(t.valori), _valori_corsa(righe[i + 1:fine]), tol)):
                    out.append(reso._Riga(r.didascalia, list(t.valori), r.pagina))
                    i = fine + 1
                    continue
        out.append(r)
        i += 1
    return out


def _titoli_con_totale(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Una voce che stampa il proprio totale sul titolo ed e' seguita da sotto-voci piu' profonde
    (o da righe di scadenza) e' un'intestazione: il suo importo diventa il totale che chiude il
    gruppo, verificato come ogni altro sulle sotto-voci. Se il gruppo ha gia' il suo totale
    stampato, uguale, il titolo perde solo l'importo. Uno zero sul titolo non e' un totale: e' il
    titolo stampato con la cella vuota a zero, e le sotto-voci le verificano i totali sopra.

    Un totale stampato che porta il nome di una voce aperta PIU' ALTA del titolo pendente ("14)
    oneri diversi 500" con le sue lettere, poi "Totale costi della produzione" di B)) chiude
    prima i titoli pendenti piu' profondi di quella voce, emettendone i totali, e poi la voce:
    altrimenti il totale del titolo uscirebbe dopo, fuori dalla sua sezione. Decide il nome, come
    per ``_stesso_nome``: un totale che nomina una voce dentro il titolo lo lascia aperto."""
    out: list[reso._Riga] = []
    pendenti: list[tuple[int, reso._Riga]] = []      # (livello, titolo) in attesa di chiusura
    aperte: list[tuple[int, str]] = []               # (livello, didascalia) delle voci aperte

    def chiudi_fino(livello: Optional[int]):
        while pendenti and (livello is None or pendenti[-1][0] >= livello):
            _, titolo = pendenti.pop()
            out.append(reso._Riga(_totale_di(titolo.didascalia), titolo._totale, titolo.pagina))

    for k, r in enumerate(righe):
        liv = _livello(r.didascalia)
        if r.didascalia in _RADICI or reso._calcolato(r.didascalia) \
                or r.didascalia in ("Totale attivo", "Totale passivo"):
            chiudi_fino(None)
            aperte = []
        elif liv is not None:
            chiudi_fino(liv)
            while aperte and aperte[-1][0] >= liv:
                aperte.pop()
            aperte.append((liv, r.didascalia))
        elif reso._e_totale(r.didascalia) and pendenti:
            # un totale stampato che chiude il titolo pendente piu' interno con lo stesso importo
            if r.valori == pendenti[-1][1]._totale:
                pendenti.pop()
            else:
                livello_pendente = pendenti[-1][0]
                # il nome uguale prima di quello contenuto: "Totale DEBITI" e' di "D) DEBITI",
                # non di "14) Altri debiti" che lo contiene
                voce = next((lv for lv, d in reversed(aperte)
                             if _parole_nome(r.didascalia) == _parole_nome(d)), None)
                if voce is None:
                    voce = next((lv for lv, d in reversed(aperte)
                                 if _stesso_nome(r.didascalia, d)), None)
                if voce is not None and voce < livello_pendente:
                    chiudi_fino(voce + 1)
                    while aperte and aperte[-1][0] >= voce:
                        aperte.pop()
        out.append(r)
        if liv is not None and r.valori and k + 1 < len(righe):
            dopo = righe[k + 1]
            liv_dopo = _livello(dopo.didascalia)
            if (liv_dopo is not None and liv_dopo > liv) or reso._scadenza(dopo.didascalia):
                totale = list(r.valori)
                r.valori = []
                if any(totale):
                    r._totale = totale
                    pendenti.append((liv, r))
    chiudi_fino(None)
    return out


def _perdite_su_cambi(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "17-bis) Utili e perdite su cambi 40" seguita da "a) Utili su cambi 60" e "b) Perdite su cambi 20", la perdita
    stampata positiva: il segno lo dice la voce, che e' la differenza. Si gira la riga della perdita solo se cosi' le
    righe riproducono il totale stampato in ogni colonna e sommate com'erano no."""
    out = list(righe)
    for i, r in enumerate(out):
        if reso._enumeratore(r.didascalia) != ("N", ["17-bis"]) or r.valori:
            continue
        fine = next((k for k in range(i + 1, len(out)) if reso._e_totale(out[k].didascalia)
                     or reso._LIVELLO.get((reso._enumeratore(out[k].didascalia) or ("l",))[0], 9)
                     <= reso._LIVELLO["N"]), None)
        if fine is None or not reso._e_totale(out[fine].didascalia) or not out[fine].valori:
            continue
        totale = out[fine].valori
        corpo = [k for k in range(i + 1, fine) if out[k].valori]
        perdite = [k for k in corpo if re.match(r"^(?:[a-z]\) )?perdit", _norm(out[k].didascalia))]
        if not perdite or any(v < 0 for k in perdite for v in out[k].valori):
            continue

        def somma(girate):
            return [sum((-out[k].valori[c] if k in girate else out[k].valori[c] for k in corpo), _ZERO)
                    for c in range(len(totale))]
        if _uguali(somma(perdite), totale, _ZERO) and not _uguali(somma(()), totale, _ZERO):
            for k in perdite:
                out[k] = reso._Riga(out[k].didascalia, [-v for v in out[k].valori], out[k].pagina)
    return out


def _imposte_come_totale(righe: list[reso._Riga]) -> list[reso._Riga]:
    """"20) Imposte sul reddito 2.000" stampata col suo importo e senza un totale sotto: la
    voce e' il totale delle imposte, e lo e' anche per il controllo prima delle imposte - imposte
    = utile, che legge il totale. Diventa la voce, la sua riga e il suo totale."""
    out: list[reso._Riga] = []
    in_ce = False
    for k, r in enumerate(righe):
        in_ce = in_ce or r.didascalia == "Conto economico"
        e = reso._enumeratore(r.didascalia)
        dopo = righe[k + 1] if k + 1 < len(righe) else None
        if (in_ce and r.valori and e and e[0] == "N" and e[1] == ["20"]
                and not (dopo is not None and reso._e_totale(dopo.didascalia))):
            out.append(reso._Riga(r.didascalia, [], r.pagina))
            out.append(reso._Riga(_senza_enumeratore(r.didascalia), r.valori, r.pagina))
            out.append(reso._Riga(_totale_di(r.didascalia), r.valori, r.pagina))
            continue
        out.append(r)
    return out


def _totali_di_sezione_ce(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Nel conto economico un "TOTALE" senza altro, che chiude la sezione (subito dopo viene la
    sezione seguente o un risultato calcolato: "Differenza ...", "Risultato prima delle
    imposte"), e' il totale di quella sezione: prende il suo nome di legge, quello che i
    controlli A - B, + C + D leggono."""
    out = list(righe)
    in_ce = False
    lettera: Optional[str] = None
    for k, r in enumerate(righe):
        in_ce = in_ce or r.didascalia == "Conto economico"
        if not in_ce:
            continue
        e = reso._enumeratore(r.didascalia)
        if e and e[0] == "L":
            lettera = e[1][0].upper()
            continue
        if reso._calcolato(r.didascalia):
            lettera = None
            continue
        if _norm(r.didascalia) != "totale" or not r.valori or lettera not in _TOTALI_SEZIONE_CE:
            continue
        dopo = righe[k + 1] if k + 1 < len(righe) else None
        e_dopo = reso._enumeratore(dopo.didascalia) if dopo is not None else None
        if dopo is not None and ((e_dopo and e_dopo[0] == "L") or reso._calcolato(dopo.didascalia)):
            out[k] = reso._Riga(_TOTALI_SEZIONE_CE[lettera], r.valori, r.pagina)
    return out


# Sezione del conto economico stampata col solo saldo -> (voce del saldo positivo, voce del
# saldo negativo stampata positiva, nome del totale).
_SEZIONI_NETTE = {
    "C": ("16) altri proventi finanziari", "17) interessi e altri oneri finanziari",
          "Totale proventi e oneri finanziari"),
    "D": ("18) rivalutazioni", "19) svalutazioni",
          "Totale delle rettifiche di valore di attivita' e passivita' finanziarie"),
}


def _sezioni_finanziarie_nette(righe: list[reso._Riga]) -> list[reso._Riga]:
    """ "C) Proventi e oneri finanziari -100" senza sotto-voci (lo schema abbreviato e micro): la
    sezione e' stampata col suo saldo. Non c'e' un campo per la sezione intera: il saldo va sulla
    voce del suo segno, colonna per colonna - negativo sugli oneri (17), positivo sui proventi
    (16); per la D, svalutazioni (19) o rivalutazioni (18) - e il saldo stampato resta il totale
    della sezione, verificato come ogni altro. E' la massa letta sulla voce che il segno indica:
    un saldo, non la scomposizione in proventi e oneri, che il documento non stampa (la
    didascalia lo dichiara)."""
    out: list[reso._Riga] = []
    in_ce = False
    for k, r in enumerate(righe):
        in_ce = in_ce or r.didascalia == "Conto economico"
        e = reso._enumeratore(r.didascalia)
        dopo = righe[k + 1] if k + 1 < len(righe) else None
        liv_dopo = _livello(dopo.didascalia) if dopo is not None else None
        if (in_ce and e and e[0] == "L" and e[1][0].upper() in _SEZIONI_NETTE and r.valori
                and any(r.valori) and not (dopo is not None and (
                    (liv_dopo is not None and liv_dopo > 1) or reso._e_totale(dopo.didascalia)))):
            positiva, negativa, totale = _SEZIONI_NETTE[e[1][0].upper()]
            nota = " (saldo della sezione, stampata senza dettaglio)"
            out.append(reso._Riga(r.didascalia, [], r.pagina))
            out.append(reso._Riga(positiva + nota, [max(v, _ZERO) for v in r.valori], r.pagina))
            out.append(reso._Riga(negativa + nota, [max(-v, _ZERO) for v in r.valori], r.pagina))
            out.append(reso._Riga(totale, list(r.valori), r.pagina))
            continue
        out.append(r)
    return out


def _sezioni_vuote(righe: list[reso._Riga]) -> list[reso._Riga]:
    """Una sezione di primo livello ("D) Rettifiche di valore ...") stampata con importi tutti a
    zero e senza sotto-voci e' vuota: resta il titolo, senza importi. Non c'e' un campo per la
    sezione intera, e uno zero non ha bisogno di casa."""
    for k, r in enumerate(righe):
        e = reso._enumeratore(r.didascalia)
        if not (e and e[0] == "L" and r.valori and not any(r.valori)):
            continue
        dopo = righe[k + 1] if k + 1 < len(righe) else None
        liv_dopo = _livello(dopo.didascalia) if dopo else None
        if dopo is not None and ((liv_dopo is not None and liv_dopo > 1)
                                 or reso._scadenza(dopo.didascalia)):
            continue
        r.valori = []
    return righe


# --------------------------------------------------------------------------------------
# Punto d'ingresso
# --------------------------------------------------------------------------------------

def riconosci(file_path: str) -> bool:
    """Testo con stato patrimoniale, conto economico e le voci di legge di primo livello."""
    try:
        with fitz.open(file_path) as d:
            testo = _norm(" ".join(p.get_text() for p in list(d)[:12]))
    except Exception:
        return False
    testo = testo.replace(" ", "")
    return ("statopatrimoniale" in testo or "attivo" in testo) and "contoeconomico" in testo \
        and "immobilizzazioni" in testo and "valoredellaproduzione" in testo


def estrai(file_path: str) -> Optional[dict]:
    """Stessa forma del candidato di ``xbrl_reso_parser.estrai``: None se il documento non e'
    uno schema di legge; altrimenti adottabile solo quando ogni controllo chiude al centesimo."""
    if not riconosci(file_path):
        return None
    try:
        documento = fitz.open(file_path)
    except Exception:
        return None
    with documento:
        try:
            righe, colonne, anni = _leggi(documento)
        except reso._Rifiuto as exc:
            return reso._rifiutato([], exc.controllo, **exc.dettaglio)
        candidato = _giudica(documento, righe, colonne, anni)
        if candidato["adottabile"]:
            candidato["avvisi"] = _avvisi_del_documento(righe, candidato)
            candidato["conti_sospetti"] = _fondi_ammortamento_fra_i_rischi(documento, candidato)
            attivo = _totale_attivo_stampato(righe)
            candidato["da_rivedere"] = ["totale_attivo_negativo"] if attivo is not None and attivo < 0 else []
        return candidato


_RE_CONTO_IN_TESTA = re.compile(r"^\s*\d[\d./]{3,}\s+(?P<nome>\S.*)$")


def _fondi_ammortamento_fra_i_rischi(documento: fitz.Document, candidato: dict) -> list[dict]:
    """I conti che il gestionale stampa sotto «B) Fondi per rischi e oneri» e che si chiamano fondi ammortamento (PDF
    1fe10c8f e d8e9af13): lo schema quadra, ma le immobilizzazioni sono al lordo e il passivo porta il fondo. La
    voce resta dove il documento la stampa; i conti si nominano (`lettore/sospetti.py`), e il bilancio e' da rivedere."""
    from importers.lettore.sospetti import Conto, conti_sospetti

    if not Decimal(candidato["bs"].get("sp14_fondi_rischi") or 0):
        return []
    dentro, conti = False, []
    for pagina, didascalia, importi in _grezze_pdf(documento)[0]:
        testo = reso._norm(didascalia)
        if re.match(r"^b\W+(?:totale )?fondi (?:per )?rischi", testo):
            dentro = True
        elif re.match(r"^(?:c\W+)?(?:totale )?trattamento di fine rapporto|^[cd]\W+(?:trattamento|debiti)", testo):
            dentro = False
        conto = _RE_CONTO_IN_TESTA.match(didascalia) if dentro else None
        if conto and importi and importi[0]:
            conti.append(Conto(f"p{pagina}", conto["nome"], (), "sp14d", abs(importi[0])))
    return conti_sospetti(conti)


def _totale_attivo_stampato(righe: list[reso._Riga]) -> Optional[Decimal]:
    return next((r.valori[0] for r in righe if r.didascalia == "Totale attivo" and r.valori), None)


def _avvisi_del_documento(righe: list[reso._Riga], candidato: dict) -> list[str]:
    """Cio' che il lettore ha corretto o trovato strano nel documento, da dire all'utente coi numeri stampati."""
    from importers.iv_cee_hierarchy import eur_it

    avvisi = []
    doppio = next((r._utile_ripetuto for r in righe if hasattr(r, "_utile_ripetuto")), None)
    if doppio:
        nome, stampato, utile = doppio
        avvisi.append(
            f"UTILE STAMPATO DUE VOLTE NEL PATRIMONIO NETTO: il documento lo mette nella riserva «{nome}» "
            f"(€{eur_it(stampato[0])}) e alla voce IX (€{eur_it(utile[0])}), e il suo «Totale patrimonio netto» lo conta "
            f"una volta sola. È stato tenuto alla voce IX; nella riserva resta la differenza di "
            f"€{eur_it(stampato[0] - utile[0])}.")
    attivo = _totale_attivo_stampato(righe)
    if attivo is not None and attivo < 0:
        bs, ce = candidato["bs"], candidato["ce"]
        variazione = Decimal(ce.get("ce10_var_rimanenze_mat_prime") or 0) - Decimal(
            ce.get("ce02_variazioni_rimanenze") or 0)
        rimanenze = (f" Il conto economico porta €{eur_it(variazione)} di rimanenze iniziali e lo stato patrimoniale "
                     "non ha rimanenze finali: se mancano, il risultato e l'attivo sono sottostimati di tanto."
                     if variazione > 0 and not Decimal(bs.get("sp05_rimanenze") or 0) else "")
        avvisi.append(
            f"TOTALE ATTIVO NEGATIVO NEL DOCUMENTO: il documento stampa un totale attivo di €{eur_it(attivo)}, che una "
            "situazione definitiva non può avere (conti a saldo invertito, scritture di chiusura mancanti). È stato "
            "importato com'è, coi saldi invertiti passati all'altro lato."
            f"{rimanenze} Controllarlo in Rettifiche prima di usarlo.")
    return avvisi


def _giudica(documento: fitz.Document, righe: list[reso._Riga], colonne: int, anni: list[int],
             tabelle_nota: Optional[list[tuple[int, list]]] = None):
    """Il cuore del lettore XBRL sulle righe normalizzate, e la variante coi segni come
    contributo quando la prima lettura non e' adottabile. Sul candidato adottabile i saldi
    negativi passano all'altro lato (``_saldi_negativi_all_altro_lato``)."""
    primo = reso.estrai_da_righe(documento, righe, colonne, anni, vuote_zero=True,
                                 eredita_dal_padre=True, tolleranza=_tolleranza(righe),
                                 tabelle_nota=tabelle_nota)
    if primo["adottabile"]:
        return _saldi_negativi_all_altro_lato(primo)
    variante = _segni_come_contributo(righe)
    if variante is None:
        return primo
    secondo = reso.estrai_da_righe(documento, variante, colonne, anni, vuote_zero=True,
                                   eredita_dal_padre=True, tolleranza=_tolleranza(variante),
                                   tabelle_nota=tabelle_nota)
    return _saldi_negativi_all_altro_lato(secondo) if secondo["adottabile"] else primo


def _sposta_saldi_negativi(bs: dict) -> tuple[dict, Decimal, list[dict]]:
    """(bs, massa spostata, spostamenti). La stessa regola del lettore (``lettore.componi``,
    regole D2/D12/D15 del proprietario), sulle voci di legge che questo lettore compone: un
    credito che esce negativo e' un debito (tributario se tributario, altrimenti fra gli altri
    debiti), un debito che esce negativo e' un credito (tributario, liquidita' se verso banche,
    altrimenti fra gli altri crediti), le disponibilita' liquide negative sono un debito verso
    banche. Non e' un ribaltamento per descrizione: e' aritmetica, attivo e passivo salgono
    della stessa massa e il pareggio resta. Si sposta il campo che esce negativo, mai una parte."""
    from importers.iv_cee_hierarchy import detail_fields
    from importers.lettore.componi import (_SALDO_NEGATIVO_ATTIVO, _SALDO_NEGATIVO_PASSIVO,
                                           _TRIBUTARI)
    from importers.import_snello.percorsi import NOMI

    def aggiungi(campo: str, importo: Decimal) -> None:
        out[campo] = Decimal(out.get(campo) or 0) + importo
        aggregato = NOMI[campo[:4]]
        if aggregato != campo:
            out[aggregato] = Decimal(out.get(aggregato) or 0) + importo

    tabella = {**_SALDO_NEGATIVO_ATTIVO, **_SALDO_NEGATIVO_PASSIVO}
    out = dict(bs)
    spostati = _ZERO
    spostamenti: list[dict] = []
    for macro, bersaglio in tabella.items():
        aggregato = NOMI[macro]
        dettagli = [d for d in detail_fields(aggregato) if out.get(d)]
        # il campo che esce negativo: il dettaglio di legge, o l'aggregato stampato senza dettaglio
        campi = dettagli or ([aggregato] if out.get(aggregato) else [])
        for campo in campi:
            valore = Decimal(out[campo])
            if valore >= 0:
                continue
            arrivo = NOMI[_TRIBUTARI.get(campo[:5]) or bersaglio]
            aggiungi(campo, -valore)
            aggiungi(arrivo, -valore)
            spostati -= valore
            spostamenti.append({"da": campo, "a": arrivo, "importo": str(-valore)})
    if not spostamenti:
        return bs, _ZERO, []
    return out, spostati, spostamenti


def _saldi_negativi_all_altro_lato(candidato: dict) -> dict:
    """Il candidato con i saldi negativi passati all'altro lato (``_sposta_saldi_negativi``),
    corrente e precedente. I totali stampati, che quella massa la contano sul suo lato col
    meno, salgono di tanto su entrambi i lati: il cancello confronta attivo e passivo composti
    (come ``lettore.percorso._stampati``). Gli spostamenti si dichiarano in ``saldi_negativi``."""
    bs, spostati, spostamenti = _sposta_saldi_negativi(candidato["bs"])
    out = dict(candidato)
    if spostamenti:
        out["bs"] = bs
        out["stampati"] = {k: (v + spostati if k in ("totale_attivo", "totale_passivo") else v)
                           for k, v in (candidato.get("stampati") or {}).items()}
    dichiarati = {"corrente": spostamenti} if spostamenti else {}
    if candidato.get("prior_bs") is not None:
        prior, _, prior_spostamenti = _sposta_saldi_negativi(candidato["prior_bs"])
        if prior_spostamenti:
            out["prior_bs"] = prior
            dichiarati["precedente"] = prior_spostamenti
    if dichiarati:
        out["saldi_negativi"] = dichiarati
    return out


# il richiamo di una nota in coda all'importo: "220.159 (1)", "220.159 (*)", "220.159 *"
_RICHIAMO_NOTA = re.compile(r"\s*(?:\(\s*(?:\d{1,2}|\*+)\s*\)|\*+)$")


def _cella_mineru(cella: str) -> Optional[Decimal]:
    """L'importo di una cella MinerU, senza il richiamo di nota in coda."""
    if not cella:
        return None
    v = _importo(cella)
    if v is None:
        senza = _RICHIAMO_NOTA.sub("", cella)
        if senza != cella and senza:
            v = _importo(senza)
    return v


def _grezze_mineru(tables) -> tuple[list[tuple[int, str, list[Optional[Decimal]]]], int, dict[int, int]]:
    """Le tabelle di MinerU -> le stesse righe grezze che ``_grezze_pdf`` ricava dalla geometria.

    MinerU consegna ogni riga gia' divisa in celle: la didascalia nella prima, poi una cella
    per colonna. Le colonne-esercizio sono quelle che l'intestazione della tabella data
    ("31-12-2025", "31-12-2024"); una tabella senza intestazione eredita quelle della tabella
    prima (il prospetto che continua sulla pagina dopo). Una tabella con un'intestazione che
    non e' di date (la nota "Varie altre riserve" in mezzo al prospetto) non e' il prospetto."""
    grezze: list[tuple[int, str, list[Optional[Decimal]]]] = []
    anni_doc: dict[int, int] = {}
    n_col = 0
    for table in tables:
        dentro = True
        for indice, row in enumerate(table.rows):
            celle = [str(c.text or "").strip() for c in row.cells]
            date = [_DATA.match(c) for c in celle[1:]]
            if len(celle) > 1 and all(date) and not _norm(celle[0]):
                # l'intestazione delle colonne: gli anni, nell'ordine stampato
                n_col = max(n_col, len(date))
                for pos, m in enumerate(date):
                    anni_doc.setdefault(pos, _anno(m))
                dentro = True
                continue
            if indice == 0 and len(celle) > 1 and any(date):
                dentro = False      # una tabella con un'intestazione propria: nota, non prospetto
            if not dentro:
                continue
            valori: list[Optional[Decimal]] = []
            didascalia = celle[0] if celle else ""
            for c in celle[1:]:
                v = _cella_mineru(c)
                if v is None and c and not valori and not re.search(r"\d", c):
                    didascalia = f"{didascalia} {c}".strip()   # didascalia spezzata in due celle
                    continue
                valori.append(v)
            grezze.append((table.page, didascalia, valori))
    if n_col:
        grezze = [(p, d, (v + [None] * n_col)[:n_col]) for p, d, v in grezze]
    return grezze, n_col, anni_doc


def estrai_da_mineru(context) -> Optional[dict]:
    """Lo schema di legge di una scansione, dalle tabelle di MinerU: stesse regole e stessi
    controlli al centesimo di ``estrai``, solo le righe vengono dalle celle e non dalla
    geometria. None se il documento non e' uno schema di legge."""
    testo = _norm(getattr(context, "full_text", "") or "").replace(" ", "")
    if not (("statopatrimoniale" in testo or "attivo" in testo) and "contoeconomico" in testo
            and "immobilizzazioni" in testo and "valoredellaproduzione" in testo):
        return None
    tables = getattr(context, "tables", ()) or ()
    try:
        righe, colonne, anni = _righe_da_grezze(*_grezze_mineru(tables))
    except reso._Rifiuto as exc:
        return reso._rifiutato([], exc.controllo, **exc.dettaglio)
    # le tabelle della nota con le scadenze (crediti e debiti entro/oltre) vengono anch'esse
    # dalle celle di MinerU: il documento vuoto non ha pagine da cui rileggerle
    nota = [(t.page, [[str(c.text or "") for c in r.cells] for r in t.rows]) for t in tables]
    with fitz.open() as vuoto:
        return _giudica(vuoto, righe, colonne, anni, tabelle_nota=nota)


def _negativa(r: reso._Riga) -> bool:
    return bool(r.valori) and all(v <= 0 for v in r.valori) and any(v < 0 for v in r.valori)


def _totale_di_sezione(r: reso._Riga) -> bool:
    """Il totale della sezione C o D, non quello di una sua voce."""
    n = _norm(r.didascalia)
    return bool(re.search(r"proventi e oneri|rettifiche", n)) or n == "totale"


def _segni_come_contributo(righe: list[reso._Riga]) -> Optional[list[reso._Riga]]:
    """Una seconda lettura del conto economico per i gestionali che stampano costi e oneri col
    segno del loro effetto sul risultato ("TOTALE (B) -90.000", "17) interessi -500",
    "22) imposte -2.000"), mentre lo schema di legge li stampa positivi e li sottrae.
    - costi della produzione (B) stampati in maggioranza negativi: tutta la sezione ha il segno
      del contributo, e si gira tutta (anche la variazione delle rimanenze positiva);
      altrimenti si girano solo i totali di B stampati negativi. Se le voci sono negative ma i totali di B sono
      stampati quasi tutti in valore assoluto, si girano le voci e i totali restano come sono;
    - oneri finanziari (17), svalutazioni (18-19 lato 19) e imposte (20): si girano le righe
      stampate tutte negative, non il totale della sezione C o D che le comprende.
    Si prova solo se la lettura letterale non chiude, e si adotta solo se OGNI controllo chiude:
    un'imposta negativa vera (un provento fiscale) girata non tornerebbe con l'utile stampato.
    None se non c'e' nulla da girare."""

    def scorri():
        """(indice, riga, sezione A..E, voce aperta) per le righe del conto economico."""
        in_ce, lettera, voce = False, None, None
        for k, r in enumerate(righe):
            if r.didascalia == "Conto economico":
                in_ce = True
            if not in_ce:
                continue
            e = reso._enumeratore(r.didascalia)
            if e and e[0] == "L":
                lettera, voce = e[1][0], None
            elif e and e[0] == "N":
                voce = e[1][0]
            elif reso._calcolato(r.didascalia):
                lettera = voce = None
                continue
            yield k, r, lettera, voce

    voci_b = [r for _, r, lettera, _ in scorri() if lettera == "B" and r.valori
              and not reso._e_totale(r.didascalia) and any(v != 0 for v in r.valori)]
    totali_b = [r for _, r, lettera, _ in scorri() if lettera == "B" and reso._e_totale(r.didascalia) and any(r.valori)]
    # i totali di B col segno delle voci, o in valore assoluto ("a) salari -600", "TOTALE per il personale 750")
    totali_b_col_segno = not totali_b or sum(1 for r in totali_b if _negativa(r)) * 2 >= len(totali_b)
    b_tutta_negativa = bool(voci_b) and sum(1 for r in voci_b if _negativa(r)) * 2 > len(voci_b)
    # 17), 19) e 20): se il totale della voce e' negativo ed e' la somma delle sue righe cosi' come sono stampate, il
    # segno del contributo vale per tutte le sue righe, anche per quella positiva (un contributo in conto interessi)
    per_voce: dict[str, tuple[list[reso._Riga], list[reso._Riga]]] = {}
    for _, r, _, voce in scorri():
        if voce in ("17", "19", "20") and r.valori:
            per_voce.setdefault(voce, ([], []))[reso._e_totale(r.didascalia) and not _totale_di_sezione(r)].append(r)
    voci_col_segno = {
        voce for voce, (righe_voce, totali) in per_voce.items()
        if len(totali) == 1 and _negativa(totali[0]) and _uguali(
            [sum((r.valori[c] for r in righe_voce if not reso._e_totale(r.didascalia)), _ZERO)
             for c in range(len(totali[0].valori))], totali[0].valori, _ZERO)}
    out = list(righe)
    girate = 0
    for k, r, lettera, voce in scorri():
        if not r.valori:
            continue
        totale = reso._e_totale(r.didascalia)
        if lettera == "B":
            da_girare = (b_tutta_negativa and (not totale or totali_b_col_segno)) or (totale and _negativa(r))
        elif voce in ("17", "19", "20") and (_negativa(r) or voce in voci_col_segno):
            # il totale della voce si', quello della sezione (C, D) che la comprende no
            da_girare = not (totale and _totale_di_sezione(r))
        else:
            da_girare = False
        if da_girare:
            out[k] = reso._Riga(r.didascalia, [-v for v in r.valori], r.pagina)
            girate += 1
    return out if girate else None


# Documento a importi interi: ogni voce e' gia' arrotondata all'euro, e il totale stampato e'
# l'arrotondamento della somma vera, non la somma degli arrotondati. Lo scarto resta sotto il
# tappo dichiarato dell'importatore (10 euro), che poi lo misura e lo dichiara.
_TOLLERANZA_INTERI = Decimal("5")


def _tolleranza(righe: list[reso._Riga]) -> Decimal:
    valori = [v for r in righe for v in r.valori]
    if valori and all(v == v.to_integral_value() for v in valori):
        return _TOLLERANZA_INTERI
    return _ZERO
