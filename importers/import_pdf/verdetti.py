"""Verdetti sull'import: rifiuti, avvisi, classificazione dello sbilancio, stato di validazione, anno precedente.

Spostato da importers/pdf_importer.py senza cambiare il codice; quel modulo resta
la facciata da cui importare (vedi il suo docstring)."""

import json
import logging
import re
from decimal import Decimal
from typing import Any, Dict, NamedTuple, Optional
from importers.import_pdf.riassunti import (
    _euro_it, _is_aggregated_summary, _summary_internal_contradiction,
)

# il nome di prima: i filtri e i test sui log non cambiano
logger = logging.getLogger("importers.pdf_importer")


def _validation_report_payload(q, reliability=None) -> Dict[str, Any]:
    """JSON-safe persisted form of the immutable accounting validation."""
    payload = {
        "arithmetic_balanced": abs(q.sbilancio) <= Decimal("0.01"),
        "income_result_consistent": q.utile_match,
        "hierarchy_consistent": q.hierarchy_consistent,
        "semantic_valid": q.semantic_valid,
        "masked": q.masked,
        "is_empty": q.is_empty,
        "totale_attivo": str(q.totale_attivo),
        "totale_passivo": str(q.totale_passivo),
        "sbilancio": str(q.sbilancio),
        "utile_ce": None if q.utile_ce is None else str(q.utile_ce),
        "sp13": str(q.sp13),
        "plug_residual": str(q.plug_residual),
        "hierarchy_differences": {
            key: str(value) for key, value in q.hierarchy_differences.items()
        },
        "warnings": list(q.warnings),
    }
    if reliability is not None:
        payload["critical_accounts"] = reliability.to_dict()
    return payload

def _avviso_risultato_ricostruito(importo) -> str:
    return (
        "RISULTATO ESERCIZIO PRECEDENTE RICOSTRUITO DAI TOTALI: il documento stampa la "
        "didascalia del risultato dell'esercizio precedente ma l'importo non e' leggibile; "
        f"€{_euro_it(Decimal(str(importo)))} e' stato ricostruito come differenza dei totali "
        "dello Stato Patrimoniale meno l'utile del Conto Economico (verificato dai suoi "
        "totali) e messo negli utili portati a nuovo. Verificarlo in Rettifiche.")

def _avvisi_fondi_snello(diag: dict) -> list[str]:
    """Gli avvisi sui fondi che l'importatore ha dichiarato nel suo diag."""
    avvisi = []
    gia_nettati = diag.get('fondi_gia_nettati')
    if gia_nettati:
        # la voce stampava gia' il netto: il fondo letto a parte non si sottrae una seconda volta
        avvisi.append(
            'FONDO GIA\' NETTATO: la voce stampa gia\' il valore al netto del fondo, che non e\' '
            'stato sottratto una seconda volta ('
            + ', '.join(f'{q[:-2]} {v}' for q, v in gia_nettati) + ').')
    non_dettagliato = diag.get('valore_produzione_non_dettagliato')
    if non_dettagliato:
        # decisione del proprietario 2026-11-19: la voce A senza dettaglio va nei ricavi delle vendite
        avvisi.append(
            'VALORE DELLA PRODUZIONE NON DETTAGLIATO: il documento stampa solo il totale di A) '
            '(' + ', '.join(non_dettagliato) + '), messo per intero nei ricavi delle vendite (ce01). '
            'Se comprende variazioni delle rimanenze, incrementi o altri ricavi, ripartirlo in Rettifiche.')
    solo_totale = diag.get('immobilizzazioni_solo_totale')
    if solo_totale:
        # SUP-18 (#68), decisione del proprietario 2026-12-21: un dettaglio negativo -> solo il totale
        avvisi.append(
            'IMMOBILIZZAZIONI SENZA DETTAGLIO: il documento stampa una sotto-voce negativa (il fondo '
            'ammortamento supera il costo: ' + ', '.join(', '.join(neg) for _, neg in solo_totale)
            + '), che non e\' una voce valida. Si e\' salvato solo il totale di '
            + ', '.join(agg for agg, _ in solo_totale)
            + ', che resta quello stampato; ripartirlo in Rettifiche se serve il dettaglio.')
    sospetti = diag.get('conti_sospetti')
    if sospetti:
        # un fondo ammortamento letto come riserva lascia tornare ogni totale (lettore/sospetti.py): si nomina
        avvisi.append(
            'CONTI DA CONTROLLARE NEL PASSIVO: '
            + '; '.join(f"«{s['conto']}» €{_euro_it(Decimal(s['importo']))} è finito {_dove_sta(s['campo'])}, ma {s['motivo']}"
                        for s in sospetti[:8])
            + (f'; e altri {len(sospetti) - 8}' if len(sospetti) > 8 else '')
            + '. I totali tornano lo stesso: se è un fondo, attivo e passivo sono gonfiati del suo importo. '
              'Riclassificarlo in Rettifiche.')
    # SUP-18 (#68): le rimanenze contro il «Totale Rimanenze» stampato (import_snello.rimanenze_stampate)
    _anni = {'corrente': 'esercizio', 'precedente': 'esercizio precedente'}
    for anno, esito in (diag.get('rimanenze_stampate') or {}).items():
        stato = (esito or {}).get('stato')
        if stato == 'riportate_da_sp08':
            avvisi.append(
                f'RIMANENZE RIPORTATE IN C.I ({_anni.get(anno, anno)}): la lettura aveva messo '
                f'{esito["spostato"]} € fra le attivita\' finanziarie che non costituiscono immobilizzazioni '
                f'(C.III), oltre quanto il documento stampa in quella voce. Riportati nelle voci delle rimanenze stampate, che '
                f'sommano al «Totale Rimanenze» di {esito["totale_stampato"]} € - verificare in Rettifiche.')
        elif stato == 'incoerente':
            avvisi.append(
                f'RIMANENZE DA VERIFICARE ({_anni.get(anno, anno)}): le rimanenze lette ({esito["letto"]} €) '
                f'non tornano con il «Totale Rimanenze» stampato ({esito["totale_stampato"]} €). Nessun importo '
                f'e\' stato spostato - controllare C.I e C.III in Rettifiche.')
    return avvisi


def _dove_sta(campo: str) -> str:
    return 'fra i fondi per rischi e oneri' if campo.startswith('sp14') else 'nel patrimonio netto'


# Le immobilizzazioni che un documento puo' stampare negative, con la causa abituale (decisioni del proprietario
# 2026-12-22): in B.I/B.II il fondo ammortamento oltre il costo, in B.III un saldo avere.
_IMMOBILIZZAZIONI_NEGATIVE = (
    ('sp02_immob_immateriali', 'immobilizzazioni immateriali (B.I)', 'il fondo ammortamento supera il costo'),
    ('sp03_immob_materiali', 'immobilizzazioni materiali (B.II)', 'il fondo ammortamento supera il costo'),
    ('sp04_immob_finanziarie', 'immobilizzazioni finanziarie (B.III)',
     'un deposito o un credito immobilizzato a saldo avere'),
)


