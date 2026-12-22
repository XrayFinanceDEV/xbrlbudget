"""La parentela fra conti la decide il totale stampato del mastro, mai il prefisso del codice (giro di dicembre
2026, causa «parentela-per-prefisso»). Due forme che il best-effort contrapposte contava due volte: un conto
con un codice d'altra famiglia a meta' del mastro, spiegato solo coi conti stampati dopo di lui, e il
partitario di un conto (stesso importo, subito sotto, codice senza prefisso comune). Importi inventati."""
from decimal import Decimal as D

from importers.situazione_contabile.best_effort import _be_adotta_orfani, _be_reclassify


def _classifica(descrizione):
    return ("sp06", False) if descrizione.startswith("CREDITI") else ("sp16", False)


def _somma(righe):
    return sum((v for _f, v in _be_reclassify(righe, _classifica)), D(0))


def test_orfano_a_meta_del_mastro_spiegato_coi_conti_dopo():
    righe = [("120", "CREDITI", D("300.00")),
             ("120101", "CREDITI VS CLIENTI", D("100.00")),
             ("660101", "ERARIO C/IVA", D("50.00")),       # codice dei debiti tributari, stampato fra i crediti
             ("120102", "CREDITI D'IMPOSTA", D("150.00")),
             ("200", "ALTRI", D("10.00"))]
    adottate = _be_adotta_orfani(righe)
    assert adottate[2][0] == "120~660101"
    assert _somma(righe) == D("310.00")


def test_partitario_sotto_il_conto_non_si_conta_due_volte():
    righe = [("510", "DEBITI VERSO FORNITORI", D("120.00")),
             ("5101010", "FORNITORI ITALIA", D("100.00")),
             ("5101015", "FATTURE DA RICEVERE", D("20.00")),
             ("880077", "FORNITORE DI PROVA", D("20.00"))]
    adottate = _be_adotta_orfani(righe)
    assert adottate[3][0] == "5101015~880077"
    assert _somma(righe) == D("120.00")


def test_orfano_che_non_spiega_nulla_resta_radice():
    righe = [("510", "DEBITI VERSO FORNITORI", D("120.00")),
             ("5101010", "FORNITORI ITALIA", D("100.00")),
             ("5101015", "FATTURE DA RICEVERE", D("20.00")),
             ("880077", "ALTRO CONTO", D("35.00"))]         # ne' completa il mastro ne' ripete il conto sopra
    assert _be_adotta_orfani(righe) == righe
    assert _somma(righe) == D("155.00")
