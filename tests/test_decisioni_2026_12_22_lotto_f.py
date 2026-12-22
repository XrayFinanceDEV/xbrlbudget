"""Decisioni del proprietario 2026-12-22, lotto F (cifre e nomi inventati).

n. 3: un documento che si contraddice da solo si importa com'e', con l'avviso che cita le cifre stampate, anche oltre
la meta' del totale attivo; una lettura fallita resta un rifiuto.
n. 5: un subtotale ad asterischi i cui conti non sommano si ignora, restano i conti.
n. 6: i conti d'ordine non si importano mai, anche col titolo spezzato fra le due meta' del prospetto.
"""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from importers import pdf_importer as pi
from importers.import_snello import deterministico as det
from importers.import_snello import verifica
from importers.import_snello.righe import Riga, escludi_conti_d_ordine, escludi_subtotali, foglie
from importers.subtotali_stampati import (codice_in_testa, livello, subtotali_accanto_ai_conti,
                                          titolo_conti_d_ordine, titolo_spezzato)


def _pdf(tmp_path, righe, nome="doc.pdf"):
    import fitz
    pdf = tmp_path / nome
    doc = fitz.open()
    pagina = doc.new_page()
    for k, testo in enumerate(righe):
        pagina.insert_text((50, 72 + 14 * k), testo)
    doc.save(pdf)
    return str(pdf)


def _qd(attivo, passivo):
    return SimpleNamespace(totale_attivo=Decimal(attivo), totale_passivo=Decimal(passivo))


# --- n. 3: il documento che si contraddice ---------------------------------------------------------------------

def test_ditta_individuale_senza_netto_si_importa_oltre_la_meta(tmp_path, monkeypatch):
    # situazione contabile: il passivo stampato non comprende la perdita, stampata accanto al pareggio, e il netto
    # del titolare non c'e'. Stampato: attivo 500.000, passivo 150.000, perdita 50.000 -> differenza 400.000
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("500000")})
    pdf = _pdf(tmp_path, ["TOTALE ATTIVITA' 500.000,00", "TOTALE PASSIVITA' 150.000,00",
                          "PERDITA D'ESERCIZIO 50.000,00", "TOTALE A PAREGGIO 500.000,00"])
    # letto: il passivo comprende sp13 = -50.000
    avviso = pi._rifiuta_lettura_non_riuscita(pdf, _qd("500000", "100000"), {})
    assert avviso.startswith("BILANCIO SBILANCIATO: il documento non quadra da solo")
    assert "500.000,00" in avviso and "150.000,00" in avviso and "50.000,00" in avviso and "400.000,00" in avviso
    assert "Restano" not in avviso


def test_schema_di_legge_che_si_contraddice_si_importa(tmp_path, monkeypatch):
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("300000")})
    pdf = _pdf(tmp_path, ["TOTALE STATO PATRIMONIALE ATTIVO 300.000", "TOTALE STATO PATRIMONIALE PASSIVO 100.000"])
    avviso = pi._rifiuta_lettura_non_riuscita(pdf, _qd("300000", "100000"), {})
    assert "300.000,00" in avviso and "100.000,00" in avviso
    # gia' dichiarata dal chiamante (totali stampati diversi): nessun secondo avviso, ma nessun rifiuto
    assert pi._rifiuta_lettura_non_riuscita(pdf, _qd("300000", "100000"), {}, contraddizione_dichiarata=True) is None


def test_il_resto_non_spiegato_si_dichiara(tmp_path, monkeypatch):
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("300000")})
    pdf = _pdf(tmp_path, ["TOTALE STATO PATRIMONIALE ATTIVO 300.000", "TOTALE STATO PATRIMONIALE PASSIVO 100.000"])
    avviso = pi._rifiuta_lettura_non_riuscita(pdf, _qd("307000", "100000"), {})
    assert "Restano €7.000,00" in avviso