def avvisi_immobilizzazioni_negative(bs: dict | None, prior_bs: dict | None = None) -> list[str]:
    """Un'immobilizzazione negativa si importa com'e' stampata, mai azzerata (decisioni del proprietario
    2026-12-22: B.III negativa e immobilizzazioni nette negative), e l'utente lo legge con l'importo. Si guarda il
    foglio che si salva, quindi vale per ogni lettore: l'aggregato negativo, e un dettaglio negativo dentro un
    aggregato che non lo e'."""
    from importers.iv_cee_hierarchy import detail_fields

    def _d(v):
        try:
            return Decimal(str(v))
        except Exception:
            return None

    avvisi = []
    for anno, foglio in (('esercizio', bs), ('esercizio precedente', prior_bs)):
        if not foglio:
            continue
        voci = []
        for campo, nome, causa in _IMMOBILIZZAZIONI_NEGATIVE:
            totale = _d(foglio.get(campo))
            if totale is not None and totale < 0:
                voci.append(f'{nome} €{_euro_it(totale)} ({causa})')
                continue
            for dettaglio in detail_fields(campo):
                v = _d(foglio.get(dettaglio))
                if v is not None and v < 0:
                    voci.append(f'{dettaglio} €{_euro_it(v)} dentro le {nome} ({causa})')
        if voci:
            avvisi.append(
                f'IMMOBILIZZAZIONI NEGATIVE ({anno}): il documento stampa ' + '; '.join(voci)
                + '. Importate come sono stampate, senza azzerarle: vanno corrette in Rettifiche prima del '
                'previsionale, riclassificando la voce (un debito, o un fondo attribuito al cespite sbagliato). '
                'Il previsionale non gestisce immobilizzazioni negative.')
    return avvisi


_NOMI_TAPPO = {'sp16g_altri_debiti_breve': 'altri debiti entro 12 mesi (sp16g)',
               'sp06g_crediti_altri_breve': 'altri crediti entro 12 mesi (sp06g)',
               'ce06_servizi': 'costi per servizi (ce06)'}


def _avvisi_tappo_snello(report: dict) -> list[str]:
    """Un tappo (scarto entro la soglia, chiuso su un campo di ripiego) si dice sempre all'utente: lo stato
    «da rivedere» che ne segue non deve restare senza motivo."""
    # Ogni tappo applicato porta campo e importo (``verifica.tappa``), anche sull'anno precedente quando
    # l'anno corrente e' «ok»: si guarda il tappo, non l'esito dell'anno corrente.
    _anni = {'corrente': 'esercizio', 'precedente': 'esercizio precedente'}
    avvisi = []
    for anno, t in ((report.get('tappo') or {}).items()):
        if not isinstance(t, dict):
            continue
        parti = []
        if t.get('campo') and t.get('importo'):
            parti.append(f"{_euro_it(Decimal(str(t['importo'])))} € su {_NOMI_TAPPO.get(t['campo'], t['campo'])} "
                         "per pareggiare attivo e passivo")
        if isinstance(t.get('ce'), dict) and t['ce'].get('importo'):
            parti.append(f"{_euro_it(Decimal(str(t['ce']['importo'])))} € su "
                         f"{_NOMI_TAPPO.get(t['ce'].get('campo'), t['ce'].get('campo'))} "
                         "per allineare l'utile del conto economico a quello dello stato patrimoniale")
        if parti:
            avvisi.append(
                f"PICCOLA DIFFERENZA CHIUSA ({_anni.get(anno, anno)}): la lettura non quadrava di pochi euro "
                "(arrotondamenti del documento o righe non lette) e la differenza e' stata messa: "
                + '; '.join(parti) + ". Verificare in Rettifiche e spostarla sulla voce giusta.")
    return avvisi

# Decisione del proprietario (2026-11-19): uno sbilancio oltre meta' del totale attivo non e' un bilancio da
# rettificare, e' una lettura non riuscita («non ha senso importare con sbilanci cosi' elevati»).
_SBILANCIO_MASSIMO_QUOTA = Decimal("0.5")

# Un totale attivo stampato sotto un quarto del lato piu' grande letto non fa da base: e' un totale letto male
# (budget_1753, prima della correzione dei sotto-totali: 11,36 € contro milioni).
_QUOTA_MINIMA_TOTALE_STAMPATO = Decimal("0.25")

# Lo stesso scarto di `_declared_totals_contradiction`: sotto, i totali stampati coincidono (arrotondamenti all'euro).
_TOLLERANZA_DOCUMENTO = Decimal("2")


def _contraddizione_del_documento(file_path: str, attivo_letto, passivo_letto) -> dict | None:
    """Lo sbilancio che il documento stampa da solo, letto dai suoi totali stampati (``_declared_control_totals``,
    sul testo: mai un importo del modello), quando spiega lo sbilancio letto. Decisione del proprietario 2026-12-22
    (n. 3): un documento che si contraddice da solo si importa com'e', con l'avviso che cita le cifre stampate,
    anche oltre la meta' del totale attivo (la ditta individuale che non stampa il patrimonio netto).

    Il passivo stampato puo' comprendere il risultato (schema di legge) o lasciarlo fuori, stampato accanto al
    pareggio (situazione contabile): lo sbilancio del documento e' attivo - passivo, o attivo - passivo - risultato,
    col risultato stampato (utile, perdita, ricavi - costi). Se una di queste convenzioni quadra (entro 2 euro) il
    documento non si contraddice: None. Altrimenti vale la convenzione piu' vicina allo sbilancio letto, e solo se lo
    riduce (stesso verso, meno di due volte tanto): uno sbilancio del documento che non spiega quello letto e' un altro
    discorso, e la lettura resta quello che e'. ``residuo`` e' la parte dello sbilancio letto che il documento non
    spiega: e' lei, non lo sbilancio intero, a dire se la lettura e' fallita."""
    try:
        from importers.pdf_extractor_llm import _declared_control_totals
        t = _declared_control_totals(file_path)
    except Exception:
        return None
    a, p = t.get("attivo"), t.get("passivo")
    if a is None or p is None:
        return None
    a, p = Decimal(a), Decimal(p)
    risultati: list = [None]                    # None: il passivo stampato comprende gia' il risultato
    if t.get("utile") is not None:
        risultati.append(Decimal(t["utile"]))
    if t.get("perdita") is not None:
        risultati.append(-Decimal(t["perdita"]))
    if t.get("costi") is not None and t.get("ricavi") is not None:
        risultati.append(Decimal(t["ricavi"]) - Decimal(t["costi"]))
    candidati = [(r, a - p - (r or Decimal(0))) for r in dict.fromkeys(risultati)]
    if any(abs(d) <= _TOLLERANZA_DOCUMENTO for _, d in candidati):
        return None
    letto = Decimal(attivo_letto or 0) - Decimal(passivo_letto or 0)
    risultato, differenza = min(candidati, key=lambda c: abs(letto - c[1]))
    residuo = letto - differenza
    if abs(residuo) >= abs(letto):
        return None
    return {"attivo": a, "passivo": p, "risultato": risultato, "differenza": differenza, "residuo": residuo}


