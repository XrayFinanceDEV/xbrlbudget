"""Lettore, i sospesi del collaudo di dicembre 2026. Importi e nomi inventati.

- il mastro centrato con un solo sotto-mastro al margine; la voce all'euro che trova il suo conto al centesimo;
- la colonna dei conti stampata rientrata rispetto a quella dei mastri;
- il conto economico a blocchi «Costi … Totale Costi», «Ricavi … Totale Ricavi»;
- lo schema all'euro sopra i conti al centesimo: valgono i conti;
- i conti del netto e dei fondi rischi che il nome smentisce."""
import pytest
from decimal import Decimal as D

from importers.lettore import leggi_importo
from importers.lettore.classifica import Classe
from importers.lettore.colonne import Colonna
from importers.lettore.componi import componi
from importers.lettore.foglie import Ancora, Foglia, _versi_dai_titoli
from importers.lettore.righe import Riga, _unisci_colonne_rientrate
from importers.lettore.sospetti import Conto, conti_sospetti
from tests.lettore.test_totali import _documento


def _figli(doc, etichetta, colonna=0):
    per_id = {r.id: r.etichetta for r in doc.righe}
    riga = next(r for r in doc.righe if r.etichetta == etichetta)
    return [per_id[f] for f in riga.figli.get(colonna, ())]


# --------------------------------------------------------------------------------------
# Totali e parentela
# --------------------------------------------------------------------------------------

def _mastri_centrati(gruppi):
    righe = []
    for n, (mastro, totale, figli) in enumerate(gruppi, 1):
        righe.append((49, f"{n}0", mastro, totale))
        righe += [(18, f"{n}0{k}", nome, v) for k, (nome, v) in enumerate(figli, 1)]
    return righe


_DUE_GRUPPI = [("COSTI PER SERVIZI", "300,00", [("Energia", "100,00"), ("Consulenze", "200,00")]),
               ("GODIMENTO DI TERZI", "90,00", [("Affitti", "50,00"), ("Noleggi", "40,00")])]


def test_il_mastro_centrato_con_un_solo_sotto_mastro_ne_e_il_padre():
    doc = _documento(_mastri_centrati(_DUE_GRUPPI + [("ONERI DIVERSI", "70,00", [("Bolli e diritti", "70,00")])]),
                     sezione="CE", tipo="elenco")
    assert _figli(doc, "ONERI DIVERSI") == ["Bolli e diritti"]


def test_senza_gruppi_che_mostrino_l_impaginazione_il_rientro_ferma_ancora():
    doc = _documento(_mastri_centrati([("ONERI DIVERSI", "70,00", [("Bolli e diritti", "70,00")])]),
                     sezione="CE", tipo="elenco")
    assert _figli(doc, "ONERI DIVERSI") == []


# --------------------------------------------------------------------------------------
# La stessa colonna a due rientri
# --------------------------------------------------------------------------------------

def _due_rientri(gruppi, *, x_conti=34.0):
    """Mastri a x=13 con l'importo nella colonna 1, conti a `x_conti` con l'importo nella colonna 0."""
    righe, k = [], 0
    for n, (mastro, conti) in enumerate(gruppi, 1):
        for codice, x, col, v in [(f"{n}0", 13.0, 1, mastro)] + [(f"{n}0{j}", x_conti, 0, c) for j, c in enumerate(conti)]:
            k += 1
            righe.append(Riga(id=f"p1r{k}U", pagina=1, y=100.0 + k, lato="U", sezione="SP", codice=codice,
                              etichetta=f"conto {codice}", celle={col: leggi_importo(v)}, intestazione=False, x=x,
                              x_etichetta=None))
    colonne = [Colonna(c, 390.0 + 26 * c, "U", "esercizio", None, None, None, False) for c in (0, 1)]
    return righe, colonne


_GRUPPI = [("30,00", ["10,00", "20,00"]), ("70,00", ["30,00", "40,00"]), ("11,00", ["5,00", "6,00"]),
           ("9,00", ["9,00"]), ("8,00", ["8,00"])]


def test_conti_rientrati_e_mastri_sono_una_colonna_sola():
    righe, colonne = _due_rientri(_GRUPPI)
    avvisi = []
    _unisci_colonne_rientrate(righe, colonne, avvisi)
    assert colonne[0].ruolo == "gemella" and colonne[0].gemella_di == 1 and colonne[1].corrente
    assert all(set(r.celle) == {1} for r in righe) and len(avvisi) == 1


def test_senza_la_prova_delle_somme_le_colonne_restano_due():
    righe, colonne = _due_rientri([("31,00", c) for _, c in _GRUPPI])
    _unisci_colonne_rientrate(righe, colonne, [])
    assert [c.ruolo for c in colonne] == ["esercizio", "esercizio"]


