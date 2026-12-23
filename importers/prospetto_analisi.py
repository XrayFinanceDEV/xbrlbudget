"""Prospetto aggregato di una «Analisi di bilancio» di Formula Finance (dicembre 2026, 90ab, dfa5, ca67; 1717, 1720).

Il report del gestionale chiude con due o tre pagine, «Bilancio IV CEE - Dati di bilancio aggregati secondo la direttiva
CEE IV», che chi lo ha solo in quella forma carica come bilancio, da sole o con tutto il report: conto economico a
valore aggiunto, attivo, passivo, piu' esercizi affiancati, importi in euro interi col simbolo dopo («4250 €»: sotto le
cinque cifre il punto non c'e') o davanti («€ 4.250»), secondo la versione. Le etichette sono fisse, quindi si legge a
regole: letto dal modello, le voci coi «di cui» e quelle con le sotto-voci a zero si perdevano e l'utile non era quello
stampato.

Le voci di legge sono aggregate: dove c'e' un «di cui» il resto va nel sotto-campo "altri" della famiglia, dove non c'e'
vale la convenzione di `prospetto_sintetico` (le materiali in impianti e macchinari), e ogni scelta si dichiara.

Il documento non ha righe per i ratei e i risconti: «ATTIVO CIRCOLANTE» e «PASSIVO CORRENTE» possono valere piu' delle
voci che elenca. Quella massa non si attribuisce a nessuna voce (sarebbe un tappo): si importa cio' che c'e', e
`voci_non_stampate` dice quanto manca in quale gruppo. Ogni altro totale stampato deve tornare, o il documento si rifiuta.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

import fitz

_FIRMA = "datidibilancioaggregatisecondoladirettivacee"
_IMPORTO = re.compile(r"^-?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d{2})?$")
_ANNO = re.compile(r"^20\d{2}$")
_EURO = ("€", "-€")
# importi in euro interi: una somma di voci arrotondate puo' stare a qualche euro dal suo totale
_ARROTONDAMENTO = Decimal(3)
_ZERO = Decimal(0)

# etichetta ridotta alle sole lettere (il PDF spezza le parole, «PRESTAZ IONI») -> chiave
_CE = {
    "ricavivenditeeprestazioni": "ce01", "variazionesemilavoratieprodotti": "ce02", "lavoriincorso": "ce03",
    "incrementiimmobilizperlavoriinterni": "ce03a", "altriricavieproventi": "ce04", "valoredellaproduzione": "T.VP",
    "materieprimesussidiariediconsumo": "ce05", "varrimmatprimeemerci": "ce10", "costiperservizi": "ce06",
    "valoreaggiunto": "T.VA", "costidelpersonale": "ce08", "risultatooperativolordo": "T.MOL",
    "ammortamenti": "ammortamenti", "altresvalutazionidelleimmobilizzazioni": "ce09c",
    "svalutazionedelcircolanteediverse": "ce09d", "accantonamentiperrischieoneridiversi": "ce11",
    "oneridiversidigestione": "ce12", "risultatooperativo": "T.RO", "proventifinanziari": "ce14",
    "interessiealtrionerifinanziari": "ce15", "utileperditasucambi": "ce16", "risultatocorrente": "T.CORRENTE",
    "oneristraordinariesvalutazionidiattivitafinanziarie": "ce17b",
    "proventistraordinarierivalutazionidiattivitafinanziarie": "ce17a", "risultatoanteimposte": "T.ANTE",
    "impostesulreddito": "ce20", "risultatodesercizio": "T.UTILE",
}
_SPA = {
    "immobilizzazionimateriali": "sp03", "immobilizzazioniimmateriali": "sp02", "immobilizzazionifinanziarie": "sp04",
    "attivoimmobilizzato": "T.IMMOBILIZZATO", "rimanenze": "sp05", "crediti": "sp06", "attivitafinanzarie": "sp08",
    "attivitafinanziarie": "sp08", "liquidita": "sp09", "attivocircolante": "T.CIRCOLANTE", "totaleattivo": "T.ATTIVO",
}
_SPP = {
    "capitaleeriserveindivisibili": "sp12e", "utilieserciziprecedenti": "sp12g", "risultatodesercizio": "sp13",
    "patrimonionetto": "T.PN", "tfr": "sp15", "fondiperrischieoneri": "sp14", "debitioltreilbt": "sp17",
    "passivoconsolidato": "T.CONSOLIDATO", "risorsepermanenti": "T.PERMANENTI", "debiticorrenti": "sp16",
    "passivocorrente": "T.CORRENTE", "totalepassivo": "T.PASSIVO",
}
_VOCI = {"CE": _CE, "SPA": _SPA, "SPP": _SPP}
# «di cui ...» sotto la sua voce: la sotto-voce, o None se il campo non la distingue
_DI_CUI = {
    ("sp04", "partecipazioni"): "sp04a", ("sp05", "immobilizzidestinatiallavendita"): None,
    ("sp06", "versoclienti"): "sp06a", ("sp17", "versobanche"): "sp17a", ("sp17", "versofornitori"): "sp17d",
    ("sp17", "previdenziali"): "sp17f", ("sp17", "tributari"): "sp17e", ("sp16", "versobanche"): "sp16a",
    ("sp16", "versofornitori"): "sp16d", ("sp16", "previdenziali"): "sp16f", ("sp16", "tributari"): "sp16e",
}
_TOTALI = {"CE": {"T.VP", "T.UTILE"}, "SPA": {"T.IMMOBILIZZATO", "T.CIRCOLANTE", "T.ATTIVO"},
           "SPP": {"T.PN", "T.CONSOLIDATO", "T.CORRENTE", "T.PASSIVO"}}


class _Rifiuto(Exception):
    def __init__(self, controllo: str, **dettagli):
        super().__init__(controllo)
        self.esito = {"controllo": controllo, **dettagli}


@dataclass(frozen=True)
class _Voce:
    sezione: str
    chiave: str                 # campo breve, «T....» per un totale, «di cui» risolto nella sotto-voce
    etichetta: str
    importi: tuple[Decimal, ...]
    padre: str | None = None    # la voce di un «di cui»


def _lettere(testo: str) -> str:
    t = unicodedata.normalize("NFKD", testo).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z]", "", t)


def _posti_degli_importi(parole: list[str]) -> dict[int, bool]:
    """Il posto di ogni importo della riga -> se il meno sta sul simbolo. Il simbolo segue l'importo («4250 €», la riga
    chiude col simbolo) o lo precede («€ 4.250», «-€ 12.300»), secondo la versione del report."""
    if parole and parole[-1] == "€":
        return {i: False for i in range(len(parole) - 1) if parole[i + 1] == "€" and _IMPORTO.match(parole[i])}
    return {i: parole[i - 1] == "-€" for i in range(1, len(parole)) if parole[i - 1] in _EURO and _IMPORTO.match(parole[i])}


def _valore(token: str, negativo: bool) -> Decimal:
    v = Decimal(token.replace(".", "").replace(",", "."))
    return -v if negativo else v


def _sezione(lettere: str) -> str | None:
    if lettere.startswith("statopatrimoniale"):
        return "SPA" if lettere.endswith("attivo") else "SPP" if lettere.endswith("passivo") else None
    return "CE" if lettere == "contoeconomico" else None


def _pagina_del_prospetto(doc: "fitz.Document") -> int | None:
    return next((n for n, p in enumerate(doc) if _FIRMA in _lettere(p.get_text())), None)


def presente(file_path: str | None) -> bool:
    """Il PDF porta il prospetto, anche in fondo a un report di molte pagine (il classificatore ne legge le prime)."""
    if not file_path:
        return False
    try:
        with fitz.open(file_path) as doc:
            return _pagina_del_prospetto(doc) is not None
    except Exception:  # noqa: BLE001 - un file illeggibile non e' di questa famiglia
        return False


def _righe(doc: "fitz.Document") -> tuple[list[_Voce], list[int]] | None:
    """Le voci del prospetto e gli anni delle colonne; None se il documento non e' di questa famiglia."""
    from importers.lettore.geometria import parole_pagina, righe_fisiche

    prima = _pagina_del_prospetto(doc)
    if prima is None:
        return None
    voci: list[_Voce] = []
    anni: list[int] = []
    sezione = aperta = None
    for n in range(prima, len(doc)):
        for r in righe_fisiche(parole_pagina(doc[n]), n + 1):
            parole = [w.testo.replace("\u2212", "-").strip() for w in r.parole if w.testo.strip()]
            valori = _posti_degli_importi(parole)
            etichetta = " ".join(w for i, w in enumerate(parole) if i not in valori and w not in _EURO)
            lettere = _lettere(etichetta)
            if not valori:
                sezione = _sezione(lettere) or sezione
                colonne = [int(w) for w in parole if _ANNO.match(w)]
                if lettere == "voce" and colonne:
                    if anni and colonne != anni:
                        raise _Rifiuto("colonne_diverse", colonne=colonne, prima=anni)
                    anni = colonne
                continue
            if sezione is None or not anni:
                continue
            if len(valori) != len(anni):
                raise _Rifiuto("riga_incompleta", didascalia=etichetta, sezione=sezione)
            importi = tuple(_valore(parole[i], valori[i]) for i in sorted(valori))
            if lettere.startswith("dicui"):
                chiave = (aperta, lettere[len("dicui"):])
                if chiave not in _DI_CUI:
                    raise _Rifiuto("riga_non_riconosciuta", didascalia=etichetta, sezione=sezione)
                if _DI_CUI[chiave] is not None:
                    voci.append(_Voce(sezione, _DI_CUI[chiave], etichetta, importi, aperta))
                continue
            if lettere not in _VOCI[sezione]:
                raise _Rifiuto("riga_non_riconosciuta", didascalia=etichetta, sezione=sezione)
            aperta = _VOCI[sezione][lettere]
            voci.append(_Voce(sezione, aperta, etichetta, importi))
            if aperta == "T.PASSIVO":
                return voci, anni       # dopo il prospetto ci sono grafici e note
    return (voci, anni) if voci else None


