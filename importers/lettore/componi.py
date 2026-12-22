"""La composizione quadrata (Fase 3, Task 4): dalle foglie classificate a SP e CE che quadrano per costruzione.

Ogni foglia somma una volta sul suo dettaglio o sul secchio «altri» della sua macro-voce; una foglia senza
classe va nel secchio «altri» del suo lato e si dichiara in `senza_classe`; se anche il lato (o il verso, nel CE)
e' ignoto, non entra in nessun lato ma resta in `senza_classe` (mai finita in un secchio). Gli aggregati sono la somma dei
dettagli (`percorsi.completa`), `sp13` e' l'utile del CE. Lo scarto attivo-passivo o utile-`sp13` fino a 1 euro
e' arrotondamento: si chiude sul secchio «altri» del lato che manca e si registra. Oltre 1 euro nulla si muove:
si misura e si dichiara, mai un plug.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from decimal import Decimal

from calculations.ce_result import calculate_ce_result
from importers.import_snello import percorsi
from importers.lettore import tavola
from importers.lettore._ereditati import (FONDO_AMM_HEAD_RE, dettaglio_sp02, dettaglio_sp03,
                                          immobilizzazioni_negative, immobilizzazioni_solo_totale,
                                          netta_fondi_negativi, variazione_fondo_senza_famiglia)
from importers.lettore.classifica import Classe
from importers.import_snello.verifica import soglia as soglia_adozione
from importers.lettore.diagnosi import TOLLERANZA_ARROTONDAMENTO
from importers.lettore.foglie import Ancora, Foglia, e_riga_del_risultato
from importers.rimanenze_ce import e_conto_rimanenze, voce_rimanenze

_ZERO = Decimal(0)
_CENT = Decimal("0.01")


@dataclass
class Composizione:
    bs: dict[str, Decimal]
    ce: dict[str, Decimal]
    scarti: dict[str, Decimal]       # per ancora: stampato - composto
    blocchi: list[str]               # chiavi delle ancore con |scarto| > 1 euro
    chiusure: list[dict] = field(default_factory=list)   # solo <= 1 euro: {"campo", "importo", "motivo"}
    senza_classe: Decimal = _ZERO    # massa (in valore assoluto) delle foglie senza macro, dichiarata
    sbilancio: Decimal = _ZERO       # attivo - passivo dopo la chiusura (0 = quadra)
    sp13_da: str = "assente"         # "ce" | "stampato" | "assente"
    scelte: list[str] = field(default_factory=list)   # scelte dichiarate (es. ce17 senza verso trattato da costo)
    rettifiche: Decimal = _ZERO      # massa delle rettifiche passate dalla colonna opposta: i totali stampati la
                                     # contano, attivo e passivo composti no (entrambi scendono di tanto)
    negative: list = field(default_factory=list)      # [[campo, importo]]: immobilizzazione negativa, tenuta com'e'
    spostati: Decimal = _ZERO        # massa dei saldi negativi passati all'altro lato (D12): attivo e passivo composti
                                     # ne salgono entrambi, i totali stampati no
    solo_totale: list = field(default_factory=list)   # [[aggregato, [dettagli negativi]]]: tenuto solo come totale


def lato_sp(f: Foglia) -> str | None:
    """«A» | «P» | None: decide la colonna (L/R); sulla colonna unica il lato di legge della foglia (F3-7).
    La stessa regola vale per la guardia di costo del percorso."""
    lato = f.lato
    if lato == "U":
        lato = {"A": "L", "P": "R"}.get(f.lato_sp or "", "U")
    return {"L": "A", "R": "P"}.get(lato)


def _bersaglio_ce(f: Foglia, classe: Classe | None) -> tuple[str | None, Decimal]:
    """(codice breve, importo col segno da sommare) per una foglia di CE."""
    importo = f.importo
    natura = None
    if e_conto_rimanenze(f.etichetta):
        natura = voce_rimanenze(f.etichetta, *reversed(f.contesto))
    if natura:
        # ce02/ce03 sono ricavi, ce10 un costo: la rimanenza dal verso opposto toglie
        proprio = "costo" if natura == "ce10" else "ricavo"
        if f.verso_ce and f.verso_ce != proprio:
            importo = -importo
        return natura, importo
    macro = classe.macro if classe else None
    if macro is None:
        if f.verso_ce == "costo":
            return tavola.altri_di("ce06"), importo
        if f.verso_ce == "ricavo":
            return tavola.altri_di("ce04"), importo
        return None, importo
    if macro == "ce17":      # mai sull'aggregato nudo: calculate_ce_result lo ignora se ci sono i dettagli
        return ("ce17a" if f.verso_ce == "ricavo" else "ce17b"), importo
    return (classe.dettaglio or tavola.altri_di(macro)), importo


def importo_sp(f: Foglia) -> Decimal:
    """L'importo che una foglia di SP somma sul suo lato."""
    if f.percorso_legale and percorsi.e_fondo(f.percorso_legale) and f.importo > 0:
        return -f.importo       # un fondo rettifica il cespite: sempre in diminuzione (F3-1)
    return f.importo