def _avviso_documento_contraddittorio(c: dict) -> str:
    """L'avviso coi numeri che il documento stampa (decisione del proprietario 2026-12-22, n. 3)."""
    r = c["risultato"]
    fuori = ("" if r is None else
             f", con {'una perdita' if r < 0 else 'un utile'} d'esercizio di €{_euro_it(abs(r))} "
             f"{'stampata' if r < 0 else 'stampato'} fuori dal passivo")
    resto = ("" if abs(c["residuo"]) <= _TOLLERANZA_DOCUMENTO else
             f" Restano €{_euro_it(abs(c['residuo']))} di sbilancio che il documento non spiega: verificarli.")
    return (f"{_INIZIO_DOCUMENTO_CONTRADDITTORIO} (bilancio squadrato di partenza): stampa un "
            f"totale attivo di €{_euro_it(c['attivo'])} e un totale passivo di €{_euro_it(c['passivo'])}{fuori}, "
            f"una differenza di €{_euro_it(abs(c['differenza']))} che lo stato patrimoniale letto riproduce (spesso e' "
            f"il patrimonio netto che il documento non stampa, come in una ditta individuale).{resto} Il bilancio e' "
            "stato importato cosi' com'e', anche quando lo sbilancio supera la meta' del totale attivo: correggilo in "
            "Rettifiche oppure carica una versione quadrata del bilancio.")


def _rifiuta_lettura_non_riuscita(file_path: str, qd, income_data=None, *, testo_affidabile: bool = True,
                                   contraddizione_dichiarata: bool = False) -> str | None:
    """Uno sbilancio oltre la meta' del totale attivo stampato (o, senza un totale stampato credibile, del lato piu'
    grande letto) e' una lettura fallita: manca meta' del bilancio o piu', e Rettifiche non e' lo strumento per
    ricostruirlo (budget_1786: 105 milioni di sbilancio su un attivo di circa 9). Si rifiuta col motivo, invece di
    salvare numeri senza senso. Uno sbilancio piu' piccolo resta importato con l'avviso, come sempre.
    Lo sbilancio si misura sui totali col loro segno: un passivo letto negativo (il meno stampato davanti alle
    passivita' e preso per un saldo) e' una lettura sbagliata, e togliergli il segno ne nasconderebbe lo sbilancio
    vero - un attivo di 100 e un passivo di -60 non quadrano di 40 ma di 160.

    Eccezione (proprietario, 2026-11-23): se il documento stampa un totale dei costi della produzione piu' alto
    delle voci lette e quella differenza riporta lo sbilancio sotto la soglia, non si rifiuta: restituisce l'avviso
    da mostrare all'utente (None quando non c'e' nulla da dire).

    Decisione del proprietario 2026-12-22 (n. 3): lo sbilancio che il documento stampa da solo
    (``_contraddizione_del_documento``, dal testo; mai con ``testo_affidabile`` falso: scansione, OCR, testo
    corrotto) non conta per il rifiuto. Si misura solo il resto, con la stessa soglia: un documento che si
    contraddice si importa con l'avviso che cita le cifre stampate, una lettura fallita resta un rifiuto. L'avviso
    si restituisce anche sotto la soglia, salvo che il chiamante l'abbia gia' dichiarato
    (``contraddizione_dichiarata``: totali stampati diversi, o la contraddizione dell'importatore)."""
    att, pas = Decimal(qd.totale_attivo or 0), Decimal(qd.totale_passivo or 0)
    sbilancio = abs(att - pas)
    letto = max(abs(att), abs(pas))
    base = letto
    try:
        from importers.import_snello.verifica import totali_stampati
        stampato = totali_stampati(file_path).get("totale_attivo")
        if stampato is not None and Decimal(stampato) >= _QUOTA_MINIMA_TOTALE_STAMPATO * letto:
            base = Decimal(stampato)
    except Exception:
        pass
    nascosti = _costi_produzione_non_mostrati(file_path, income_data) if income_data else None
    avviso = None
    # l'avviso solo se quei costi spiegano lo sbilancio (aggiungerli lo riduce), mai su un divario estraneo
    if nascosti is not None and abs(att - pas + nascosti[2]) < sbilancio:
        stampato, letto, differenza = nascosti
        avviso = ("COSTI DELLA PRODUZIONE NON DETTAGLIATI: il documento stampa un totale dei costi della produzione "
                  f"(B) di €{_euro_it(stampato)}, ma le voci lette sommano €{_euro_it(letto)}: "
                  f"€{_euro_it(differenza)} di costi non hanno una riga nel documento (o non sono stati letti) e "
                  "lo sbilancio ne deriva. Inserire quei costi nelle loro voci in Rettifiche.")
    documento = _contraddizione_del_documento(file_path, att, pas) if testo_affidabile and sbilancio else None
    avviso_documento = (_avviso_documento_contraddittorio(documento)
                        if documento is not None and not contraddizione_dichiarata else None)
    if base <= 0 or sbilancio <= _SBILANCIO_MASSIMO_QUOTA * base:
        return avviso or avviso_documento
    if avviso is not None and abs(att - pas + nascosti[2]) <= _SBILANCIO_MASSIMO_QUOTA * base:
        # Decisione del proprietario (2026-11-23, «per ora importiamo con eccezione»): lo sbilancio e' spiegato
        # da costi che il documento mette nel totale di B senza stamparne le righe (budget_1790). Si importa con
        # lo sbilancio dichiarato e l'avviso coi numeri stampati, mai un tappo: la ripartizione e' dell'utente.
        return avviso
    if documento is not None and abs(documento["residuo"]) <= _SBILANCIO_MASSIMO_QUOTA * base:
        # Decisione del proprietario (2026-12-22, n. 3): lo sbilancio e' quello che il documento stampa da solo
        # (il patrimonio netto che una ditta individuale non stampa); il resto sta sotto la soglia. Si importa com'e'.
        return avviso_documento
    negativo = _totale_attivo_stampato_negativo(file_path)
    if negativo is not None:
        # budget_1810: una colonna senza saldi (conti azzerati, restano solo i fondi) stampa un totale attivo
        # negativo. Il rifiuto e' lo stesso; il motivo dice che cosa c'e' nel documento, non uno sbilancio.
        raise PDFImportError(
            "Documento non importabile: il totale attivo stampato e' negativo "
            f"(€-{_euro_it(negativo)}), quindi la colonna letta non e' uno stato patrimoniale (conti azzerati, "
            "periodo o anno sbagliato). Il bilancio non e' stato importato.")
    raise PDFImportError(
        "Lettura non riuscita: lo stato patrimoniale letto non quadra di "
        f"€{_euro_it(sbilancio)} (attivo €{_euro_it(att)}, passivo €{_euro_it(pas)}), piu' della meta' del "
        f"totale attivo (€{_euro_it(base)}). Non e' un bilancio da correggere in Rettifiche: il documento non e' "
        "stato letto correttamente e non e' stato importato.")

_TOTALE_ATTIVO_NEGATIVO = re.compile(
    r"totale\s+(?:dello\s+)?(?:stato\s+patrimoniale\s*[-–]?\s*)?attiv[oita']*\s*:?\s*"
    r"(?:-\s*(?P<pre>\d{1,3}(?:\.\d{3})*,\d{2})|(?P<post>\d{1,3}(?:\.\d{3})*,\d{2})[ \t]*-(?![ \t]*\d))",
    re.I)

