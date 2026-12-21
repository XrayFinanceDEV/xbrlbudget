"""Il gate di import distingue cio' che si puo' rettificare da cio' che non si puo'.

Uno sbilancio e' correggibile in Rettifiche, quindi si importa con un avviso.
Un'estrazione vuota o un documento che non e' uno schema IV-CEE non lo sono,
quindi restano errori duri: non c'e' nulla su cui l'utente possa intervenire.
"""
import os
import sys
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest

from importers.pdf_importer import (
    _UNBALANCED_WARNING_PREFIX,
    _classify_balance_failure,
    _declared_totals_contradiction,
    _snello_squadrato_reason,
)


def _sheet(**overrides):
    """Uno stato patrimoniale minimo che quadra, salvo gli override."""
    data = {
        "totale_attivo": Decimal("1000"),
        "totale_passivo": Decimal("1000"),
        "sp09_disponibilita_liquide": Decimal("1000"),
        "sp16_debiti_breve": Decimal("1000"),
    }
    data.update(overrides)
    return data


def test_estrazione_vuota_resta_errore_duro():
    verdict = _classify_balance_failure(
        _sheet(totale_attivo=Decimal("0"), totale_passivo=Decimal("0"),
               sp09_disponibilita_liquide=Decimal("0"),
               sp16_debiti_breve=Decimal("0")),
        is_scanned=False, ocr_source=False,
        is_trial_balance=False, sample_text="B) II 1) Terreni 100",
        file_path="x.pdf", ocr_text=None,
    )
    assert verdict.hard_error is not None
    assert "nessun dato" in verdict.hard_error.lower()


def test_ocr_molto_sbilanciato_resta_errore_duro():
    # oltre il 5% del totale (decisione del proprietario, 2026-10-14): sotto, avviso
    verdict = _classify_balance_failure(
        _sheet(totale_passivo=Decimal("600")),
        is_scanned=True, ocr_source=False,
        is_trial_balance=False, sample_text="B) II 1) Terreni 100",
        file_path="x.pdf", ocr_text=None,
    )
    assert verdict.hard_error is not None
    assert "OCR" in verdict.hard_error


def test_scansione_ocr_poco_sbilanciata_si_importa_con_avviso():
    """Entro il 5% del totale la scansione letta dall'OCR si importa con l'avviso;
    oltre resta il rifiuto (l'OCR ha perso colonne o totali)."""
    piccolo = _classify_balance_failure(
        {**_sheet(totale_passivo=Decimal("990")), "sp09_disponibilita_liquide": Decimal("1000"),
         "sp16_debiti_breve": Decimal("990")},
        is_scanned=True, ocr_source=True,
        is_trial_balance=True, sample_text="", file_path="x.pdf", ocr_text=None,
    )
    assert piccolo.hard_error is None and "OCR" in piccolo.warning
    grande = _classify_balance_failure(
        {**_sheet(totale_passivo=Decimal("500")), "sp09_disponibilita_liquide": Decimal("1000"),
         "sp16_debiti_breve": Decimal("500")},
        is_scanned=True, ocr_source=True,
        is_trial_balance=True, sample_text="", file_path="x.pdf", ocr_text=None,
    )
    assert grande.hard_error is not None


def test_avviso_scansione_cita_gli_aggregati_che_non_quadrano():
    """budget_689: i totali dichiarati dal lettore pareggiavano fra loro, gli aggregati
    no, e l'avviso diceva "non quadra di 10 (attivo 1.000, passivo 1.000)"."""
    verdict = _classify_balance_failure(
        {**_sheet(), "sp16_debiti_breve": Decimal("990")},
        is_scanned=True, ocr_source=True,
        is_trial_balance=True, sample_text="", file_path="x.pdf", ocr_text=None,
    )
    assert verdict.hard_error is None
    assert "attivo 1.000,00, passivo 990,00" in verdict.warning


def test_scansione_letta_dalla_vision_si_importa_con_avviso():
    """ERREGI 30/09/2026: schema di legge scansionato, cifre lette dalla vision sulle
    immagini; una volta su tre l'attivo usciva 1.000 sotto. Errore di lettura
    correggibile in Rettifiche, non un OCR che ha perso colonne e totali."""
    for ocr_source in (False, True):          # con e senza il testo di MinerU
        verdict = _classify_balance_failure(
            _sheet(totale_passivo=Decimal("960")),
            is_scanned=True, ocr_source=ocr_source,
            is_trial_balance=False, sample_text="B) II 1) Terreni 100",
            file_path="x.pdf", ocr_text=None, cifre_da_vision=True,
        )
        assert verdict.hard_error is None
        assert verdict.warning.startswith("BILANCIO SBILANCIATO")
        assert "immagini" in verdict.warning


