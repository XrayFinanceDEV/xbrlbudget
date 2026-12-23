"""Le foglie contate una volta e le ancore stampate, per colonna (Fase 3, Task 2).

Una foglia e' una riga di prospetto che non e' un totale e porta un importo sulla colonna: un mastro coi figli
verificati non e' mai foglia, quindi la somma delle foglie conta ogni importo una volta. Un'ancora e' un importo che
il documento stampa e che le foglie devono rifare: un totale chiuso che si risolve a una macro-voce, oppure il
totale generale dell'attivo/passivo e il risultato d'esercizio.

Il lettore non classifica: qui il percorso di legge viene composto dalle etichette (la voce, poi gli antenati) e
risolto dalla tavola; il lato e il verso dei conti vengono dalla colonna e dalla sezione, mai dalla descrizione.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal

from importers.lettore import tavola
from importers.lettore._ereditati import (_CONNETTIVI, _TOTALE_DI_CHIUSURA, _scadenza as _scadenza_inizio,
                                         _scadenza_in_coda)
from importers.lettore.righe import Documento, Riga
from importers.lettore.totali import (DICE_ATTIVO, DICE_PASSIVO, DICE_TOTALE, _CONTROLLO, _RISULTATO_DI_LEGGE,
                                      _RISULTATO, _RISULTATO_ESERCIZIO, _controllo_sotto, _costo_del_risultato,
                                      _norm, _risultato, _su_schema, _valore_di_somma, valore_nel_totale)
from importers.schema_etichette_parser import percorso as _percorso_etichetta
from importers.subtotali_stampati import subtotali_accanto_ai_conti

_ZERO = Decimal(0)
_RUOLI_VALORE = ("esercizio", "saldo")

# Un'etichetta fatta delle sole parole del risultato («Utile», «Perdita», «Utile (perdita)», «Risultato netto») e' il
# risultato anche senza «esercizio»: fra i costi a pareggio di un conto economico contrapposto non e' un costo
# «Utile stato patrimoniale» / «Utile conto economico»: il risultato che un elenco a sezioni stampa in calce a ciascun
# prospetto (giro di dicembre 2026), non un conto del netto ne' un ricavo
_RISULTATO_NUDO = re.compile(r"^\W*(?:utile|perdita|risultato)(?:\W+(?:utile|perdita|netto|netta|del|di|periodo"
                             r"|stato\W+patrimoniale|conto\W+economico))*\W*$")


def e_riga_del_risultato(etichetta: str) -> bool:
    """La riga del risultato d'esercizio: «Utile (perdita) dell'esercizio», o un'etichetta di sole parole del
    risultato («Utile»)."""
    n = _norm(etichetta)
    if _VOCE_DI_COSTI_O_RICAVI.search(n):
        return False
    return bool(_RISULTATO_ESERCIZIO.search(n) or _RISULTATO_NUDO.match(n))


# «PERDITE E COSTI VARI D'ESERCIZIO» e' un mastro di costi, non la perdita dell'esercizio (budget_1645): la riga del
# risultato non nomina costi, oneri, spese, ricavi o proventi
_VOCE_DI_COSTI_O_RICAVI = re.compile(r"\b(?:costi|oneri|spese|ricavi|proventi)\b")

# L'enumeratore di una voce di legge stampato come titolo: «C)», «II -», «1)», «5-bis)», «c)». Il maiuscolo A-E
# vuole la parentesi e il romano la parentesi o il trattino, cosi' «A. Rossi s.r.l.» e «I.V.A.» non sono voci.
_ENUMERATORE = re.compile(
    r"^\s*(?:(?P<lettera>[A-E])\)|(?P<romano>[IVX]{1,4})(?:\)|\s+[-–]\s)"
    r"|(?P<arabo>\d{1,2})(?:\s?-\s?(?P<suffisso>(?i:bis|ter|quater)))?\)|(?P<minuscola>[a-z])\))")
# Il percorso di legge intero in testa all'etichetta, senza parentesi: «B.II.3 Attrezzature», «A.1 Ricavi», «B.9.a Salari»
_PERCORSO_NUDO = re.compile(r"^\s*([A-E](?:\.(?:[IVX]{1,4}|\d{1,2}(?:-(?:bis|ter|quater))?|[a-z]))+)(?=\s|$)")
_CODICE_DI_LEGGE = re.compile(r"^[A-E](?:\.(?:[IVX]{1,4}|\d{1,2}(?:-bis|-ter|-quater)?|[a-z]))*$")


@dataclass(frozen=True)
class Foglia:
    id: str
    etichetta: str
    codice: str
    lato: str                    # il lato fisico della riga: "U" | "L" | "R"
    sezione: str                 # "SP" | "CE" | ""
    importo: Decimal             # col segno normale per il suo lato: positivo = saldo naturale (F3-1)
    percorso_legale: str | None  # dal proprio codice/etichetta o dal primo antenato che ne ha uno
    antenati: tuple[str, ...]    # etichette degli antenati verificati, per il prompt
    verso_ce: str | None = None  # "costo" | "ricavo" | None se ignoto (F3-2)
    lato_sp: str | None = None   # "A" | "P" | None se ignoto (F3-7)
    mastri: tuple[str, ...] = ()  # i titoli sopra il conto, verificati o no (`Riga.percorso`, dalla sezione al
                                  # padre): il mastro di una catena di un solo conto non e' un antenato verificato ma
                                  # ne dice la natura. Solo contesto per il modello e per le regole di testo, mai importi

    @property
    def contesto(self) -> tuple[str, ...]:
        """I titoli sopra il conto per chi legge la natura: i mastri, o gli antenati verificati se mancano."""
        return self.mastri if len(self.mastri) >= len(self.antenati) else self.antenati


@dataclass(frozen=True)
class Ancora:
    chiave: str                  # un campo macro ("sp06", "ce08"), oppure "attivo" | "passivo" | "utile"
    importo: Decimal
    riga: str
    foglie: tuple[str, ...]      # id delle foglie sotto l'ancora


# --------------------------------------------------------------------------------------
# Colonne
# --------------------------------------------------------------------------------------

_QUOTA_SPURIA = 0.1     # una colonna senza data con meno di un decimo delle celle della piu' piena del suo lato
_DOMINIO = 2            # la colonna che domina il suo lato: almeno il doppio delle celle di ognuna delle altre


def _piene(doc: Documento, colonne: list[Colonna]) -> list[Colonna]:
    """Le colonne di un lato senza quelle spurie (Fase 5, F2: la colonna dei soli totali spostati, un numero dentro le
    descrizioni). Spuria e' solo una colonna senza data con meno di un decimo delle celle della piu' piena: una
    colonna datata resta sempre (l'anno precedente stampato sui soli totali e' un periodo, non un difetto)."""
    conto = doc.celle_per_colonna
    massimo = max((conto.get(c.indice, 0) for c in colonne), default=0)
    return [c for c in colonne if c.fine is not None or conto.get(c.indice, 0) >= _QUOTA_SPURIA * massimo]


def _dominante(doc: Documento, colonne: list[Colonna]) -> Colonna | None:
    """La colonna con piu' celle, se ne ha almeno il doppio di ognuna delle altre; altrimenti nessuna (due colonne
    piene senza data possono essere corrente e precedente: non si indovina)."""
    conto = doc.celle_per_colonna
    ordinate = sorted(colonne, key=lambda c: -conto.get(c.indice, 0))
    if not ordinate:
        return None
    if len(ordinate) == 1 or conto.get(ordinate[0].indice, 0) >= _DOMINIO * conto.get(ordinate[1].indice, 0):
        return ordinate[0]
    return None


class ColonnaNonDeterminata(ValueError):
    """Il documento non dice quale colonna e' il periodo corrente: il lettore si ferma e lo dichiara, non indovina."""


def colonne_utili(doc: Documento) -> tuple[int | None, int | None]:
    """(corrente, precedente) fra le colonne di esercizio o di saldo; differenze e percentuali mai.

    La corrente la dice il documento: la colonna di valori piu' recente per data (`colonne._corrente`), l'unica
    colonna di valori, o l'unico periodo di una coppia parziali/totali. Fra piu' colonne datate con la stessa data
    piu' recente, la prima di quelle (lo stesso periodo). Piu' periodi senza alcuna data, o colonne dare/avere senza
    una colonna di saldo, sollevano `ColonnaNonDeterminata`: prima si prendeva la colonna piu' a sinistra, e il saldo
    iniziale, il dare, la colonna «Dettaglio» o quella dei mastri diventavano l'esercizio corrente e il precedente
    (dicembre 2026, `lettore-colonna-corrente-indovinata`)."""
    valori = [c for c in doc.colonne if c.ruolo in _RUOLI_VALORE]
    if any(c.lato == "L" for c in valori):     # contrapposte: le colonne di riferimento sono quelle di sinistra,
        valori = _piene(doc, [c for c in valori if c.lato == "L"])   # quelle di destra con `_colonna_della_riga`
    if not valori:
        lati = sorted(c.indice + 1 for c in doc.colonne if c.ruolo in ("dare", "avere"))
        if lati:
            raise ColonnaNonDeterminata(f"colonna corrente non determinata: colonne dare/avere ({lati}) senza una "
                                        "colonna di saldo")
        return None, None
    # Una coppia parziali -> totali (Q1) e' UN periodo: si legge sulla colonna dei totali, e i conti sui parziali
    # (`_cella`). La data puo' stare sopra una sola delle due: la colonna dei totali non e' mai il «precedente» dei
    # suoi parziali (Fase 5: 1451, e lo schema coi conti stampato tutto all'unita').
    coppie = getattr(doc.profilo, "coppie", {}) or {}
    per_indice = {c.indice: c for c in doc.colonne}

    def periodo(c: Colonna) -> tuple[Colonna, set[int], object]:
        totali = next((t for t, p in coppie.items() if p == c.indice), c.indice)
        membri = {totali, coppie.get(totali, totali)}
        col = per_indice.get(totali, c)
        return col, membri, col.fine or next((per_indice[m].fine for m in membri if per_indice[m].fine), None)

    scelta = _colonna_corrente(doc, valori, periodo)
    if scelta is None:          # colonne che stampano gli stessi numeri (`_copie`): un periodo, nessun precedente
        return valori[0].indice, None
    corrente, membri_c, fine_c = periodo(scelta)
    altre, visti = [], set(membri_c)
    for c in valori:
        if c.ruolo != "esercizio" or c.indice in visti:
            continue
        col, membri, fine = periodo(c)
        visti |= membri
        altre.append((col, fine))
    if not altre:
        return corrente.indice, None
    prima = [(c, f) for c, f in altre if f and fine_c and f < fine_c]
    precedente = max(prima, key=lambda x: x[1])[0] if prima else altre[0][0]
    return corrente.indice, precedente.indice


_MIN_RIGHE_COPIA = 4


def _copie(doc: Documento, colonne: list[Colonna]) -> bool:
    """Le colonne di valori senza data stampano gli stessi numeri: su ogni riga del prospetto con un importo diverso da
    zero in una di esse, tutte lo portano e uguale, su almeno `_MIN_RIGHE_COPIA` righe («Rettifiche · Importazione ·
    Differenza» con la differenza sempre zero, dicembre 2026). E' un valore solo: qualunque delle colonne si legga il
    numero e' lo stesso, e nessuna e' un esercizio precedente. Basta una riga diversa, o un importo in una sola, e non
    lo sono: due esercizi non si scelgono."""
    if len(colonne) < 2:
        return False
    uguali = 0
    for r in doc.righe_del_prospetto():
        valori = [c.valore if (c := r.celle.get(col.indice)) is not None else None for col in colonne]
        if not any(valori):
            continue
        if any(v is None or v != valori[0] for v in valori):
            return False
        uguali += 1
    return uguali >= _MIN_RIGHE_COPIA