def _quadra(totale: str, stampato: Decimal, letto: Decimal) -> None:
    if abs(stampato - letto) > _ARROTONDAMENTO:
        raise _Rifiuto("totale_non_torna", totale=totale, stampato=str(stampato), letto=str(letto))


def _conto_economico(v: dict[str, Decimal]) -> dict[str, Decimal]:
    def c(*campi: str) -> Decimal:
        return sum((v.get(k, _ZERO) for k in campi), _ZERO)

    _quadra("CE.VP", v["T.VP"], c("ce01", "ce02", "ce03", "ce03a", "ce04"))
    # il segno di stampa della variazione delle materie lo dice il valore aggiunto: costo (B.11) o ricavo
    variazione = c("ce10")
    if variazione and "T.VA" not in v:
        raise _Rifiuto("segno_della_variazione_ignoto", importo=str(variazione))
    if "T.VA" in v:
        netto = v["T.VP"] - c("ce05", "ce06")
        if abs(v["T.VA"] - (netto - variazione)) > _ARROTONDAMENTO:
            variazione = -variazione
        _quadra("CE.VA", v["T.VA"], netto - variazione)
    operativi = c("ce05", "ce06", "ce08", "ammortamenti", "ce09c", "ce09d", "ce11", "ce12") + variazione
    ante = v["T.VP"] - operativi + c("ce14", "ce16", "ce17a") - c("ce15", "ce17b")
    parziali = {"T.MOL": v["T.VP"] - c("ce05", "ce06", "ce08") - variazione, "T.RO": v["T.VP"] - operativi,
                "T.CORRENTE": v["T.VP"] - operativi + c("ce14", "ce16") - c("ce15"), "T.ANTE": ante,
                "T.UTILE": ante - c("ce20")}
    for chiave, letto in parziali.items():
        if chiave in v:
            _quadra(f"CE.{chiave[2:]}", v[chiave], letto)
    ce = {k: x for k, x in v.items() if k.startswith("ce") and x}
    ce["ce10"] = variazione
    ce["ce09"] = c("ammortamenti", "ce09c", "ce09d")
    ce["ce17"] = c("ce17a") - c("ce17b")
    return {k: x for k, x in ce.items() if x}