def test_dare_e_avere_allo_stesso_rientro_restano_due_colonne():
    righe, colonne = _due_rientri(_GRUPPI, x_conti=13.0)
    _unisci_colonne_rientrate(righe, colonne, [])
    assert [c.ruolo for c in colonne] == ["esercizio", "esercizio"]


# --------------------------------------------------------------------------------------
# Conto economico a blocchi
# --------------------------------------------------------------------------------------

def _blocchi(totale_costi="150,00", titolo_ricavi="Ricavi"):
    stampate = [("Costi", None), ("Consulenze", "100,00"), ("Costi", None), ("Viaggi", "50,00"),
                ("Totale Costi", totale_costi), ("Utile del periodo", "90,00"), (titolo_ricavi, None),
                ("Prestazioni", "240,00"), ("Totale Ricavi", "240,00")]
    righe, foglie = [], []
    for k, (nome, v) in enumerate(stampate):
        conto = nome in ("Consulenze", "Viaggi", "Prestazioni")
        celle = {0: leggi_importo(v)} if v else {}
        righe.append(Riga(id=f"r{k}", pagina=1, y=float(k), lato="U", sezione="CE", codice="70.01" if conto else "",
                          etichetta=nome, celle=celle, intestazione=not celle, x=10.0, x_etichetta=None))
        if conto:
            foglie.append(Foglia(f"r{k}", nome, "70.01", "U", "CE", celle[0].valore, None, (), None, None))
    return righe, foglie


def test_il_titolo_e_il_totale_del_blocco_danno_il_verso_ai_conti():
    righe, foglie = _blocchi()
    assert [f.verso_ce for f in _versi_dai_titoli(None, righe, foglie)] == ["costo", "costo", "ricavo"]


def test_un_blocco_che_non_torna_non_da_nessun_verso():
    righe, foglie = _blocchi(totale_costi="151,00")
    assert _versi_dai_titoli(None, righe, foglie) == foglie


def test_un_conto_fuori_dai_blocchi_o_un_verso_contrario_ferma_tutto():
    righe, foglie = _blocchi(titolo_ricavi="Altro")
    assert _versi_dai_titoli(None, righe, foglie) == foglie
    righe, foglie = _blocchi()
    foglie[0] = Foglia(*[getattr(foglie[0], c) for c in ("id", "etichetta", "codice", "lato", "sezione", "importo",
                                                         "percorso_legale", "antenati")], "ricavo", None)
    assert _versi_dai_titoli(None, righe, foglie) == foglie


# --------------------------------------------------------------------------------------
# Schema all'euro, conti al centesimo
# --------------------------------------------------------------------------------------

def _foglia(id, importo, lato="L", sezione="SP", verso=None, etichetta="Voce", codice="10.1"):
    return Foglia(id, etichetta, codice, lato, sezione, D(importo), None, (), verso, None)


def _al_centesimo(riserva="2"):
    foglie = [_foglia("a", "1000.40"), _foglia("p", "900.00", "R"), _foglia("r", "100.40", "R", "CE", "ricavo"),
              _foglia("e", riserva, "R", etichetta="Altre riserve", codice="")]
    classi = {"a": Classe("sp06", None, "modello"), "p": Classe("sp16", None, "modello"),
              "r": Classe("ce01", None, "modello"), "e": Classe("sp12", "sp12e", "modello")}
    return foglie, classi, [Ancora("utile", D("100"), "u", ())]


def test_la_riserva_di_arrotondamento_cede_ai_conti_al_centesimo():
    c = componi(*_al_centesimo())
    assert c.bs["sp13_utile_perdita"] == D("100.40") and c.sbilancio == 0 and c.chiusure == []
    assert any("arrotondamento all'euro" in s for s in c.scelte)


def test_una_riserva_oltre_dieci_euro_non_e_un_arrotondamento():
    c = componi(*_al_centesimo(riserva="12"))
    assert c.bs["sp12e_altre_riserve"] == D("12")


# --------------------------------------------------------------------------------------
# Conti sospetti nel netto e fra i fondi rischi
# --------------------------------------------------------------------------------------

def _c(nome, campo, importo="100", mastri=()):
    return Conto(nome, nome, tuple(mastri), campo, D(importo))


