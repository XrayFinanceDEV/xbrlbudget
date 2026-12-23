"""Il prospetto aggregato in coda a una «Analisi di bilancio» di Formula Finance (dicembre 2026: 90ab, dfa5, ca67; 1717
e 1720 dello stesso formato). Etichette fisse, tre esercizi, importi interi col simbolo dell'euro. Prima lo leggeva il
modello: prendeva l'anno prima dove l'importo non ha il punto («4250 €»), perdeva le voci con le sotto-voci a zero e
l'utile non era quello stampato. Importi e nomi inventati."""
from decimal import Decimal as D

import fitz
import pytest

from importers.bilancio_classifier import ROUTE_IVCEE, classify_bilancio
from importers.import_pdf.verdetti import _snello_squadrato_reason
from importers.import_snello.deterministico import tentativo
from importers.prospetto_analisi import estrai

_ANNI = (2025, 2024)
# circolante e passivo corrente valgono piu' delle loro voci: +1.500 e +700 (i ratei, che il prospetto non ha)
_CE = [("RICAVI VENDITE E PRESTAZ IONI", 200000, 180000), ("Variazione semilavorati e prodotti", 0, 0),
       ("Lavori in corso", 0, 0), ("Incrementi immobiliz. per lavori interni", 0, 0),
       ("Altri ricavi e proventi", 4250, 12300), ("VALORE DELLA PRODUZ IONE", 204250, 192300),
       ("Materie prime, sussidiarie,di consumo", 60000, 55000), ("Var rim mat prime e merci", -3000, 1000),
       ("Costi per servizi", 50000, 48000), ("VALORE AGGIUNTO", 97250, 88300), ("Costi del personale", 70000, 68000),
       ("RISULTATO OPERATIVO LORDO", 27250, 20300), ("Ammortamenti", 9000, 8000),
       ("Altre svalutazioni delle immobilizzazioni", 0, 0), ("Svalutazione del circolante e diverse", 500, 0),
       ("Accantonamenti per rischi e oneri diversi", 0, 0), ("Oneri diversi di gestione", 2750, 2300),
       ("RISULTATO OPERATIVO", 15000, 10000), ("Proventi finanziari", 17, 0),
       ("Interessi e altri oneri finanziari", 5017, 4000), ("Utile/perdita su cambi", 0, 0),
       ("RISULTATO CORRENTE", 10000, 6000), ("Oneri straordinari e svalutazioni di attività finanziarie", 0, 0),
       ("Proventi straordinari e rivalutazioni di attività finanziarie", 0, 0),
       ("RISULTATO ANTE IMPOSTE", 10000, 6000), ("Imposte sul reddito", 3000, 2000), ("RISULTATO D'ESERCIZ IO", 7000, 4000)]
_SPA = [("Immobilizzazioni materiali", 80000, 85000), ("Immobilizzazioni immateriali", 5000, 6000),
        ("Immobilizzazioni finanziarie", 0, 0), ("di cui partecipazioni", 0, 0), ("ATTIVO IMMOBILIZ Z ATO", 85000, 91000),
        ("Rimanenze", 13000, 10000), ("di cui immobilizzi destinati alla vendita", 0, 0), ("Crediti", 60000, 50000),
        ("di cui verso clienti", 52000, 45000), ("Attività finanzarie", 0, 0), ("Liquidità", 20500, 9000),
        ("ATTIVO CIRCOLANTE", 95000, 69000), ("TOTALE ATTIVO", 180000, 160000)]
_SPP = [("Capitale e riserve indivisibili", 40000, 36000), ("Utili esercizi precedenti", 0, 0),
        ("Risultato d`esercizio", 7000, 4000), ("PATRIMONIO NETTO", 47000, 40000), ("TFR", 15000, 14000),
        ("Fondi per rischi e oneri", 0, 0), ("Debiti oltre il b.t.", 30000, 35000), ("di cui verso banche", 30000, 35000),
        ("di cui previdenziali", 0, 0), ("di cui tributari", 0, 0), ("PASSIVO CONSOLIDATO", 45000, 49000),
        ("RISORSE PERMANENTI", 92000, 89000), ("Debiti Correnti", 87300, 71000), ("di cui verso banche", 40000, 30000),
        ("di cui verso fornitori", 30000, 28000), ("di cui previdenziali", 3311, 3000), ("di cui tributari", 6000, 5000),
        ("PASSIVO CORRENTE", 88000, 71000), ("TOTALE PASSIVO", 180000, 160000)]