def _totale_attivo_stampato_negativo(file_path: str) -> Decimal | None:
    """Il valore assoluto del primo «Totale attivo» stampato col segno meno (davanti o dietro), se c'e'.
    Serve solo a dire il motivo giusto di un rifiuto gia' deciso: non cambia mai un esito."""
    try:
        import fitz
        with fitz.open(file_path) as doc:
            testo = "\n".join(p.get_text() for p in doc)
    except Exception:
        return None
    m = _TOTALE_ATTIVO_NEGATIVO.search(testo)
    if not m:
        return None
    return Decimal((m.group("pre") or m.group("post")).replace(".", "").replace(",", "."))

_TOTALE_COSTI_PRODUZIONE = re.compile(
    r"totale\s+costi\s+della\s+produzione\s*(?:\(\s*b\s*\))?\s*:?\s*(?P<v>\d{1,3}(?:\.\d{3})*(?:,\d{2})?)(?![\d,])",
    re.I)

_CAMPI_COSTI_PRODUZIONE = ("ce05", "ce06", "ce07", "ce08", "ce09", "ce10", "ce11", "ce12")

def _costi_produzione_non_mostrati(file_path: str, income_data) -> tuple[Decimal, Decimal, Decimal] | None:
    """(totale B stampato, somma delle voci B lette, differenza) quando il documento stampa un totale dei costi della
    produzione piu' alto delle voci lette; altrimenti None. Lo schema «BILANCIO PER FORMULA» (budget_1772/1774/1790)
    stampa il totale di B ma solo tre delle sue righe: le altre sono nel totale e non compaiono."""
    try:
        import fitz
        with fitz.open(file_path) as doc:
            testo = "\n".join(p.get_text() for p in doc)
    except Exception:
        return None
    m = _TOTALE_COSTI_PRODUZIONE.search(testo)
    if not m:
        return None
    stampato = Decimal(m.group("v").replace(".", "").replace(",", "."))
    letto = Decimal(0)
    for pref in _CAMPI_COSTI_PRODUZIONE:
        aggregato = [k for k in (income_data or {}) if k.split("_")[0] == pref]
        if aggregato:
            letto += sum((Decimal(income_data[k] or 0) for k in aggregato), Decimal(0))
        else:
            letto += sum((Decimal(v or 0) for k, v in (income_data or {}).items()
                          if re.fullmatch(pref + r"[a-z]", k.split("_")[0])), Decimal(0))
    differenza = stampato - letto
    if differenza <= 0:
        return None
    return stampato, letto, differenza

def _rifiuta_passivo_non_letto(bs) -> None:
    """Un attivo letto con il passivo tutto a zero non e' un bilancio sbilanciato: e' una lettura
    mancante (budget_1423/1418, vLLM che ometteva sp11-sp18 e pydantic che li riempiva a zero).
    Salvarlo come "squadrato" consegnerebbe all'utente un passivo inventato a zero."""
    if not bs:
        return
    from importers.iv_cee_hierarchy import _ATTIVO_FIELDS, _PASSIVO_FIELDS
    attivo = sum((abs(Decimal(bs.get(k, 0) or 0)) for k in _ATTIVO_FIELDS), Decimal(0))
    passivo = sum((abs(Decimal(bs.get(k, 0) or 0)) for k in _PASSIVO_FIELDS), Decimal(0))
    if attivo > 0 and passivo == 0:
        raise PDFImportError(
            "Lettura del passivo mancante: il modello ha restituito l'attivo "
            f"(€{_euro_it(attivo)}) ma nessuna voce del passivo. Il bilancio non e' stato "
            "importato; riprovare l'import.")

class PDFImportError(Exception):
    """Exception raised when PDF import fails."""
    pass

_UNBALANCED_WARNING_PREFIX = "BILANCIO SBILANCIATO"
_INIZIO_DOCUMENTO_CONTRADDITTORIO = f"{_UNBALANCED_WARNING_PREFIX}: il documento non quadra da solo"
_INIZIO_OLTRE_SOGLIA = f"{_UNBALANCED_WARNING_PREFIX}: l'importatore resta oltre soglia"

# Sbilancio che una scansione letta dall'OCR puo' avere ed essere importata con avviso:
# oltre, l'OCR ha perso colonne o totali (decisione del proprietario, 2026-10-14).
_SCANSIONE_SBILANCIO_AMMESSO = Decimal("0.05")

_UNBALANCED_WARNING_SUFFIX = (
    "Il bilancio è stato importato così com'è: correggilo in Rettifiche "
    "prima di calcolare la proiezione."
)

class BalanceFailureVerdict(NamedTuple):
    """Esito della diagnosi su un bilancio che non supera ``validate_balance``.

    Esattamente uno dei due campi e' valorizzato. ``hard_error`` significa che
    non c'e' nulla che l'utente possa correggere in Rettifiche (estrazione
    vuota, documento che non e' uno schema IV-CEE, totali letti dall'OCR e
    quindi inaffidabili di per se'). ``warning`` significa che il bilancio e'
    leggibile ma non quadra: si importa e si corregge a mano.
    """
    hard_error: Optional[str]
    warning: Optional[str]

def _it_amount(value: Decimal) -> str:
    """Formattazione italiana: 1.234.567,89."""
    return f"{value:,.2f}".replace(',', '#').replace('.', ',').replace('#', '.')

def _declared_totals_contradiction(file_path: str, text: Optional[str]) -> Optional[str]:
    """Diagnosi pura: il documento sorgente contraddice se stesso, Attivo dichiarato !=
    Passivo dichiarato (oltre 2 euro). Legge solo i totali che il documento stampa
    (``_declared_control_totals``), non tocca alcun valore contabile e non impedisce
    l'estrazione: e' il chiamante che decide come proseguire (Task 17, decisione del
    proprietario 2026-09-27 — «se il bilancio non e' quadrato deve essere comunque
    importato con avviso»: questi documenti non si scartano piu' prima di scegliere un
    estrattore, si importano con questo avviso). None quando i totali dichiarati
    mancano, non sono leggibili o coincidono.
    """
    try:
        from importers.pdf_extractor_llm import _declared_control_totals
        source_controls = _declared_control_totals(file_path, text=text)
    except Exception as source_control_error:
        # Controllo best-effort: totali non leggibili non bloccano ne' dichiarano nulla.
        logger.info(
            "IV-CEE source preflight unavailable (%s: %s)",
            type(source_control_error).__name__, source_control_error,
        )
        return None
    source_attivo = source_controls.get("attivo")
    source_passivo = source_controls.get("passivo")
    if source_attivo is None or source_passivo is None:
        return None
    source_difference = abs(source_attivo - source_passivo)
    if source_difference <= Decimal("2"):
        return None
    return (
        f"{_UNBALANCED_WARNING_PREFIX}: il bilancio sorgente non quadra prima "
        f"dell'importazione: Totale Attivo €{_euro_it(source_attivo)} != Totale "
        f"Passivo €{_euro_it(source_passivo)} (scarto €{_euro_it(source_difference)}). "
        f"{_UNBALANCED_WARNING_SUFFIX}"
    )