def _colonna_corrente(doc: Documento, valori: list[Colonna], periodo) -> Colonna | None:
    """La colonna corrente che il documento dice (vedi `colonne_utili`), o `ColonnaNonDeterminata`; None se le
    colonne senza data sono copie l'una dell'altra (`_copie`)."""
    marcata = next((c for c in valori if c.corrente), None)
    if marcata is not None:
        return marcata
    gruppi: dict[int, tuple[Colonna, object]] = {}      # un periodo (la colonna dei totali di una coppia) -> la prima
    for c in valori:
        col, _, fine = periodo(c)
        gruppi.setdefault(col.indice, (c, fine))
    if len(gruppi) == 1:
        return valori[0]
    datate = [(c, f) for c, f in gruppi.values() if f is not None]
    if datate:
        recente = max(f for _, f in datate)
        return next(c for c, f in datate if f == recente)
    if _copie(doc, [c for c, _ in gruppi.values()]):
        return None
    raise ColonnaNonDeterminata(
        f"colonna corrente non determinata: {len(gruppi)} colonne di valori senza data "
        f"({', '.join(str(c.indice + 1) for c, _ in gruppi.values())}) e nessuna testata che ne dica il ruolo")


# --------------------------------------------------------------------------------------
# Lato, verso, segno
# --------------------------------------------------------------------------------------

_ENUM_INIZIALE = re.compile(r"^(?:[a-e]|p)\)\s*")


def _nome(r: Riga) -> str:
    """L'etichetta normalizzata, senza l'enumeratore di sezione in testa («A) TOTALE STATO PATRIMONIALE - ATTIVO»)."""
    return _ENUM_INIZIALE.sub("", _norm(r.etichetta))


# Le parole che un totale generale puo' avere oltre a «totale» e al lato: se ne resta una, e' la voce di una macro
# («Totale attivo circolante»). Le parole che lo dicono totale e i lati stanno nel lessico C12 di totali.py.
_PAROLE_DEL_GENERALE = {"totale", "totali", "generale", "stato", "patrimoniale", "patrimoniali", "dell", "del", "e",
                        "patrimonio", "netto", "a", "pareggio"}


def _totale_generale(r: Riga) -> str | None:
    """«attivo» | «passivo» se la riga e' il totale generale di un lato dello stato patrimoniale (anche «A pareggio» di
    un lato fisico), altrimenti None."""
    n = _nome(r)
    if r.sezione != "SP" or not DICE_TOTALE.search(n):
        return None
    parole = re.findall(r"[a-z]+", n)
    attivo, passivo = bool(DICE_ATTIVO.search(n)), bool(DICE_PASSIVO.search(n))
    resto = [w for w in parole if w not in _PAROLE_DEL_GENERALE and not DICE_ATTIVO.search(w)
             and not DICE_PASSIVO.search(w)]
    if resto or (attivo and passivo and "netto" not in parole):
        return None
    if attivo and not passivo:
        return "attivo"
    if passivo:
        return "passivo"
    if "pareggio" in parole and r.lato in ("L", "R"):
        return "attivo" if r.lato == "L" else "passivo"
    return None


_CONTO_CON_BARRE = re.compile(r"^\d+(?:/\d+)+$")


def _codice_di_conto(codice: str) -> bool:
    """Il codice di un conto del piano dei conti con le barre («15/0005/1711»): un totale con questo codice e' un
    mastro di conti, non la chiusura di una voce di legge, e non riporta indietro l'outline (1753: un conto letto per
    totale del conto sotto, 27,40 = 0,00 + 27,40, azzerava «C.II» e le liquidita' restavano senza percorso)."""
    return bool(codice) and bool(_CONTO_CON_BARRE.match(codice.strip()))


def _lato_del_titolo(r: Riga, gettoni: tuple[str, ...]) -> str | None:
    """«A» | «P» se la riga e' il titolo di un lato («STATO PATRIMONIALE ATTIVO», «Passivo»): breve, senza numerazione
    di legge e senza essere un totale."""
    n = _nome(r)
    if gettoni or len(n.split()) > 5 or DICE_TOTALE.search(n):
        return None
    attivo, passivo = bool(DICE_ATTIVO.search(n)), bool(DICE_PASSIVO.search(n))
    return "A" if attivo and not passivo else "P" if passivo and not attivo else None


@dataclass(frozen=True)
class _Posizione:
    lato_sp: str | None          # "A" | "P" | None
    livelli: tuple[str, ...]     # l'outline di legge a questa riga: capitale, romano, arabo, lettera
    scad: str | None             # "E" | "O" | None


_TIPO_ROMANO = re.compile(r"^[IVX]{1,4}$")
_TIPO_ARABO = re.compile(r"^\d{1,2}(?:-(?:bis|ter|quater))?$")


def _tipo(gettone: str) -> int:
    """0 capitale A-E, 1 romano, 2 arabo, 3 lettera minuscola: il livello dell'outline di legge."""
    if _TIPO_ARABO.match(gettone):
        return 2
    if _TIPO_ROMANO.match(gettone):
        return 1
    return 0 if gettone.isupper() else 3


# Art. 2425 c.c.: i numeri arabi di ogni lettera del conto economico. Un arabo fuori dalla sua lettera («5) da altri»
# sotto «C) 16) a)», la numerazione dei debitori nel prospetto reso da XBRL) non e' una voce di legge: e' un elenco
# dentro la voce, e prenderlo come livello manderebbe un provento finanziario fra gli altri ricavi (C.5 -> A.5).
_ARABI_DEL_CE = {"A": (1, 5), "B": (6, 14), "C": (15, 17), "D": (18, 19)}


def arabo_fuori_lettera(lettera: str | None, arabo: str) -> bool:
    """L'arabo non appartiene alla lettera del conto economico sopra di lui (A 1-5, B 6-14, C 15-17-bis, D 18-19).
    Imposte (20) e risultato (21) seguono le lettere senza una propria: valgono sotto qualunque lettera."""
    limiti = _ARABI_DEL_CE.get(lettera or "")
    m = re.match(r"\d+", arabo)
    return bool(limiti and m and int(m.group()) < 20 and not limiti[0] <= int(m.group()) <= limiti[1])


def _arabo_all_indietro(sezione: str, lettera: str | None, gettoni: tuple[str, ...]) -> bool:
    """Il solo arabo della riga sta prima dei numeri della sua lettera del CE («5) da altri» sotto C): e' un elenco
    dentro la voce e non entra nell'outline. Un arabo in avanti («6)» sotto A, quando l'intestazione «B)» manca)
    entra, e il percorso che ne viene, fuori dalla lettera, non si risolve (`percorso_valido`): decide il modello,
    mai la voce sbagliata dell'outline di prima (che manderebbe un costo fra i ricavi)."""
    if sezione != "CE" or len(gettoni) != 1 or _tipo(gettoni[0]) != 2:
        return False
    limiti = _ARABI_DEL_CE.get(lettera or "")
    m = re.match(r"\d+", gettoni[0])
    return bool(limiti and m and int(m.group()) < limiti[0])


def _titoli_di_lato_sui_due_lati(righe: list[Riga]) -> bool:
    """Due tabelle affiancate dello stato patrimoniale con un titolo «attivo» a sinistra e uno «passivo» a destra:
    sono le sezioni contrapposte che il profilo ha tipato male, non due tabelle diverse. Il flusso sequenziale non puo'
    decidere i lati quando i titoli li dicono gia'."""
    titoli = {(r.lato, _lato_del_titolo(r, gettoni_di_legge(r.etichetta, r.codice)))
              for r in righe if r.sezione == "SP" and r.lato in ("L", "R")}
    return ("L", "A") in titoli and ("R", "P") in titoli


def _romano_in_sequenza(r: Riga, livelli: list[str | None], prefisso: str | None) -> tuple[str, ...]:
    """«II. Crediti»: il romano col punto e' un livello dell'outline solo se e' un totale sotto una voce con lettera,
    fa salire il romano aperto (I, II, poi IV se III manca) e divide davvero quella voce nello schema di legge del
    lato («SPA.C.IV» si', «SPA.C.V» no); «V. ROSSI» fra i conti no."""
    m = _ROMANO_COL_PUNTO.match(r.etichetta)
    if not m or not r.totale or not livelli[0] or not prefisso or m["n"] not in _VALORE_ROMANO:
        return ()
    if _VALORE_ROMANO[m["n"]] <= _VALORE_ROMANO.get(livelli[1] or "", 0):
        return ()
    voce = f"{prefisso}.{livelli[0]}"
    figlio = _campo(f"{voce}.{m['n']}")
    return (m["n"],) if figlio is not None and figlio != _campo(voce) else ()


def _scorri(righe: list[Riga], contrapposto: bool = True) -> dict[str, _Posizione]:
    """Per ogni riga: il lato dello stato patrimoniale (L/R dal lato fisico; su una colonna unica dal titolo
    «attivo»/«passivo», dal totale dell'attivo, o dalla lettera maiuscola che riparte da A dopo la B), l'outline di
    legge corrente (l'ultimo enumeratore visto a ogni livello, per lato e sezione) e la scadenza dichiarata. Le righe
    prima della prima prova sono dell'attivo solo se la prova e' un passaggio al passivo; altrimenti restano senza
    lato. Due tabelle affiancate che non sono contrapposte (1426) non hanno L = attivo e R = passivo: ogni tabella e'
    una colonna unica. L'outline vale da solo: il percorso degli antenati del lettore non sempre porta il livello piu' alto."""
    if not contrapposto and _titoli_di_lato_sui_due_lati(righe):
        contrapposto = True     # il profilo non l'ha vista, ma i titoli dicono L = attivo e R = passivo
    out: dict[str, _Posizione] = {}
    stato: str | None = None
    prima_della_prova: list[str] = []
    outline: dict[tuple[str, str], list[str | None]] = {}
    scadenze: dict[tuple[str, str], str | None] = {}

    def azzera() -> None:
        for k in [k for k in outline if k[0] == "SP"]:
            outline[k], scadenze[k] = [None] * 4, None

    def passa_al_passivo() -> None:
        nonlocal stato
        if stato is None:
            for i in prima_della_prova:
                out[i] = _Posizione("A", out[i].livelli, out[i].scad)
        prima_della_prova.clear()
        stato = "P"

    for k_riga, r in enumerate(righe):
        n = _nome(r)
        chiave = (r.sezione, r.lato)
        livelli = outline.setdefault(chiave, [None] * 4)
        unico = r.lato == "U" or not contrapposto
        lato_qui = ({"L": "A", "R": "P"}.get(r.lato) if contrapposto and not unico else stato) \
            if r.sezione == "SP" else None
        gettoni = gettoni_di_legge(r.etichetta, r.codice) or _romano_in_sequenza(
            r, livelli, {"A": "SPA", "P": "SPP"}.get(lato_qui or ""))
        if r.sezione == "SP" and unico:
            titolo = _lato_del_titolo(r, gettoni)
            if titolo == "A" and stato != "A":
                stato = "A"
                prima_della_prova.clear()
                azzera()
            elif titolo == "P" and stato != "P":
                prima_della_prova.clear()
                stato = "P"
                azzera()
            elif gettoni and gettoni[0] == "A" and stato != "P" and livelli[0] in ("B", "C", "D"):
                passa_al_passivo()          # la lettera A che riparte dopo la B: comincia il passivo
                azzera()
        if _arabo_all_indietro(r.sezione, livelli[0], gettoni):
            gettoni = ()
        for g in gettoni:
            t = _tipo(g)
            livelli[t] = g
            for j in range(t + 1, 4):
                livelli[j] = None
        s_riga = _scadenza([r.etichetta])
        if gettoni or s_riga:
            scadenze[chiave] = s_riga
        lato_sp = None
        if r.sezione == "SP":
            lato_sp = {"L": "A", "R": "P"}.get(r.lato, stato) if contrapposto else stato
        out[r.id] = _Posizione(lato_sp, tuple(g for g in livelli if g), scadenze.get(chiave))
        if r.totale and not gettoni and not _totale_generale(r) and not s_riga and not _codice_di_conto(r.codice):
            # (una ripartizione «- entro esercizio successivo» divide la voce per scadenza, non la chiude)
            # un totale chiuso senza numerazione («Totale crediti») chiude la voce che porta il suo nome: sotto di lui
            # i livelli tornano a quelli del titolo, meno quello chiuso
            titolo = _titolo_del_totale(r, righe[:k_riga])
            base = list(out[titolo.id].livelli) if titolo is not None and titolo.id in out else [g for g in livelli if g]
            livelli[:] = [None] * 4
            for g in base[:-1]:
                livelli[_tipo(g)] = g
            scadenze[chiave] = None
        if r.sezione == "SP" and unico:
            if stato is None:
                prima_della_prova.append(r.id)
            if _totale_generale(r) == "attivo":
                if stato is None:
                    prima_della_prova.pop()
                    out[r.id] = _Posizione("A", out[r.id].livelli, out[r.id].scad)
                    passa_al_passivo()
                else:
                    stato = "P"
                azzera()
    return out