def _stato_patrimoniale(attivo: dict[str, Decimal], passivo: dict[str, Decimal], di_cui: dict[str, dict[str, Decimal]]
                        ) -> tuple[dict[str, Decimal], list[dict], list[dict]]:
    """(campi brevi, scelte dichiarate, gruppi che valgono piu' delle loro voci)."""
    from importers.prospetto_sintetico import _secchio

    def a(*campi: str) -> Decimal:
        return sum((attivo.get(k, _ZERO) for k in campi), _ZERO)

    def p(*campi: str) -> Decimal:
        return sum((passivo.get(k, _ZERO) for k in campi), _ZERO)

    _quadra("SPA.IMMOBILIZZATO", a("T.IMMOBILIZZATO"), a("sp02", "sp03", "sp04"))
    _quadra("SPA.ATTIVO", a("T.ATTIVO"), a("T.IMMOBILIZZATO", "T.CIRCOLANTE"))
    _quadra("SPP.PN", p("T.PN"), p("sp12e", "sp12g", "sp13"))
    _quadra("SPP.CONSOLIDATO", p("T.CONSOLIDATO"), p("sp14", "sp15", "sp17"))
    _quadra("SPP.PASSIVO", p("T.PASSIVO"), p("T.PN", "T.CONSOLIDATO", "T.CORRENTE"))

    mancanti = []
    for nome, lato, stampato, letto in (
            ("ATTIVO CIRCOLANTE", "attivo", a("T.CIRCOLANTE"), a("sp05", "sp06", "sp08", "sp09")),
            ("PASSIVO CORRENTE", "passivo", p("T.CORRENTE"), p("sp16"))):
        if letto - stampato > _ARROTONDAMENTO:
            _quadra(nome, stampato, letto)      # le voci superano il gruppo: non e' massa senza riga
        if stampato - letto > _ARROTONDAMENTO:
            mancanti.append({"gruppo": nome, "lato": lato, "stampato": str(stampato), "voci": str(letto),
                             "mancano": str(stampato - letto)})

    bs: dict[str, Decimal] = {}
    scelte: list[dict] = []
    for campo, valore in (*attivo.items(), *passivo.items()):
        if campo.startswith("T.") or campo in ("sp12e", "sp12g") or not valore:
            continue
        bs[campo] = valore
        dettagli = {k: x for k, x in di_cui.get(campo, {}).items() if x}
        bs.update(dettagli)
        resto = valore - sum(dettagli.values(), _ZERO)
        if dettagli and (resto if valore > 0 else -resto) < -_ARROTONDAMENTO:
            raise _Rifiuto("di_cui_oltre_la_voce", campo=campo, voce=str(valore))
        if not resto:
            continue
        secchio = f"{campo}g" if dettagli and campo in ("sp06", "sp16", "sp17") else _secchio(campo)
        if secchio:
            bs[secchio] = bs.get(secchio, _ZERO) + resto
            scelte.append({"voce": campo, "campo": secchio, "importo": str(resto)})
    bs["sp12e"], bs["sp12g"] = p("sp12e"), p("sp12g")
    bs["sp12"] = bs["sp12e"] + bs["sp12g"]
    if bs["sp12e"]:
        scelte.append({"voce": "capitale e riserve indivisibili", "campo": "sp12e", "importo": str(bs["sp12e"])})
    return {k: x for k, x in bs.items() if x}, scelte, mancanti