def test_sbilancio_e_importabile_con_avviso():
    # _is_aggregated_summary richiede >= 3 righe con numero romano di voce legale
    # (una sola riga, come nei due test precedenti, e' sempre < 3 e farebbe
    # cadere il verdetto nel ramo "riepilogo aggregato" invece che nello sbilancio).
    verdict = _classify_balance_failure(
        _sheet(totale_passivo=Decimal("960")),
        is_scanned=False, ocr_source=False,
        is_trial_balance=False,
        sample_text=(
            "B) II 1) Terreni 100\n"
            "B) III 2) Impianti 50\n"
            "C) II Crediti 20"
        ),
        file_path="x.pdf", ocr_text=None,
    )
    assert verdict.hard_error is None
    assert verdict.warning.startswith(_UNBALANCED_WARNING_PREFIX)
    assert "Rettifiche" in verdict.warning


from importers.pdf_importer import _resolve_validation_status


def test_status_unbalanced_ha_precedenza_su_review_required():
    assert _resolve_validation_status(warning_free=False, forecastable=False) == "unbalanced"


def test_status_unbalanced_anche_se_forecastable_fosse_vero():
    # Difensivo: un bilancio per cui e' stato mostrato un avviso di sbilancio
    # non e' mai "verified", anche se sarebbe altrimenti forecastable.
    assert _resolve_validation_status(warning_free=False, forecastable=True) == "unbalanced"


def test_status_verified_solo_se_nessun_avviso_ed_e_forecastable():
    assert _resolve_validation_status(warning_free=True, forecastable=True) == "verified"


def test_status_review_required_se_nessun_avviso_ma_non_forecastable():
    assert _resolve_validation_status(warning_free=True, forecastable=False) == "review_required"


def test_status_unbalanced_coincide_sempre_con_avviso_mostrato_allutente():
    """Invariante del fix: lo stato e' "unbalanced" se e solo se all'utente e'
    stato mostrato un avviso "BILANCIO SBILANCIATO" (``unbalanced_reason`` non
    None). Stato e avviso sono derivati dalla STESSA condizione, quindi non
    possono mai disaccordare — a differenza della vecchia implementazione, che
    derivava lo stato dalla tolleranza rigorosa di ``arithmetic_balanced``
    (0,01 €) mentre l'avviso veniva prodotto dai gate con tolleranze piu'
    larghe (``validate_balance``, ``check_quadratura(tol=2)``), lasciando uno
    sbilancio nella fascia (0,01 €; 2,00 €] senza alcun avviso a spiegare lo
    stato "unbalanced"."""
    for unbalanced_reason in (None, "BILANCIO SBILANCIATO: scarto 1,82"):
        for forecastable in (True, False):
            status = _resolve_validation_status(
                unbalanced_reason is None, forecastable
            )
            assert (status == "unbalanced") == (unbalanced_reason is not None)


from importers.pdf_importer import _should_import_prior


def test_prior_che_quadra_si_importa_sempre():
    assert _should_import_prior(True, False, has_existing=False) is True
    assert _should_import_prior(True, False, has_existing=True) is True


def test_prior_sbilanciato_si_importa_se_non_ce_n_e_gia_uno():
    # Meglio uno storico sbilanciato da correggere che nessuno storico:
    # senza anno di raffronto il wizard infrannuale non parte affatto.
    assert _should_import_prior(False, False, has_existing=False) is True


def test_prior_sbilanciato_non_sovrascrive_un_record_esistente():
    assert _should_import_prior(False, False, has_existing=True) is False


def test_prior_vuoto_non_si_importa_mai():
    assert _should_import_prior(False, True, has_existing=False) is False
    assert _should_import_prior(False, True, has_existing=True) is False
    assert _should_import_prior(False, True, has_existing=True, existing_replaceable=True) is False


def test_prior_sbilanciato_sostituisce_un_record_che_non_quadra_nemmeno_lui():
    # SUP-18: ricaricando il PDF il 2024 non si rinfrescava mai, perche' il record di prima
    # (letto prima della correzione) era a sua volta da rivedere.
    assert _should_import_prior(False, False, has_existing=True, existing_replaceable=True) is True


from importers.import_pdf.verdetti import _prior_esistente_sostituibile


def test_sostituibile_solo_un_anno_da_rivedere():
    assert _prior_esistente_sostituibile("unbalanced", None) is True
    assert _prior_esistente_sostituibile("review_required", "[]") is True
    for stato in ("verified", "legacy", "draft", None):
        assert _prior_esistente_sostituibile(stato, None) is False