def e_risultato(f: Foglia) -> bool:
    """La riga del risultato d'esercizio: nel CE mai una foglia, il risultato e' la cifra di chiusura; nello SP lo e'
    solo se vale il risultato del periodo (`e_questo_risultato`)."""
    return e_riga_del_risultato(f.etichetta)


def risultato_con_segno(f: Foglia) -> Decimal | None:
    """Il risultato che una riga di SP stampa: positivo (utile) nel passivo, negativo (perdita) nell'attivo."""
    lato = lato_sp(f)
    if lato is None:
        return None
    return importo_sp(f) if lato == "P" else -importo_sp(f)


def e_questo_risultato(f: Foglia, risultato: Decimal, soglia: Decimal) -> bool:
    """Una riga del risultato nello SP e' la cifra di chiusura di questo periodo solo se ne ha l'importo (a meno del
    segno, che un «Perdita d'esercizio» stampato positivo nel passivo sbaglia); altrimenti e' il risultato di un
    altro esercizio non ancora destinato, un conto del patrimonio netto (utili/perdite portati a nuovo)."""
    return abs(abs(f.importo) - abs(risultato)) <= soglia


def righe_di_questo_risultato(righe: list[Foglia], risultato: Decimal, soglia: Decimal) -> list[Foglia]:
    """Le righe che sono il risultato di questo periodo. Quelle che ne hanno l'importo a meno dell'arrotondamento lo
    sono tutte: e' la stessa cifra stampata due volte (l'aggregato «A.IX) Utile (perdita)» e il suo dettaglio
    «A.IX.2) Perdita d'esercizio», o il risultato ripetuto in calce). Se nessuna e' esatta, lo e' una sola: la piu'
    vicina entro la soglia, a parita' la prima. La soglia di adozione (una quota dell'attivo) e' larga, e due righe
    diverse - l'utile dell'esercizio e gli utili portati a nuovo, che il modello puo' dire entrambe risultato - ci
    stanno tutte e due: contarle entrambe come risultato perde l'altra e il passivo resta corto della sua massa. Le
    righe escluse sono conti del patrimonio netto."""
    def distanza(f: Foglia) -> Decimal:
        return abs(abs(f.importo) - abs(risultato))
    esatte = [f for f in righe if distanza(f) <= TOLLERANZA_ARROTONDAMENTO]
    if esatte:
        return esatte
    vicina = min((f for f in righe if e_questo_risultato(f, risultato, soglia)), key=distanza, default=None)
    return [] if vicina is None else [vicina]


# Saldi negativi (proprietario, regole D2/D12/D15 del 2026-10-28): un saldo negativo fra le attivita' e' un debito -
# verso banche se e' liquidita', tributario se e' un credito tributario, altrimenti fra gli altri debiti; un debito
# negativo e' un credito (tributario o altro). Non e' il ribaltamento per descrizione (vietato): e' aritmetica, e attivo
# e passivo salgono della stessa massa, quindi il pareggio resta. Un fondo o una rettifica col meno restano dove sono.
# La liquidita' negativa (una banca, una carta di credito) e' un debito verso banche conto per conto (D2, D15); un
# credito o un debito negativo passa solo quando il campo su cui somma esce negativo: una nota di credito da ricevere
# fra i fornitori rettifica una voce che resta positiva, e li' resta nettata; un secchio «altri» negativo invece non
# esiste (Task 11).
_SALDO_NEGATIVO_ATTIVO = {"sp06": "sp16g", "sp07": "sp16g", "sp09": "sp16a"}
_SALDO_NEGATIVO_PASSIVO = {"sp16": "sp06g", "sp17": "sp06g"}
# per natura: tributario contro tributario, un debito verso banche in dare e' liquidita' (revisione Task 11)
_TRIBUTARI = {"sp06e": "sp16e", "sp07e": "sp16e", "sp16e": "sp06e", "sp17e": "sp06e", "sp16a": "sp09", "sp17a": "sp09"}
_CONTO_PER_CONTO = {"sp09"}
_RETTIFICA_NEL_NOME = re.compile(r"\bF(?:ONDO|\.\s*DO|/DO|DO)\b|SVALUT|RETTIFIC|\bAMM(?:\.|TO|ORT)", re.I)