def _avviso_risultato_in_apertura(bs: Dict[str, Any]) -> str:
    """Verifica progressiva il cui saldo d'apertura non riapre il risultato dell'anno prima
    (budget_680): l'importo e' messo negli utili (perdite) portati a nuovo e si dichiara."""
    v = Decimal(str(bs['_risultato_anno_prima_apertura']))
    voce = "perdita" if v < 0 else "utile"
    def e(k):
        try:
            return f"€{_euro_it(Decimal(str(bs[k])))}"
        except Exception:
            return "n/d"
    return (f"RISULTATO DELL'ANNO PRIMA NON DESTINATO: nella colonna d'apertura del bilancio di "
            f"verifica attività ({e('_apertura_attivo')}) e passività ({e('_apertura_passivo')}) "
            f"differiscono di €{_euro_it(abs(v))}, la stessa cifra che sbilancia il saldo finale: "
            f"è la {voce} dell'anno prima non riaperta. È stata messa negli utili (perdite) portati "
            f"a nuovo — verificare in Rettifiche")

def _avviso_risultato_anno_prima_conti(bs: Dict[str, Any]) -> str:
    """Un conto "utile (perdita) d'esercizio" fra i conti del patrimonio, diverso dal risultato
    del periodo (COLOMBO 2026): e' il risultato dell'anno prima non ancora destinato."""
    v = Decimal(str(bs['_risultato_anno_prima_conti']))
    voce = "perdita" if v < 0 else "utile"
    try:
        periodo = f"€{_euro_it(Decimal(str(bs.get('sp13_utile_perdita', bs.get('sp13', 0)))))}"
    except Exception:
        periodo = "n/d"
    return (f"RISULTATO DELL'ANNO PRIMA NON DESTINATO: il conto {voce} d'esercizio di "
            f"€{_euro_it(abs(v))} fra i conti del patrimonio non è il risultato del periodo "
            f"({periodo}): è il risultato dell'anno prima non ancora destinato, ed è stato messo "
            f"negli utili (perdite) portati a nuovo — verificare in Rettifiche")

def _snello_squadrato_reason(report: Dict[str, Any]) -> str:
    """Avviso per un risultato dell'importatore con esito 'squadrato' (Task 17): lo
    scarto e' quello MISURATO dall'importatore stesso (``report['misura']['corrente']``),
    mai ricalcolato qui — puo' venire dall'attivo/passivo del foglio ricostruito, dal
    confronto CE/SP, o dal confronto coi totali stampati dal documento (quest'ultimo non
    e' visto da ``mapper.validate_balance``, che guarda solo gli aggregati del foglio)."""
    misura = (report.get("misura") or {}).get("corrente") or {}

    def _fmt(chiave: str) -> str:
        valore = misura.get(chiave)
        if valore is None:
            return "n/d"
        try:
            return f"€{_euro_it(Decimal(str(valore)))}"
        except Exception:
            return str(valore)

    if report.get("causa") == "ce_non_letto":
        c = report.get("ce_non_letto") or {}
        try:
            massa, ris, tot, letti = (f"€{_euro_it(Decimal(str(c[k])))}" for k in
                                      ("massa", "risultato", "totale_costi", "costi_letti"))
        except Exception:
            massa = ris = tot = letti = "n/d"
        return (
            f"{_UNBALANCED_WARNING_PREFIX}: nel conto economico mancano {massa} di costi che il "
            f"PDF disegna come grafica e non come testo (TOTALE COSTI stampato {tot}, conti "
            f"letti {letti}). Lo Stato Patrimoniale quadra con il risultato stampato dal "
            f"documento ({ris}). Inserisci i costi mancanti in Rettifiche prima di calcolare "
            f"la proiezione.")
    if report.get("causa") == "documento_sbilanciato":
        # Nessuna rilettura e' avvenuta: il documento si contraddice da solo e le voci lette lo
        # riproducono (Task 25 round 2: i totali; Task 27: il risultato SP/CE). Una frase per
        # contraddizione; un rapporto senza ``contraddizioni`` e' quello dei totali, come prima.
        tipi = report.get("contraddizioni") or [{"tipo": "totali"}]
        frasi = []
        for c in tipi:
            if c.get("tipo") == "verifica":
                try:
                    dare, avere, diff = (f"€{_euro_it(abs(Decimal(str(c[k]))))}"
                                         for k in ("dare", "avere", "differenza"))
                except Exception:
                    dare = avere = diff = "n/d"
                frasi.append(
                    f"i totali stampati dal bilancio di verifica non pareggiano: dare {dare} "
                    f"(attività e costi), avere {avere} (passività e ricavi), differenza {diff}, "
                    f"e le voci lette li riproducono (spesso è il risultato dell'anno prima non "
                    f"ancora destinato).")
                continue
            if c.get("tipo") == "voci_non_stampate":
                gruppi = c.get("gruppi") or []
                parti = [f"«{g['gruppo']}» vale €{_euro_it(Decimal(g['stampato']))} ma le sue voci sommano a "
                         f"€{_euro_it(Decimal(g['voci']))} (mancano €{_euro_it(Decimal(g['mancano']))})" for g in gruppi]
                frasi.append(
                    f"il documento stampa gruppi più alti delle voci che elenca: {'; '.join(parti)}. Il prospetto non "
                    f"ha righe per ratei e risconti, che di solito sono la differenza: aggiungili in Rettifiche.")
                continue
            if c.get("tipo") == "risultato":
                try:
                    sp, ce, diff = (f"€{_euro_it(Decimal(str(c[k])))}" for k in ("sp", "ce", "differenza"))
                except Exception:
                    sp = ce = diff = "n/d"
                frasi.append(
                    f"il risultato dell'esercizio stampato nello Stato Patrimoniale ({sp}) e quello "
                    f"stampato nel Conto Economico ({ce}) differiscono di {diff}, e le voci lette "
                    f"li riproducono.")
            else:
                try:
                    scarto = f"€{_euro_it(abs(Decimal(str(misura.get('scarto_sp')))))}"
                except Exception:
                    scarto = "n/d"
                frasi.append(
                    f"il Totale Attivo e il Totale Passivo stampati dal documento differiscono di "
                    f"{scarto}, e le voci lette li riproducono.")
        solo_totali = all(c.get("tipo") != "risultato" for c in tipi)
        chiusura = ("Il bilancio è stato importato così com'è: correggilo in Rettifiche oppure "
                    "carica una versione quadrata del bilancio." if solo_totali else
                    "Il bilancio è stato importato così com'è (bilancio squadrato di partenza): "
                    "correggilo in Rettifiche oppure carica una versione coerente del bilancio.")
        return f"{_UNBALANCED_WARNING_PREFIX}: {' '.join(frasi)} {chiusura}"
    _precedente = (" L'anno precedente (colonna comparativa) non è stato importato: "
                   "puoi inserirlo in Rettifiche."
                   if report.get("precedente") == "non_letto_dalla_lettura_deterministica" else "")
    return (
        f"{_INIZIO_OLTRE_SOGLIA} dopo "
        f"l'unica rilettura (scarto Attivo/Passivo {_fmt('scarto_sp')}, scarto CE/SP "
        f"{_fmt('scarto_ce')}, scarto sui totali stampati dal documento "
        f"{_fmt('scarto_stampati')}). {_UNBALANCED_WARNING_SUFFIX}{_precedente}"
    )

