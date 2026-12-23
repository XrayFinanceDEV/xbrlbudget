"""Un elenco di conti senza titoli ne' totali (dicembre 2026, c296: l'export di un foglio di calcolo, «CONTO, ANAGRAFICA,
SALDO, SEGNO»): attivo, passivo, costi e ricavi li dicono insieme la prima cifra del codice e la lettera D/A, e li prova
la somma di tutti i conti, che e' zero. Prima il lettore leggeva ogni riga ma non sapeva in quale sezione stesse, e il
file finiva all'importatore classico, che sbagliava di milioni. Importi e nomi inventati."""
from decimal import Decimal as D

import pytest

from importers.lettore import leggi_pdf
from importers.lettore.foglie import ancore, foglie_contabili
from importers.lettore.percorso import _foglie_non_in_pari
from tests.lettore.pdf_sintetico import scrivi_pdf

# attivo 9.500, passivo 7.900, costi 4.400, ricavi 6.000: utile 1.600
_CONTI = [("1.2.1.50", "SOFTWARE GESTIONALI", "1.000,00", "D"), ("1.2.2.20", "IMPIANTI GENERICI", "4.000,00", "D"),
          ("1.2.3.20", "F.DO AMM.TO IMPIANTI", "-1.500,00", "D"), ("1.3.2.10", "CLIENTI ITALIA", "5.200,00", "D"),
          ("1.3.7.10", "BANCA ALFA C/C", "-200,00", "D"), ("1.3.7.90", "CASSA CONTANTI", "1.000,00", "D"),
          ("2.1.1.10", "CAPITALE SOCIALE", "-2.000,00", "A"), ("2.1.1.20", "RISERVA LEGALE", "-337,00", "A"),
          ("2.3.4.10", "FORNITORE BETA SRL", "-4.000,00", "A"), ("2.3.4.11", "FORNITORE GAMMA SPA", "100,00", "A"),
          ("2.3.6.10", "ERARIO C/IVA", "-963,00", "A"), ("2.3.7.50", "DIPENDENTI C/RETRIBUZIONI", "-700,00", "A"),
          ("3.1.1.10", "ACQUISTI MATERIE", "1.500,00", "D"), ("3.2.1.10", "SPESE TELEFONICHE", "300,00", "D"),
          ("3.2.1.20", "CONSULENZE TECNICHE", "600,00", "D"), ("3.3.1.10", "STIPENDI IMPIEGATI", "1.900,00", "D"),
          ("3.5.1.10", "INTERESSI PASSIVI", "63,00", "D"),
          ("3.5.1.20", "ONERI DIVERSI", "37,00", "D"), ("4.1.1.10", "RICAVI ITALIA", "-4.000,00", "A"),
          ("4.1.1.20", "RICAVI ESTERO", "-1.500,00", "A"), ("4.1.1.30", "LAVORAZIONI CONTO TERZI", "-300,00", "A"),
          ("4.2.1.10", "RIMBORSI DIVERSI", "-150,00", "A"), ("4.2.1.20", "PLUSVALENZE", "-50,00", "A")]


def _doc(tmp_path, conti):
    voci = [(40, 60, "CONTO"), (130, 60, "ANAGRAFICA"), (460, 60, "SALDO"), (520, 60, "SEGNO")]
    for k, (codice, nome, importo, lettera) in enumerate(conti):
        y = 80 + 16 * k
        voci += [(40, y, codice)] * bool(codice) + [(130, y, nome), (500, y, importo)]
        voci += [(504, y, lettera)] * bool(lettera)
    p = tmp_path / "elenco.pdf"
    scrivi_pdf(p, [voci])
    return leggi_pdf(str(p))


def _foglie(doc):
    return {f.etichetta: f for f in foglie_contabili(doc, 0)}


def _somma(foglie, **k):
    return sum((f.importo for f in foglie.values() if all(getattr(f, c) == v for c, v in k.items())), D(0))


def test_le_quattro_classi_e_i_segni(tmp_path):
    doc = _doc(tmp_path, _CONTI)
    f = _foglie(doc)
    assert len(f) == len(_CONTI)
    assert _somma(f, lato_sp="A") == D("9500.00") and _somma(f, lato_sp="P") == D("7900.00")
    assert _somma(f, verso_ce="costo") == D("4400.00") and _somma(f, verso_ce="ricavo") == D("6000.00")
    # la lettera non e' il segno: lo scoperto di banca resta un saldo negativo dell'attivo, il debito rovesciato del passivo
    assert (f["BANCA ALFA C/C"].lato_sp, f["BANCA ALFA C/C"].importo) == ("A", D("-200.00"))
    assert (f["FORNITORE GAMMA SPA"].lato_sp, f["FORNITORE GAMMA SPA"].importo) == ("P", D("-100.00"))
    assert _foglie_non_in_pari(list(f.values()), ancore(doc, 0)) is None
    assert any("prima cifra del codice" in a for a in doc.avvisi)


def test_un_conto_senza_codice_prende_la_classe_dei_vicini(tmp_path):
    conti = [("" if n == "SPESE TELEFONICHE" else c, n, v, s) for c, n, v, s in _CONTI]
    assert _foglie(_doc(tmp_path, conti))["SPESE TELEFONICHE"].verso_ce == "costo"
    # fra due classi diverse non si sceglie: nessuna classe a nessuno
    confine = [("" if n == "ACQUISTI MATERIE" else c, n, v, s) for c, n, v, s in _CONTI]
    assert all(not f.sezione for f in _foglie(_doc(tmp_path, confine)).values())


@pytest.mark.parametrize("cambia", [
    {"CASSA CONTANTI": ("1.3.7.90", "3.000,00", "D")},          # la somma non e' zero: manca o avanza un conto
    {"ERARIO C/IVA": ("2.3.6.10", "963,00", "D")},              # la lettera e' il segno, non la classe
    {"ERARIO C/IVA": ("5.3.6.10", "-963,00", "A")},             # una quinta classe
    {"CAPITALE SOCIALE": ("2.1.1.10", "-2.000,00", "A", "FONDO DI DOTAZIONE"),
     "RISERVA LEGALE": ("2.1.1.20", "-337,00", "A", "ALTRE POSTE")},      # nessun conto proprio del passivo
])
def test_senza_tutte_le_prove_nulla_cambia(tmp_path, cambia):
    conti = [(cambia[n][0], cambia[n][3] if len(cambia[n]) > 3 else n, *cambia[n][1:3]) if n in cambia else (c, n, v, s)
             for c, n, v, s in _CONTI]
    doc = _doc(tmp_path, conti)
    assert all(not f.sezione and not f.lato_sp and not f.verso_ce for f in foglie_contabili(doc, 0))
    assert not any("prima cifra del codice" in a for a in doc.avvisi)


def test_un_documento_coi_titoli_resta_com_era(tmp_path):
    voci = [(40, 60, "STATO PATRIMONIALE"), (460, 60, "SALDO"), (520, 60, "SEGNO")]
    for k, (codice, nome, importo, lettera) in enumerate(_CONTI):
        voci += [(40, 80 + 16 * k, codice), (130, 80 + 16 * k, nome), (500, 80 + 16 * k, importo), (504, 80 + 16 * k, lettera)]
    p = tmp_path / "titolo.pdf"
    scrivi_pdf(p, [voci])
    doc = leggi_pdf(str(p))
    foglie_contabili(doc, 0)
    assert not any("prima cifra del codice" in a for a in doc.avvisi)
