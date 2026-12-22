"""I sospesi del collaudo di dicembre 2026, fuori dal lettore di righe. Importi e nomi inventati.

- schema di legge generico: il riepilogo finale col risultato, lo schema prima del 2015, i numeri composti, il totale
  col nome della voce, l'utile ripetuto nelle riserve, la voce sorella a segno opposto, le perdite su cambi positive;
- gli avvisi che ne escono: utile stampato due volte, totale attivo negativo, fondi ammortamento fra i fondi rischi;
- un solo avviso per uno sbilancio del documento, e i totali stampati che i conti non raggiungono;
- «3 *** UTILE» non e' un conto; un attivo negativo non e' un'estrazione vuota.

Run: python -m pytest tests/test_sospesi_dicembre.py -v
"""
import dataclasses
import os
import sys
from decimal import Decimal as D

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from importers import schema_legge_generico as G  # noqa: E402
from importers import xbrl_reso_parser as reso  # noqa: E402
from importers.import_pdf import verdetti  # noqa: E402
from importers.import_snello.risultato import has_account_code  # noqa: E402
from importers.iv_cee_hierarchy import check_quadratura  # noqa: E402

ZERO = D(0)


def _r(didascalia, *valori):
    return reso._Riga(didascalia, [D(v) for v in valori], 0)


def _coppie(righe):
    return [(r.didascalia, [str(v) for v in r.valori]) for r in righe]


# --------------------------------------------------------------------------------------
# Il riepilogo finale che stampa il risultato
# --------------------------------------------------------------------------------------

def _riepilogo(passivo="700"):
    voci = [("ATTIVO", "1000"), ("PASSIVO", passivo), ("UTILE STATO PATRIMONIALE", "300"), ("COSTI", "500"),
            ("RICAVI", "800"), ("UTILE CONTO ECONOMICO", "300")]
    return [(3, n, [D(v)]) for n, v in voci]


def test_il_riepilogo_finale_da_il_risultato_solo_se_torna_da_solo():
    assert G._blocco_risultato(_riepilogo(), 0) == (D(300), D(300))
    assert G._blocco_risultato(_riepilogo(passivo="650"), 0) is None
    assert G._blocco_risultato(_riepilogo()[1:], 0) is None


def test_il_risultato_del_riepilogo_va_alla_voce_ix_e_alza_i_totali_del_passivo():
    righe = [_r("Passivo"), _r("A) Patrimonio netto"), _r("I - Capitale", 100), _r("Totale patrimonio netto", 100),
             _r("D) Debiti", 600), _r("Totale passivo", 700), _r("Conto economico"), _r("1) ricavi", 800)]
    out = _coppie(G._risultato_nel_netto(righe, D(300), D(300), 3))
    assert ("Totale patrimonio netto", ["400"]) in out and ("Totale passivo", ["1000"]) in out
    assert ("IX - Utile (perdita) dell'esercizio", ["300"]) in out
    assert out[-1] == ("Utile (perdita) dell'esercizio", ["300"])


def test_un_risultato_gia_stampato_nel_netto_non_si_conta_due_volte():
    righe = [_r("Passivo"), _r("A) Patrimonio netto"), _r("IX - Utile (perdita) dell'esercizio", 300),
             _r("Totale passivo", 1000), _r("Conto economico")]
    assert G._risultato_nel_netto(righe, D(300), D(300), 3) is righe


# --------------------------------------------------------------------------------------
# Numerazioni
# --------------------------------------------------------------------------------------

def test_altri_fondi_prima_del_2015_e_la_voce_quattro_di_oggi():
    righe = [_r("Passivo"), _r("B) Fondi per rischi e oneri"), _r("3) altri", 50), _r("D) Debiti"), _r("3) altri", 9)]
    out = [r.didascalia for r in G._altri_fondi_schema_precedente(righe)]
    assert out[2] == "4) altri" and out[4] == "3) altri"
    # «3) strumenti finanziari derivati passivi» resta dov'e'
    derivati = [_r("Passivo"), _r("B) Fondi per rischi e oneri"), _r("3) strumenti finanziari derivati passivi", 5)]
    assert [r.didascalia for r in G._altri_fondi_schema_precedente(derivati)] == [r.didascalia for r in derivati]