def _campo(p: str) -> str | None:
    return tavola.campo_di_legge(p)


def _lettera_significativa(base: str, lettera: str) -> bool:
    """La lettera divide davvero la voce `base` in sotto-voci: il resolver della legge la manda su un campo diverso
    da quello della voce (CE.B.9.a-e, CE.B.10.a-d). Sotto «1) verso clienti» (gia' sp06a) «a)» e' un conto."""
    figlio = _campo(f"{base}.{lettera}")
    return figlio is not None and figlio != _campo(base)


def _scadenza_significativa(base: str) -> bool:
    """La voce ha una ripartizione entro/oltre: E e O cadono su campi diversi (crediti, debiti, B.III.2)."""
    e, o = _campo(f"{base}.E"), _campo(f"{base}.O")
    return e is not None and o is not None and e != o


def percorso_valido(p: str) -> bool:
    """F3-9: un percorso di legge si assegna solo se e' ben formato nello schema che il codice conosce
    (`percorsi.campo_da_percorso`): livelli in ordine (capitale, romano, arabo, lettera) senza ripetizioni, voce che il
    resolver sa tradurre (cosi' un arabo senza il romano sopra, «SPA.C.1», cade), lettera solo dove divide la voce,
    scadenza solo dove la voce ha entro/oltre."""
    parti = p.split(".")
    if len(parti) < 2 or parti[0] not in ("SPA", "SPP", "CE"):
        return False
    livelli = parti[1:]
    scad = livelli[-1] if len(livelli) > 1 and livelli[-1] in ("E", "O") else None
    if scad:
        livelli = livelli[:-1]
    if not livelli or _campo(p) is None:
        return False
    tipi = [_tipo(g) for g in livelli]
    if any(b <= a for a, b in zip(tipi, tipi[1:])):
        return False
    if parti[0] == "CE" and tipi[0] == 0 and any(arabo_fuori_lettera(livelli[0], g) for g, t in zip(livelli, tipi) if t == 2):
        return False
    base = ".".join((parti[0], *livelli))
    if tipi[-1] == 3 and not _lettera_significativa(".".join((parti[0], *livelli[:-1])), livelli[-1]):
        return False
    return scad is None or _scadenza_significativa(base)


def _percorso(r: Riga, pos: _Posizione) -> tuple[str | None, str | None]:
    """(percorso di legge, campo) dall'outline della riga; (None, None) se il lato manca o il percorso non e' ben
    formato (F3-9: un percorso mancante costa una chiamata al modello, uno sbagliato una macro sbagliata). Una lettera
    che non divide la voce (F3-10: la ripartizione entro/oltre «a) … esigibili entro», un conto «a) Rossi» sotto
    «1) verso clienti») non e' un livello: si toglie e la foglia tiene il percorso della voce, che deve valere da solo."""
    prefisso = _prefisso(r, pos.lato_sp)
    if prefisso is None or not pos.livelli:
        return None, None
    livelli = list(pos.livelli)
    if len(livelli) > 1 and _tipo(livelli[-1]) == 3 \
            and not _lettera_significativa(".".join((prefisso, *livelli[:-1])), livelli[-1]):
        livelli.pop()
    p = ".".join((prefisso, *livelli, *((pos.scad,) if pos.scad else ())))
    if not percorso_valido(p):
        return None, None
    return p, _campo(p)


def _colonna_della_riga(doc: Documento, colonna: int, r: Riga) -> int | None:
    """Sulle contrapposte attivo e passivo hanno ciascuno le proprie colonne: la colonna `colonna` di un lato si
    legge, per una riga dell'altro lato, nella colonna che ha lo stesso posto (corrente con corrente, poi in ordine)."""
    base = next((c for c in doc.colonne if c.indice == colonna), None)
    if base is None or r.lato not in ("L", "R") or base.lato not in ("L", "R") or r.lato == base.lato:
        return colonna
    proprie = _piene(doc, [c for c in doc.colonne if c.ruolo in _RUOLI_VALORE and c.lato == base.lato])
    altre = _piene(doc, [c for c in doc.colonne if c.ruolo in _RUOLI_VALORE and c.lato == r.lato])
    if base.corrente or proprie == [base]:      # l'unica colonna piena del suo lato e' la sua corrente (1456)
        scelta = [c for c in altre if c.corrente]
        if not scelta:
            # l'altro lato non ha una corrente datata (Fase 5, F2): la colonna dello stesso ruolo se e' una sola
            # (il saldo accanto a una colonna spuria, 229), altrimenti quella che domina (1430)
            stesso = [c for c in altre if c.ruolo == base.ruolo]
            unica = stesso[0] if len(stesso) == 1 else _dominante(doc, stesso or altre)
            scelta = [unica] if unica is not None else []
    else:
        scelta = [c for c in altre if not c.corrente]
        scelta = scelta[[c for c in proprie if not c.corrente].index(base):][:1] if base in proprie else scelta[:1]
    return scelta[0].indice if scelta else None


def _cella(doc: Documento, r: Riga, colonna: int):
    """La cella della riga sulla colonna; per un conto di una coppia parziali/totali, quella dei parziali."""
    c = r.celle.get(colonna)
    if c is None:
        c = r.celle.get(getattr(doc.profilo, "coppie", {}).get(colonna, -1))
    return c


def _chiave_figli(doc: Documento, padre: Riga, r: Riga, colonna: int) -> int | None:
    coppie = getattr(doc.profilo, "coppie", {})
    for k in (colonna, coppie.get(colonna)):
        if k is not None and r.id in padre.figli.get(k, ()):
            return k
    return None


def _importo(doc: Documento, r: Riga, colonna: int, per_id: dict[str, Riga], lato_sp: str | None,
             verso_ce: str | None) -> Decimal | None:
    """Il valore della cella col segno normale per il suo lato (F3-1). Con un padre verificato si usa il valore che
    la riga porta nella somma del padre (poste rettificative, versi rovesciati), tranne il costo dentro un
    risultato, che resta positivo: il segno meno e' della somma, non del conto."""
    colonna = _colonna_della_riga(doc, colonna, r)
    cella = _cella(doc, r, colonna) if colonna is not None else None
    if cella is None or cella.forma == "percentuale":
        return None
    padre = per_id.get(r.padre) if r.padre and r.padre_verificato else None
    chiave = _chiave_figli(doc, padre, r, colonna) if padre is not None else None
    if padre is not None and chiave is not None:
        v = valore_nel_totale(doc, padre, r, chiave)
        if _risultato(padre, _su_schema(doc)) and _costo_del_risultato(r):
            v = -v        # il meno e' della somma: il costo e' positivo comunque sia stampato
        elif _risultato(padre, _su_schema(doc)) and verso_ce == "costo" and v < 0:
            v = -v        # un costo di legge (C.17 della riga fusa, F11) stampato col meno dentro il risultato
        rovesciato = padre.verso.get(chiave, 1) == -1
    else:
        v = cella.valore
        rovesciato = False
    # colonna unica con marcatore D/A: il saldo in dare e' positivo, quindi un passivo o un ricavo col marcatore A
    # arriva negativo; il verso rovesciato del padre l'ha gia' girato.
    if r.lato == "U" and cella.marcatore is not None and not rovesciato and (lato_sp == "P" or verso_ce == "ricavo"):
        v = -v
    return v


_MACRO_RICAVI = set(tavola.MACRO_RICAVI)
_MACRO_COSTI = set(tavola.MACRO_COSTI)


def _verso_ce(r: Riga, campo: str | None) -> str | None:
    if r.sezione != "CE":
        return None
    if r.lato == "L":
        return "costo"
    if r.lato == "R":
        return "ricavo"
    if campo:
        m = tavola.macro_di(campo)
        if m in _MACRO_RICAVI and m not in _MACRO_COSTI:
            return "ricavo"
        if m in _MACRO_COSTI and m not in _MACRO_RICAVI:
            return "costo"
    return None


# --------------------------------------------------------------------------------------
# Percorso di legge
# --------------------------------------------------------------------------------------

def gettoni_di_legge(r_etichetta: str, codice: str = "") -> tuple[str, ...]:
    """I livelli di legge che una riga stampa nel proprio codice o nella propria etichetta."""
    puntato = _gettoni_del_codice_puntato(codice) or _gettoni_del_codice_puntato(
        (r_etichetta.split() or [""])[0])
    if puntato:
        return puntato
    if codice and _CODICE_DI_LEGGE.match(codice):
        t = _percorso_etichetta(codice + ") x")
        if t:
            return t
    nudo = _PERCORSO_NUDO.match(r_etichetta)
    if nudo:
        return tuple(nudo.group(1).split("."))
    fusa = _VOCE_FUSA.match(_norm(r_etichetta))
    if fusa:        # «C) Proventi e oneri finanziari - 17) Interessi»: la voce C.17 (F11)
        return (fusa["lettera"].upper(), fusa["arabo"] + (f"-{fusa['suffisso']}" if fusa["suffisso"] else ""))
    t = _percorso_etichetta(r_etichetta)
    if t and (len(t) > 1 or _ENUMERATORE.match(r_etichetta)):
        return t
    m = _ENUMERATORE.match(r_etichetta)
    if not m:
        return _gettoni_col_codice_di_struttura(r_etichetta, codice)
    if m["lettera"]:
        return (m["lettera"].upper(),)
    if m["romano"]:
        return (m["romano"].upper(),)
    if m["arabo"]:
        return (m["arabo"] + (f"-{m['suffisso'].lower()}" if m["suffisso"] else ""),)
    return (m["minuscola"],)