def test_le_conferme_non_sono_rettifiche():
    log = '[{"entry_type": "confirm"}, {"entry_type": "confirm"}]'
    assert _prior_esistente_sostituibile("review_required", log) is True


def test_una_rettifica_dell_utente_protegge_il_record():
    for voce in ('{"entry_type": null}', '{"entry_type": "quadratura_iniziale"}', '{}'):
        log = f'[{{"entry_type": "confirm"}}, {voce}]'
        assert _prior_esistente_sostituibile("unbalanced", log) is False


def test_un_giornale_illeggibile_protegge_il_record():
    assert _prior_esistente_sostituibile("unbalanced", "non json") is False
    assert _prior_esistente_sostituibile("unbalanced", '{"a": 1}') is False


# --- Task 17 (decisione del proprietario, 2026-09-27) --------------------------------------
# «se il bilancio non è quadrato deve essere comunque importato con avviso, l'utente lo
# correggerà nella tab rettifiche». Un documento internamente incoerente coi propri stessi
# totali stampati (budget_137: _summary_internal_contradiction) non è più un errore duro.

from tests.test_summary_internal_contradiction import LUGS_137


def test_contraddizione_interna_diventa_avviso_non_errore_duro():
    verdict = _classify_balance_failure(
        _sheet(totale_attivo=Decimal("4079635.72"), totale_passivo=Decimal("4079635.72")),
        is_scanned=False, ocr_source=False,
        is_trial_balance=False, sample_text=LUGS_137,
        file_path="x.pdf", ocr_text=None,
    )
    assert verdict.hard_error is None
    assert verdict.warning is not None
    assert verdict.warning.startswith(_UNBALANCED_WARNING_PREFIX)
    assert "internamente incoerente" in verdict.warning
    assert "89.354,38" in verdict.warning
    assert "Rettifiche" in verdict.warning


def test_declared_totals_contradiction_none_quando_i_totali_coincidono():
    assert _declared_totals_contradiction("x.pdf", "nessun totale qui") is None


def test_declared_totals_contradiction_none_quando_i_totali_non_sono_leggibili(monkeypatch):
    from importers import pdf_extractor_llm

    monkeypatch.setattr(
        pdf_extractor_llm, "_declared_control_totals",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("testo illeggibile")),
    )
    assert _declared_totals_contradiction("x.pdf", "qualunque cosa") is None


def test_declared_totals_contradiction_dichiara_lo_scarto(monkeypatch):
    from importers import pdf_extractor_llm

    monkeypatch.setattr(
        pdf_extractor_llm, "_declared_control_totals",
        lambda *a, **k: {"attivo": Decimal("524466.19"), "passivo": Decimal("549441.14")},
    )
    message = _declared_totals_contradiction("x.pdf", "qualunque cosa")
    assert message is not None
    assert message.startswith(_UNBALANCED_WARNING_PREFIX)
    assert "non quadra prima dell'importazione" in message
    assert "524.466,19" in message and "549.441,14" in message
    assert "scarto €24.974,95" in message
    assert "Rettifiche" in message


def test_snello_squadrato_reason_dichiara_i_tre_scarti_misurati():
    report = {"misura": {"corrente": {
        "scarto_sp": "4100.00", "scarto_ce": "0.00", "scarto_stampati": "0.00",
    }}}
    message = _snello_squadrato_reason(report)
    assert message.startswith(_UNBALANCED_WARNING_PREFIX)
    assert "4.100,00" in message
    assert "Rettifiche" in message


def test_snello_squadrato_reason_tollera_una_misura_assente():
    assert _snello_squadrato_reason({}).startswith(_UNBALANCED_WARNING_PREFIX)


def test_una_situazione_contabile_con_codici_puntati_non_e_un_riepilogo():
    # budget_1776/1786 (testo inventato): conti «10.05.3K - ...» di un gestionale, senza numeri
    # romani ne' «esigibili»; prima passavano per un riepilogo per macro-voci e venivano rifiutati.
    from importers.pdf_importer import _is_aggregated_summary
    testo = "\n".join([
        "STATO PATRIMONIALE - ATTIVO",
        "   10.05.3K - CONCESSIONI-LICENZE-MARCHI", "1.000,00",
        "   10.05.3N - MANUTENZIONI E RIPARAZIONI", "200,00",
        "  10.05 - Immobilizzazioni immateriali", "1.200,00",
        "   10.07.46 - TERRENI", "5.000,00",
        "   20.30.CS - FORNITORI", "-3.000,00",
        "   20.30.DR - DEBITI TRIBUTARI", "-400,00",
    ])
    assert _is_aggregated_summary(testo) is False
    assert _is_aggregated_summary("Immobilizzazioni: 1.200,00\nCrediti: 300,00\nPatrimonio netto: 900,00") is True