def test_il_numero_composto_diventa_voce_e_scadenza():
    out = _coppie(G._enumeratori_composti([_r("5-bis.b) Crediti tributari (oltre es. successivo)", 40)]))
    assert out == [("5-bis) Crediti tributari", []), ("esigibili oltre l'esercizio successivo", ["40"])]
    out = _coppie(G._enumeratori_composti([_r("1.d-bis) Partecipazioni in altre imprese", 7)]))
    assert out == [("1) Partecipazioni in altre imprese", []), ("d-bis) Partecipazioni in altre imprese", ["7"])]


# --------------------------------------------------------------------------------------
# Totali e dettagli
# --------------------------------------------------------------------------------------

def test_la_riga_col_nome_della_voce_e_il_suo_totale_se_la_somma_lo_prova():
    voce = "22) imposte sul reddito dell'esercizio"
    righe = [_r(voce), _r("imposte correnti", 500), _r("imposte differite", 20), _r("imposte sul reddito dell'esercizio", 520)]
    assert reso._e_totale(G._totali_col_nome_della_voce(righe)[3].didascalia)
    righe[3] = _r("imposte sul reddito dell'esercizio", 90)
    assert not reso._e_totale(G._totali_col_nome_della_voce(righe)[3].didascalia)


def test_la_sorella_coi_conti_a_segno_opposto_non_sparisce_nel_dettaglio():
    corsa = [_r("- IRES", 90), _r("Imposte anticipate", 20), _r("- IRES", -15), _r("- IRAP", -5)]
    assert G._sorella_a_segno_opposto([D(90)], corsa, ZERO) == 1
    # senza una sorella che si annulla coi suoi conti non c'e' nulla da staccare
    assert G._sorella_a_segno_opposto([D(90)], [_r("- IRES", 60), _r("- IRAP", 30)], ZERO) == 0


def test_un_gruppo_che_si_annulla_non_e_una_prova():
    valori = [[D(100)], [D(600)], [D(400)], [D(200)]]
    assert G._gruppo_che_si_annulla([1, 1, -1, -1], valori, ZERO)
    assert not G._gruppo_che_si_annulla([1, 1, 1, 1], valori, ZERO)


def test_le_perdite_su_cambi_positive_prendono_il_segno_della_voce():
    righe = [_r("17-bis) Utili e perdite su cambi"), _r("a) Utili su cambi", 60), _r("b) Perdite su cambi", 20),
             _r("Totale utili e perdite su cambi", 40)]
    assert _coppie(G._perdite_su_cambi(righe))[2] == ("b) Perdite su cambi", ["-20"])
    righe[3] = _r("Totale utili e perdite su cambi", 80)       # il totale le somma: restano come sono
    assert _coppie(G._perdite_su_cambi(righe))[2] == ("b) Perdite su cambi", ["20"])


# --------------------------------------------------------------------------------------
# Utile ripetuto, attivo negativo, fondi fra i rischi: gli avvisi
# --------------------------------------------------------------------------------------

def _netto(totale):
    return [_r("Passivo"), _r("A) Patrimonio netto"), _r("I - Capitale", 10000), _r("VI - Altre riserve"),
            _r("Varie altre riserve", 50003), _r("Totale altre riserve", 50003),
            _r("IX - Utile (perdita) dell'esercizio", 50000), _r("Totale patrimonio netto", totale)]


def test_l_utile_ripetuto_nella_riserva_si_toglie_e_si_dice():
    righe = G._utile_ripetuto_nelle_riserve(_netto(60003))
    assert dict(_coppie(righe))["Varie altre riserve"] == ["3"]
    avvisi = G._avvisi_del_documento(righe, {"bs": {}, "ce": {}})
    assert len(avvisi) == 1 and avvisi[0].startswith("UTILE STAMPATO DUE VOLTE")
    assert "50.003,00" in avvisi[0] and "€3,00" in avvisi[0]


def test_se_il_totale_del_netto_comprende_l_utile_la_riserva_resta():
    righe = _netto(110003)
    assert G._utile_ripetuto_nelle_riserve(righe) == righe
    assert G._avvisi_del_documento(righe, {"bs": {}, "ce": {}}) == []