# Il codice puntato del «prospetto di bilancio» di certi gestionali (budget_1764): sezione (1 attivo, 2 passivo,
# 3 conto economico), lettera della voce, poi i livelli in cifre («1.B.2.1 Terreni e fabbricati» = B.II.1,
# «2.D.4 Debiti verso banche» = D.4, «3.B.9.a Salari e stipendi» = B.9.a, «1.C.2.5quater» = C.II.5-quater). La prima
# cifra e' un romano solo dove la legge ha il romano (attivo B e C, passivo A). Quello che non si traduce in un
# livello di legge si lascia: un percorso che non esiste lo scarta `percorso_valido`, e la foglia va al modello.
_CODICE_PUNTATO = re.compile(r"^([123])\.([A-E])((?:\.[0-9a-z]+)*)$")
_ROMANI = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")
_CON_ROMANO = {("1", "B"), ("1", "C"), ("2", "A")}
_ARABO_CON_SUFFISSO = re.compile(r"^(\d{1,2})(bis|ter|quater)?$")


def _gettoni_del_codice_puntato(codice: str) -> tuple[str, ...]:
    m = _CODICE_PUNTATO.match(codice or "")
    if not m:
        return ()
    sezione, lettera = m.group(1), m.group(2)
    resto = [x for x in m.group(3).split(".") if x]
    out = [lettera]
    if resto and (sezione, lettera) in _CON_ROMANO:
        if not resto[0].isdigit() or not 1 <= int(resto[0]) <= len(_ROMANI):
            return tuple(out)
        out.append(_ROMANI[int(resto.pop(0)) - 1])
    if resto:
        a = _ARABO_CON_SUFFISSO.match(resto.pop(0))
        if not a:
            return tuple(out)
        out.append(a.group(1) + (f"-{a.group(2)}" if a.group(2) else ""))
    if resto and re.fullmatch(r"[a-e]", resto[0]):
        out.append(resto[0])
    return tuple(out)


# Il codice della struttura di legge che certi gestionali stampano davanti alla voce: sezione (A attivo, P passivo,
# E economico), lettera della voce, poi le cifre dei livelli («AB010400 4 Concessioni…», «EB000700 7 Per servizi»,
# «AC020502 5-bis crediti tributari», 1753). Su una riga cosi' l'enumeratore in testa all'etichetta vale anche
# senza parentesi («B IMMOBILIZZAZIONI», «II CREDITI»), e il numero o la lettera in coda al codice e' la voce.
_CODICE_DI_STRUTTURA = re.compile(r"^[APE][A-E]\d{6}(?:\s+(?P<arabo>\d{1,2})|(?P<lettera>[a-z]))?$")
_ENUMERATORE_NUDO = re.compile(
    r"^\s*(?:(?P<lettera>[A-E])|(?P<romano>[IVX]{1,4})|(?P<arabo>\d{1,2})(?:-(?P<suffisso>bis|ter|quater))?)\s+\S",
    re.I)


def _gettoni_col_codice_di_struttura(etichetta: str, codice: str) -> tuple[str, ...]:
    m = _CODICE_DI_STRUTTURA.match(codice or "")
    if not m:
        return ()
    e = _ENUMERATORE_NUDO.match(etichetta)
    if e and e["lettera"] and e["lettera"].isupper():
        return (e["lettera"],)
    if e and e["romano"] and e["romano"].isupper():
        return (e["romano"],)
    if e and e["arabo"]:
        return (e["arabo"] + (f"-{e['suffisso'].lower()}" if e["suffisso"] else ""),)
    if m["arabo"]:
        return (m["arabo"],)
    if m["lettera"]:
        return (m["lettera"],)
    return ()


# «- entro esercizio successivo», «- oltre l'esercizio successivo»: la ripartizione senza «esigibili» (Passepartout)
_SCADENZA_A_TRATTINO = re.compile(r"^\W*(entro|oltre)\s+(?:l\W?\s*)?esercizio\s+successivo\b", re.I)
# «a) Entro 12 mesi», «b) Finanziamento soci oltre 12 mesi», «a) Altri debiti entro 12 mesi»: la ripartizione per
# scadenza che alcuni gestionali stampano sotto la voce, con la lettera (Fase 5)
_SCADENZA_DODICI_MESI = re.compile(r"\b(entro|oltre)\s+(?:i\s+)?12\s*mesi\b", re.I)


def _scadenza(etichette: list[str]) -> str | None:
    for e in etichette:
        s = _scadenza_in_coda(e) or _scadenza_inizio(e)
        if s:
            return "E" if "entro" in s else "O"
        m = _SCADENZA_A_TRATTINO.match(e) or _SCADENZA_DODICI_MESI.search(e)
        if m:
            return "E" if m.group(1).lower() == "entro" else "O"
    return None


def _prefisso(r: Riga, lato_sp: str | None) -> str | None:
    if r.sezione == "CE":
        return "CE"
    if r.sezione == "SP":
        return {"A": "SPA", "P": "SPP"}.get(lato_sp or "")
    return None


# --------------------------------------------------------------------------------------
# Foglie
# --------------------------------------------------------------------------------------

def _antenati_verificati(r: Riga, per_id: dict[str, Riga]) -> tuple[str, ...]:
    out: list[str] = []
    corrente = r
    while corrente.padre and corrente.padre_verificato and corrente.padre in per_id:
        corrente = per_id[corrente.padre]
        out.append(corrente.etichetta)
    return tuple(reversed(out))


_DI_CUI = re.compile(r"^[-\u2013\s]*\(?di cui\b")

# «*** TOTALE COSTI», «*** TOTALE RICAVI»: il totale stampato che chiude un blocco del conto economico a colonna unica
_TOTALE_DEL_VERSO = re.compile(r"\btotale\s+(costi|ricavi)\b")


def _verso_dal_totale(r: Riga, per_id: dict[str, Riga]) -> str | None:
    """Il verso di un conto del CE a colonna unica dal totale stampato che chiude il suo blocco: risalendo i padri, il
    primo «totale costi» o «totale ricavi», raggiunto con un legame verificato dalla somma. E' la stessa regola delle
    contrapposte, dove il lato lo decide la colonna e non la descrizione: un conto di costo stampato fra i ricavi
    (un costo con saldo avere, «Acqua» sotto «TOTALE RICAVI», 1705) e' nella somma dei ricavi, e contarlo fra i
    costi spostava l'utile del doppio del suo importo. None se nessun totale cosi' chiude la riga."""
    corrente, visti = r, set()
    while corrente.padre and corrente.padre in per_id and corrente.padre not in visti:
        visti.add(corrente.padre)
        padre = per_id[corrente.padre]
        m = _TOTALE_DEL_VERSO.search(_norm(padre.etichetta))
        if m:
            return ("costo" if m.group(1) == "costi" else "ricavo") \
                if corrente.padre_verificato or _eco_del_padre(corrente, padre) else None
        corrente = padre
    return None


def _eco_del_padre(r: Riga, padre: Riga) -> bool:
    """La riga e' l'unico membro del padre, con lo stesso importo, ed e' a sua volta un totale («RICAVI» sotto
    «TOTALE RICAVI»): la catena di un solo membro resta un'ipotesi per le somme (R14), ma per il percorso di legge e
    per il verso vale come il padre (la stessa regola di `_Percorsi._eco`). Senza, i ricavi di un elenco a colonna
    unica che stampa «RICAVI» e poi «TOTALE RICAVI» restavano senza verso (giro di dicembre 2026)."""
    if not r.totale or not any(g == (r.id,) for g in padre.figli.values()):
        return False
    return bool({c.valore for c in padre.celle.values()} & {c.valore for c in r.celle.values() if c.valore})


# Una voce di legge stampata sulla riga della sua lettera madre («C) Proventi e oneri finanziari - 17) Interessi»,
# Fase 5, F11: 1434, 1433): l'enumeratore arabo dopo la lettera dice che la riga e' la voce, non il sottototale.
_VOCE_FUSA = re.compile(r"^(?P<lettera>[a-e])\s?[).\-]\D*?\s(?P<arabo>\d{1,2})\s?(?P<suffisso>bis|ter)?\s?\)\s")


def _e_controllo(r: Riga) -> bool:
    """Una riga che chiude o pareggia, non una voce: «Totale…», «A pareggio», e nel conto economico il risultato.
    Anche «di cui esigibili oltre…»: e' un sottoinsieme della voce sopra, contarlo sarebbe contarla due volte."""
    n = _norm(r.etichetta)
    if _DI_CUI.search(n) or (not n and not r.codice):     # «di cui…», o un sottototale di soli importi
        return True
    if DICE_TOTALE.search(n):
        return True
    if _VOCE_FUSA.search(n):
        return False        # «C) Proventi e oneri finanziari - 17) Interessi»: la voce 17, non un risultato (F11)
    if r.sezione == "":     # sezione non riconosciuta (il conto economico oltre la pagina): solo il lessico di legge
        return bool(_RISULTATO_DI_LEGGE.search(n) or _CONTROLLO.search(n) and "utile" not in n and "perdit" not in n)
    # su uno schema `_risultato` scarta ogni riga con «utile», «perdita», «differenza»: un conto del piano dei conti
    # (col suo codice) non e' mai la riga del risultato, e lo scarta solo il lessico di controllo per intero
    # (budget_1764: «Risarcim.danni perdita prodotti/sinistri», un ricavo perso e l'utile che non tornava)
    conto = _codice_di_un_conto(r.codice) and not gettoni_di_legge(r.etichetta, r.codice)   # «4308 C) Proventi…» e' la voce
    return r.sezione == "CE" and bool(_CONTROLLO.search(n) or (_risultato(r) and not conto))


def _codice_di_un_conto(codice: str) -> bool:
    """Il codice di un conto del piano dei conti (cifre, punti, barre: «53.01.15», «6800010», «15/0005/1711»), non
    quello di una voce di legge o di una struttura di legge."""
    c = (codice or "").strip()
    return (bool(re.fullmatch(r"[\d./\- ]*\d[\d./\- ]*", c)) and not _CODICE_PUNTATO.match(c))


_GENERALE_ABBREVIATO = re.compile(r"^tot(?:ale)?\.?\s+(attivo|passivo)$")
_saldi_dai_generali: dict[tuple[int, int], bool] = {}


def _saldo_dai_generali(doc: Documento, colonna: int) -> bool:
    """Una colonna «esercizio» che e' in realta' un saldo dare - avere: lo stato patrimoniale stampa il totale
    dell'attivo positivo e quello del passivo uguale e negativo (la struttura IV Dir. CEE di SAP, «TOT ATTIVO
    1.250.000,00» e «TOT PASSIVO 1.250.000,00-», 1642). Senza, passivo e ricavi restavano negativi e le foglie
    non potevano mai quadrare. Decide il documento coi suoi due totali, mai un segno da solo."""
    chiave = (id(doc), colonna)
    if chiave not in _saldi_dai_generali:
        stampati: dict[str, list[Decimal]] = {"attivo": [], "passivo": []}
        for r in doc.righe_del_prospetto():
            m = _GENERALE_ABBREVIATO.match(_nome(r)) if r.sezione == "SP" else None
            cella = r.celle.get(colonna) if m else None
            if cella is not None and cella.valore:
                stampati[m.group(1)].append(cella.valore)
        a, p = stampati["attivo"], stampati["passivo"]
        _saldi_dai_generali.clear() if len(_saldi_dai_generali) > 64 else None
        _saldi_dai_generali[chiave] = (len(a) == 1 and len(p) == 1 and a[0] > 0 > p[0]
                                       and abs(a[0] + p[0]) <= Decimal("0.01"))
    return _saldi_dai_generali[chiave]


