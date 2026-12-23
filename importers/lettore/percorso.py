"""Il percorso del lettore (Fase 3, Task 5-6): dal PDF a SP e CE quadrati, anno corrente e anno precedente.

Foglie e ancore della colonna corrente -> passo 1 (macro-voce) -> `componi`; i blocchi che non tornano contro un
totale stampato si rivotano (solo le macro-voci ancorate: un totale attivo/passivo/utile che non torna non dipende
dalla classe, il lato lo decide la colonna) -> passo 2 (il dettaglio di ogni macro che ne ha) -> composizione finale. Le foglie della
colonna precedente si accoppiano per id di riga a quelle della corrente e usano le STESSE classi; una foglia
presente solo nel precedente entra nello stesso giro di classificazione, senza chiamate in piu'.

Il risultato ha la forma che `deterministico._esito` si aspetta (nomi pieni di colonna, chiavi diagnostiche sempre
presenti, anche a zero). Mai un'eccezione verso il chiamante: un errore da' bs/ce vuoti e `diagnostica["errore"]`.
"""
from __future__ import annotations

import threading
from dataclasses import replace
import time
from collections import Counter
from decimal import Decimal

from importers import llm_provider
from importers.import_snello import percorsi
from importers.lettore.celle import leggi_celle
from importers.lettore.diagnosi import TOLLERANZA_ARROTONDAMENTO
from importers.lettore.classifica import (acconti_fra_gli_altri_debiti, classifica_dettagli, classifica_macro,
                                          effetti_fra_i_crediti, imposte_anticipate_oltre, rivota,
                                          scadenza_dei_crediti, scadenza_dei_debiti, spese_bancarie_nei_servizi)
from importers.lettore.componi import (Composizione, componi, e_risultato, importo_sp, lato_sp,
                                       righe_di_questo_risultato, risultato_con_segno)
from importers.lettore.foglie import (AVVISO_CLASSI_DAL_CODICE, ancore, colonne_utili, foglie_contabili,
                                       senza_colonna)
from importers.lettore.righe import Documento, leggi_pdf
from importers.lettore.sospetti import Conto, conti_sospetti

_ZERO = Decimal(0)
_VOTI = 3          # i turni di `rivota` per foglia (il suo default)
_MACRO_ANCORATE = set(percorsi.NOMI)
MAX_CHIAMATE = 40  # tetto di chiamate al modello per documento (Ruling F3-15): oltre, le foglie restano senza classe


def _leggi(file_path: str, contesto) -> Documento:
    tabelle = list(getattr(contesto, "tables", ()) or ())
    if tabelle:
        # MinerU numera le pagine da 0 (page_idx), il lettore da 1
        return leggi_celle([t.html for t in tabelle], [int(t.page or 0) + 1 for t in tabelle],
                           titoli=[t.caption for t in tabelle])
    return leggi_pdf(file_path)


def _contatore(chiama_json, diag: dict | None = None):
    """Avvolge il modello contando le chiamate (da piu' thread); oltre `MAX_CHIAMATE` non chiama piu' e
    solleva `LLMProviderError` (le foglie restano senza classe), dichiarando `diag["tetto_chiamate"]`."""
    blocco = threading.Lock()
    conto = {"n": 0, "rotto": False}

    def chiama(*a, **k):
        with blocco:
            if conto["rotto"]:      # interruttore: dopo il primo errore del provider il modello non si chiama piu'
                raise llm_provider.LLMProviderError("modello non disponibile: errore gia' visto in questo documento")
            if conto["n"] >= MAX_CHIAMATE:
                if diag is not None:
                    diag["tetto_chiamate"] = MAX_CHIAMATE
                raise llm_provider.LLMProviderError(f"tetto di {MAX_CHIAMATE} chiamate al modello raggiunto")
            conto["n"] += 1
        try:
            return chiama_json(*a, **k)
        except (llm_provider.RispostaTroncata, llm_provider.ContestoEccessivo):
            raise                   # non e' il provider che non risponde: il blocco si dimezza
        except Exception:
            conto["rotto"] = True
            raise
    return chiama, conto


