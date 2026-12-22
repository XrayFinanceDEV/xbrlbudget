"""Un conto economico micro o abbreviato che stampa solo il netto della sezione C (o D).

Contesto (2026-12-22, giro1d): «C) Proventi e oneri finanziari -40», senza le voci 15-17.
`campo_di_legge('CE.C')` non ha un campo per la sezione intera, l'importo finiva in `non_mappati`
e l'utile del CE si spostava di tanto. Ora il netto va sulla voce del suo verso, dichiarato.
Numeri inventati.

Run: python -m pytest tests/test_snello_sezione_solo_netto.py -v
"""
from decimal import Decimal as D

from importers.import_snello.conti import da_coppie
from importers.import_snello.verifica import misura


def _ce(*coppie):
    return [("CE.A.1", D("1000")), ("CE.B.7", D("700")), *coppie]


def test_il_netto_negativo_della_sezione_c_sono_oneri_finanziari():
    bs, ce, diag = da_coppie(_ce(("CE.C", D("-40"))))
    assert ce["ce15_oneri_finanziari"] == D("40")
    assert diag["sezione_solo_netto"] == [["CE.C", "ce15", "-40.00"]]
    assert not diag["non_mappati"]
    assert misura(bs, ce)["utile_ce"] == D("260")


def test_il_netto_positivo_della_sezione_c_sono_proventi_finanziari():
    _, ce, diag = da_coppie(_ce(("CE.C", D("25"))))
    assert ce["ce14_altri_proventi_finanziari"] == D("25")
    assert diag["sezione_solo_netto"] == [["CE.C", "ce14", "25.00"]]


def test_il_netto_della_sezione_d_va_sulle_rettifiche_del_suo_verso():
    _, ce, _ = da_coppie(_ce(("CE.D", D("-15"))))
    assert ce["ce17b_svalutazioni"] == D("15")
    _, ce, _ = da_coppie(_ce(("CE.D", D("15"))))
    assert ce["ce17a_rivalutazioni"] == D("15")


def test_con_le_voci_lette_la_sezione_resta_alle_sue_voci():
    _, ce, diag = da_coppie(_ce(("CE.C", D("-40")), ("CE.C.16", D("10")), ("CE.C.17", D("50"))))
    assert ce["ce14_altri_proventi_finanziari"] == D("10")
    assert ce["ce15_oneri_finanziari"] == D("50")
    assert diag["sezione_solo_netto"] == []


def test_la_chiave_c_e_anche_vuota():
    _, _, diag = da_coppie(_ce())
    assert diag["sezione_solo_netto"] == []