def _e_saldo(doc: Documento, r: Riga, colonna: int) -> bool:
    """La cella sta in una colonna di saldi (dare - avere, il testo della testata) di una tabella a lato unico, e il
    segno e' stampato: il documento ha dei saldi negativi, oppure la colonna porta la lettera D/A (1561: il saldo
    e' assoluto, la lettera D/A e' il segno). Un saldo che non e' mai negativo e senza lettera non dice il lato
    dal segno. Una colonna «esercizio» e' un saldo quando i totali stampati dell'attivo e del passivo sono opposti
    (`_saldo_dai_generali`)."""
    if r.lato != "U":
        return False
    ruolo = next((c.ruolo for c in doc.colonne if c.indice == colonna), None)
    # il saldo avere stampato nella sua colonna accanto al saldo dare (`colonne._saldi_affiancati`): il segno lo da' la
    # colonna, come una lettera D/A
    segno_stampato = (bool(doc.profilo.negativi & {"meno", "parentesi", "meno-finale", "meno-staccato", "meno-colonna"})
                      or colonna in doc.profilo.marcatori
                      or any(c.saldo_di == colonna for c in doc.colonne))
    if not segno_stampato:
        return False
    return ruolo == "saldo" or (ruolo == "esercizio" and _saldo_dai_generali(doc, colonna))


def _lato_dal_saldo(r: Riga, lato_sp: str | None, verso: str | None, v: Decimal) -> tuple[str | None, str | None, Decimal]:
    """In una colonna di saldi il segno e' la colonna: il dare (positivo) e' attivo o costo, l'avere (negativo)
    passivo o ricavo. Un lato o un verso gia' decisi dal documento (titolo, percorso di legge) restano; l'importo
    arriva col segno normale del suo lato. Senza lato ne' verso lo decide il segno (1566)."""
    if r.sezione == "SP":
        lato_sp = lato_sp or ("A" if v > 0 else "P")
        return lato_sp, verso, v if lato_sp == "A" else -v
    if r.sezione == "CE":
        verso = verso or ("costo" if v > 0 else "ricavo")
        return lato_sp, verso, v if verso == "costo" else -v
    return lato_sp, verso, v


def _generali_stampati(doc: Documento, colonna: int, righe: list[Riga]) -> dict[str, list[Riga]]:
    """Le righe che si dichiarano totale generale di un lato e hanno una cella su questa colonna."""
    gen: dict[str, list[Riga]] = {"attivo": [], "passivo": []}
    for r in righe:
        lato_gen = _totale_generale(r)
        c = _colonna_della_riga(doc, colonna, r) if lato_gen else None
        if lato_gen and c is not None and _cella(doc, r, c) is not None:
            gen[lato_gen].append(r)
    return gen


def _titoli_come_totali(doc: Documento, colonna: int, righe: list[Riga], per_id: dict[str, Riga],
                        gen: dict[str, list[Riga]]) -> dict[str, list[Riga]]:
    """Il titolo di un lato che porta il suo totale («STATO PATRIMONIALE ATTIVO» seguito dall'importo) vale come totale
    solo dove nessuna riga «Totale attivo» lo dice, il suo importo non e' zero e coincide con quello dell'altro lato,
    titolo o totale (attivo = passivo e' la prova stampata che e' un totale: senza, un titolo con un numero e' un
    titolo, 1426, 680; due zeri non provano nulla). Una riga che e' l'ancora non e' una foglia
    (`_senza_titoli_ancora`): ogni importo si conta una volta."""
    def valore(r: Riga, lato: str) -> Decimal | None:
        c = _colonna_della_riga(doc, colonna, r)
        if c is None or _cella(doc, r, c) is None:
            return None
        return _importo(doc, r, colonna, per_id, lato, None)

    cand_lato: dict[str, set[Decimal]] = {"attivo": set(), "passivo": set()}
    for chiave_lato, lato in (("attivo", "A"), ("passivo", "P")):
        for r in gen[chiave_lato]:
            v = valore(r, lato)
            if v is not None:
                cand_lato[chiave_lato].add(v)
    titoli: dict[str, list[tuple[Riga, Decimal]]] = {}
    for r in righe:
        lato_titolo = _lato_del_titolo(r, gettoni_di_legge(r.etichetta, r.codice)) if r.sezione == "SP" else None
        chiave = {"A": "attivo", "P": "passivo"}.get(lato_titolo or "")
        if chiave and not gen[chiave]:
            v = valore(r, lato_titolo)
            if v is not None and v != _ZERO:
                titoli.setdefault(chiave, []).append((r, v))
    out: dict[str, list[Riga]] = {}
    for chiave, voci in titoli.items():
        altro = "passivo" if chiave == "attivo" else "attivo"
        valori_altro = cand_lato[altro] | {v for _, v in titoli.get(altro, [])}
        out[chiave] = [r for r, v in voci if v in valori_altro]
    return out


def _senza_titoli_ancora(doc: Documento, colonna: int, foglie: list[Foglia]) -> list[Foglia]:
    """Un titolo di lato usato come ancora e' un totale stampato, non una foglia: contarlo accanto ai suoi conti
    mostrerebbe come doppio conteggio il divario fra l'ancora e la loro somma."""
    righe = doc.righe_del_prospetto()
    per_id = {r.id: r for r in righe}
    gen = _generali_stampati(doc, colonna, righe)
    usati = {r.id for rr in _titoli_come_totali(doc, colonna, righe, per_id, gen).values() for r in rr}
    return [f for f in foglie if f.id not in usati] if usati else foglie


def foglie_contabili(doc: Documento, colonna: int) -> list[Foglia]:
    grezze = _classi_dal_codice(doc, colonna, _foglie_grezze(doc, colonna))
    return _costi_col_segno_normale(_senza_echi(doc, _senza_titoli_ancora(doc, colonna, grezze)))


_TOLLERANZA_ECO = Decimal("0.01")
# «I. Immobilizzazioni immateriali»: il romano col punto (e non la parentesi) e' un livello di legge per questo
# solo scopo; `gettoni_di_legge` non lo legge, e cambiarlo sposterebbe i percorsi di tutti i lettori
_ROMANO_COL_PUNTO = re.compile(r"^\s*(?P<n>[IVX]{1,4})\.\s+\S")
_VALORE_ROMANO = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}


def _livello_aperto(livello: dict[int, int]) -> int | None:
    """Il livello dell'ultima riga di legge vista (None se nessuna)."""
    return livello[max(livello)] if livello else None


def _livelli_eco(righe: list[Riga]) -> dict[int, int]:
    """Indice di riga -> livello di legge (0-3), -1 il titolo di un lato."""
    livello: dict[int, int] = {}
    romano = 0                        # l'ultimo romano col punto accettato nella sequenza aperta
    for k, r in enumerate(righe):
        g = gettoni_di_legge(r.etichetta, r.codice)
        m = _ROMANO_COL_PUNTO.match(r.etichetta) if not g else None
        if g:
            livello[k] = _tipo(g[-1])
            if _tipo(g[-1]) == 0:
                romano = 0
        elif m and m["n"] in _VALORE_ROMANO and (
                _VALORE_ROMANO[m["n"]] == romano + 1 or (_VALORE_ROMANO[m["n"]] == 1 and _livello_aperto(livello) == 0)):
            # «V. ROSSI» fra i conti non e' un livello di legge: conta solo il romano che continua la sequenza
            # aperta (I, II, III...) o che comincia subito sotto una voce con lettera (B), C))
            livello[k] = 1
            romano = _VALORE_ROMANO[m["n"]]
        elif _lato_del_titolo(r, g) is not None:
            livello[k] = -1
    return livello


def _fine_finestra(righe: list[Riga], pos: dict[str, "_Posizione"], livello: dict[int, int], k: int) -> int:
    """L'indice dove finiscono i conti di una voce: la prossima voce di livello pari o piu' alto, un totale chiuso
    «Totale ...» o il cambio di lato o di sezione."""
    r = righe[k]
    for j in range(k + 1, len(righe)):
        q = righe[j]
        if q.sezione != r.sezione or q.lato != r.lato or pos[q.id].lato_sp != pos[r.id].lato_sp \
                or (q.totale and DICE_TOTALE.search(_nome(q))) \
                or (j in livello and 0 <= livello[j] <= livello[k]):
            return j
    return len(righe)


def _senza_echi(doc: Documento, foglie: list[Foglia]) -> list[Foglia]:
    """Toglie le voci che ripetono i propri conti. Una voce di legge (o il titolo di un lato) con un importo che nessun
    totale ha chiuso sembra una foglia, ma se i conti stampati sotto di lei (fino alla prossima voce dello stesso
    livello o piu' alto, a un totale chiuso «Totale ...» o al cambio di lato o di sezione; i totali chiusi delle sotto-voci,
    «Costo storico», stanno dentro la finestra: sono i conti stessi) sommano esattamente il suo importo, e' il loro riepilogo:
    contarla accanto a loro raddoppia la massa (1440: «I. Immobilizzazioni immateriali» sopra «7) Altre» di pari
    importo, e «B) Immobilizzazioni» sopra entrambe; 1426). Il caso piu' semplice e' la catena k=1 di uguale importo
    (R14): resta un'ipotesi, nessuna parentela nuova si registra, cambia solo che non si conta due volte. Si procede
    dalle voci piu' profonde: l'eco di un livello basso non entra nella somma di quello sopra. La somma si chiude al
    centesimo (come il reintegro dal testo): una tolleranza trasformerebbe il riepilogo in un conto qualunque."""
    if len(foglie) < 2:
        return foglie
    righe = doc.righe_del_prospetto()
    pos = _scorri(righe, doc.contrapposto)
    indice = {r.id: k for k, r in enumerate(righe)}
    livello = _livelli_eco(righe)
    aperte = [(indice[f.id], f) for f in foglie if indice.get(f.id) in livello]
    eco: set[str] = set()
    for k, f in sorted(aperte, key=lambda kf: (-livello[kf[0]], -kf[0])):
        r = righe[k]
        fine = _fine_finestra(righe, pos, livello, k)
        sotto = [g for g in foglie if k < indice.get(g.id, -1) < fine and g.id not in eco]
        if sotto and abs(sum((g.importo for g in sotto), _ZERO) - f.importo) <= _TOLLERANZA_ECO:
            eco.add(f.id)
    return [f for f in foglie if f.id not in eco]


def _chiude_su(doc: Documento, r: Riga, col: int, per_id: dict[str, Riga], ordine: dict[str, int]) -> bool:
    """La riga chiude dei conti sulla colonna `col`, quindi non e' una foglia: ha un gruppo su `col` (o sulla sua
    colonna dei parziali) che non contiene una riga di controllo stampata sotto di lei (`totali._controllo_sotto`:
    «B.I.3» che «somma» il «Totale B.I» stampato sotto, «C.16.d» = C.17 + «TOTALE C)» per caso). Un totale senza
    gruppo su `col` chiude se un suo gruppo di un'altra colonna ha figli con un importo su `col`; un gruppo il cui
    totale vale zero su quella colonna non prova niente (+x e -x sommano a zero dovunque: il conto «Imm. in corso» a
    zero nel precedente, «sopra» due conti di un'altra voce). Altrimenti la massa della riga non la conterebbe nessuno."""
    coppie = getattr(doc.profilo, "coppie", {})
    gruppi = [r.figli[k] for k in (col, coppie.get(col)) if k is not None and r.figli.get(k)]
    if gruppi:
        # un risultato del conto economico non e' mai un conto, anche quando la sua somma non prova nulla
        return any(not _controllo_sotto(r, [per_id[f] for f in g if f in per_id], ordine) for g in gruppi) \
            or (r.sezione == "CE" and bool(_RISULTATO.search(_norm(r.etichetta))))
    if not r.totale:
        return False
    if not r.figli:
        return True     # un totale senza figli in nessuna colonna resta com'era: non una foglia
    totale_di = {v: k for k, v in coppie.items()}     # colonna dei parziali -> la sua colonna dei totali
    for k, g in r.figli.items():
        proprio = r.celle.get(k) or r.celle.get(totale_di.get(k, -1))
        if proprio is None or not proprio.valore:
            continue
        for f in g:
            if f not in per_id:
                continue
            c = _colonna_della_riga(doc, col, per_id[f])
            cella = _cella(doc, per_id[f], c) if c is not None else None
            if cella is not None and cella.valore:
                return True
    return False