def test_un_totale_attivo_negativo_si_dice_con_le_rimanenze_mancanti():
    righe = [_r("Attivo"), _r("Totale attivo", -4000)]
    a, = G._avvisi_del_documento(righe, {"bs": {}, "ce": {"ce10_var_rimanenze_mat_prime": D(700)}})
    assert a.startswith("TOTALE ATTIVO NEGATIVO") and "€-4.000,00" in a and "€700,00 di rimanenze iniziali" in a
    a, = G._avvisi_del_documento(righe, {"bs": {"sp05_rimanenze": D(1)}, "ce": {"ce10_var_rimanenze_mat_prime": D(700)}})
    assert "rimanenze iniziali" not in a


def _pdf_coi_fondi(nome_conto):
    doc = fitz.open()
    pagina = doc.new_page()
    voci = [("PASSIVO", ""), ("A) Patrimonio netto", "1.000,00"), ("B) Fondi per rischi e oneri", ""),
            (f"11.01.0001 {nome_conto}", "250,00"), ("Totale fondi per rischi e oneri", "250,00"),
            ("C) Trattamento di fine rapporto", "90,00"), ("D) Debiti", "400,00"),
            ("22.01.0001 FONDO AMMORTAMENTO MAL POSTO", "400,00")]
    for k, (nome, v) in enumerate(voci):
        pagina.insert_text((50, 100 + 16 * k), nome, fontsize=9)
        if v:
            pagina.insert_text((500 - fitz.get_text_length(v, fontsize=9), 100 + 16 * k), v, fontsize=9)
    return doc


def test_i_fondi_ammortamento_stampati_fra_i_rischi_si_nominano():
    candidato = {"bs": {"sp14_fondi_rischi": D(250)}}
    with _pdf_coi_fondi("FONDO AMMORTAMENTO MOBILI") as doc:
        sospetti = G._fondi_ammortamento_fra_i_rischi(doc, candidato)
    assert [(s["conto"], D(s["importo"])) for s in sospetti] == [("FONDO AMMORTAMENTO MOBILI", D(250))]
    with _pdf_coi_fondi("FONDO CAUSE LEGALI") as doc:
        assert G._fondi_ammortamento_fra_i_rischi(doc, candidato) == []


def test_l_avviso_dei_conti_sospetti_nomina_conto_importo_e_posto():
    diag = {"conti_sospetti": [{"id": "x", "conto": "F,DO AMM. MOBILI", "campo": "sp12e", "importo": "250.00",
                                "motivo": "il nome dice un fondo ammortamento o svalutazione"}]}
    a, = verdetti._avvisi_fondi_snello(diag)
    assert a.startswith("CONTI DA CONTROLLARE NEL PASSIVO")
    assert "«F,DO AMM. MOBILI» €250,00 è finito nel patrimonio netto" in a


# --------------------------------------------------------------------------------------
# Avvisi sullo sbilancio
# --------------------------------------------------------------------------------------

_DOCUMENTO = ("BILANCIO SBILANCIATO: il documento non quadra da solo: attivo stampato 1.000,00, passivo stampato "
              "900,00, differenza 100,00.")
_IMPORTATORE = "BILANCIO SBILANCIATO: l'importatore resta oltre soglia dopo l'unica rilettura (scarto €100,00)."
_QUADRATURA = "BILANCIO NON QUADRATO: attivo 1.000,00 != passivo 900,00 (sbilancio 100,00)"


def test_lo_sbilancio_del_documento_si_dice_una_volta_sola():
    out = verdetti.unifica_avvisi_sbilancio(["prima", _IMPORTATORE, _QUADRATURA, "altro", _DOCUMENTO])
    assert out == ["prima", _DOCUMENTO, "altro"]


def test_uno_sbilancio_diverso_o_senza_la_frase_del_documento_resta():
    altra = _QUADRATURA.replace("(sbilancio 100,00)", "(sbilancio 40,00)")
    assert altra in verdetti.unifica_avvisi_sbilancio([_IMPORTATORE, altra, _DOCUMENTO])
    assert verdetti.unifica_avvisi_sbilancio([_IMPORTATORE, _QUADRATURA]) == [_IMPORTATORE, _QUADRATURA]


def _totali(monkeypatch, **valori):
    from importers import pdf_extractor_llm
    monkeypatch.setattr(pdf_extractor_llm, "_declared_control_totals",
                        lambda _p: {k: D(v) for k, v in valori.items()})