# Fino a qui lo scarto e' arrotondamento o una riga di pochi euro, la tolleranza del proprietario (2026-10-03).
_SCARTO_SUI_TOTALI_STAMPATI = Decimal("10")


def avviso_totali_non_raggiunti(file_path: str, report: Dict[str, Any], utile_letto) -> Optional[str]:
    """I conti elencati non arrivano ai totali che il documento stampa: quale lato, di quanto (PDF e5b4db60, un
    elenco riscritto a mano in un foglio di calcolo a cui mancano righe). L'avviso generico dava solo la somma degli
    scarti, e chi corregge in Rettifiche non sapeva dove cercare. Diagnosi pura, dal testo del documento, nessun
    importo cambia. Si parla solo su prove concordi:
    - conto economico: il documento stampa totale costi, totale ricavi e un risultato che e' la loro differenza, e le
      voci lette danno un altro risultato. Costi uguali ai ricavi sono i totali a pareggio, e non dicono nulla;
    - stato patrimoniale: la somma dei conti di un lato (``diag.grezzo_sp``) manca il suo totale mentre l'altro lato
      lo rifa': le due somme sono allora confrontabili coi totali stampati."""
    try:
        from importers.pdf_extractor_llm import _declared_control_totals
        t = {k: (None if v is None else Decimal(v)) for k, v in _declared_control_totals(file_path).items()}
    except Exception:
        return None
    frasi = []
    grezzo = ((report or {}).get("diag") or {}).get("grezzo_sp") or {}
    if set(grezzo) == {"L", "R"} and t.get("attivo") is not None and t.get("passivo") is not None:
        scarti = {"attivo": (t["attivo"], Decimal(grezzo["L"])), "passivo": (t["passivo"], Decimal(grezzo["R"]))}
        fuori = [k for k, (st, letto) in scarti.items() if abs(st - letto) > _SCARTO_SUI_TOTALI_STAMPATI]
        if len(fuori) == 1:
            st, letto = scarti[fuori[0]]
            frasi.append(f"nel {fuori[0]} i conti elencati sommano a €{_euro_it(letto)} contro un totale stampato di "
                         f"€{_euro_it(st)} (€{_euro_it(abs(st - letto))} {'in meno' if letto < st else 'in più'})")
    costi, ricavi = t.get("costi"), t.get("ricavi")
    if costi is not None and ricavi is not None and costi != ricavi and utile_letto is not None:
        stampato, letto = ricavi - costi, Decimal(str(utile_letto))
        nome = t.get("utile") if stampato > 0 else (None if t.get("perdita") is None else -t["perdita"])
        if nome is not None and abs(nome - stampato) <= _TOLLERANZA_DOCUMENTO \
                and abs(letto - stampato) > _SCARTO_SUI_TOTALI_STAMPATI:
            frasi.append(f"nel conto economico il documento stampa costi per €{_euro_it(costi)} e ricavi per "
                         f"€{_euro_it(ricavi)}, cioè {'un utile' if stampato > 0 else 'una perdita'} di "
                         f"€{_euro_it(abs(stampato))}, mentre le voci lette danno "
                         f"{'un utile' if letto >= 0 else 'una perdita'} di €{_euro_it(abs(letto))} "
                         f"(differenza €{_euro_it(abs(letto - stampato))})")
    if not frasi:
        return None
    return (f"TOTALI STAMPATI NON RAGGIUNTI: {'; '.join(frasi)}. Nel documento mancano delle righe, o qualche riga non "
            "è stata letta: aggiungerle in Rettifiche.")


_PREFISSO_NON_QUADRATO = "BILANCIO NON QUADRATO: attivo "
_RE_DIFFERENZA_DETTA = re.compile(r"\((?:sbilancio|diff) -?([\d.]+,\d{2})\)$")


def unifica_avvisi_sbilancio(warnings: list[str]) -> list[str]:
    """Uno sbilancio del documento, un avviso. Quando i totali stampati non quadrano da soli, lo stesso scarto arrivava
    all'utente tre volte: dall'importatore («resta oltre soglia dopo l'unica rilettura»), dalla quadratura («BILANCIO
    NON QUADRATO: attivo ... != passivo ...», «Utile CE ... != sp13 ...») e dal confronto coi totali stampati («il
    documento non quadra da solo»), che e' il solo a dire di chi e' lo sbilancio e a citare i numeri del documento.
    Quella frase prende il posto dell'altra dell'importatore, e le righe della quadratura cadono quando la loro
    differenza e' gia' scritta li'; con una differenza diversa dicono altro, e restano. Senza la frase del documento
    non si tocca nulla: la riga della quadratura e' allora la sola che dice quanto valgono attivo e passivo."""
    documento = next((w for w in warnings if w.startswith(_INIZIO_DOCUMENTO_CONTRADDITTORIO)), None)
    if documento is None:
        return warnings
    out = list(warnings)
    importatore = next((w for w in out if w.startswith(_INIZIO_OLTRE_SOGLIA)), None)
    if importatore is not None:
        out.remove(documento)
        out[out.index(importatore)] = documento

    def ridetto(w: str) -> bool:
        if not w.startswith((_PREFISSO_NON_QUADRATO, "Utile CE ")):
            return False
        m = _RE_DIFFERENZA_DETTA.search(w)
        return bool(m) and bool(re.search(rf"(?<![\d.]){re.escape(m.group(1))}(?!\d)", documento))
    return [w for w in out if not ridetto(w)]