_CONTI_D_ORDINE = re.compile(r"\bconti d\W?\s*ordine\b|\bsistema improprio\b")


def _totale_senza_conti(r: Riga, precedente: Riga | None) -> bool:
    """«Totale CLIENTI ITALIA:» stampato subito sotto il titolo del suo mastro («0201 CLIENTI ITALIA», senza importi),
    senza alcun conto in mezzo (Fase 5, F5: la stampa compatta di 1325, 1401): e' l'unico portatore della massa del
    mastro, quindi una foglia. Solo un totale che non somma nulla in nessuna colonna e il cui nome e' quello del
    titolo: coi conti sotto resta un totale (mastro OPPURE foglie, mai entrambi)."""
    if r.totale or r.figli or precedente is None or not precedente.intestazione or precedente.celle:
        return False
    if gettoni_di_legge(precedente.etichetta, precedente.codice):
        return False        # una voce dello schema di legge («VI - Altre riserve», «B) Immobilizzazioni …»), non un
                            # mastro del gestionale: il suo totale si legge coi conti o resta un totale (682, 1405)
    if not DICE_TOTALE.search(_norm(r.etichetta)) or _DI_CUI.search(_norm(r.etichetta)) \
            or _TOTALE_DI_CHIUSURA.search(r.etichetta.upper()):
        return False        # «TOTALE RICAVI» sotto il titolo «RICAVI» chiude la sezione, non un mastro (615)
    nome = _parole_in_ordine(r.etichetta)
    titolo = _parole_in_ordine(precedente.etichetta, cifre=True)
    if not nome or titolo[len(titolo) - len(nome):] != nome:
        return False
    # davanti al nome il titolo puo' portare solo il codice del mastro, in cifre o abbreviato dal nome
    # («0201 CLIENTI ITALIA», «CLIENTI IT CLIENTI ITALIA» in 1401); «Varie altre riserve» non e' «altre riserve» (682)
    return all(t.isdigit() or any(n.startswith(t) for n in nome) for t in titolo[:len(titolo) - len(nome)])


def _parole_in_ordine(etichetta: str, cifre: bool = False) -> list[str]:
    """Le parole di `_parole_nome`, nell'ordine stampato; con `cifre` anche i numeri (il codice del mastro)."""
    return [t for t in re.split(r"[^0-9a-z]+", _norm(etichetta))
            if (cifre and t.isdigit()) or (len(t) > 1 and t not in _STOP and not _TIPO_ROMANO.match(t.upper())
                                           and not t.isdigit())]


def _di_cui_che_ripartiscono(doc: Documento, r: Riga, col: int, per_id: dict[str, Riga]) -> bool:
    """«di cui esigibili entro» + «di cui esigibili oltre» che sommano esattamente la voce sopra (padre verificato) e
    sono i suoi soli figli su quella colonna (Fase 5, F16: 1427): la voce chiude su di loro e non e' una foglia, quindi
    la massa la portano loro, con la scadenza stampata. Un «di cui» solo, o accanto ad altri conti, resta un
    sottoinsieme della voce: un controllo."""
    if not _DI_CUI.search(_norm(r.etichetta)) or not r.padre_verificato or r.padre not in per_id:
        return False
    padre = per_id[r.padre]
    coppie = getattr(doc.profilo, "coppie", {})
    gruppo = next((padre.figli[k] for k in (col, coppie.get(col)) if k is not None and r.id in padre.figli.get(k, ())),
                  ())
    return len(gruppo) >= 2 and all(f in per_id and _DI_CUI.search(_norm(per_id[f].etichetta)) for f in gruppo)


# Le parole di una riga di riepilogo: le sezioni, i loro totali e il risultato («ATTIVO», «PASSIVO», «COSTI», «RICAVI»,
# «UTILE STATO PATRIMONIALE», «SBILANCIO», «TOTALE A PAREGGIO»). Un conto ha sempre una parola che ne dice la natura
_PAROLE_DI_RIEPILOGO = {"attivo", "attivita", "passivo", "passivita", "costi", "ricavi", "utile", "utili", "perdita",
                        "perdite", "risultato", "sbilancio", "totale", "totali", "generale", "stato", "patrimoniale",
                        "conto", "economico", "esercizio", "periodo", "pareggio", "a", "e", "d", "del", "dell", "di"}
# il nome di sezione che la riga deve portare, per la sezione in cui sta: nello SP «Costi» e' il costo storico di
# un'immobilizzazione (con i suoi fondi sotto), non un riepilogo; fuori dai prospetti (il quadro in calce) ogni nome
_NOMI_DI_RIEPILOGO = {"SP": {"attivo", "attivita", "passivo", "passivita", "sbilancio"},
                      "CE": {"costi", "ricavi", "sbilancio"}}
_NOMI_DI_RIEPILOGO[""] = _NOMI_DI_RIEPILOGO["SP"] | _NOMI_DI_RIEPILOGO["CE"] | {"utile", "perdita", "risultato"}


def _solo_riepilogo(r: Riga) -> bool:
    parole = re.findall(r"[a-z]+", _nome(r))
    nomi = _NOMI_DI_RIEPILOGO.get(r.sezione, _NOMI_DI_RIEPILOGO[""])
    return (not r.codice and bool(parole) and all(w in _PAROLE_DI_RIEPILOGO for w in parole)
            and any(w in nomi for w in parole))


def _riepiloghi_ripetuti(doc: Documento, righe: list[Riga], colonna: int) -> set[str]:
    """Le righe di riepilogo che ripetono un totale stampato altrove, mai conti: «ATTIVO 5.000,00» in testa a ogni
    pagina col totale dell'attivo, il quadro «RISULTATO D'ESERCIZIO» in calce (ATTIVO / PASSIVO / UTILE STATO
    PATRIMONIALE / COSTI / RICAVI / UTILE CONTO ECONOMICO / SBILANCIO) che ripete i totali dei prospetti (giro di
    dicembre 2026: contate come foglie senza sezione, o sommate all'attivo, impedivano ogni pareggio). Una riga fatta
    delle sole parole di riepilogo (senza codice conto) e' una ripetizione se il suo importo sulla colonna e' stampato
    da un totale del documento, o da una riga con la stessa etichetta stampata prima. Il risultato d'esercizio resta
    una foglia (lo tratta chi compone) salvo che, fuori da SP e CE, ripeta una riga identica stampata prima."""
    def valore(r: Riga):
        col = _colonna_della_riga(doc, colonna, r)
        c = _cella(doc, r, col) if col is not None else None
        return c.valore if c is not None and c.valore else None

    totali = {v for r in righe if (r.totale or DICE_TOTALE.search(_nome(r))) and (v := valore(r)) is not None}
    viste: set[tuple[str, object]] = set()
    out: set[str] = set()
    for r in righe:
        v = valore(r)
        if v is None or not _solo_riepilogo(r):
            continue
        chiave = (" ".join(re.findall(r"[a-z]+", _nome(r))), v)
        if e_riga_del_risultato(r.etichetta):
            ripetuta = r.sezione not in ("SP", "CE") and chiave in viste
        else:
            ripetuta = chiave in viste or (v in totali and not r.totale)
        if ripetuta:
            out.add(r.id)
        viste.add(chiave)
    return out


def _subtotali_ad_asterischi(righe: list[Riga]) -> set[str]:
    """Gli id dei subtotali col codice ad asterischi stampati accanto ai loro conti, per lato e sezione nell'ordine
    del documento (`subtotali_stampati`, decisione del proprietario 2026-12-22, n. 5): quando i conti non sommano al
    subtotale nessun totale lo riconosce, e senza questa regola sarebbe una foglia accanto ai suoi conti."""
    per_lato: dict[tuple[str, str], list[Riga]] = {}
    for r in righe:
        per_lato.setdefault((r.lato, r.sezione), []).append(r)
    out: set[str] = set()
    for seq in per_lato.values():
        out |= {seq[i].id for i in subtotali_accanto_ai_conti([r.codice for r in seq])}
    return out


def _foglie_grezze(doc: Documento, colonna: int) -> list[Foglia]:
    dal_saldo = 0
    righe = doc.righe_del_prospetto()
    subtotali = _subtotali_ad_asterischi(righe)
    per_id = {r.id: r for r in righe}
    ordine = {r.id: k for k, r in enumerate(doc.righe)}
    pos = _scorri(righe, doc.contrapposto)
    perc = _Percorsi(righe, pos)
    out: list[Foglia] = []
    prima_sul_lato: dict[str, Riga] = {}
    ripetuti = _riepiloghi_ripetuti(doc, righe, colonna)
    for r in righe:
        precedente, prima_sul_lato[r.lato] = prima_sul_lato.get(r.lato), r
        col = _colonna_della_riga(doc, colonna, r)
        if _CONTI_D_ORDINE.search(_norm(" ".join((r.etichetta,) + tuple(r.percorso)))):
            continue        # conti d'ordine («Sistema improprio …»): non sono conti dello stato patrimoniale (Fase 5)
        if r.id in ripetuti:
            continue        # la ripetizione di un totale stampato altrove (`_riepiloghi_ripetuti`), mai un conto
        if r.id in subtotali:
            continue        # un subtotale ad asterischi i cui conti non sommano: si ignora, restano i conti
        if r.intestazione or col is None or _cella(doc, r, col) is None or _chiude_su(doc, r, col, per_id, ordine) \
                or (_e_controllo(r) and not _totale_senza_conti(r, precedente)
                    and not _di_cui_che_ripartiscono(doc, r, col, per_id)):
            continue
        lato_sp = pos[r.id].lato_sp
        p, campo = _percorso(r, perc.posizione(r))
        verso = _verso_ce(r, campo)
        if verso is None and r.sezione == "CE" and r.lato == "U":
            cella = _cella(doc, r, col)
            verso = {"D": "costo", "A": "ricavo"}.get(cella.marcatore or "") or _verso_dal_totale(r, per_id)
        v = _importo(doc, r, colonna, per_id, lato_sp, verso)
        if v is None or v == _ZERO:
            continue
        # in una colonna a marcatore D/A il lato o il verso gia' decisi (titolo, percorso, lettera di un conto del CE)
        # hanno gia' il segno di `_importo`: girarlo di nuovo lo rovescerebbe. Solo cio' che e' ancora ignoto si
        # decide dal segno
        decisa = verso if r.sezione == "CE" else lato_sp
        if _e_saldo(doc, r, col) and not (col in doc.profilo.marcatori and decisa):
            prima = (lato_sp, verso)
            lato_sp, verso, v = _lato_dal_saldo(r, lato_sp, verso, v)
            dal_saldo += (lato_sp, verso) != prima
        out.append(Foglia(r.id, r.etichetta, r.codice, r.lato, r.sezione, v, p, _antenati_verificati(r, per_id),
                          verso, lato_sp, tuple(r.percorso)))
    if dal_saldo:
        avviso = (f"{dal_saldo} righe hanno avuto il lato (attivo/passivo) o il verso (costo/ricavo) dal segno del "
                  f"saldo: titoli e percorso di legge non lo dicevano")
        if avviso not in doc.avvisi:
            doc.avvisi.append(avviso)
    return _versi_dai_titoli(doc, righe, out)


