"""Gli avvisi sui fondi dichiarati dall'importatore (lotto week-43).

budget_1452 (1STOP): i fondi ammortamento degli immateriali (1.086,25) superano il costo storico
(1.000). Il clamp a zero e' giusto, ma l'utente vedeva solo un generico «bilancio sbilanciato di
86,25»: l'avviso deve dire che e' il fondo a superare il lordo, cioe' un errore del documento.

Run: python -m pytest tests/test_avvisi_fondi_snello.py -v
"""
from importers.pdf_importer import _avvisi_fondi_snello


def test_un_fondo_oltre_il_lordo_si_dichiara_come_errore_del_documento():
    avvisi = _avvisi_fondi_snello(
        {"immobilizzazioni_negative_tagliate": [["sp02_immob_immateriali", "86.25"]]})
    assert len(avvisi) == 1
    assert avvisi[0].startswith("FONDO OLTRE IL COSTO STORICO")
    assert "sp02_immob_immateriali eccedenza 86.25" in avvisi[0]
    assert "errore del documento" in avvisi[0]


def test_il_fondo_gia_nettato_si_dichiara_ancora():
    avvisi = _avvisi_fondi_snello({"fondi_gia_nettati": [["SPA.C.II.1.F", "-300.00"]]})
    assert avvisi and avvisi[0].startswith("FONDO GIA' NETTATO") and "SPA.C.II.1 -300.00" in avvisi[0]


def test_senza_diagnostica_nessun_avviso():
    assert _avvisi_fondi_snello({}) == []
    assert _avvisi_fondi_snello({"fondi_gia_nettati": [], "immobilizzazioni_negative_tagliate": []}) == []


def test_una_sotto_voce_negativa_dice_che_resta_solo_il_totale():
    # SUP-18 (#68), decisione del proprietario 2026-12-21
    avvisi = _avvisi_fondi_snello({"immobilizzazioni_solo_totale": [
        ["sp03_immob_materiali", ["sp03b_impianti_macchinari"]]]})
    assert len(avvisi) == 1
    assert avvisi[0].startswith("IMMOBILIZZAZIONI SENZA DETTAGLIO")
    assert "sp03b_impianti_macchinari" in avvisi[0] and "sp03_immob_materiali" in avvisi[0]


def test_un_tappo_si_dice_sempre_all_utente():
    from importers.import_pdf.verdetti import _avvisi_tappo_snello
    report = {"esito": "tappo", "tappo": {"corrente": {
        "soglia": "10", "campo": "sp06g_crediti_altri_breve", "importo": "3.00",
        "ce": {"campo": "ce06_servizi", "importo": "0.50"}}}}

    avvisi = _avvisi_tappo_snello(report)

    assert len(avvisi) == 1
    assert avvisi[0].startswith("PICCOLA DIFFERENZA CHIUSA (esercizio)")
    assert "sp06g" in avvisi[0] and "ce06" in avvisi[0] and "3,00" in avvisi[0]


def test_senza_tappo_nessun_avviso():
    from importers.import_pdf.verdetti import _avvisi_tappo_snello
    assert _avvisi_tappo_snello({"esito": "ok", "tappo": {"corrente": None}}) == []
    assert _avvisi_tappo_snello({"esito": "tappo", "tappo": {"corrente": None}}) == []
    assert _avvisi_tappo_snello({}) == []