def test_un_documento_che_quadra_letto_male_resta_un_rifiuto(tmp_path, monkeypatch):
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("300000")})
    pdf = _pdf(tmp_path, ["TOTALE ATTIVITA' 300.000,00", "TOTALE PASSIVITA' 290.000,00",
                          "UTILE D'ESERCIZIO 10.000,00"])
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita(pdf, _qd("300000", "100000"), {})


def test_una_contraddizione_piccola_non_copre_una_lettura_fallita(tmp_path, monkeypatch):
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("300000")})
    pdf = _pdf(tmp_path, ["TOTALE STATO PATRIMONIALE ATTIVO 300.000", "TOTALE STATO PATRIMONIALE PASSIVO 290.000"])
    # il documento spiega 10.000, la lettura ne sbaglia 240.000 in piu': oltre la meta'
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita(pdf, _qd("300000", "50000"), {})


def test_testo_non_affidabile_non_esenta(tmp_path, monkeypatch):
    monkeypatch.setattr(verifica, "totali_stampati", lambda *_a, **_k: {"totale_attivo": Decimal("300000")})
    pdf = _pdf(tmp_path, ["TOTALE STATO PATRIMONIALE ATTIVO 300.000", "TOTALE STATO PATRIMONIALE PASSIVO 100.000"])
    with pytest.raises(pi.PDFImportError, match="Lettura non riuscita"):
        pi._rifiuta_lettura_non_riuscita(pdf, _qd("300000", "100000"), {}, testo_affidabile=False)


def _situazione_con_due_risultati(tmp_path):
    return _pdf(tmp_path, ["Totale attivita' 1.000.000,00", "Totale passivita' 700.000,00",
                           "Eccedenza (Utile) 300.000,00", "Totale a quadratura 1.000.000,00",
                           "Totale costi 400.000,00", "Totale ricavi 704.000,00", "Utile d'esercizio 304.000,00"])


def test_utile_sp_diverso_da_utile_ce_si_adotta_squadrato(tmp_path):
    pdf = _situazione_con_due_risultati(tmp_path)
    assert det.risultati_del_documento(pdf) == {"sp": Decimal("300000.00"), "ce": Decimal("304000.00")}
    bs = {"sp09": Decimal("1000000"), "sp16": Decimal("396000"), "sp13": Decimal("304000"),
          "_plug_residual": Decimal(0), "_unclassified_mass": Decimal(0)}
    bs["sp11"] = Decimal("300000")
    ce = {"ce01": Decimal("704000"), "ce06": Decimal("400000")}
    # attivo 1.000.000, passivo 396.000 + 300.000 + 304.000 = 1.000.000 + 4.000: la differenza fra i due risultati
    bs["sp16"] = Decimal("400000")
    esito = det._esito("situazione_contabile_parser", bs, ce, None, documento=pdf)
    assert esito["adottato"] and esito["esito"] == "squadrato" and esito["causa"] == "documento_sbilanciato"
    assert esito["contraddizioni"] == [{"tipo": "risultato", "sp": "300000.00", "ce": "304000.00",
                                        "differenza": "4000.00"}]
    # senza il documento la stessa lettura resta oltre soglia, come prima
    assert not det._esito("situazione_contabile_parser", bs, ce, None)["adottato"]


def test_risultato_sp_non_stampato_non_e_una_contraddizione(tmp_path):
    # la differenza dei totali non e' stampata come risultato (il netto del titolare che manca): non si sa
    pdf = _pdf(tmp_path, ["Totale attivita' 1.000.000,00", "Totale passivita' 700.000,00",
                          "Totale costi 400.000,00", "Totale ricavi 704.000,00", "Utile d'esercizio 304.000,00"])
    assert det.risultati_del_documento(pdf) is None


# --- n. 5: subtotali ad asterischi ------------------------------------------------------------------------------