_TITOLO_DEL_VERSO = re.compile(r"^(costi|ricavi)$")


def _versi_dai_titoli(doc: Documento, righe: list[Riga], foglie: list[Foglia]) -> list[Foglia]:
    """Un conto economico a colonna unica a blocchi: il titolo «Costi» (ripetuto in testa a ogni pagina), i conti,
    «Totale Costi»; poi «Ricavi», i conti, «Totale Ricavi» (PDF fe8ba784). Quando la parentela non arriva fino al
    totale (`_verso_dal_totale`: i mastri in una colonna e i conti nell'altra) i conti restavano senza verso e lo
    sceglieva il modello conto per conto. Il titolo da solo non basta, lo prova la somma: le foglie fra i titoli e il
    totale dello stesso nome lo rifanno al centesimo. Vale solo se entrambi i blocchi sono provati e se nessuna foglia
    del conto economico a colonna unica ne resta fuori; un verso gia' deciso che dice il contrario ferma tutto."""
    ce = [f for f in foglie if f.sezione == "CE" and f.lato == "U"]
    if not ce or all(f.verso_ce for f in ce):
        return foglie
    per_id = {f.id: f for f in ce}
    blocco: str | None = None
    versi: dict[str, str] = {}
    somme = {"costi": _ZERO, "ricavi": _ZERO}
    stampati: dict[str, Decimal] = {}
    for r in righe:
        if r.sezione != "CE" or r.lato != "U":
            continue
        n = _norm(r.etichetta).strip(" .:|")
        titolo = _TITOLO_DEL_VERSO.match(n) if not r.celle and not r.codice else None
        chiude = _TOTALE_DEL_VERSO.search(n) if r.celle and not r.codice else None
        if titolo:
            blocco = titolo.group(1) if titolo.group(1) not in stampati else None
        elif chiude:
            valori = {c.valore for c in r.celle.values()}
            if len(valori) != 1 or chiude.group(1) in stampati:
                return foglie
            stampati[chiude.group(1)], blocco = valori.pop(), None
        elif r.id in per_id:
            if blocco is None:
                return foglie
            versi[r.id] = {"costi": "costo", "ricavi": "ricavo"}[blocco]
            somme[blocco] += per_id[r.id].importo
    if set(stampati) != {"costi", "ricavi"} or any(abs(somme[k] - v) > _CENTESIMO for k, v in stampati.items()):
        return foglie
    if any(f.verso_ce and f.verso_ce != versi[f.id] for f in ce):
        return foglie
    return [replace(f, verso_ce=versi[f.id]) if f.id in versi else f for f in foglie]


# Le quattro classi di un piano dei conti a colonna unica: la prima cifra del codice puntato, la lettera che il documento
# stampa accanto a ogni saldo, e parole che solo quella classe porta.
_CLASSE_DEL_CODICE = re.compile(r"^\s*([1-9])\.\d")
_CLASSI = {
    "1": ("D", "SP", "A", re.compile(r"\b(?:banc[ah]e?|cassa|client[ei]|credit[oi]|impiant[oi]|software|macchin\w+)\b")),
    "2": ("A", "SP", "P", re.compile(r"\bcapitale sociale\b|\briserva legale\b")),
    "3": ("D", "CE", "costo", re.compile(r"\b(?:acquist[oi]|salari|stipendi|spese|consulenz[ae]|energia|manutenzion[ei])\b")),
    "4": ("A", "CE", "ricavo", re.compile(r"\b(?:ricav[oi]|vendit[ae]|corrispettivi|prestazioni|lavorazion[ei])\b")),
}
_MIN_CONTI_PER_CLASSE = 5
_QUOTA_SENZA_SEGNI = 0.01       # conti senza codice, o senza la lettera (caduta su una riga sua in fondo alla pagina)
_TOLLERANZA_PAREGGIO = Decimal(1)
# in `Documento.avvisi`: il percorso ne fa un avviso per l'utente e un bilancio da rivedere (nessun totale stampato)
AVVISO_CLASSI_DAL_CODICE = ("il documento non stampa titoli ne' totali: attivo, passivo, costi e ricavi dalla prima cifra "
                            "del codice e dalla lettera D/A, confermati dalla somma di tutti i conti, che e' zero")


def _classi_dal_codice(doc: Documento, colonna: int, foglie: list[Foglia]) -> list[Foglia]:
    """Un elenco di conti senza alcun titolo ne' totale (l'export di un foglio di calcolo, «CONTO, ANAGRAFICA, SALDO,
    SEGNO», dicembre 2026, c296): la sezione di ogni conto non era scritta da nessuna parte e il lettore si fermava. La
    dicono insieme la prima cifra del codice e la lettera D/A, che qui non e' il segno del saldo (stampato a parte, «-
    500,00 A») ma la classe del conto. Una convenzione del gestionale non basta: si accetta solo se tornano tutte le
    prove, o nulla cambia.
    - quattro classi e solo quelle, 1 e 3 sempre «D», 2 e 4 sempre «A»;
    - ognuna contiene conti che solo lei puo' avere (il capitale sociale nella 2, i ricavi nella 4...);
    - la somma di tutti i conti e' zero: attivo e costi pareggiano passivo e ricavi, che e' il totale mai stampato.
    Un conto senza codice prende la classe dei due conti fra cui e' stampato, se e' la stessa. Il segno resta quello
    stampato: un saldo avere nell'attivo resta negativo, e lo tratta `componi` come ogni altro."""
    if colonna not in doc.profilo.marcatori or len(foglie) < 4 * _MIN_CONTI_PER_CLASSE \
            or any(f.sezione or f.lato != "U" or f.lato_sp or f.verso_ce for f in foglie):
        return foglie
    celle = {r.id: r.celle.get(colonna) for r in doc.righe}
    classi = [(m.group(1) if (m := _CLASSE_DEL_CODICE.match(f.codice or f.etichetta)) else None) for f in foglie]
    conti = Counter(c for c in classi if c)
    if set(conti) != set(_CLASSI) or min(conti.values()) < _MIN_CONTI_PER_CLASSE:
        return foglie
    senza_codice = [i for i, c in enumerate(classi) if c is None]
    for i in senza_codice:
        prima = next((classi[j] for j in range(i - 1, -1, -1) if j not in senza_codice), None)
        dopo = next((classi[j] for j in range(i + 1, len(classi)) if j not in senza_codice), None)
        if prima is None or prima != dopo:
            return foglie
        classi[i] = prima
    out, saldo, senza_lettera = [], _ZERO, 0
    for f, classe in zip(foglie, classi):
        lettera, sezione, parte, _ = _CLASSI[classe]
        cella = celle.get(f.id)
        if cella is None or cella.marcatore not in (lettera, None):
            return foglie
        senza_lettera += cella.marcatore is None
        # la lettera A ha gia' girato il segno (`importi.segno_del_lato`): senza, lo si gira qui
        importo = -f.importo if lettera == "A" and cella.marcatore is None else f.importo
        saldo += importo if lettera == "D" else -importo
        out.append(replace(f, sezione=sezione, importo=importo, lato_sp=parte if sezione == "SP" else None,
                           verso_ce=parte if sezione == "CE" else None))
    if max(len(senza_codice), senza_lettera) > max(1, _QUOTA_SENZA_SEGNI * len(foglie)) or abs(saldo) > _TOLLERANZA_PAREGGIO:
        return foglie
    for classe, (*_, proprie) in _CLASSI.items():
        if not any(c == classe and proprie.search(_norm(f.etichetta)) for f, c in zip(foglie, classi)):
            return foglie
    if AVVISO_CLASSI_DAL_CODICE not in doc.avvisi:
        doc.avvisi.append(AVVISO_CLASSI_DAL_CODICE)
    return out


_CENTESIMO = Decimal("0.01")
_MIN_COSTI_NEGATIVI = 5
_QUOTA_COSTI_NEGATIVI = 0.7


def _costi_stampati_negativi(foglie: list[Foglia]) -> bool:
    """Un conto economico che stampa i costi col meno (importi fra parentesi sul totale dei servizi) segue una convenzione
    del documento intero, non storna ogni conto. La prova e' la maggioranza: almeno cinque costi e almeno il 70% di
    loro negativo (i cinque documenti misurati sono tutti sopra il 95%; una percentuale piu' bassa e' un documento
    con storni, che resta com'e'). Un costo positivo dentro un documento sopra soglia e' lo storno."""
    costi = [f for f in foglie if f.sezione == "CE" and f.verso_ce == "costo"]
    negativi = sum(1 for f in costi if f.importo < _ZERO)
    return len(costi) >= _MIN_COSTI_NEGATIVI and negativi >= _QUOTA_COSTI_NEGATIVI * len(costi)


def _costi_col_segno_normale(foglie: list[Foglia]) -> list[Foglia]:
    """Se il documento stampa i costi col meno, i costi arrivano col segno normale positivo (F3-1); la cella resta lo
    stampato. Le ancore dei costi seguono la stessa regola (`ancore`), cosi' foglie e ancore concordano."""
    if not _costi_stampati_negativi(foglie):
        return foglie
    return [replace(f, importo=-f.importo) if f.sezione == "CE" and f.verso_ce == "costo" else f for f in foglie]


# --------------------------------------------------------------------------------------
# Ancore
# --------------------------------------------------------------------------------------

def _sotto(r: Riga, per_id: dict[str, Riga], ids: set[str], colonna: int, coppie: dict[int, int]) -> tuple[str, ...]:
    """Gli id delle foglie sotto un totale, scendendo per i figli verificati."""
    out: list[str] = []
    visti: set[str] = set()

    def scendi(t: Riga) -> None:
        for k in (colonna, coppie.get(colonna)):
            for f in t.figli.get(k, ()) if k is not None else ():
                if f in visti or f not in per_id:
                    continue
                visti.add(f)
                if f in ids:
                    out.append(f)
                elif per_id[f].totale:
                    scendi(per_id[f])

    scendi(r)
    return tuple(out)


_STOP = {"totale", "totali"} | _CONNETTIVI


def _parole_nome(r: Riga) -> frozenset[str]:
    """Le parole del nome di una voce, senza enumeratori, connettivi e lessico dei totali."""
    return frozenset(t for t in re.split(r"[^0-9a-z]+", _norm(r.etichetta))
                     if len(t) > 1 and t not in _STOP and not _TIPO_ROMANO.match(t.upper()) and not t.isdigit())


def _titolo_del_totale(t: Riga, sopra: list[Riga]) -> Riga | None:
    """La voce con enumeratore, sopra il totale (`sopra`: le righe che lo precedono), che ha il suo nome
    («Totale crediti» -> «II - Crediti»): prima quella con le stesse parole, poi quella che ne contiene o ne e'
    contenuta; la piu' vicina."""
    nome = _parole_nome(t)
    if not nome:
        return None
    sopra = [r for r in reversed(sopra) if r.lato == t.lato and r.sezione == t.sezione
             and gettoni_di_legge(r.etichetta, r.codice)]
    for ammesso in (lambda p: p == nome, lambda p: p and (p <= nome or nome <= p)):
        for r in sopra:
            if ammesso(_parole_nome(r)):
                return r
    return None