def _foglie_non_in_pari(foglie, ancore=()) -> str | None:
    """Il motivo per cui le foglie, classificate comunque, non potrebbero mai quadrare (il lato lo decide la
    colonna, non il modello): nessuna foglia di SP, o attivo diverso da passivo piu' un risultato candidato oltre la
    soglia di adozione. Lato, segno e righe del risultato come li tratta la composizione (`componi`): una riga del
    risultato nello SP che non vale il risultato candidato e' un conto del patrimonio netto e resta sul suo lato.
    Candidati del risultato: zero, l'utile delle foglie di CE (se ognuna ha il verso) e l'utile stampato col suo
    segno. None se non si sa: una foglia di sezione ignota con un importo, o una foglia di SP senza lato."""
    from importers.import_snello.verifica import soglia

    if any(f.sezione not in ("SP", "CE") and f.importo for f in foglie):
        return None     # sezione ignota: potrebbe essere CE come SP, non lo so (e «non lo so» non blocca)
    sp = [f for f in foglie if f.sezione == "SP" and f.importo]
    if not sp:
        return "senza_foglie_sp"
    if any(lato_sp(f) is None for f in sp):
        return None
    conti = [f for f in sp if not e_risultato(f)]
    righe_risultato = [f for f in sp if e_risultato(f)]
    attivo = sum((importo_sp(f) for f in conti if lato_sp(f) == "A"), _ZERO)
    passivo = sum((importo_sp(f) for f in conti if lato_sp(f) == "P"), _ZERO)
    utili = [_ZERO]
    utili += [a.importo for a in ancore if a.chiave == "utile"]
    ce = [f for f in foglie if f.sezione == "CE" and f.importo and not e_risultato(f)]
    if not ce:
        pass
    elif all(f.verso_ce in ("costo", "ricavo") for f in ce):
        utili.append(sum((f.importo if f.verso_ce == "ricavo" else -f.importo for f in ce), _ZERO))
    else:
        return None     # un verso ignoto rende libero l'utile composto (sp13 viene dal CE, non dallo stampato)
    s = soglia(attivo)
    senza_sp13 = not ce and len(utili) == 1     # ne' CE ne' utile stampato: `componi` non ha sp13 e toglie le righe
    for u in utili:
        del_periodo = righe_di_questo_risultato(righe_risultato, u, s)
        altri = _ZERO if senza_sp13 else sum(
            (risultato_con_segno(f) for f in righe_risultato if not any(f is r for r in del_periodo)), _ZERO)
        if abs(attivo - (passivo + altri + u)) <= s:
            return None
    return "foglie_non_in_pari"


_ANCORE_DEI_DEBITI = ("sp06", "sp07", "sp16", "sp17")    # e dei crediti (Fase 5, Task 6)


def _scadenze_contro_ancore(foglie, prima: dict, dopo: dict, ancore, scelte: list[str]) -> tuple[dict, list[str]]:
    """Il totale stampato dei debiti entro/oltre decide piu' di una regola di testo: uno spostamento di scadenza che
    rompe un'ancora sp16/sp17 che con la classe del modello tornava (entro 1 euro) non si applica. Tornano alla classe
    del modello le foglie spostate sotto l'ancora rotta o verso la sua macro; la scelta si dichiara al posto di quella
    della regola. Senza ancore dei debiti, nulla da controllare."""
    chiavi = [a for a in ancore if a.chiave in _ANCORE_DEI_DEBITI]
    mosse = {f.id for f in foglie if f.id in dopo and f.id in prima and dopo[f.id].macro != prima[f.id].macro}
    if not chiavi or not mosse:
        return dopo, scelte
    tornavano = {a.chiave for a in chiavi
                 if abs(componi(foglie, prima, ancore).scarti.get(a.chiave, _ZERO)) <= TOLLERANZA_ARROTONDAMENTO}
    out = dict(dopo)
    tenute: list[str] = []
    while True:
        scarti = componi(foglie, out, ancore).scarti
        rotte = [a for a in chiavi if a.chiave in tornavano and abs(scarti.get(a.chiave, _ZERO)) > TOLLERANZA_ARROTONDAMENTO]
        tornano = {i for i in mosse if out[i] is not prima[i]
                   and any(i in a.foglie or out[i].macro == a.chiave for a in rotte)}
        if not tornano:
            break
        for i in sorted(tornano):
            out[i] = prima[i]
            tenute.append(f"scadenza del modello tenuta, l'ancora stampata {prima[i].macro} torna solo cosi': {i}")
    if not tenute:
        return out, scelte
    ritornate = {t.rsplit(": ", 1)[1] for t in tenute}
    return out, [s for s in scelte if s.rsplit(": ", 1)[1] not in ritornate] + tenute