def test_livello_e_codice():
    assert livello("10/05/005") == 0 and livello("1 10/05/**") == 1 and livello("10/**/**") == 2
    assert livello("") == 0 and livello("AB/**") == 0
    # gli asterischi da soli sono un marcatore di riga, non il codice di un subtotale
    assert livello("***") == 0 and livello("********") == 0 and livello("**/**") == 0
    assert codice_in_testa("* 31500 AMM.TO IMPIANTI") == "" and codice_in_testa("******** VARIAZ. FONDO") == ""
    assert codice_in_testa("1 20/05/** DEPOSITI BANCARI") == "20/05/**"
    assert codice_in_testa("80.01.07 Fideiussioni") == "80.01.07"
    assert codice_in_testa("Totale attivita'") == "" and codice_in_testa("2 Crediti") == ""


def test_subtotali_accanto_ai_conti():
    # conti prima del subtotale, poi il subtotale di livello sopra
    codici = ["10/05/001", "10/05/002", "10/05/**", "10/10/001", "10/10/**", "10/**/**", None, "Totale"]
    assert subtotali_accanto_ai_conti(codici) == {2, 4, 5}
    # il mastro di un partitario stampato a parte, dopo il subtotale del gruppo prima e prima dei conti del gruppo
    # dopo: e' il solo portatore della sua massa
    assert subtotali_accanto_ai_conti(["28/05/010", "28/05/***", "28/**/***", "30/00/***", "31/05/005",
                                       "31/05/***"]) == {1, 2, 5}
    # una stampa di soli mastri dello stesso livello: ciascuno porta la sua massa
    assert subtotali_accanto_ai_conti(["10/05/**", "10/10/**", "10/15/**"]) == set()


def _riga(k, testo, valore, lato="L", pagina=1, sezione="bs"):
    return Riga(id=f"p{pagina}{lato}r{k}", pagina=pagina, lato=lato, testo=testo,
                valore=None if valore is None else Decimal(valore), sezione=sezione)


def test_subtotale_che_non_somma_si_ignora_restano_i_conti():
    righe = [_riga(1, "1 20/05/001 BANCA ALFA", "100.00"), _riga(2, "1 20/05/002 BANCA BETA", "250.00"),
             _riga(3, "1 20/05/** DEPOSITI BANCARI", "999.00"), _riga(4, "1 22/05/001 CASSA", "50.00")]
    escludi_subtotali(righe)
    assert [r.testo for r in foglie(righe)] == ["1 20/05/001 BANCA ALFA", "1 20/05/002 BANCA BETA",
                                                 "1 22/05/001 CASSA"]


# --- n. 6: conti d'ordine ---------------------------------------------------------------------------------------

def test_titoli_dei_conti_d_ordine():
    assert titolo_conti_d_ordine("CONTI D'ORDINE") and titolo_conti_d_ordine("Conti d’ordine")
    assert not titolo_conti_d_ordine("Conti correnti")
    assert titolo_spezzato("CONTI", "D'ORDINE") and not titolo_spezzato("CONTI", "PASSIVITA'")


def test_conti_d_ordine_col_titolo_spezzato_non_sono_foglie():
    righe = [_riga(1, "10 CLIENTI", "500.00", pagina=1), _riga(2, "CONTI", None, pagina=2),
             _riga(3, "80.01 FIDEIUSSIONI PRESTATE", "700.00", pagina=2), _riga(4, "D'ORDINE", None, "R", 2),
             _riga(5, "81.01 IMPEGNI", "300.00", "R", 2)]
    escludi_conti_d_ordine(righe)
    assert [r.testo for r in foglie(righe)] == ["10 CLIENTI"]


def test_un_titolo_di_sezione_chiude_i_conti_d_ordine():
    righe = [_riga(1, "CONTI D'ORDINE", None), _riga(2, "Beni di terzi", "100.00"),
             _riga(3, "CONTO ECONOMICO", None), _riga(4, "Vendite", "900.00")]
    escludi_conti_d_ordine(righe)
    assert [r.testo for r in foglie(righe)] == ["Vendite"]


def test_un_mastro_chiamato_conti_d_ordine_con_importo_non_apre_nulla():
    righe = [_riga(1, "50/10/*** CONTI D'ORDINE", "500.00"), _riga(2, "40/00000 FORNITORI", "800.00")]
    escludi_conti_d_ordine(righe)
    assert not any(r.esclusa for r in righe)