def _candidato_saldo_negativo(f: Foglia, classe: Classe | None) -> str | None:
    """Il campo dell'altro lato su cui andrebbe una foglia di SP a saldo negativo, o None se non e' un candidato."""
    if f.sezione != "SP" or classe is None or classe.macro is None or classe.rettifica or importo_sp(f) >= 0:
        return None
    if (f.percorso_legale and percorsi.e_fondo(f.percorso_legale)) or _RETTIFICA_NEL_NOME.search(f.etichetta):
        return None
    tabella = {"A": _SALDO_NEGATIVO_ATTIVO, "P": _SALDO_NEGATIVO_PASSIVO}.get(lato_sp(f) or "", {})
    if classe.macro not in tabella:
        return None
    return _TRIBUTARI.get(classe.dettaglio or "") or tabella[classe.macro]


def saldi_negativi(foglie: list[Foglia], classi: dict[str, Classe]) -> dict[str, str]:
    """{id: campo dell'altro lato} delle foglie a saldo negativo che passano di lato: la liquidita' conto per conto,
    crediti e debiti solo se il campo su cui sommano esce negativo."""
    somme: dict[str, Decimal] = {}
    for f in foglie:
        c = classi.get(f.id)
        if f.sezione == "SP" and f.importo and c is not None and c.macro and not c.rettifica:
            campo = c.dettaglio or tavola.altri_di(c.macro)
            somme[campo] = somme.get(campo, _ZERO) + importo_sp(f)
    out: dict[str, str] = {}
    for f in foglie:
        c = classi.get(f.id)
        altro = _candidato_saldo_negativo(f, c)
        if altro and (c.macro in _CONTO_PER_CONTO or somme.get(c.dettaglio or tavola.altri_di(c.macro), _ZERO) < 0):
            out[f.id] = altro
    return out


def _bersaglio_sp(f: Foglia, classe: Classe | None, altro_lato: str | None = None) -> tuple[str | None, Decimal]:
    importo = importo_sp(f)
    macro = classe.macro if classe else None
    if altro_lato:
        return altro_lato, -importo
    if macro and classe.rettifica:
        # rettifica della colonna opposta: in diminuzione del bene o del netto, sul dettaglio se noto, altrimenti
        # sull'aggregato (senza dettaglio si netta all'aggregato, come `conti.py`). Il segno e' l'opposto di quello
        # con cui la colonna la conta, cosi' attivo e passivo scendono della stessa massa e il pareggio resta.
        return (classe.dettaglio or macro), -importo
    if macro:
        return (classe.dettaglio or tavola.altri_di(macro)), importo
    lato = lato_sp(f)
    if lato == "A":
        return tavola.altri_di("sp06"), importo
    if lato == "P":
        return tavola.altri_di("sp16"), importo
    return None, importo


def _categoria_cespite(etichetta: str) -> str | None:
    """La famiglia del cespite che un conto nomina, con le stesse regole del percorso C per cespiti e fondi
    (`_sp02_detail_field`/`_sp03_detail_field`): un fondo e il suo bene cadono nella stessa famiglia. La testa
    «F.DO AMM.» di un fondo si toglie prima (la stessa testa che `_canon_fondo_amm` riconosce)."""
    testo = _senza_testa(etichetta)
    return dettaglio_sp02(testo) or dettaglio_sp03(testo)


_PAROLA = re.compile(r"[A-Z0-9]+")
# le parole che dicono «fondo ammortamento (ordinario)» e non nominano il cespite
_PAROLE_DEL_FONDO = {"FONDO", "FONDI", "FDO", "FDI", "AMM", "AMMTO", "AMMORT", "AMMORTAMENTO", "AMMORTAMENTI", "ORD",
                     "ORDINARIO", "ORDINARI", "DEL", "DELLA", "DEI", "DELLE", "PER"}


def _senza_testa(etichetta: str) -> str:
    testo = re.sub(r"^[^A-Z0-9]+", "", etichetta.upper())       # «-F.Amm.» di un elenco a trattini
    return FONDO_AMM_HEAD_RE.sub("", testo, count=1)