def _dati(c: Composizione) -> tuple[dict, dict]:
    """bs/ce con le chiavi diagnostiche sempre dichiarate: a valle una chiave assente vale zero."""
    plug = sum((x["importo"] for x in c.chiusure), _ZERO)
    # `_netted_contra`: la massa rettificata che i totali stampati contano ancora (stessa chiave del percorso C)
    return ({**c.bs, "_plug_residual": plug, "_unclassified_mass": c.senza_classe, "_netted_contra": c.rettifiche},
            dict(c.ce))


def _stampati(c: Composizione, anc) -> dict:
    """Totale attivo e passivo stampati, al netto delle rettifiche passate dalla colonna opposta: il documento li
    stampa lordi, il cancello li confronta con attivo e passivo composti (come `net_contra_accounts` chiede al
    chiamante di ridurre l'ancora dichiarata). Un saldo negativo passato all'altro lato fa salire entrambi i lati
    composti della stessa massa: i totali stampati, che lo contano sul suo lato, salgono di tanto."""
    return {f"totale_{a.chiave}": a.importo - c.rettifiche + c.spostati for a in anc
            if a.chiave in ("attivo", "passivo")}


def _somma_macro(c: Composizione, chiave: str) -> Decimal:
    pieno = percorsi.NOMI.get(chiave)
    return (c.bs if chiave.startswith("sp") else c.ce).get(pieno, _ZERO) if pieno else _ZERO


def passivo_col_risultato(anc: list, diag: dict | None = None) -> list:
    """Il totale passivo stampato SENZA il risultato d'esercizio, che il documento stampa sotto di lui («Stato
    patrimoniale passivo totale 300,00 / Risultato d'esercizio 50,00» contro un attivo di 350,00): il passivo
    composto contiene sp13, quindi l'ancora vale passivo stampato + risultato stampato. Lo decide l'aritmetica dei
    tre totali stampati, al centesimo: passivo + risultato = attivo, e passivo diverso dall'attivo. Dichiarato."""
    per_chiave = {a.chiave: a for a in anc}
    att, pas, ris = (per_chiave.get(k) for k in ("attivo", "passivo", "utile"))
    if att is None or pas is None or ris is None or not ris.importo:
        return anc
    if pas.importo == att.importo or pas.importo + ris.importo != att.importo:
        return anc
    if diag is not None:
        diag.setdefault("passivo_stampato_senza_risultato", []).append(
            {"passivo": str(pas.importo), "risultato": str(ris.importo), "attivo": str(att.importo)})
    return [replace(a, importo=a.importo + ris.importo) if a is pas else a for a in anc]


def _conti_sospetti(foglie, classi) -> list[dict]:
    """I conti finiti nel netto o fra i fondi per rischi che il nome smentisce (`sospetti`), sulle classi definitive."""
    conti = []
    for f in foglie:
        c = classi.get(f.id)
        if f.sezione == "SP" and c is not None and c.macro and not c.rettifica:
            conti.append(Conto(f.id, f.etichetta, f.contesto, c.dettaglio or c.macro, importo_sp(f)))
    return conti_sospetti(conti)