def test_un_fondo_comunque_scritto_nel_netto_si_nomina():
    for nome in ("F,DO AMM. IMPIANTI", "F..DO AMM.TO MOBILI", "F/AMM. AUTOCARRI", "Fondo ammortamento software",
                 "F.DO SVALUTAZIONE PARTECIPAZIONI"):
        assert [s["conto"] for s in conti_sospetti([_c(nome, "sp12e")])] == [nome], nome
    assert conti_sospetti([_c("Impianti", "sp12e", mastri=("PASSIVO", "FONDI AMMORTAMENTO"))])
    assert conti_sospetti([_c("Fondo ammortamento mobili", "sp14d")])


def test_un_conto_del_netto_col_nome_del_cespite_si_nomina():
    cespite = _c("AUTOCARRI", "sp03d", "500")
    assert conti_sospetti([cespite, _c("F/ AUTOCARRI", "sp12e", "300")])
    # piu' grande del cespite: non e' il suo fondo
    assert conti_sospetti([cespite, _c("AUTOCARRI", "sp12e", "900")]) == []


def test_riserve_utili_e_fondi_veri_non_sono_sospetti():
    veri = [_c("Fondo riserva svalutazione crediti", "sp12e"), _c("Riserva legale", "sp12c"), _c("Capitale sociale", "sp11"),
            _c("Utile portato a nuovo", "sp12g"), _c("Riserva di rivalutazione immobili", "sp12b"),
            _c("Fondo rischi cause in corso", "sp14d"), _c("Fondo svalutazione crediti", "sp14d"),
            _c("Fondo imposte differite", "sp14b"), _c("IMMOBILI", "sp03a", "9000")]
    assert conti_sospetti(veri) == []
    # lo stesso fondo gia' nettato fra le immobilizzazioni non e' un sospetto
    assert conti_sospetti([_c("Fondo ammortamento mobili", "sp03d", "-100")]) == []


# --------------------------------------------------------------------------------------
# Effetti all'incasso e acconti dei clienti
# --------------------------------------------------------------------------------------

def _conto_sp(id, nome, lato, *mastri):
    return Foglia(id, nome, "", lato, "SP", D("10.00"), None, (), mastri=mastri)


def test_gli_effetti_all_incasso_sono_crediti_e_la_banca_sbf_resta_liquidita():
    from importers.lettore.classifica import effetti_fra_i_crediti
    foglie = [_conto_sp("effetti", "Effetti SBF Banca Alfa", "L", "BANCHE S.B.F."),
              _conto_sp("ricevute", "RICEVUTE BANCARIE", "L", "BANCHE"),
              _conto_sp("banca", "BANCA ALFA SBF", "L", "DEPOSITI BANCARI"),
              _conto_sp("mastro", "BANCA ALFA SBF", "L", "ATTIVITA'", "ALTRI CREDITI V/CLIENTI"),
              _conto_sp("saldo", "Saldo effettivo di cassa", "L", "CASSA"),
              _conto_sp("legge", "Effetti attivi", "L", "IV - Disponibilita' liquide")]
    classi = {f.id: Classe("sp09", None, "modello") for f in foglie}
    out, scelte = effetti_fra_i_crediti(foglie, classi, [Ancora("sp09", D("10.00"), "r", ("legge",))])
    assert {k: (c.macro, c.dettaglio) for k, c in out.items() if c.macro != "sp09"} == {
        "effetti": ("sp06", "sp06a"), "ricevute": ("sp06", "sp06a"), "mastro": ("sp06", "sp06a")} and len(scelte) == 3


def test_i_conti_del_mastro_acconti_non_sono_mai_fornitori():
    from importers.lettore.classifica import acconti_fra_gli_altri_debiti
    foglie = [_conto_sp("a", "Rossi Mario", "R", "DEBITI", "Anticipi da clienti"),
              _conto_sp("b", "CLIENTI C/CAPARRE", "R", "ACCONTI"),
              _conto_sp("c", "Beta Srl", "R", "FORNITORI C/ACCONTI"), _conto_sp("d", "Gamma Srl", "R", "FORNITORI"),
              _conto_sp("e", "Banca Alfa", "R", "ACCONTI")]
    classi = {i: Classe("sp16", "sp16d", "modello") for i in "abcd"} | {"e": Classe("sp16", "sp16a", "modello")}
    out, _ = acconti_fra_gli_altri_debiti(foglie, classi)
    assert {k: c.dettaglio for k, c in out.items()} == {"a": "sp16g", "b": "sp16g", "c": "sp16d", "d": "sp16d",
                                                         "e": "sp16a"}


# --------------------------------------------------------------------------------------
# Regola D9: le spese bancarie stampate fra i servizi restano nei servizi
# --------------------------------------------------------------------------------------

def _costo(id, nome, *mastri, verso="costo"):
    return Foglia(id, nome, "", "L", "CE", D("10.00"), None, (), verso_ce=verso, mastri=mastri)