def test_uno_sbilancio_oltre_meta_dell_attivo_e_una_lettura_non_riuscita(monkeypatch):
    # Decisione del proprietario (2026-11-19), budget_1786: 105 milioni di sbilancio su un attivo di circa 9.
    # Cifre inventate.
    import pytest
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("1000000")})
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita("x.pdf", SimpleNamespace(totale_attivo=Decimal("1600000"), totale_passivo=Decimal("990000")))
    # sotto la meta': resta un bilancio sbilanciato, importato con l'avviso
    pi._rifiuta_lettura_non_riuscita("x.pdf", SimpleNamespace(totale_attivo=Decimal("1000000"), totale_passivo=Decimal("700000")))


def test_un_totale_stampato_assurdo_non_fa_da_base(monkeypatch):
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("11.36")})
    # base = il lato piu' grande letto (1.000.000), sbilancio 100.000: si importa
    pi._rifiuta_lettura_non_riuscita("x.pdf", SimpleNamespace(totale_attivo=Decimal("1000000"), totale_passivo=Decimal("900000")))


def test_un_passivo_letto_negativo_non_nasconde_lo_sbilancio(monkeypatch):
    # il meno stampato davanti alle passivita' letto come saldo: attivo 100, passivo -60. Senza segno lo sbilancio
    # sembrava 40 (sotto la meta' dell'attivo, importato); col segno e' 160, una lettura non riuscita. Cifre inventate.
    import pytest
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {})
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita("x.pdf", SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("-60000")))
    # lo stesso documento con il passivo letto col segno giusto resta uno sbilancio da Rettifiche
    pi._rifiuta_lettura_non_riuscita("x.pdf", SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("60000")))


def _pdf_con_testo(tmp_path, testo):
    import fitz
    pdf = tmp_path / "doc.pdf"
    doc = fitz.open()
    doc.new_page().insert_text((50, 72), testo)
    doc.save(pdf)
    return str(pdf)


def test_costi_della_produzione_senza_righe_importano_con_eccezione(tmp_path, monkeypatch):
    # Decisione del proprietario (2026-11-23), budget_1790 (cifre inventate): il totale di B stampato comprende
    # righe che il documento non mostra; lo sbilancio e' quella differenza. Si importa con l'avviso, mai un tappo.
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("100000")})
    pdf = _pdf_con_testo(tmp_path, "Totale Costi della produzione (B)\n500.000\nDifferenza (A - B)\n30.000")
    ce = {"ce01_ricavi_vendite": Decimal("530000"), "ce05_materie_prime": Decimal("250000"),
          "ce06_servizi": Decimal("50000"), "ce07_godimento_beni": Decimal("20000")}   # B letto 320.000
    qd = SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("280100"))
    avviso = pi._rifiuta_lettura_non_riuscita(pdf, qd, ce)
    assert avviso.startswith("COSTI DELLA PRODUZIONE NON DETTAGLIATI")
    assert "500.000" in avviso and "320.000" in avviso and "180.000" in avviso

    # sotto la soglia l'avviso c'e' lo stesso: lo sbilancio e' spiegato dagli stessi costi
    ce_quasi = dict(ce, ce08_costi_personale=Decimal("140000"))            # B letto 460.000, 40.000 senza riga
    qd_piccolo = SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("140000"))
    assert pi._rifiuta_lettura_non_riuscita(pdf, qd_piccolo, ce_quasi).startswith("COSTI DELLA PRODUZIONE")


def test_costi_non_mostrati_che_non_spiegano_lo_sbilancio_restano_un_rifiuto(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("100000")})
    pdf = _pdf_con_testo(tmp_path, "Totale Costi della produzione (B)\n330.000")
    ce = {"ce05_materie_prime": Decimal("320000")}                        # 10.000 non mostrati
    qd = SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("280000"))
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita(pdf, qd, ce)


def test_costi_non_mostrati_che_peggiorano_lo_sbilancio_non_danno_l_avviso(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from importers import pdf_importer as pi
    from importers.import_snello import verifica

    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("100000")})
    pdf = _pdf_con_testo(tmp_path, "Totale Costi della produzione (B)\n350.000")
    ce = {"ce05_materie_prime": Decimal("320000")}
    # passivo letto sotto l'attivo: altri costi abbasserebbero ancora l'utile e il passivo, peggiorando il divario
    qd = SimpleNamespace(totale_attivo=Decimal("100000"), totale_passivo=Decimal("90000"))
    assert pi._rifiuta_lettura_non_riuscita(pdf, qd, ce) is None