def _parole(etichetta: str) -> list[str]:
    """Le parole significative (3 lettere o piu') di un conto, senza la dicitura del fondo e senza i numeri: il codice
    del conto stampato dentro l'etichetta («! 101012 IMPIANTI !», budget_1645) e' diverso fra fondo e cespite, e
    impediva ogni abbinamento per etichetta."""
    return [w for w in _PAROLA.findall(_senza_testa(etichetta))
            if len(w) >= 3 and w not in _PAROLE_DEL_FONDO and not w.isdigit()]


def _nomina(fondo: list[str], cespite: list[str]) -> int:
    """Quante parole del cespite il fondo nomina, se ogni parola del fondo e' l'inizio di una parola del cespite o
    viceversa (abbreviazioni: «LAV. STR. SU BENI DI TERZ» e «LAVORI STRAOR. SU BENI DI TERZI», «UFFICIO» e «UFF»);
    0 se una parola del fondo non c'e'."""
    if not fondo or not cespite:
        return 0
    usate: set[int] = set()
    for w in fondo:
        k = next((k for k, c in enumerate(cespite) if k not in usate and (c.startswith(w) or w.startswith(c))), None)
        if k is None:
            return 0
        usate.add(k)
    return len(usate)


def _campo_del_cespite(c: Classe) -> str:
    """Il campo su cui il cespite somma davvero: il suo dettaglio, o il secchio «altri» della macro. Il fondo va
    li', non sull'aggregato: un cespite nel secchio con il fondo sull'aggregato lascia il secchio lordo."""
    return c.dettaglio or tavola.altri_di(c.macro)