def test_le_spese_bancarie_sotto_un_mastro_di_servizi_restano_nei_servizi():
    from importers.lettore.classifica import spese_bancarie_nei_servizi
    foglie = [_costo("banca", "Spese bancarie", "TOTALE COSTI", "COSTI PER SERVIZI", "Altri servizi amministrativi"),
              _costo("incasso", "Commissioni di incasso", "COSTI PER SERVIZI"),
              _costo("finanziari", "Commissioni bancarie", "TOTALE COSTI", "ONERI FINANZIARI", "SERVIZI BANCARI"),
              _costo("interessi", "Interessi passivi di conto", "COSTI PER SERVIZI"),
              _costo("generali", "Oneri bancari", "TOTALE COSTI", "COSTI DI AMMINISTRAZIONE"),
              _costo("ricavo", "Interessi attivi", "PRESTAZIONI DI SERVIZI", verso="ricavo"),
              _costo("altro", "Consulenze", "COSTI PER SERVIZI")]
    classi = {f.id: Classe("ce15", None, "modello") for f in foglie} | {"altro": Classe("ce06", None, "modello")}
    out, scelte = spese_bancarie_nei_servizi(foglie, classi)
    assert {k for k, c in out.items() if c.macro == "ce06"} == {"banca", "incasso", "altro"} and len(scelte) == 2
    assert classi["banca"].macro == "ce15"       # copie, mai gli oggetti del modello


def test_il_percorso_di_legge_stampato_vince_sul_mastro_di_servizi():
    from importers.lettore.classifica import spese_bancarie_nei_servizi
    f = _costo("a", "Oneri bancari", "COSTI PER SERVIZI")
    out, scelte = spese_bancarie_nei_servizi([f], {"a": Classe("ce15", None, "legale")})
    assert out["a"].macro == "ce15" and not scelte


def test_il_fondo_svalutazione_magazzino_rettifica_le_rimanenze():
    from importers.lettore.classifica import _da_regola
    k = _da_regola(_conto_sp("a", "FONDO SVALUTAZIONE MAGAZZINO MATERIE PRIME", "R", "FONDI RISCHI"))
    assert (k.macro, k.dettaglio, k.rettifica) == ("sp05", "sp05a", "SPA.C.I.F")
    assert _da_regola(_conto_sp("b", "F.DO OBSOLESCENZA MAGAZZINO", "R")).macro == "sp05"
    for altro in ("FONDO SVALUTAZIONE CREDITI", "FONDO AMM. ATTREZZATURE DI MAGAZZINO", "FONDO RISCHI DIVERSI"):
        assert _da_regola(_conto_sp("c", altro, "R")) is None, altro
    # la foglia toglie dalle rimanenze, e i due lati tornano
    foglie = [_conto_sp("m", "Rimanenze materie prime", "L"), _conto_sp("f", "FONDO SVALUTAZIONE MAGAZZINO MATERIE", "R"),
              _conto_sp("c", "Capitale sociale", "R")]
    foglie[0] = Foglia("m", "Rimanenze materie prime", "", "L", "SP", D("50.00"), None, ())
    foglie[2] = Foglia("c", "Capitale sociale", "", "R", "SP", D("40.00"), None, ())
    comp = componi(foglie, {"m": Classe("sp05", "sp05a", "modello"), "f": _da_regola(foglie[1]),
                            "c": Classe("sp11", None, "modello")}, [])
    assert comp.bs["sp05a_materie_prime"] == D("40.00") and comp.bs["sp05_rimanenze"] == D("40.00")


@pytest.mark.parametrize("testo, attesa", [
    ("Debiti oltre il b.t.", "O"), ("Debiti oltre il breve termine", "O"), ("DEBITI OLTRE L'ES. SUCC.", "O"),
    ("Debiti v/soci oltre es.suc", "O"), ("esigibili oltre l'eser", "O"), ("FINANZIAMENTI DEI SOCI (OLTRE 12", "O"),
    ("MUTUO CHIROGRAFARIO OLTRE 1", "O"), ("CREDITI D'IMPOSTA (ENTRO 12", "E"), ("Debiti per addizionali entro es.", "E"),
    ("Debiti a breve termine", "E"), ("RICAVI OLTRE IL 10%", None), ("OLTRE 12.000 EURO", None),
    ("Commissioni oltre 12%", None), ("RICAVI OLTRE IL PAREGGIO", None), ("OLTRE ESPOSIZIONE", None)])
def test_scadenza_stampata_abbreviata_o_troncata(testo, attesa):
    from importers.lettore.classifica import scadenza_stampata
    assert scadenza_stampata(testo) == attesa