class _Percorsi:
    """Il percorso di legge di una riga. Prima la catena degli antenati VERIFICATI: eredita il percorso del padre
    verificato e lo affina col proprio enumeratore solo se la riga e' una voce di legge piu' profonda di lui (un
    «1) Rossi» sotto un padre che ha gia' un livello arabo e' un conto, non un livello). Solo la riga senza padre
    verificato ripiega sull'outline posizionale di `_scorri`."""

    def __init__(self, righe: list[Riga], pos: dict[str, _Posizione]):
        self.per_id = {r.id: r for r in righe}
        self.pos = pos
        self._memo: dict[str, tuple[tuple[str, ...], str | None, bool]] = {}

    def _eco(self, r: Riga) -> bool:
        """La riga e' l'unico membro del padre, con lo stesso importo, ed e' a sua volta il totale verificato dei suoi
        conti («5) Altri ricavi e proventi» nella colonna dei totali, «Altri» con lo stesso importo nei parziali, Fase 5): la
        catena di un solo membro resta un'ipotesi per le somme (R14), ma per il percorso di legge vale come il padre.
        I suoi conti stanno sotto la voce 5) anche se un sottotitolo li separa."""
        padre = self.per_id.get(r.padre)
        if padre is None or not r.totale:
            return False
        if not any(g == (r.id,) for g in padre.figli.values()):
            return False
        return bool({c.valore for c in padre.celle.values()} & {c.valore for c in r.celle.values() if c.valore})

    def _livelli(self, r: Riga) -> tuple[tuple[str, ...], str | None, bool]:
        """(livelli, scadenza, ancorato): `ancorato` dice che la catena porta almeno un enumeratore di legge; un
        padre verificato senza alcun enumerator («Totale», una riga di soli importi) non e' un'autorita'."""
        if r.id in self._memo:
            return self._memo[r.id]
        self._memo[r.id] = ((), None, False)         # contro un ciclo
        if _totale_generale(r):
            # «A) TOTALE STATO PATRIMONIALE - ATTIVO»: la lettera numera il lato, non la voce A di legge; un totale
            # di sezione verificato sotto di lui («C) TOTALE ATTIVO CIRCOLANTE») non deve ereditarla
            return (), None, False
        if r.sezione == "CE" and e_riga_del_risultato(r.etichetta):
            # «21) Utile (perdite) dell'esercizio» e' una differenza: ha fra i membri «Totale proventi e oneri
            # finanziari», ma non e' la voce sopra di loro. Il suo «21» faceva scartare il «17» dei conti degli
            # interessi come un arabo sotto un arabo (1753: oneri finanziari e imposte senza voce di legge)
            return (), None, False
        posizionale = (self.pos[r.id].livelli, self.pos[r.id].scad)
        propri = gettoni_di_legge(r.etichetta, r.codice)
        padre = self.per_id.get(r.padre) if r.padre and (r.padre_verificato or self._eco(r)) else None
        base, scad, ancorato = self._livelli(padre) if padre is not None else ((), None, False)
        romano = _ROMANO_COL_PUNTO.match(r.etichetta) if not propri else None
        if romano and r.totale and ancorato and base and _tipo(base[-1]) == 0 and romano["n"] in _VALORE_ROMANO:
            # «II. Crediti» sotto «C) Attivo circolante», verificato dai suoi conti: il romano col punto e' un livello
            # quando e' un totale subito sotto una voce con lettera («V. ROSSI» fra i conti resta un conto)
            propri = (romano["n"],)
        slots: list[str | None] = [None] * 4
        for g in base if ancorato else ():
            slots[_tipo(g)] = g
        presenti = [i for i, g in enumerate(slots) if g]
        if _arabo_all_indietro(r.sezione, slots[0], propri):
            propri = ()         # un elenco dentro la voce, non un livello
        accettati = bool(propri) and (len(propri) > 1 or not presenti or _tipo(propri[0]) > max(presenti))
        if accettati and ancorato:
            if len(propri) > 1:
                slots = [None] * 4
            for g in propri:
                t = _tipo(g)
                slots[t] = g
                for j in range(t + 1, 4):
                    slots[j] = None
            propria = _scadenza([r.etichetta])
            res = (tuple(g for g in slots if g), propria, True)
        elif accettati:
            res = (*posizionale, True)               # la riga e' una voce di legge e nessun antenato lo e'
        elif ancorato:
            propria = _scadenza([r.etichetta])
            res = (base, propria or scad, True)      # un conto: eredita dall'antenato che ha un enumeratore
        else:
            res = (*posizionale, False)
        self._memo[r.id] = res
        return res

    def posizione(self, r: Riga) -> _Posizione:
        livelli, scad, _ = self._livelli(r)
        return _Posizione(self.pos[r.id].lato_sp, livelli, scad)


def _macro_del_totale(t: Riga, righe: list[Riga], perc: _Percorsi) -> tuple[str | None, bool]:
    """(macro-voce del totale, ambigua sulla scadenza). Dal proprio enumeratore; se il totale non ha un nome di
    legge («Totale crediti»), da quello della voce sopra che ne porta il nome."""
    candidati = [t] if gettoni_di_legge(t.etichetta, t.codice) else []
    titolo = _titolo_del_totale(t, righe[:righe.index(t)])
    if titolo is not None:
        candidati.append(titolo)
    for c in candidati:
        p = perc.posizione(c)
        _, campo = _percorso(t, _Posizione(perc.pos[t.id].lato_sp or p.lato_sp, p.livelli, p.scad))
        if campo:
            macro = tavola.macro_di(campo)
            if macro != campo:
                return None, False       # un dettaglio, non la macro-voce: l'importo non e' della macro
            return macro, macro in ("sp06", "sp07", "sp16", "sp17") and p.scad is None
    return None, False


def ancore(doc: Documento, colonna: int) -> list[Ancora]:
    righe = doc.righe_del_prospetto()
    per_id = {r.id: r for r in righe}
    ordine = {r.id: k for k, r in enumerate(doc.righe)}
    pos = _scorri(righe, doc.contrapposto)
    perc = _Percorsi(righe, pos)
    coppie = getattr(doc.profilo, "coppie", {})
    grezze = _senza_echi(doc, _senza_titoli_ancora(doc, colonna, _foglie_grezze(doc, colonna)))
    costi_negativi = _costi_stampati_negativi(grezze)
    tutte = _costi_col_segno_normale(grezze)
    ids = {f.id for f in tutte}
    per_foglia = {f.id: f for f in tutte}
    out: list[Ancora] = []
    visti: set[tuple[str, Decimal]] = set()

    def aggiungi(chiave: str, importo: Decimal, riga: str, foglie: tuple[str, ...]) -> None:
        if (chiave, importo) not in visti:
            visti.add((chiave, importo))
            out.append(Ancora(chiave, importo, riga, foglie))

    def col(r: Riga) -> int | None:
        return _colonna_della_riga(doc, colonna, r)

    def cella(r: Riga):
        c = col(r)
        return None if c is None else _cella(doc, r, c)

    # macro-voci: solo da un totale chiuso su questa colonna
    for t in righe:
        c = col(t)
        if not t.totale or c is None or cella(t) is None or _e_controllo(t) and not _parole_nome(t):
            continue
        if not (t.figli.get(c) or t.figli.get(coppie.get(c, -1))):
            continue
        if not _chiude_su(doc, t, c, per_id, ordine):
            avviso = (f"«{t.etichetta}» (pagina {t.pagina}): la sua somma sulla colonna {c + 1} contiene una riga di "
                      f"controllo stampata sotto: non e' un'ancora, il suo importo conta come foglia")
            if avviso not in doc.avvisi:
                doc.avvisi.append(avviso)
            continue
        macro, ambigua = _macro_del_totale(t, righe, perc)
        if macro is None:
            continue
        sotto = _sotto(t, per_id, ids, c, coppie)
        macro_foglie = {tavola.macro_di(m) for f in sotto if per_foglia[f].percorso_legale
                        and (m := tavola.campo_di_legge(per_foglia[f].percorso_legale))}
        if ambigua:
            if len(macro_foglie) != 1:
                continue
            macro = next(iter(macro_foglie))
        elif macro_foglie - {macro}:
            continue                    # una foglia sotto il totale si risolve altrove: il totale non e' questa macro
        v = _al_lato(doc, t, c, pos[t.id].lato_sp, _verso_ce(t, macro),
                     _importo(doc, t, colonna, per_id, pos[t.id].lato_sp, _verso_ce(t, macro)))
        if v is not None:
            if costi_negativi and macro in _MACRO_COSTI and macro not in _MACRO_RICAVI:
                v = -v          # come le sue foglie (`_costi_col_segno_normale`)
            aggiungi(macro, v, t.id, sotto)

    # totali generali stampati: il totale chiuso se c'e', altrimenti l'ultima riga che si dichiara tale
    gen = _generali_stampati(doc, colonna, righe)
    for chiave_titolo, rr in _titoli_come_totali(doc, colonna, righe, per_id, gen).items():
        gen[chiave_titolo].extend(rr)
    for chiave, lista in gen.items():
        if not lista:
            continue
        r = ([x for x in lista if x.totale] or lista)[-1]
        lato = "A" if chiave == "attivo" else "P"
        v = _al_lato(doc, r, col(r), lato, None, _importo(doc, r, colonna, per_id, lato, None))
        if v is not None:
            aggiungi(chiave, v, r.id, tuple(f.id for f in tutte if f.lato_sp == lato))

    # risultato d'esercizio: il totale chiuso del conto economico, poi una sua riga, poi quello dello stato
    # patrimoniale (che e' una foglia del passivo); legato alle foglie che lo compongono se e' un totale
    cand = [r for r in righe if cella(r) is not None and r.sezione in ("CE", "SP")
            and e_riga_del_risultato(r.etichetta) and not _totale_generale(r)]
    cand.sort(key=lambda r: (r.sezione != "CE", not r.totale))
    if cand:
        r = cand[0]
        v = _importo(doc, r, colonna, per_id, "P" if r.sezione == "SP" else None,
                     "ricavo" if r.sezione == "CE" else None)
        if v is not None:
            n = _norm(r.etichetta)
            if "perdit" in n and "utile" not in n and v > 0:
                v = -v
            c = col(r)
            aggiungi("utile", v, r.id, _sotto(r, per_id, ids, c, coppie) if r.totale and c is not None else ())
    return out


def _al_lato(doc: Documento, r: Riga, col: int | None, lato_sp: str | None, verso: str | None,
             v: Decimal | None) -> Decimal | None:
    """Il totale stampato in una colonna di saldi fuori profilo (il saldo avere accanto al saldo dare,
    `colonne._saldi_affiancati`) col segno normale del suo lato, come le foglie sotto di lui (`_lato_dal_saldo`):
    senza, il totale del passivo restava negativo e nessuna somma di foglie poteva rifarlo."""
    if v is None or col is None or not any(c.saldo_di == col for c in doc.colonne) or not _e_saldo(doc, r, col):
        return v
    return _lato_dal_saldo(r, lato_sp, verso, v)[2] if (lato_sp or verso) else v


def senza_colonna(doc: Documento, colonna: int) -> tuple[str, ...]:
    """Gli id delle righe con importi che non hanno una colonna equivalente a `colonna` (contrapposte: l'altro lato
    non stampa quella colonna). Non sono foglie ne' ancore: si dichiarano, mai si perdono in silenzio."""
    return tuple(r.id for r in doc.righe_del_prospetto()
                 if r.celle and _colonna_della_riga(doc, colonna, r) is None)