def _stampa(v, davanti):
    if davanti:     # la versione nuova: «€ 4.250», «−€ 3.000»
        return ("−€ " if v < 0 else "€ ") + f"{abs(v):,}".replace(",", ".")
    testo = f"{abs(v):,}".replace(",", ".") if abs(v) >= 10000 else str(abs(v))     # «4250 €», «12.300 €»
    return ("-" if v < 0 else "") + testo + " €"


def _pdf(tmp_path, *, davanti=False, cambia=None, prima=0, aggiungi=(), nome="p.pdf"):
    """Il prospetto su tre pagine, dopo `prima` pagine di report. `cambia`: {(sezione, etichetta): (importi)}."""
    doc, font = fitz.open(), fitz.Font("helv")
    for n in range(prima):
        pagina = doc.new_page()
        pagina.insert_text((40, 60), f"Conto economico in crescita, commento alla pagina {n + 1}", fontsize=9)
    sezioni = [("CE", "CONTO ECONOMICO", _CE), ("SPA", "STATO PAT RIMONIALE - AT T IVO", _SPA),
               ("SPP", "STATO PAT RIMONIALE - PASSIVO", _SPP)]
    for k, (sezione, titolo, voci) in enumerate(sezioni):
        pagina = doc.new_page()
        tw, y = fitz.TextWriter(pagina.rect), 60
        if k == 0:
            tw.append((40, 40), "Dati di bilancio aggregati secondo la direttiva CEE IV", font, 9)
        tw.append((40, y), titolo, font, 9)
        tw.append((40, y + 16), "Voce", font, 9)
        for j, anno in enumerate(_ANNI):
            tw.append((380 + 90 * j, y + 16), str(anno), font, 9)
        y += 32
        for etichetta, *importi in [*voci, *(a[1:] for a in aggiungi if a[0] == sezione)]:
            importi = (cambia or {}).get((sezione, etichetta), importi)
            tw.append((40, y), etichetta, font, 9)
            for j, v in enumerate(importi):
                tw.append((380 + 90 * j, y), _stampa(v, davanti), font, 9)
            y += 16
        tw.write_text(pagina)
    percorso = str(tmp_path / nome)
    doc.save(percorso)
    return percorso


@pytest.mark.parametrize("davanti", [False, True])
def test_si_legge_a_regole_nelle_due_versioni(tmp_path, davanti):
    letto = estrai(_pdf(tmp_path, davanti=davanti))
    assert letto.get("rifiuto") is None and letto["anno"] == 2025
    bs, ce = letto["bs"], letto["ce"]
    assert ce["ce04"] == D(4250) and ce["ce14"] == D(17)                 # non l'anno prima (12.300)
    assert ce["ce09"] == D(9500) and ce["ce09d"] == D(500)               # gli ammortamenti non spariscono
    assert ce["ce10"] == D(-3000)                                        # il segno lo prova il valore aggiunto
    assert bs["sp13"] == D(7000) and bs["sp12"] == bs["sp12e"] == D(40000)
    assert (bs["sp06"], bs["sp06a"], bs["sp06g"]) == (D(60000), D(52000), D(8000))
    assert (bs["sp16"], bs["sp16a"], bs["sp16d"], bs["sp16e"], bs["sp16f"], bs["sp16g"]) == (
        D(87300), D(40000), D(30000), D(6000), D(3311), D(7989))
    assert bs["sp17"] == bs["sp17a"] == D(30000) and "sp17g" not in bs
    assert bs["sp03"] == bs["sp03b"] == D(80000)                         # come `prospetto_sintetico`
    assert letto["voci_non_stampate"] == [
        {"gruppo": "ATTIVO CIRCOLANTE", "lato": "attivo", "stampato": "95000", "voci": "93500", "mancano": "1500"},
        {"gruppo": "PASSIVO CORRENTE", "lato": "passivo", "stampato": "88000", "voci": "87300", "mancano": "700"}]