def _abbina_fondi(foglie: list[Foglia], classi: dict[str, Classe]) -> tuple[dict[str, Classe], list[str]]:
    """F3-16: un fondo ammortamento si netta sulla macro (e sul dettaglio) del suo cespite, anche se il modello ha
    nominato un'altra categoria. Prima l'etichetta: il fondo che nomina un solo cespite (ogni sua parola e' l'inizio
    di una parola del cespite) va su quello; poi la famiglia, con le regole del percorso C per cespiti e fondi
    (`_categoria_cespite`). Un fondo entra solo se il cespite (o la famiglia) ha ancora lordo che lo contenga
    (fondo <= cespite, i fondi dal piu' grande). Senza un cespite che lo accolga resta la classe del modello,
    dichiarata. Le classi del chiamante non si mutano: ritorna copie."""
    immob = ("sp02", "sp03")
    cespiti = [f for f in foglie
               if f.sezione == "SP" and (c := classi.get(f.id)) is not None and not c.rettifica and c.macro in immob
               and lato_sp(f) == "A" and importo_sp(f) > 0]
    fondi = [f for f in foglie if f.sezione == "SP" and f.importo and classi.get(f.id) is not None
             and classi[f.id].rettifica and percorsi.e_fondo(classi[f.id].rettifica) and classi[f.id].macro in immob]
    if not fondi:
        return classi, []
    residuo = {f.id: importo_sp(f) for f in cespiti}
    parole = {f.id: _parole(f.etichetta) for f in cespiti}
    famiglia = {f.id: _categoria_cespite(f.etichetta) for f in cespiti}
    nuove = dict(classi)
    scelte: list[str] = []

    def assegna(fondo: Foglia, macro: str, dettaglio: str | None, come: str) -> None:
        nuove[fondo.id] = replace(classi[fondo.id], macro=macro, dettaglio=dettaglio)
        scelte.append(f"fondo abbinato al cespite per {come} ({dettaglio or macro}): {fondo.id}")

    for fondo in sorted(fondi, key=lambda x: (-x.importo, x.id)):
        if fondo.importo < 0:       # un fondo col segno del cespite non si abbina: resta com'e', dichiarato
            scelte.append(f"fondo senza cespite che lo contenga, resta la classe del modello ({classi[fondo.id].macro}): "
                          f"{fondo.id}")
            continue
        # punteggio: parole nominate, poi quanta parte del cespite spiegano («Attrezzature L Gamma» batte
        # «Attrez. Cred Imp+Gamma» per «F.Amm.ord.Attr L Gamma»)
        voti = [((n, n / len(parole[c.id])), c) for c in cespiti
                if (n := _nomina(_parole(fondo.etichetta), parole[c.id])) and residuo[c.id] >= fondo.importo]
        voti.sort(key=lambda x: (-x[0][0], -x[0][1]))
        if voti and (len(voti) == 1 or voti[0][0] > voti[1][0]):
            c = voti[0][1]
            residuo[c.id] -= fondo.importo
            assegna(fondo, classi[c.id].macro, _campo_del_cespite(classi[c.id]), "etichetta")
            continue
        cat = _categoria_cespite(fondo.etichetta)
        if cat is None and cespiti and variazione_fondo_senza_famiglia(fondo.etichetta):
            # una variazione del fondo che non nomina il cespite va sulla categoria di immobilizzazioni con l'importo
            # piu' grande, della stessa colonna (decisione del proprietario 2026-12-22)
            per_categoria: dict[tuple[str, str], Decimal] = {}
            for c in cespiti:
                k = (classi[c.id].macro, _campo_del_cespite(classi[c.id]))
                per_categoria[k] = per_categoria.get(k, _ZERO) + importo_sp(c)
            macro, campo = max(sorted(per_categoria), key=lambda k: per_categoria[k])
            resta = fondo.importo
            for c in sorted((c for c in cespiti if (classi[c.id].macro, _campo_del_cespite(classi[c.id]))
                             == (macro, campo)), key=lambda c: -residuo[c.id]):
                preso = min(resta, residuo[c.id])
                residuo[c.id] -= preso
                resta -= preso
            assegna(fondo, macro, None if campo == macro else campo, "categoria piu' grande")
            continue
        stessi = [c for c in cespiti if cat is not None and famiglia[c.id] == cat]
        if not stessi or sum((residuo[c.id] for c in stessi), _ZERO) < fondo.importo:
            scelte.append(f"fondo senza cespite che lo contenga, resta la classe del modello ({classi[fondo.id].macro}): "
                          f"{fondo.id}")
            continue
        per_macro: dict[str, Decimal] = {}
        for c in stessi:
            per_macro[classi[c.id].macro] = per_macro.get(classi[c.id].macro, _ZERO) + importo_sp(c)
        # la macro del modello, se fra i cespiti della famiglia ce n'e' che contengono il fondo: «SPESE DI COSTITUZIONE
        # E IMPIANTO» (immateriale) cade nella famiglia degli impianti per la parola IMPIANTO, e da piu' grande si
        # prendeva il fondo degli impianti materiali (budget_1645)
        del_modello = classi[fondo.id].macro
        if sum((residuo[c.id] for c in stessi if classi[c.id].macro == del_modello), _ZERO) >= fondo.importo:
            macro = del_modello
            stessi = [c for c in stessi if classi[c.id].macro == del_modello]
        else:
            macro = max(sorted(per_macro), key=lambda m: per_macro[m])
        # i cespiti della famiglia possono stare su piu' dettagli (il modello mette «Impianti telefonici» negli
        # impianti, la famiglia li dice altri beni): il fondo va sul dettaglio che la sua famiglia nomina, se i suoi
        # cespiti lo contengono. Senza, il fondo restava sull'aggregato e il dettaglio lordo: gerarchia incoerente
        # su un foglio che quadra
        nominato = [c for c in stessi if classi[c.id].macro == macro and cat is not None
                    and _campo_del_cespite(classi[c.id]) == cat.split("_")[0]]
        if nominato and len({_campo_del_cespite(classi[c.id]) for c in stessi if classi[c.id].macro == macro}) > 1 \
                and sum((residuo[c.id] for c in nominato), _ZERO) >= fondo.importo:
            stessi = nominato
        dettagli = {_campo_del_cespite(classi[c.id]) for c in stessi if classi[c.id].macro == macro}
        resta = fondo.importo
        for c in sorted(stessi, key=lambda c: -residuo[c.id]):
            preso = min(resta, residuo[c.id])
            residuo[c.id] -= preso
            resta -= preso
        assegna(fondo, macro, dettagli.pop() if len(dettagli) == 1 else None, "famiglia")
    return nuove, scelte


def _somma(importi: dict[str, Decimal]) -> tuple[dict, dict, list]:
    """bs, ce e le immobilizzazioni negative: un fondo piu' fine del lordo dentro un aggregato positivo lascia il
    solo totale, un'immobilizzazione negativa nel suo insieme resta com'e' e si dichiara (decisioni del
    proprietario 2026-12-22) - le regole dell'importatore (`conti.py`), mai una seconda."""
    bs, ce = percorsi.completa(netta_fondi_negativi(importi))
    return bs, ce, immobilizzazioni_negative(bs)