def _importa(file_path, contesto_mineru, chiama_json, diag: dict) -> dict:
    doc = _leggi(file_path, contesto_mineru)
    if not doc.righe:
        raise ValueError("nessun testo e nessuna tabella")
    corrente, precedente = colonne_utili(doc)
    if corrente is None:
        raise ValueError("nessuna colonna di esercizio")
    base = chiama_json or llm_provider.chiama_gx10_json
    chiama, conto = _contatore(base, diag)

    foglie_c = foglie_contabili(doc, corrente)
    anc_c = passivo_col_risultato(ancore(doc, corrente), diag)
    foglie_p = foglie_contabili(doc, precedente) if precedente is not None else []
    anc_p = passivo_col_risultato(ancore(doc, precedente)) if precedente is not None else []
    ids_c = {f.id for f in foglie_c}
    tutte = foglie_c + [f for f in foglie_p if f.id not in ids_c]   # un solo giro per le due colonne
    diag.update(foglie=len(foglie_c), ancore=len(anc_c), voti=0, foglie_rivotate=0)
    motivo = _foglie_non_in_pari(foglie_c, anc_c)
    if motivo:      # guardia di costo (F3-15): nessuna classe puo' sistemarlo, quindi nessuna chiamata al modello
        diag["motivo"] = motivo
        diag.setdefault("mesi_precedente", None)
        return {"bs": {}, "ce": {}, "prior_bs": None, "prior_ce": None, "anno_precedente": None,
                "prior_stato": "assente", "stampati": {}, "diagnostica": diag}

    def _modello_rotto():
        """Il provider ha sbagliato: il risultato non e' adottabile e il percorso di oggi prosegue. Dichiarato."""
        diag["motivo"] = "modello_non_disponibile"
        diag.setdefault("mesi_precedente", None)
        return {"bs": {}, "ce": {}, "prior_bs": None, "prior_ce": None, "anno_precedente": None,
                "prior_stato": "assente", "stampati": {}, "diagnostica": diag}

    cache: dict = {}
    classi = classifica_macro(tutte, chiama_json=chiama, cache=cache, diagnostica=diag)
    if conto["rotto"]:
        return _modello_rotto()
    comp = componi(foglie_c, classi, anc_c)
    voti = rivotate = 0
    for a in anc_c:
        if a.chiave not in comp.blocchi or a.chiave not in _MACRO_ANCORATE:
            continue
        sotto = [f for f in foglie_c if f.id in set(a.foglie)]
        if not sotto:
            continue
        classi = rivota(sotto, classi, chiama_json=chiama, ancora=a, somma=_somma_macro(comp, a.chiave),
                        cache=cache)
        rivotate += len(sotto)
        voti += len(sotto) * _VOTI
        comp = componi(foglie_c, classi, anc_c)
        if conto["rotto"]:
            return _modello_rotto()
    # la scadenza dei debiti la decide il testo stampato, prima del dettaglio (sp16a e sp17a sono sotto-voci diverse)
    classi_del_modello = classi
    classi, diag["scadenze"] = scadenza_dei_debiti(tutte, classi)
    classi, scadenze_crediti = scadenza_dei_crediti(tutte, classi)     # Fase 5, Task 6
    diag["scadenze"] += scadenze_crediti
    classi, diag["scadenze"] = _scadenze_contro_ancore(foglie_c, classi_del_modello, classi, anc_c, diag["scadenze"])
    classi, nei_servizi = spese_bancarie_nei_servizi(tutte, classi)      # D9: decide il mastro stampato
    classi, effetti = effetti_fra_i_crediti(tutte, classi, [*anc_c, *anc_p])
    diag["scadenze"] += nei_servizi + effetti
    prima = conto["n"]
    classi = {k: replace(c) for k, c in classi.items()}      # il dettaglio scrive in posto: mai sugli oggetti del modello
    classifica_dettagli(tutte, classi, chiama_json=chiama, cache=cache)
    diag["chiamate_dettagli"] = conto["n"] - prima
    if conto["rotto"]:
        return _modello_rotto()
    classi, anticipate = imposte_anticipate_oltre(tutte, classi)    # dopo il dettaglio: sp06f si sa solo ora
    classi, acconti = acconti_fra_gli_altri_debiti(tutte, classi)
    diag["scadenze"] += anticipate + acconti
    comp = componi(foglie_c, classi, anc_c)
    bs, ce = _dati(comp)

    out = {"bs": bs, "ce": ce, "prior_bs": None, "prior_ce": None, "anno_precedente": None,
           "prior_stato": "assente"}
    out["stampati"] = _stampati(comp, anc_c)
    prec = next((c for c in doc.colonne if c.indice == precedente), None)
    # Una durata diversa da 12 vale solo se la colonna stampa anche l'inizio: senza, `mesi` conta da gennaio, e un
    # esercizio non solare (1/7-30/6) risulterebbe di 6 mesi. Senza inizio stampato la durata e' ignota (None).
    diag["mesi_precedente"] = prec.mesi if prec and (prec.mesi == 12 or prec.inizio is not None) else None
    if prec is not None and prec.fine is not None:
        out["anno_precedente"] = prec.fine.year
    if foglie_p:
        comp_p = componi(foglie_p, classi, anc_p)
        if comp_p.blocchi:
            out["prior_stato"] = "scartato"
            diag["prior_rifiuto"] = {"controllo": "blocchi", "blocchi": list(comp_p.blocchi)}
        else:
            # lo stesso cancello dell'anno corrente e di `_con_precedente`: adottato e "ok" (niente tappo, massa
            # non classificata sotto soglia), altrimenti il precedente si scarta e si dice perche'
            from importers.import_snello.deterministico import esito as _esito_deterministico   # import tardivo: niente cicli col T7
            bs_p, ce_p = _dati(comp_p)
            ps = _stampati(comp_p, anc_p)
            e = _esito_deterministico("lettore", bs_p, ce_p, ps)
            if e["adottato"] and e["esito"] == "ok":
                out["prior_bs"], out["prior_ce"] = e["bs"], e["ce"]
                out["prior_stato"] = "letto"
            else:
                out["prior_stato"] = "scartato"
                diag["prior_rifiuto"] = {"controllo": e["esito"],
                                         **({"unclassified_mass": e["unclassified_mass"]}
                                            if "unclassified_mass" in e else {})}

    diag.update(
        blocchi=list(comp.blocchi), voti=voti, foglie_rivotate=rivotate, chiamate=conto["n"],
        classi_per_fonte=dict(Counter(classi[f.id].fonte for f in foglie_c if f.id in classi)),
        scarti={k: str(v) for k, v in comp.scarti.items()}, sbilancio=str(comp.sbilancio),
        chiusure=[{**x, "importo": str(x["importo"])} for x in comp.chiusure], scelte=list(comp.scelte),
        sp13_da=comp.sp13_da, senza_colonna=list(senza_colonna(doc, corrente)), rettifiche=str(comp.rettifiche),
        immobilizzazioni_negative=list(comp.negative),
        immobilizzazioni_solo_totale=list(comp.solo_totale),
        conti_sospetti=_conti_sospetti(foglie_c, classi),
        classi_dal_codice=AVVISO_CLASSI_DAL_CODICE in doc.avvisi)
    out["diagnostica"] = diag
    return out


def importa_col_lettore(file_path: str, contesto_mineru=None, *, chiama_json=None) -> dict:
    """SP e CE del PDF, corrente e precedente. Mai un'eccezione: un errore da' bs/ce vuoti e `diagnostica["errore"]`."""
    inizio = time.monotonic()
    diag: dict = {"foglie": 0, "ancore": 0, "blocchi": [], "voti": 0, "foglie_rivotate": 0, "chiamate": 0, "classi_per_fonte": {},
                  "scadenze": [],
                  "secondi": 0.0}
    try:
        out = _importa(file_path, contesto_mineru, chiama_json, diag)
    except Exception as e:  # noqa: BLE001 - il percorso non fa mai fallire un import
        diag["errore"] = f"{type(e).__name__}: {e}"[:300]
        diag.setdefault("mesi_precedente", None)
        out = {"bs": {}, "ce": {}, "prior_bs": None, "prior_ce": None, "anno_precedente": None,
               "prior_stato": "assente", "stampati": {}, "diagnostica": diag}
    diag["secondi"] = round(time.monotonic() - inizio, 3)
    return out
