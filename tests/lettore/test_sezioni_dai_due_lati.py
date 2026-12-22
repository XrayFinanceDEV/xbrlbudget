"""Le sezioni di un elenco di conti a sezioni contrapposte senza titoli «Stato patrimoniale» / «Conto economico»
(giro di dicembre 2026, causa «subtotali-sommati-alle-foglie»): la testata coi due lati della sezione la apre
(«Attività / Passività», «Costi / Ricavi», o le testate di colonna «Conto costi ... Saldo ricavi»), e il totale
passivo stampato senza il risultato, stampato sotto di lui, si confronta col passivo composto piu' il risultato.
Senza, ogni riga prendeva la sezione del «Totale costi» in fondo al documento (tutto CE, `senza_foglie_sp`).
Importi e nomi inventati."""
from decimal import Decimal as D

from importers.lettore import leggi_pdf
from importers.lettore.foglie import Ancora, ancore, colonne_utili, foglie_contabili
from importers.lettore.geometria import Parola, RigaFisica
from importers.lettore.percorso import _foglie_non_in_pari, passivo_col_risultato
from importers.lettore.profilo import _titolo_dai_due_lati
from tests.lettore.pdf_sintetico import scrivi_pdf


def _riga(testo):
    parole, x = [], 30.0
    for t in testo.split():
        parole.append(Parola(x, 100, x + 6 * len(t), 108, t))
        x += 6 * len(t) + 30
    return RigaFisica(1, 100.0, parole)


def test_la_testata_coi_due_lati_apre_la_sezione():
    assert _titolo_dai_due_lati(_riga("Attività Passività")) == "SP"
    assert _titolo_dai_due_lati(_riga("Costi Ricavi")) == "CE"
    assert _titolo_dai_due_lati(_riga(
        "Pagina Conto costi Descrizione costi Saldo costi Conto ricavi Descrizione ricavi Saldo ricavi")) == "CE"
    assert _titolo_dai_due_lati(_riga("Conto attività Saldo attività Conto passività Saldo passività")) == "SP"


def test_un_lato_solo_o_altre_parole_non_aprono_nulla():
    assert _titolo_dai_due_lati(_riga("Passività")) is None           # a meta' di un CE resta un conto
    assert _titolo_dai_due_lati(_riga("Costi Passività")) is None      # due sezioni diverse
    assert _titolo_dai_due_lati(_riga("Ratei passivi Risconti attivi")) is None
    assert _titolo_dai_due_lati(_riga("Saldi dell'esercizio")) is None


def _pagine():
    sp = [(40, 60, "Attività"), (440, 60, "Passività")]
    righe_sp = [("Immobilizzazioni", "1.000,00", "Patrimonio netto", "600,00"),
                ("1010001 Impianti", "600,00", "2010001 Capitale sociale", "400,00"),
                ("1010002 Attrezzature", "400,00", "2010002 Riserva legale", "200,00"),
                ("Crediti", "500,00", "Debiti", "800,00"),
                ("1020001 Clienti", "300,00", "2020001 Fornitori", "500,00"),
                ("1020002 Altri crediti", "200,00", "2020002 Erario c/ritenute", "300,00")]
    y = 80
    for ls, vs, ld, vd in righe_sp:
        sp += [(40, y, ls), (400, y, vs), (440, y, ld), (800, y, vd)]
        y += 16
    sp += [(40, y, "Stato patrimoniale attivo totale"), (400, y, "1.500,00"),
           (440, y, "Stato patrimoniale passivo totale"), (800, y, "1.400,00")]
    sp += [(440, y + 16, "Risultato d'esercizio"), (800, y + 16, "100,00")]
    ce = [(40, 60, "Costi"), (440, 60, "Ricavi")]
    righe_ce = [("Costi per servizi", "900,00", "Valore della produzione", "1.000,00"),
                ("3010001 Consulenze", "600,00", "4010001 Vendite Italia", "700,00"),
                ("3010002 Manutenzioni", "300,00", "4010002 Vendite estero", "300,00")]
    y = 80
    for ls, vs, ld, vd in righe_ce:
        ce += [(40, y, ls), (400, y, vs), (440, y, ld), (800, y, vd)]
        y += 16
    ce += [(40, y, "Totale costi"), (400, y, "900,00"), (440, y, "Totale ricavi"), (800, y, "1.000,00"),
           (40, y + 16, "Risultato d'esercizio"), (400, y + 16, "100,00")]
    return [sp, ce]


def test_elenco_contrapposto_senza_titoli_di_sezione(tmp_path):
    p = tmp_path / "due_sezioni.pdf"
    scrivi_pdf(p, _pagine(), larghezza=845, altezza=595)
    doc = leggi_pdf(str(p))
    corrente, _ = colonne_utili(doc)
    foglie = foglie_contabili(doc, corrente)
    sezioni = {f.etichetta: f.sezione for f in foglie}
    assert sezioni.get("Impianti") == "SP" and sezioni.get("Fornitori") == "SP", sezioni
    assert sezioni.get("Consulenze") == "CE" and sezioni.get("Vendite Italia") == "CE", sezioni
    anc = ancore(doc, corrente)
    assert _foglie_non_in_pari(foglie, anc) is None


def test_passivo_stampato_senza_il_risultato():
    anc = [Ancora("attivo", D("1500"), "a", ()), Ancora("passivo", D("1400"), "p", ()),
           Ancora("utile", D("100"), "u", ())]
    diag: dict = {}
    nuove = {a.chiave: a.importo for a in passivo_col_risultato(anc, diag)}
    assert nuove == {"attivo": D("1500"), "passivo": D("1500"), "utile": D("100")}
    assert diag["passivo_stampato_senza_risultato"] == [{"passivo": "1400", "risultato": "100", "attivo": "1500"}]


def test_passivo_che_contiene_gia_il_risultato_non_cambia():
    anc = [Ancora("attivo", D("1500"), "a", ()), Ancora("passivo", D("1500"), "p", ()),
           Ancora("utile", D("100"), "u", ())]
    assert passivo_col_risultato(anc) == anc
    # tre totali che non tornano: nessuna ipotesi
    anc = [Ancora("attivo", D("1500"), "a", ()), Ancora("passivo", D("1390"), "p", ()),
           Ancora("utile", D("100"), "u", ())]
    assert passivo_col_risultato(anc) == anc