def test_la_massa_senza_voce_si_dichiara_e_non_si_attribuisce(tmp_path):
    esito = tentativo(_pdf(tmp_path))
    assert esito["adottato"] and esito["parser"] == "prospetto_analisi" and esito["esito"] == "squadrato"
    assert esito["tappo"] is None and esito["misura"]["scarto_sp"] == D("-800.00") and esito["misura"]["scarto_ce"] == 0
    assert "sp10_ratei_risconti_attivi" not in esito["bs"] and "sp18_ratei_risconti_passivi" not in esito["bs"]
    # il 2024 stampa un passivo senza ratei e un attivo che vale le sue voci: quadra, e si importa
    assert esito["prior_stato"] == "letto" and esito["anno_precedente"] == 2024
    assert esito["prior_ce"]["ce04_altri_ricavi"] == D("12300.00")
    avviso = _snello_squadrato_reason({"causa": esito["causa"], "contraddizioni": esito["contraddizioni"],
                                       "misura": {"corrente": esito["misura"]}})
    for atteso in ("«ATTIVO CIRCOLANTE» vale €95.000,00", "€93.500,00", "mancano €1.500,00", "«PASSIVO CORRENTE»",
                   "mancano €700,00", "ratei e risconti", "Rettifiche"):
        assert atteso in avviso


def test_un_prospetto_completo_quadra_senza_dichiarare_nulla(tmp_path):
    esito = tentativo(_pdf(tmp_path, cambia={
        ("SPA", "ATTIVO CIRCOLANTE"): (93500, 69000), ("SPA", "TOTALE ATTIVO"): (178500, 160000),
        ("SPP", "Debiti Correnti"): (86500, 71000), ("SPP", "PASSIVO CORRENTE"): (86500, 71000),
        ("SPP", "TOTALE PASSIVO"): (178500, 160000)}))
    assert esito["adottato"] and esito["esito"] == "ok" and "contraddizioni" not in esito


@pytest.mark.parametrize("cambia, controllo", [
    ({("CE", "RISULTATO D'ESERCIZ IO"): (7100, 4000)}, "totale_non_torna"),
    ({("SPA", "Rimanenze"): (23000, 10000)}, "totale_non_torna"),             # le voci superano il gruppo
    ({("SPP", "PATRIMONIO NETTO"): (48000, 40000)}, "totale_non_torna"),
    ({("SPA", "di cui verso clienti"): (62000, 45000)}, "di_cui_oltre_la_voce"),
])
def test_ogni_altro_totale_deve_tornare(tmp_path, cambia, controllo):
    pdf = _pdf(tmp_path, cambia=cambia)
    assert estrai(pdf)["rifiuto"]["controllo"] == controllo
    assert tentativo(pdf).get("parser") != "prospetto_analisi" or not tentativo(pdf)["adottato"]


def test_una_voce_sconosciuta_rifiuta(tmp_path):
    letto = estrai(_pdf(tmp_path, aggiungi=[("CE", "Voce mai vista", 10, 10)]))
    assert letto["rifiuto"]["controllo"] == "riga_non_riconosciuta"


def test_il_report_intero_col_prospetto_in_fondo_si_riconosce(tmp_path):
    # dfa5: venti pagine di grafici e commenti, il classificatore ne legge quattordici e rifiutava il file
    pdf = _pdf(tmp_path, prima=20)
    with fitz.open(pdf) as doc:
        testo = "".join(p.get_text() for p in doc[:14])
    assert classify_bilancio(file_path=pdf, text=testo).route == ROUTE_IVCEE
    assert tentativo(pdf)["parser"] == "prospetto_analisi"
    vuoto = str(tmp_path / "v.pdf")
    with fitz.open() as doc:
        doc.new_page().insert_text((40, 60), "Relazione commerciale", fontsize=9)
        doc.save(vuoto)
    assert classify_bilancio(file_path=vuoto, text="Relazione commerciale").route != ROUTE_IVCEE