def _totali(bs: dict[str, Decimal]) -> tuple[Decimal, Decimal]:
    att = sum((bs.get(percorsi.NOMI[m], _ZERO) for m in tavola.MACRO_ATTIVO), _ZERO)
    pas = sum((bs.get(percorsi.NOMI[m], _ZERO) for m in tavola.MACRO_PASSIVO), _ZERO)
    return att, pas


def _utile(ce: dict[str, Decimal]) -> Decimal:
    return calculate_ce_result(ce).net_profit.quantize(_CENT)


def _aggiungi(importi: dict[str, Decimal], campo: str, valore: Decimal) -> None:
    importi[campo] = importi.get(campo, _ZERO) + valore


def _ancora_della_macro_per_ultima(ancore: list[Ancora]) -> list[Ancora]:
    """Lo scarto e' per chiave e l'ultima ancora della chiave vince. Con piu' totali stampati della stessa macro
    (budget_1764: «1.C.4 Disponibilita' liquide» e le sue «1.C.4.1 Depositi», «1.C.4.3 Cassa», tutte sp09) la cassa da
    sola faceva da controllo di tutte le liquidita'. Il totale che contiene gli altri va per ultimo, ed e' lui il
    controllo della macro, solo se la prova e' aritmetica: le sue sotto-voci dirette si dividono le sue foglie senza
    sovrapporsi e sommano al suo importo entro 1 euro (per esempio 1.600 = 1.200 + 400). Altrimenti l'ordine resta quello
    stampato: due totali della stessa macro col segno opposto (oneri finanziari, imposte) non sono padre e figlio."""
    per_chiave: dict[str, list[Ancora]] = {}
    for a in ancore:
        per_chiave.setdefault(a.chiave, []).append(a)
    ultime: list[Ancora] = []
    for lista in per_chiave.values():
        if len(lista) < 2:
            continue
        padre = max(lista, key=lambda a: len(a.foglie))
        altre = [a for a in lista if a is not padre]
        # le sotto-voci dirette: quelle non contenute in un'altra sotto-voce
        figli = [a for a in altre if not any(b is not a and set(a.foglie) < set(b.foglie) for b in altre)]
        foglie_figli = [f for a in figli for f in a.foglie]
        if (padre.foglie and len(foglie_figli) == len(set(foglie_figli)) and set(foglie_figli) == set(padre.foglie)
                and all(set(a.foglie) <= set(padre.foglie) for a in altre)
                and abs(sum((a.importo for a in figli), Decimal(0)) - padre.importo) <= Decimal(1)):
            ultime.append(padre)    # la prova e' aritmetica: le sotto-voci si dividono le sue foglie e sommano a lui
    return [a for a in ancore if not any(a is u for u in ultime)] + ultime


# Le righe con cui uno schema stampato all'euro chiude i propri arrotondamenti: la riserva da arrotondamento all'unita'
# di euro (art. 2423 c.c.), stampata intera fra le altre riserve e senza un conto, e la «differenza di arrotondamento
# all'EURO» del conto economico. «Arrotondamenti attivi» e' invece un conto vero.
_ARROTONDAMENTO_ALL_EURO = re.compile(r"arrotondament\w*\b.*\b(?:euro|unit)", re.I)
_ALTRE_RISERVE = re.compile(r"\baltre riserve\b", re.I)
_MASSIMO_ARROTONDAMENTO = Decimal(10)      # il tetto dei totali stampati all'unita' (totali.py, `_TOL_ALTRE_RISERVE`)


def _dell_arrotondamento(f: Foglia) -> bool:
    if not f.importo or abs(f.importo) > _MASSIMO_ARROTONDAMENTO or f.importo != f.importo.to_integral_value():
        return False
    return bool(_ARROTONDAMENTO_ALL_EURO.search(f.etichetta)
                or (f.sezione == "SP" and not f.codice and _ALTRE_RISERVE.search(f.etichetta)))