def _classify_balance_failure(
    balance_sheet_data: Dict[str, Decimal],
    *,
    is_scanned: bool,
    ocr_source: bool,
    is_trial_balance: bool,
    sample_text: str,
    file_path: str,
    ocr_text: Optional[str],
    cifre_da_vision: bool = False,
) -> BalanceFailureVerdict:
    """Decide se un fallimento di ``validate_balance`` blocca o solo avvisa.

    L'ordine conta: le diagnosi irrecuperabili girano per prime, cosi' un
    documento che non e' importabile non viene salvato come "sbilanciato".
    """
    # 1. Testo OCR: i totali stessi possono essere letti male, quindi non si puo'
    #    dichiarare sbilanciato il documento sorgente. Non quando le cifre le ha lette la
    #    vision dalle immagini: allora e' uno sbilancio di lettura come su un PDF di
    #    testo, si importa con l'avviso e l'utente lo corregge in Rettifiche (ERREGI).
    if (is_scanned or ocr_source) and cifre_da_vision and \
            balance_sheet_data.get('totale_attivo', Decimal('0')) != Decimal('0'):
        from importers.iv_cee_hierarchy import check_quadratura, eur_it
        _q = check_quadratura(balance_sheet_data)
        return BalanceFailureVerdict(
            None,
            f"{_UNBALANCED_WARNING_PREFIX}: le cifre sono lette dalle immagini della "
            f"scansione e lo Stato Patrimoniale non quadra (attivo {eur_it(_q.totale_attivo)}, "
            f"passivo {eur_it(_q.totale_passivo)}). {_UNBALANCED_WARNING_SUFFIX}",
        )
    if (is_scanned or ocr_source) and \
            balance_sheet_data.get('totale_attivo', Decimal('0')) != Decimal('0'):
        # Uno sbilancio piccolo su una scansione letta dall'OCR (MinerU o locale) si
        # importa con l'avviso: si blocca il previsionale, mai il salvataggio (decisione
        # del proprietario, 2026-10-14). Oltre la soglia l'OCR ha perso colonne o totali
        # e il file non si dichiara sbilanciato.
        from importers.iv_cee_hierarchy import check_quadratura, eur_it
        _q = check_quadratura(balance_sheet_data)
        _ta = Decimal(str(balance_sheet_data.get('totale_attivo') or 0))
        _tp = Decimal(str(balance_sheet_data.get('totale_passivo') or 0))
        # lo scarto peggiore fra aggregati e totali dichiarati
        _scarto = max(abs(_q.sbilancio), abs(_ta - _tp),
                      abs(_q.totale_attivo - _ta), abs(_q.totale_passivo - _tp))
        _base = max(abs(_q.totale_attivo), abs(_q.totale_passivo), abs(_ta), abs(_tp))
        if _base > 0 and _scarto <= _base * _SCANSIONE_SBILANCIO_AMMESSO:
            # attivo e passivo degli aggregati, cioe' di cio' che si salva: i totali
            # dichiarati dal lettore possono pareggiare fra loro mentre gli aggregati no, e
            # l'avviso citava "attivo X, passivo X" accanto a uno scarto (budget_689)
            return BalanceFailureVerdict(
                None,
                f"{_UNBALANCED_WARNING_PREFIX}: scansione letta dall'OCR, lo Stato "
                f"Patrimoniale non quadra di {eur_it(_scarto)} (attivo "
                f"{eur_it(_q.totale_attivo or _ta)}, passivo {eur_it(_q.totale_passivo or _tp)}): "
                "verificare le righe lette. "
                f"{_UNBALANCED_WARNING_SUFFIX}",
            )
        # Oltre la soglia: si dice che cosa e' stato letto, non si da' la colpa all'OCR. Il testo OCR
        # (MinerU) spesso e' buono e lo scarto nasce nella lettura delle righe che lo segue (dicembre
        # 2026: la stessa situazione contabile falliva uguale anche nel PDF di testo).
        return BalanceFailureVerdict(
            "Il documento è una scansione contabile: il testo è stato ricostruito con l'OCR, ma lo "
            f"Stato Patrimoniale letto non quadra di {eur_it(_scarto)} (attivo "
            f"{eur_it(_q.totale_attivo or _ta)}, passivo {eur_it(_q.totale_passivo or _tp)}), oltre "
            "lo scarto ammesso per una scansione. Il file sorgente non viene dichiarato sbilanciato: "
            "serve un PDF con testo selezionabile.",
            None,
        )
    if is_scanned or ocr_source:
        return BalanceFailureVerdict(
            "Il documento è una scansione contabile, ma dal testo ricostruito con l'OCR non si è "
            "letto alcuno Stato Patrimoniale. Il file sorgente non viene dichiarato sbilanciato: "
            "serve un PDF con testo selezionabile.",
            None,
        )

    # 2. Estrazione vuota: non c'e' niente da rettificare.
    if balance_sheet_data.get('totale_attivo', Decimal('0')) == Decimal('0'):
        return BalanceFailureVerdict(
            "Nessun dato estratto dal documento: lo Stato Patrimoniale "
            "risulta vuoto (Totale Attivo pari a zero). Verificare che il "
            "file contenga un prospetto leggibile.",
            None,
        )

    # 3. Riepilogo aggregato: manca lo schema IV-CEE, non la quadratura.
    if not is_trial_balance and _is_aggregated_summary(sample_text):
        contradiction = _summary_internal_contradiction(sample_text)
        if contradiction:
            # Task 17 (decisione del proprietario, 2026-09-27): un documento internamente
            # incoerente con i propri totali stampati non e' piu' un errore duro — si
            # importa comunque, con questo stesso testo diagnostico come avviso, e
            # l'utente lo corregge in Rettifiche.
            return BalanceFailureVerdict(
                None,
                f"{_UNBALANCED_WARNING_PREFIX}: {contradiction} {_UNBALANCED_WARNING_SUFFIX}",
            )
        return BalanceFailureVerdict(
            "Formato non supportato: il documento è un riepilogo aggregato per "
            "macro-voci, non uno schema di bilancio IV-CEE (art. 2424/2425) "
            "importabile. Carica il prospetto di Stato Patrimoniale e Conto "
            "Economico completo.",
            None,
        )

    # 4. Tutto il resto e' uno sbilancio correggibile. Il messaggio d'errore
    #    che prima bloccava e' la migliore diagnosi disponibile: diventa il
    #    testo dell'avviso, cosi' l'utente sa cosa cercare in Rettifiche.
    try:
        from importers.pdf_extractor_llm import _declared_control_totals
        controls = _declared_control_totals(file_path, text=ocr_text)
        source_attivo = controls.get('attivo')
        source_passivo = controls.get('passivo')
    except Exception:
        source_attivo = source_passivo = None

    if source_attivo is not None and source_passivo is not None:
        # In a two-sided ledger, the liabilities footer often EXCLUDES the
        # profit printed immediately below. That is not a source imbalance.
        printed_profit = controls.get('utile') or -(controls.get('perdita') or Decimal('0'))
        if not printed_profit and controls.get('pareggio') == source_attivo:
            # Some ledgers label profit "ECCEDENZA (UTILE)". Reuse the
            # independently cross-footed source controls, without another LLM.
            from importers.ledger_evidence import prepare_ledger
            from importers.detail_enrichment import collect_source_rows
            try:
                _, source_audit = prepare_ledger(collect_source_rows(file_path))
            except (OSError, ValueError, RuntimeError):
                source_audit = {}
            if source_audit.get('status') == 'ready':
                printed_profit = Decimal(source_audit['controls']['bs_profit'])
        if (printed_profit and abs(source_attivo-source_passivo-printed_profit)<=Decimal('.01')
                and controls.get('pareggio') == source_attivo):
            source_passivo += printed_profit
        difference = abs(source_attivo - source_passivo)
        if difference > Decimal('2'):
            detail = (
                "il bilancio sorgente non quadra già nel documento: Totale "
                f"Attivo €{_it_amount(source_attivo)} != Totale Passivo "
                f"€{_it_amount(source_passivo)} (scarto €{_it_amount(difference)})"
            )
        else:
            detail = (
                "i totali Attivo e Passivo stampati coincidono, ma le "
                "componenti patrimoniali estratte non li ricostruiscono"
            )
    else:
        detail = (
            "il bilancio non quadra oppure il documento non contiene "
            "dettaglio sufficiente per ricostruire Attivo, Passivo e "
            "Patrimonio netto"
        )

    return BalanceFailureVerdict(
        None,
        f"{_UNBALANCED_WARNING_PREFIX}: {detail}. {_UNBALANCED_WARNING_SUFFIX}",
    )

# Sbilancio che i gate di import considerano rumore di arrotondamento (budget_305: 1,82 EUR): sotto non c'e' avviso
# all'utente, quindi nemmeno le frasi del lettore. E' piu' larga della tolleranza di arrotondamento del lettore
# (`diagnosi.TOLLERANZA_ARROTONDAMENTO`, 1 EUR, sui singoli blocchi): per l'innesco vale la maggiore.
_TOL_QUADRATURA = Decimal("2")

