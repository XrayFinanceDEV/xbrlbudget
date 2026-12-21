"""SUP-18 (#68): le rimanenze contro il «Totale Rimanenze» stampato.

Il caso reale: un bilancio abbreviato con il dettaglio dei conti, il «Totale Rimanenze» stampato
dopo il salto pagina, staccato da «I) Rimanenze». Il modello lo ha nominato C.III e ha scartato
le sotto-voci C.I: rimanenze a zero, l'intero magazzino fra le attivita' finanziarie, foglio in
pari. Importi inventati.
"""
from decimal import Decimal as D
from types import SimpleNamespace

import fitz

from importers import import_snello as S
from importers.import_pdf.verdetti import _avvisi_fondi_snello
from importers.import_snello.rimanenze_stampate import riporta, stampate
from importers.struttura_documento.analisi import Struttura

TOL = D("10.00")


def _riga(testo, *importi, statement="bs"):
    return SimpleNamespace(text=testo, amounts=tuple(D(x) for x in importi), statement=statement)


def _documento(c3=None):
    righe = [
        _riga("C) Attivo circolante"),
        _riga("I) Rimanenze"),
        _riga("3) Rimanenze lavori in corso su ordinazione 1.200,00 3.000,00", "1200", "3000"),
        _riga("4) Rimanenze prodotti finiti e merci 800,00 500,00", "800", "500"),
        _riga("055500001 Rimanenze merci di terzi A 799,60 500,10", "55500001", "799.60", "500.10"),
        _riga("Totale Rimanenze 2.000,00 3.500,00", "2000", "3500"),
        _riga("II) Crediti"),
    ]
    if c3 is not None:
        righe.append(_riga("III) Attivita' finanziarie che non costituiscono immobilizzazioni", *c3))
    return righe


def test_il_blocco_stampato_si_legge_dal_documento():
    b = stampate(_documento())
    assert b["totale"] == (D("2000"), D("3500"))
    assert b["voci"] == {3: (D("1200"), D("3000")), 4: (D("800"), D("500"))}   # la riga-conto non e' una voce
    assert b["c3"] == ()                                                       # C.III non stampata


def test_il_totale_finito_in_c3_torna_nelle_voci_c1_stampate():
    bs = {"sp08_attivita_finanziarie": D("2000.00"), "sp09_disponibilita_liquide": D("1000.00")}
    esito = riporta(bs, stampate(_documento()), 0, TOL)
    assert esito["stato"] == "riportate_da_sp08" and esito["spostato"] == "2000.00"
    assert bs["sp05c_lavori_in_corso"] == D("1200.00") and bs["sp05d_prodotti_finiti"] == D("800.00")
    assert bs["sp05_rimanenze"] == D("2000.00") and bs["sp08_attivita_finanziarie"] == D("0.00")
    assert bs["sp09_disponibilita_liquide"] == D("1000.00")


def test_la_colonna_dell_anno_precedente():
    bs = {"sp08_attivita_finanziarie": D("3500.00")}
    assert riporta(bs, stampate(_documento()), 1, TOL)["stato"] == "riportate_da_sp08"
    assert (bs["sp05c_lavori_in_corso"], bs["sp05d_prodotti_finiti"]) == (D("3000.00"), D("500.00"))


def test_rimanenze_lette_giuste_non_si_tocca_nulla():
    bs = {"sp05_rimanenze": D("2000.00"), "sp05c_lavori_in_corso": D("1200.00"),
          "sp05d_prodotti_finiti": D("800.00"), "sp08_attivita_finanziarie": D("0.00")}
    prima = dict(bs)
    assert riporta(bs, stampate(_documento()), 0, TOL)["stato"] == "coerente"
    assert bs == prima


def test_si_sposta_solo_l_eccedenza_sul_c3_stampato():
    bs = {"sp08_attivita_finanziarie": D("2300.00")}
    esito = riporta(bs, stampate(_documento(c3=("300", "0"))), 0, TOL)
    assert esito["stato"] == "riportate_da_sp08"
    assert bs["sp08_attivita_finanziarie"] == D("300.00") and bs["sp05_rimanenze"] == D("2000.00")


def test_c3_stampata_senza_importo_non_si_puo_provare():
    bs = {"sp08_attivita_finanziarie": D("2000.00")}
    esito = riporta(bs, stampate(_documento(c3=())), 0, TOL)
    assert esito["stato"] == "incoerente" and bs == {"sp08_attivita_finanziarie": D("2000.00")}