def test_i_totali_stampati_che_i_conti_non_raggiungono(monkeypatch):
    _totali(monkeypatch, attivo="1000", passivo="940", costi="500", ricavi="560", utile="60")
    a = verdetti.avviso_totali_non_raggiunti("x.pdf", {"diag": {"grezzo_sp": {"L": "1000", "R": "900"}}}, D(20))
    assert a.startswith("TOTALI STAMPATI NON RAGGIUNTI") and "nel passivo" in a and "€40,00 in meno" in a
    assert "un utile di €60,00" in a and "(differenza €40,00)" in a


def test_i_totali_a_pareggio_e_i_conti_che_tornano_non_dicono_nulla(monkeypatch):
    _totali(monkeypatch, attivo="1000", passivo="1000", costi="560", ricavi="560", utile="60")
    assert verdetti.avviso_totali_non_raggiunti("x.pdf", {}, D(20)) is None
    _totali(monkeypatch, costi="500", ricavi="560", utile="60")
    assert verdetti.avviso_totali_non_raggiunti("x.pdf", {}, D(60)) is None
    # il risultato stampato non e' la differenza dei due totali: non sono confrontabili
    _totali(monkeypatch, costi="500", ricavi="560", utile="75")
    assert verdetti.avviso_totali_non_raggiunti("x.pdf", {}, D(20)) is None


# --------------------------------------------------------------------------------------
# Due regole puntuali
# --------------------------------------------------------------------------------------

def test_il_marcatore_ad_asterischi_non_e_il_codice_di_un_conto():
    assert not has_account_code("3 *** UTILE DI ESERCIZIO")
    assert has_account_code("28.05.010 UTILE ESERCIZIO PRECEDENTE")


def test_un_attivo_negativo_non_e_un_estrazione_vuota():
    vuoto = check_quadratura({}, {})
    assert vuoto.is_empty
    negativo = check_quadratura({"sp06_crediti_breve": D(-500), "sp16_debiti_breve": D(-500)}, {})
    assert not negativo.is_empty


# --------------------------------------------------------------------------------------
# Dal lettore allo stato salvato
# --------------------------------------------------------------------------------------

def _stati():
    from database.models import FinancialYear
    from importers import pdf_importer

    with pdf_importer.SessionLocal() as db:
        return {fy.year: fy.validation_status for fy in db.query(FinancialYear).all()}


def _importa_con(tmp_path, monkeypatch, *, diag=None, prior=None, **report):
    from importers import import_snello, pdf_importer
    from tests.test_snello_innesto import _db_in_memoria, _pdf, _risultato_quadrato, RIGHE_PAREGGIO

    monkeypatch.setenv("IMPORT_MOTORE", "snello")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(pdf_importer, "_rifiuta_lettura_non_riuscita", lambda *a, **k: None)
    risultato = _risultato_quadrato(modo="conti")
    risultato.report["diag"].update(diag or {})
    risultato.report.update(report)
    if prior is not None:
        risultato = dataclasses.replace(risultato, prior_bs=dict(prior), prior_ce={
            "ce01_ricavi_vendite": D(10), "ce06_servizi": D(10)})
    monkeypatch.setattr(import_snello, "importa", lambda *a, **k: risultato)
    _db_in_memoria(monkeypatch)
    return pdf_importer.import_pdf_balance_sheet(
        file_path=_pdf(tmp_path, RIGHE_PAREGGIO), fiscal_year=2025, company_name="Azienda inventata",
        create_company=True, sector=1, user_id="sospesi", period_months=12)


def test_un_conto_sospetto_toglie_il_verificato(tmp_path, monkeypatch):
    sospetto = {"id": "x", "conto": "F,DO AMM. MOBILI", "campo": "sp12e", "importo": "250.00",
                "motivo": "il nome dice un fondo ammortamento o svalutazione"}
    pulito = _importa_con(tmp_path, monkeypatch)
    r = _importa_con(tmp_path, monkeypatch, diag={"conti_sospetti": [sospetto]})
    assert pulito["validation_status"] == "verified" and pulito["forecastable"]
    assert r["validation_status"] == "review_required" and not r["forecastable"]
    assert any(w.startswith("CONTI DA CONTROLLARE NEL PASSIVO") for w in r["warnings"])