def _senza_arrotondamenti(foglie: list[Foglia], classi: dict[str, Classe],
                          ancore: list[Ancora]) -> tuple[list[Foglia], list[str]] | None:
    """Lo schema stampa le voci all'euro sopra i conti al centesimo. I conti quadrano fra loro al centesimo; le voci no,
    e lo schema chiude lo scarto con righe sue (`_dell_arrotondamento`) o con un risultato arrotondato: composte
    insieme ai conti lasciano uno sbilancio di pochi euro che il documento non ha. Se i conti, tolte quelle righe,
    danno attivo = passivo + utile del CE al centesimo, valgono i conti: (foglie senza quelle righe, dichiarazioni).
    None se il risultato stampato non e' intero o dista piu' dell'arrotondamento, se nello stato patrimoniale c'e' una
    riga del risultato che non e' quello del periodo, o se la prova non torna: allora decide `componi`, come sempre."""
    stampato = next((a.importo for a in ancore if a.chiave == "utile"), None)
    if stampato is None or stampato != stampato.to_integral_value():
        return None
    if not any(f.sezione == "CE" and f.importo for f in foglie):
        return None
    tolte = [f for f in foglie if _dell_arrotondamento(f)]
    for via in ([], tolte) if tolte else ([],):
        fuori = {f.id for f in via}
        conti = [f for f in foglie if f.id not in fuori]
        prova = _componi(conti, classi, [], chiusura=False)
        if prova.sbilancio or prova.sp13_da != "ce" or prova.senza_classe:
            continue
        utile = prova.bs.get("sp13_utile_perdita", _ZERO)
        if abs(utile - stampato) > TOLLERANZA_ARROTONDAMENTO or utile == utile.to_integral_value():
            continue
        return conti, [f"arrotondamento all'euro dello schema, i conti quadrano al centesimo senza: {f.id}"
                       for f in via]
    return None


def componi(foglie: list[Foglia], classi: dict[str, Classe], ancore: list[Ancora]) -> Composizione:
    al_centesimo = _senza_arrotondamenti(foglie, classi, ancore)
    if al_centesimo is None:
        return _componi(foglie, classi, ancore)
    conti, dichiarate = al_centesimo
    comp = _componi(conti, classi, ancore, chiusura=False)
    comp.scelte += dichiarate
    return comp