def _resolve_validation_status(warning_free: bool, forecastable: bool) -> str:
    """Stato di validazione a tre vie.

    Invariante: lo stato e' ``unbalanced`` esattamente quando all'utente e'
    stato mostrato un avviso "BILANCIO SBILANCIATO" (``warning_free=False``,
    cioe' ``unbalanced_reason`` non era ``None``) — stato e avviso non
    possono mai essere in disaccordo. Deliberatamente NON e' derivato dalla
    tolleranza rigorosa di ``arithmetic_balanced`` (0,01 €): i gate che
    generano l'avviso (``validate_balance``, ``check_quadratura(tol=2)``)
    usano tolleranze piu' larghe, quindi uno sbilancio nella fascia
    (0,01 €; 2,00 €] — rumore che i gate considerano accettabile (vedi
    budget_305, scarto 1,82 €) — non deve produrre uno stato "unbalanced"
    senza alcun avviso a spiegarlo.
    """
    if not warning_free:
        return "unbalanced"
    return "verified" if forecastable else "review_required"

def _should_import_prior(
    fresh_balances: bool, is_empty: bool, *, has_existing: bool, existing_replaceable: bool = False
) -> bool:
    """Se salvare l'anno di raffronto appena estratto.

    Un anno vuoto non si importa mai: non c'e' nulla da rettificare. Un anno
    sbilanciato si importa se non ne esiste gia' uno: meglio uno storico
    da correggere che nessuno storico (senza anno di raffronto il wizard
    infrannuale non parte), ma mai al prezzo di degradare un record buono.
    Sostituisce invece un record che a sua volta non quadra e che l'utente non ha
    toccato (``existing_replaceable``, vedi ``_prior_esistente_sostituibile``): fra
    due letture da rivedere vince la piu' recente, che porta con se' le correzioni
    dell'estrattore (SUP-18: ricaricare il PDF non rinfrescava mai il 2024).
    """
    if is_empty:
        return False
    if fresh_balances:
        return True
    return not has_existing or existing_replaceable

# Stati con cui un import salva un anno da rivedere (`_resolve_validation_status`, e l'XBRL e il CSV per
# `review_required`). "verified", "legacy", "draft" (creato a mano) e i promossi non si toccano.
_STATI_DA_RIVEDERE = ("unbalanced", "review_required")

def _prior_esistente_sostituibile(validation_status: Optional[str], rettifiche_log: Optional[str]) -> bool:
    """True se l'anno precedente gia' salvato puo' cedere il posto a una nuova lettura che non quadra.

    Solo un anno che non quadra nemmeno lui e su cui l'utente non ha registrato rettifiche: le
    conferme (``entry_type == "confirm"``) non sono lavoro dell'utente, ogni altra voce si' (anche la
    quadratura iniziale, che sposta importi). Un giornale illeggibile vale come rettifiche presenti:
    nel dubbio non si cancella il lavoro di nessuno.
    """
    if validation_status not in _STATI_DA_RIVEDERE:
        return False
    if not rettifiche_log:
        return True
    try:
        voci = json.loads(rettifiche_log)
    except (TypeError, ValueError):
        return False
    if not isinstance(voci, list):
        return False
    return all(isinstance(v, dict) and v.get("entry_type") == "confirm" for v in voci)

def _avviso_comparato_non_letto(
    prior_fiscal_year: Optional[int],
    *,
    stampa_comparato: bool,
    prior_imported: bool,
    gia_avvisato: bool,
    has_existing: bool,
) -> Optional[str]:
    """L'avviso per un comparato stampato nel PDF che l'import non ha salvato (#60).

    Un lettore che non sa leggere la colonna dell'anno precedente (es. il prospetto
    a quattro colonne «corrente | comparato | scostamento | %», dove il parser
    deterministico legge solo la corrente) non la inventa: ma tacere che c'era
    farebbe sparire l'anno di riferimento senza che l'utente lo sappia. Niente
    avviso se l'anno e' stato importato, se un avviso sul precedente c'e' gia', o
    se il documento non stampa alcun comparato (un infrannuale monocolonna).
    """
    if prior_fiscal_year is None or not stampa_comparato or prior_imported or gia_avvisato:
        return None
    seguito = (
        f"resta quello gia' presente per il {prior_fiscal_year}"
        if has_existing
        else f"importa il bilancio {prior_fiscal_year} a parte se ti serve come anno di riferimento"
    )
    return (
        f"ANNO PRECEDENTE NON IMPORTATO [{prior_fiscal_year}]: il documento stampa una colonna "
        f"comparativa, ma non e' stato possibile leggerla in modo affidabile; {seguito}."
    )

def _single_year_read_prior_column(
    single_bs: Optional[Dict[str, Decimal]],
    dual_current_bs: Optional[Dict[str, Decimal]],
    dual_prior_bs: Optional[Dict[str, Decimal]],
) -> bool:
    """True quando l'estrattore a UN anno ha letto la colonna di RAFFRONTO.

    Su un bilancio annuale comparato le due colonne sono omogenee (2025 / 2024) e
    l'estrattore a un anno prende quella corrente. Su un INFRANNUALE comparato non lo
    sono — 9 mesi contro 12 — e la colonna di raffronto e' la piu' "completa" delle
    due: se il prompt la preferisse, l'anno corrente uscirebbe con i numeri dell'anno
    sbagliato. Un bilancio letto dall'anno sbagliato e' internamente coerente: quadra,
    e nessun cancello di quadratura lo vede. Lo vede solo il confronto con la colonna
    che il passaggio a due anni etichetta esplicitamente come comparato.

    Il criterio e' l'IDENTITA', non la somiglianza: leggere due volte la stessa colonna
    da' gli stessi importi al centesimo, mentre un attivo a 9 mesi e uno a 12 si
    somigliano senza mai coincidere. Da qui la tolleranza dell'euro (la stessa di
    ``validate_balance``) e le tre ancore minime non nulle.

    Serve una CONTRADDIZIONE per un verdetto positivo, mai un'assenza: senza comparato,
    con troppe poche ancore, o quando il passaggio a due anni restituisce due colonne
    uguali (e quindi il confronto non distingue nulla), la risposta e' False — «non lo
    so» non fa scartare la lettura.
    """
    if not single_bs or not dual_current_bs or not dual_prior_bs:
        return False

    tolerance = Decimal("1.00")

    def _anchorable(container, key):
        value = container.get(key)
        return isinstance(value, Decimal)

    anchors = [
        key
        for key, value in dual_prior_bs.items()
        # Le chiavi diagnostiche (``_plug_residual``, ``_ce_sp_difference``) non sono
        # poste di bilancio: contarle come ancore impedirebbe di riconoscere due
        # letture della stessa colonna con residui diversi.
        if not key.startswith("_")
        and isinstance(value, Decimal)
        and value != 0
        and _anchorable(single_bs, key)
        and _anchorable(dual_current_bs, key)
    ]
    if len(anchors) < 3:
        return False

    if any(abs(single_bs[key] - dual_prior_bs[key]) > tolerance for key in anchors):
        return False

    return any(
        abs(dual_current_bs[key] - dual_prior_bs[key]) > tolerance for key in anchors
    )