def test_sotto_voci_che_non_sommano_al_totale_non_si_spostano():
    righe = _documento()
    righe[3] = _riga("4) Rimanenze prodotti finiti e merci 700,00 500,00", "700", "500")
    bs = {"sp08_attivita_finanziarie": D("2000.00")}
    assert riporta(bs, stampate(righe), 0, TOL)["stato"] == "incoerente"
    assert "sp05_rimanenze" not in bs


def test_rimanenze_mancanti_ma_non_in_sp08_si_dichiarano_soltanto():
    bs = {"sp08_attivita_finanziarie": D("0.00"), "sp06g_crediti_altri_breve": D("2000.00")}
    esito = riporta(bs, stampate(_documento()), 0, TOL)
    assert esito["stato"] == "incoerente" and "sp05_rimanenze" not in bs


def test_senza_totale_stampato_nessun_verdetto():
    assert riporta({}, stampate([_riga("I) Rimanenze")]), 0, TOL) == {"stato": "non_stampato"}


def test_l_avviso_dice_cosa_si_e_spostato():
    diag = {"rimanenze_stampate": {
        "corrente": {"stato": "riportate_da_sp08", "spostato": "2000.00", "totale_stampato": "2000",
                     "letto": "0"},
        "precedente": {"stato": "incoerente", "letto": "0", "totale_stampato": "3500", "sp08": "0"}}}
    avvisi = _avvisi_fondi_snello(diag)
    assert any(a.startswith("RIMANENZE RIPORTATE IN C.I (esercizio)") for a in avvisi)
    assert any(a.startswith("RIMANENZE DA VERIFICARE (esercizio precedente)") for a in avvisi)
    assert _avvisi_fondi_snello({"rimanenze_stampate": {"corrente": {"stato": "coerente"}}}) == []


# --- dall'importatore, con il modello finto che nomina C.III -------------------------------------

def _pdf(path):
    doc = fitz.open()
    p1 = doc.new_page()
    for i, t in enumerate(["C) Attivo circolante", "I) Rimanenze",
                           "3) Rimanenze lavori in corso su ordinazione 1.200,00 3.000,00",
                           "4) Rimanenze prodotti finiti e merci 800,00 500,00"]):
        p1.insert_text((50, 60 + 20 * i), t)
    p2 = doc.new_page()
    for i, t in enumerate(["Totale Rimanenze 2.000,00 3.500,00", "II) Crediti"]):
        p2.insert_text((50, 60 + 20 * i), t)
    doc.save(path)
    return path


def _struttura():
    return Struttura(fonte="vision", route=None, pagine_sp=[1, 2], pagine_ce=[2], pagine_dettaglio=[],
                     chiamate_vision=1, secondi=0.1, mappe=[], modo="legge_con_dettaglio",
                     colonne_sp=["saldo_corrente", "saldo_precedente"],
                     colonne_ce=["saldo_corrente", "saldo_precedente"],
                     intestazioni_sp=["2025", "2024"], intestazioni_ce=["2025", "2024"],
                     pagine_senza_testo=[])


def _voci_in_c3(testo, intestazioni, nota=""):
    return {"corrente": [("SPA.C.III", D("2000")), ("SPA.C.IV.1", D("1000")), ("SPP.A.I", D("2900")),
                         ("SPP.A.IX", D("100")), ("CE.A.1", D("500")), ("CE.B.7", D("400")), ("CE.21", D("100"))],
            "precedente": [("SPA.C.III", D("3500")), ("SPA.C.IV.1", D("500")), ("SPP.A.I", D("3950")),
                           ("SPP.A.IX", D("50")), ("CE.A.1", D("300")), ("CE.B.7", D("250")), ("CE.21", D("50"))],
            "totali": {"totale_attivo": D("3000"), "totale_passivo": D("3000"), "utile": D("100")}}


def test_importa_riporta_le_rimanenze_in_entrambi_gli_anni(tmp_path):
    r = S.importa(_pdf(str(tmp_path / "rim.pdf")), analizza=lambda p: _struttura(), leggi_voci=_voci_in_c3)
    assert r.report["fonte"] == "qwen" and r.report["esito"] == "ok"
    for bs, rim, c, d in ((r.bs, "2000.00", "1200.00", "800.00"), (r.prior_bs, "3500.00", "3000.00", "500.00")):
        assert bs["sp05_rimanenze"] == D(rim) and bs["sp08_attivita_finanziarie"] == D("0.00")
        assert bs["sp05c_lavori_in_corso"] == D(c) and bs["sp05d_prodotti_finiti"] == D(d)
    stati = r.report["diag"]["rimanenze_stampate"]
    assert stati["corrente"]["stato"] == stati["precedente"]["stato"] == "riportate_da_sp08"