def test_il_conto_sospetto_vale_anche_per_l_anno_precedente(tmp_path, monkeypatch):
    from tests.test_snello_innesto import _risultato_quadrato
    precedente = _risultato_quadrato().bs
    sospetto = {"id": "x", "conto": "F,DO AMM. MOBILI", "campo": "sp12e", "importo": "250.00", "motivo": "prova"}
    r = _importa_con(tmp_path, monkeypatch, diag={"conti_sospetti": [sospetto]}, prior=precedente)
    assert r["validation_status"] == "review_required"
    assert _stati() == {2024: "review_required", 2025: "review_required"}


def test_un_attivo_stampato_negativo_e_da_rivedere_e_l_avviso_arriva(tmp_path, monkeypatch):
    r = _importa_con(tmp_path, monkeypatch, avvisi=["TOTALE ATTIVO NEGATIVO NEL DOCUMENTO: prova"],
                     da_rivedere=["totale_attivo_negativo"])
    assert r["validation_status"] == "review_required"
    assert "TOTALE ATTIVO NEGATIVO NEL DOCUMENTO: prova" in r["warnings"]


# --------------------------------------------------------------------------------------
# Costi col segno del contributo
# --------------------------------------------------------------------------------------

def test_costi_negativi_sotto_totali_positivi_girano_solo_le_voci():
    righe = [_r("Conto economico"), _r("B) Costi della produzione"), _r("9) per il personale"), _r("a) salari", -600),
             _r("b) oneri sociali", -150), _r("Totale per il personale", 750), _r("Totale costi della produzione", 750)]
    out = [v for _, v in _coppie(G._segni_come_contributo(righe))]
    assert out == [[], [], [], ["600"], ["150"], ["750"], ["750"]]


def test_il_contributo_in_conto_interessi_segue_il_totale_della_voce():
    righe = [_r("Conto economico"), _r("C) Proventi e oneri finanziari"), _r("17) interessi e altri oneri finanziari"),
             _r("verso banche", -100), _r("contributi in conto interessi", 30),
             _r("Totale interessi e altri oneri finanziari", -70), _r("Totale proventi e oneri finanziari", -70)]
    out = [v for _, v in _coppie(G._segni_come_contributo(righe))]
    assert out == [[], [], [], ["100"], ["-30"], ["70"], ["-70"]]


# --------------------------------------------------------------------------------------
# Lettura a conti del modello: un debito e' a lungo solo se il documento lo stampa
# --------------------------------------------------------------------------------------

def _debito(id, testo, percorso, mastro=None):
    from importers.import_snello.righe import Riga
    return Riga(id, 1, "R", testo, D("100.00"), sezione="bs", mastro=mastro, percorso=percorso)


def test_un_debito_a_lungo_senza_prova_stampata_torna_a_breve():
    from importers.import_snello.conti import debiti_a_breve_senza_prova
    righe = [_debito("m", "440 Debiti tributari entro es.succ.", None),
             _debito("a", "390 Fornitori entro es.succ.", "SPP.D.7.O"),
             _debito("b", "44010 Erario c/IVA", "SPP.D.12.O", mastro="440 Debiti tributari entro es.succ."),
             _debito("c", "500 Debiti diversi", "SPP.D.14.O"),
             _debito("d", "510 Riserva", "SPP.A.VI")]
    toccate = debiti_a_breve_senza_prova(righe[1:], righe)
    assert [r.percorso for r in righe[1:]] == ["SPP.D.7.E", "SPP.D.12.E", "SPP.D.14.E", "SPP.A.VI"]
    assert [t[2] for t in toccate] == ["entro stampato", "entro stampato", "nessuna scadenza stampata"]


def test_un_debito_a_lungo_stampato_resta_a_lungo():
    from importers.import_snello.conti import debiti_a_breve_senza_prova
    righe = [_debito("t", "DEBITI OLTRE 12 MESI", None), _debito("a", "Mutuo", "SPP.D.4.O", mastro="DEBITI OLTRE 12 MESI"),
             _debito("b", "Banca oltre es.succ.", "SPP.D.4.O"), _debito("c", "Altri debiti", "SPP.D.14.O"),
             _debito("d", "Fornitori entro es.succ.", "SPP.D.7.O")]
    debiti_a_breve_senza_prova(righe[1:], righe)
    # «Altri debiti»: il documento stampa «oltre» altrove e il conto non dice nulla, quindi la scelta del modello resta
    assert [r.percorso for r in righe[1:]] == ["SPP.D.4.O", "SPP.D.4.O", "SPP.D.14.O", "SPP.D.7.E"]