def _componi(foglie: list[Foglia], classi: dict[str, Classe], ancore: list[Ancora], *,
             chiusura: bool = True) -> Composizione:
    """`chiusura=False`: nessuna chiusura d'arrotondamento, il risultato e' quello dei conti al centesimo."""
    importi: dict[str, Decimal] = {}
    senza_classe = _ZERO
    scelte: list[str] = []
    righe_risultato: list[Foglia] = []
    classi, scelte_fondi = _abbina_fondi(foglie, classi)
    scelte += scelte_fondi
    spostabili = saldi_negativi(foglie, classi)
    rettifiche = _ZERO
    rettificate: dict[str, Decimal] = {}      # id -> importo con cui la sua colonna (e il suo totale) la conta
    rettifiche_in: dict[str, Decimal] = {}    # macro -> massa portata dalle rettifiche (col loro segno)
    spostate: dict[str, Decimal] = {}         # id -> importo (negativo) dei saldi passati all'altro lato
    spostate_in: dict[str, Decimal] = {}      # macro di arrivo -> massa (positiva) che vi e' arrivata
    for f in foglie:
        if not f.importo:
            continue
        if e_risultato(f):
            if f.sezione == "SP":
                righe_risultato.append(f)   # si decide dopo, contro il risultato del periodo
            continue            # nel CE la riga del risultato non e' mai una foglia
        classe = classi.get(f.id)
        if classe is not None and classe.macro == "sp13" and f.sezione == "SP":
            # il modello lo dice risultato: lo e' solo se ne vale l'importo, altrimenti e' un conto del netto (sp12g),
            # come la riga del risultato di un altro esercizio - mai una massa persa che sbilancia il foglio
            righe_risultato.append(f)
            continue
        if classe is not None and classe.macro in ("sp13", "ce21"):
            continue            # il risultato e' la cifra di chiusura, mai una foglia
        if (f.sezione == "CE" and classe is not None and classe.macro == "ce17"
                and f.verso_ce not in ("ricavo", "costo")):
            scelte.append(f"ce17 senza verso trattata da costo (ce17b): {f.id}")
        if f.sezione == "CE":
            campo, valore = _bersaglio_ce(f, classe)
        else:
            campo, valore = _bersaglio_sp(f, classe, spostabili.get(f.id))
        if classe is None or classe.macro is None:
            senza_classe += abs(f.importo)
        elif f.sezione != "CE" and f.id in spostabili:
            spostate[f.id] = importo_sp(f)
            spostate_in[tavola.macro_di(campo)] = spostate_in.get(tavola.macro_di(campo), _ZERO) - importo_sp(f)
            scelte.append(f"saldo negativo sull'altro lato ({campo}): {f.id}")
        elif f.sezione != "CE" and classe.rettifica:
            rettifiche += importo_sp(f)
            rettificate[f.id] = importo_sp(f)
            rettifiche_in[classe.macro] = rettifiche_in.get(classe.macro, _ZERO) - importo_sp(f)
        if campo is None:
            continue            # lato ignoto: dichiarata ma non sommata ne' di qua ne' di la'
        _aggiungi(importi, campo, valore)

    chiusure: list[dict] = []
    soglia = TOLLERANZA_ARROTONDAMENTO

    def chiudi(campo: str, importo: Decimal) -> None:
        _aggiungi(importi, campo, importo)
        chiusure.append({"campo": campo, "importo": importo, "motivo": "arrotondamento"})

    bs, ce, negative = _somma(importi)
    ha_ce = any(f.sezione == "CE" and f.importo for f in foglie)
    # utile stampato contro utile del CE: chiude sul secchio del lato che manca
    stampato = next((a.importo for a in ancore if a.chiave == "utile"), None)
    if stampato is not None and ha_ce and chiusura:
        d = stampato - _utile(ce)
        if _ZERO < abs(d) <= soglia:
            # utile stampato piu' alto: mancano ricavi; piu' basso: mancano costi
            chiudi(tavola.altri_di("ce04") if d > 0 else tavola.altri_di("ce06"), abs(d))
            bs, ce, negative = _somma(importi)

    if ha_ce:
        importi["sp13"] = _utile(ce)
        sp13_da = "ce"
    elif stampato is not None:   # solo SP: il risultato stampato e' una cifra letta, non inventata
        importi["sp13"] = stampato
        sp13_da = "stampato"
    else:
        sp13_da = "assente"
    bs, ce, negative = _somma(importi)
    if "sp13" in importi and righe_risultato:
        s_ris = soglia_adozione(_totali(bs)[0])
        del_periodo = righe_di_questo_risultato(righe_risultato, importi["sp13"], s_ris)
        for f in righe_risultato:
            segno = risultato_con_segno(f)
            if segno is None or any(f is r for r in del_periodo):
                continue
            _aggiungi(importi, "sp12g", segno)
            scelte.append(f"risultato di un altro esercizio negli utili portati a nuovo (sp12g): {f.id}")
        bs, ce, negative = _somma(importi)

    att, pas = _totali(bs)
    gap = att - pas
    if chiusura and _ZERO < abs(gap) <= soglia:
        if gap > 0:
            chiudi(tavola.altri_di("sp16"), gap)      # manca passivo
        else:
            chiudi(tavola.altri_di("sp06"), -gap)     # manca attivo
        bs, ce, negative = _somma(importi)
        att, pas = _totali(bs)

    spostati = -sum(spostate.values(), _ZERO)     # positivo: attivo e passivo composti ne salgono entrambi
    scarti: dict[str, Decimal] = {}
    for a in _ancora_della_macro_per_ultima(ancore):
        if a.chiave == "attivo":
            composto = att + rettifiche - spostati   # il totale stampato e' lordo delle rettifiche e conta i
        elif a.chiave == "passivo":                  # saldi negativi sul loro lato
            composto = pas + rettifiche - spostati
        elif a.chiave == "utile":
            # senza CE l'utile stampato e' la cifra di sp13 (letta, non da rifare dal CE): nessun falso blocco
            composto = _utile(ce) if sp13_da == "ce" else importi.get("sp13", _ZERO)
        else:
            pieno = percorsi.NOMI.get(a.chiave)
            composto = (bs if a.chiave.startswith("sp") else ce).get(pieno, _ZERO) if pieno else _ZERO
            # una macro stampata conta le rettifiche sotto di lei, non quelle portate dall'altra colonna
            composto += (sum((rettificate[i] for i in a.foglie if i in rettificate), _ZERO)
                         - rettifiche_in.get(a.chiave, _ZERO)
                         + sum((spostate[i] for i in a.foglie if i in spostate), _ZERO)
                         - spostate_in.get(a.chiave, _ZERO))
        scarti[a.chiave] = a.importo - composto
    blocchi = [k for k, s in scarti.items() if abs(s) > soglia]
    if abs(att - pas) > soglia:
        blocchi.append("pareggio")
    return Composizione(bs, ce, scarti, blocchi, chiusure, senza_classe, att - pas, sp13_da, scelte,
                        rettifiche, negative, spostati, immobilizzazioni_solo_totale(importi))