def _anno(voci: list[_Voce], i: int) -> dict:
    per_sezione: dict[str, dict[str, Decimal]] = {"CE": {}, "SPA": {}, "SPP": {}}
    di_cui: dict[str, dict[str, Decimal]] = {}
    for x in voci:
        dove = di_cui.setdefault(x.padre, {}) if x.padre else per_sezione[x.sezione]
        if x.chiave in dove:
            raise _Rifiuto("voce_ripetuta", didascalia=x.etichetta, sezione=x.sezione)
        dove[x.chiave] = x.importi[i]
    for sezione, totali in _TOTALI.items():
        mancano = sorted(totali - per_sezione[sezione].keys())
        if mancano:
            raise _Rifiuto("manca_un_totale", sezione=sezione, totale=mancano[0][2:])
    ce = _conto_economico(per_sezione["CE"])
    bs, scelte, mancanti = _stato_patrimoniale(per_sezione["SPA"], per_sezione["SPP"], di_cui)
    return {"bs": bs, "ce": ce, "approssimazioni": scelte, "voci_non_stampate": mancanti,
            "stampati": {"totale_attivo": per_sezione["SPA"]["T.ATTIVO"],
                         "totale_passivo": per_sezione["SPP"]["T.PASSIVO"]}}


def estrai(file_path: str) -> Optional[dict]:
    """None se il documento non e' di questa famiglia. Altrimenti ``{"bs", "ce", "stampati", "approssimazioni",
    "voci_non_stampate", "anno", "precedente"}`` (codici brevi, importi ``Decimal``) o ``{"rifiuto": ...}``."""
    try:
        with fitz.open(file_path) as doc:
            lette = _righe(doc)
        if lette is None:
            return None
        voci, anni = lette
        ordine = sorted(range(len(anni)), key=lambda i: -anni[i])
        out = {**_anno(voci, ordine[0]), "anno": anni[ordine[0]], "precedente": None}
    except _Rifiuto as r:
        return {"rifiuto": r.esito}
    if len(ordine) > 1:
        try:
            out["precedente"] = {**_anno(voci, ordine[1]), "anno": anni[ordine[1]]}
        except _Rifiuto as r:
            out["precedente"] = {"rifiuto": r.esito, "anno": anni[ordine[1]]}
    return out
