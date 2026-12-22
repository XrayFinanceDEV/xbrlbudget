from datetime import date
from decimal import Decimal

import fitz

from importers.lettore.colonne import colonne_documento, colonna_di
from importers.lettore.geometria import parole_pagina, righe_fisiche
from tests.lettore.pdf_sintetico import scrivi_pdf

_CORPO = 9.0


def _testata(x_destra, y, testo):
    """Un'intestazione allineata a destra sul bordo `x_destra` (scrivi_pdf allinea solo gli importi)."""
    return (x_destra - fitz.get_text_length(testo, fontsize=_CORPO), y, testo)


def _fmt(v: Decimal, decimali=2) -> str:
    segno = "-" if v < 0 else ""
    intero, _, dec = f"{abs(v):.{decimali}f}".partition(".")
    gruppi = []
    while len(intero) > 3:
        gruppi.insert(0, intero[-3:])
        intero = intero[:-3]
    gruppi.insert(0, intero)
    return f"{segno}{'.'.join(gruppi)},{dec}"


def _colonne(tmp_path, voci):
    p = tmp_path / "c.pdf"
    scrivi_pdf(p, [voci])
    with fitz.open(str(p)) as doc:
        righe = []
        for n, pagina in enumerate(doc, start=1):
            righe += righe_fisiche(parole_pagina(pagina), n)
    return colonne_documento(righe)


def _righe_dati(bordi, valori, y0=140, passo=14):
    voci = []
    for k, riga in enumerate(valori):
        y = y0 + k * passo
        voci.append((50, y, f"VOCE {k + 1}"))
        for x, v in zip(bordi, riga):
            if v is not None:
                voci.append((x, y, v if isinstance(v, str) else _fmt(v)))
    return voci


_A = [Decimal(v) for v in ("1234.56", "500.00", "98765.43", "12.30", "4500.00", "777.77")]
_B = [Decimal(v) for v in ("1000.00", "620.50", "90000.00", "15.00", "4100.10", "700.00")]


def test_due_esercizi_con_date(tmp_path):
    voci = [_testata(430, 120, "31/12/2025"), _testata(540, 120, "31/12/2024")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio"]
    assert [c.fine for c in cols] == [date(2025, 12, 31), date(2024, 12, 31)]
    assert [c.mesi for c in cols] == [12, 12]
    assert [c.corrente for c in cols] == [True, False]
    assert all(c.lato == "U" for c in cols)
    assert [c.indice for c in cols] == [0, 1]


def test_anni_nudi_sotto_esercizio(tmp_path):
    bordi = [330, 400, 470, 540]
    voci = [_testata(x, 110, "ESERCIZIO") for x in bordi[:2]]
    voci += [_testata(470, 110, "DIFFERENZA"), _testata(540, 110, "SCOST.")]
    voci += [_testata(330, 122, "2025"), _testata(400, 122, "2024")]
    valori = []
    for a, b in zip(_A, _B):
        pct = ((a - b) / b * 100).quantize(Decimal("0.001"))
        valori.append((a, b, a - b, _fmt(pct, 3)))
    voci += _righe_dati(bordi, valori)
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio", "differenza", "percentuale"]
    assert cols[0].fine.year == 2025 and cols[1].fine.year == 2024
    assert cols[0].corrente and not cols[1].corrente


def test_differenza_riconosciuta_dai_numeri_senza_intestazione(tmp_path):
    valori = [(a, b, a - b) for a, b in zip(_A[:5], _B[:5])]
    cols = _colonne(tmp_path, _righe_dati([400, 470, 540], valori))
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio", "differenza"]


def test_infrannuale_con_confronto_parziale(tmp_path):
    voci = [_testata(400, 120, "Periodo fino al 30/06/2026"), _testata(560, 120, "infrannuale al 30/06/2025")]
    voci += _righe_dati([400, 560], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2026, 6, 30), date(2025, 6, 30)]
    assert [c.inizio for c in cols] == [None, None]
    assert [c.mesi for c in cols] == [6, 6]
    assert cols[0].corrente


def test_infrannuale_con_anno_intero(tmp_path):
    voci = [_testata(400, 120, "dal 01/01/2026 al 31/05/2026"),
            _testata(560, 120, "dal 01/01/2025 al 31/12/2025")]
    voci += _righe_dati([400, 560], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.inizio for c in cols] == [date(2026, 1, 1), date(2025, 1, 1)]
    assert [c.fine for c in cols] == [date(2026, 5, 31), date(2025, 12, 31)]
    assert [c.mesi for c in cols] == [5, 12]
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio"]
    assert cols[0].corrente


def test_stesso_anno_mesi_diversi_si_tengono_entrambe(tmp_path):
    voci = [_testata(400, 120, "al 30/06/2025"), _testata(540, 120, "al 31/12/2025")]
    voci += _righe_dati([400, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio"]
    assert [c.mesi for c in cols] == [6, 12]
    assert [c.corrente for c in cols] == [False, True]


def test_corrente_a_destra(tmp_path):
    voci = [_testata(430, 120, "2024"), _testata(540, 120, "2025")]
    voci += _righe_dati([430, 540], list(zip(_B, _A)))
    cols = _colonne(tmp_path, voci)
    assert [c.corrente for c in cols] == [False, True]
    assert cols[1].fine.year == 2025


def test_data_lontana_dalle_colonne_e_una_frase(tmp_path):
    voci = [(50, 100, "Bilancio al 31/12/2025")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [None, None]
    assert [c.corrente for c in cols] == [False, False]


def test_mastri_e_conti_su_colonne_diverse(tmp_path):
    voci = [_testata(540, 110, "31/12/2025")]
    y = 130
    conti = [("100.00", "250.50"), ("40.00", "60.00", "0.10"), ("1000.00", "1.00"), ("7.25", "2.75")]
    for m, figli in enumerate(conti):
        voci += [(50, y, f"MASTRO {m + 1}"), (450, y, _fmt(sum(Decimal(v) for v in figli)))]
        y += 14
        for k, v in enumerate(figli):
            voci += [(70, y, f"CONTO {m + 1}.{k + 1}"), (540, y, _fmt(Decimal(v)))]
            y += 14
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["mastro", "esercizio"]
    assert [c.fine for c in cols] == [date(2025, 12, 31)] * 2
    assert [c.mesi for c in cols] == [12, 12]
    assert [c.corrente for c in cols] == [False, True]


def test_colonne_vicine_senza_somme_non_sono_mastri(tmp_path):
    # importi che si alternano fra due bordi ma non si sommano: restano due colonne-esercizio
    voci, y = [], 130
    for k in range(5):
        voci += [(50, y, f"A {k}"), (450, y, _fmt(Decimal("999.00") + k))]
        voci += [(50, y + 14, f"B {k}"), (540, y + 14, _fmt(Decimal("10.00") + k))]
        y += 28
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio"]


def test_dare_avere_saldo_dalle_intestazioni(tmp_path):
    bordi = [400, 470, 540]
    voci = [_testata(400, 120, "DARE"), _testata(470, 120, "AVERE"), _testata(540, 120, "SALDO")]
    voci += _righe_dati(bordi, [(a, b, a - b) for a, b in zip(_A, _B)])
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["dare", "avere", "saldo"]


def test_saldo_e_la_colonna_corrente(tmp_path):
    # Dare e avere sono movimenti, il saldo e' il valore di chiusura del periodo.
    bordi = [400, 470, 540]
    voci = [_testata(400, 120, "DARE"), _testata(470, 120, "AVERE"), _testata(540, 120, "SALDO")]
    voci += _righe_dati(bordi, [(a, b, a - b) for a, b in zip(_A, _B)])
    cols = _colonne(tmp_path, voci)
    assert [c.corrente for c in cols] == [False, False, True]


def test_colonna_di_fuori_tolleranza(tmp_path):
    cols = _colonne(tmp_path, _righe_dati([430, 540], list(zip(_A, _B))))
    assert colonna_di(390, cols) is None
    assert colonna_di(500, cols) is None
    assert colonna_di(428, cols) is cols[0]
    assert colonna_di(551, cols) is cols[1]


def test_data_di_stampa_non_e_il_periodo(tmp_path):
    voci = [_testata(540, 60, "Data stampa 15/03/2026"),
            _testata(430, 120, "31/12/2025"), _testata(540, 120, "31/12/2024")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2025, 12, 31), date(2024, 12, 31)]
    assert [c.corrente for c in cols] == [True, False]


def test_vince_la_testata_piu_vicina_agli_importi(tmp_path):
    voci = [_testata(540, 60, "31/12/2023"),
            _testata(430, 120, "31/12/2025"), _testata(540, 120, "31/12/2024")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2025, 12, 31), date(2024, 12, 31)]


def _tre_colonne_con_testata(tmp_path, parola, terza):
    voci = [_testata(400, 120, "2025"), _testata(470, 120, "2024"), _testata(540, 120, parola)]
    voci += _righe_dati([400, 470, 540], [(a, b, t) for a, b, t in zip(_A, _B, terza)])
    return _colonne(tmp_path, voci)


_NON_SOMMANO = [Decimal(v) for v in ("3.00", "77.10", "1.50", "900.00", "12.00", "45.45")]


def test_percento_in_testata_con_due_decimali(tmp_path):
    cols = _tre_colonne_con_testata(tmp_path, "%", _NON_SOMMANO)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio", "percentuale"]


def test_differenza_in_testata_senza_conferma_dei_numeri(tmp_path):
    cols = _tre_colonne_con_testata(tmp_path, "DIFFERENZA", _NON_SOMMANO)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio", "differenza"]


def test_scost_senza_conferma_dei_numeri_e_ignoto(tmp_path):
    cols = _tre_colonne_con_testata(tmp_path, "SCOST.", _NON_SOMMANO)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio", "ignoto"]


def test_due_ruoli_di_testata_sulla_stessa_colonna_e_ignoto(tmp_path):
    voci = [_testata(500, 120, "DARE"), _testata(540, 120, "SALDO")]
    voci += _righe_dati([400, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "ignoto"]


def test_mastri_a_destra_dei_conti(tmp_path):
    voci = [_testata(450, 110, "31/12/2025")]
    y = 130
    conti = [("100.00", "250.50"), ("40.00", "60.00", "0.10"), ("1000.00", "1.00"), ("7.25", "2.75")]
    for m, figli in enumerate(conti):
        voci += [(50, y, f"MASTRO {m + 1}"), (540, y, _fmt(sum(Decimal(v) for v in figli)))]
        y += 14
        for k, v in enumerate(figli):
            voci += [(70, y, f"CONTO {m + 1}.{k + 1}"), (450, y, _fmt(Decimal(v)))]
            y += 14
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "mastro"]
    assert [c.fine for c in cols] == [date(2025, 12, 31)] * 2
    assert [c.corrente for c in cols] == [True, False]


def test_importo_che_comincia_a_sinistra_di_150_non_conta_per_il_ruolo(tmp_path):
    # quattro percentuali che cominciano oltre 150 fanno la colonna; sei importi lunghi allineati allo
    # stesso bordo ma che cominciano prima di 150 non la fanno, e non devono deciderne il ruolo
    voci, y = [], 130
    for v in ("12,345", "1,500", "33,333", "7,125"):
        voci += [(20, y, "P"), (200, y, v)]
        y += 14
    for k in range(6):
        voci += [(20, y, "L"), (200, y, "1.234.567.890,00")]
        y += 14
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["percentuale"]


def test_testata_con_didascalia_a_sinistra(tmp_path):
    # 328, 1563: «Stato patrimoniale attivo 31/12/2025 31/12/2024», la didascalia nella zona della descrizione
    voci = [(50, 120, "Stato patrimoniale attivo"), _testata(430, 120, "31/12/2025"), _testata(540, 120, "31/12/2024")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [(c.fine, c.mesi) for c in cols] == [(date(2025, 12, 31), 12), (date(2024, 12, 31), 12)]


def test_didascalia_con_pagina_dopo_la_data_non_e_testata(tmp_path):
    # «Bilancio al 31/12/2025 Pagina 1» in piede: dopo la data solo date e parole di testata
    voci = [(50, 120, "Situazione"), _testata(430, 120, "31/12/2025"), (450, 120, "Pagina"), (520, 120, "1")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [None, None]


def test_data_di_stampa_accanto_al_periodo_non_e_una_testata(tmp_path):
    # 1432: «Stato Patrimoniale dal 01/01/2026 al 11/09/2026 12/10/2026», la data nuda e' la stampa
    voci = [(50, 120, "Stato Patrimoniale dal"), _testata(380, 120, "01/01/2026"), (385, 120, "al"),
            _testata(430, 120, "11/09/2026"), _testata(540, 120, "12/10/2026")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert cols[1].fine is None


def test_una_riga_datata_piu_in_alto_non_data_la_colonna_che_la_testata_lascia_vuota(tmp_path):
    # 1540: «Bilancio di verifica al 30/06/2025» sopra la testata «Periodo al 30/06/2026 … al 30/06/2025» delle
    # colonne dei totali; la colonna dei parziali resta senza data, non prende il 2025
    bordi = [330, 400, 470, 540]
    voci = [(50, 100, "Bilancio di verifica al"), _testata(330, 100, "30/06/2025"),
            (50, 122, "Descrizione"), _testata(400, 122, "30/06/2026"), _testata(540, 122, "30/06/2025")]
    voci += _righe_dati(bordi, [(a, a, b, b) for a, b in zip(_A, _B)])
    cols = _colonne(tmp_path, voci)
    assert cols[0].fine is None
    assert (cols[1].fine, cols[1].mesi) == (date(2026, 6, 30), 6)


def test_scostamento_percentuale_in_un_token_solo(tmp_path):
    # 161: «%Scost.» sopra una colonna a due decimali che i numeri non dicono percentuale
    voci = [_testata(400, 110, "Esercizio"), _testata(470, 110, "Esercizio"), _testata(540, 110, "%Scost.")]
    voci += _righe_dati([400, 470, 540], [(a, b, Decimal("14.92")) for a, b in zip(_A, _B)])
    assert [c.ruolo for c in _colonne(tmp_path, voci)][2] == "percentuale"


def test_percento_in_una_descrizione_non_fa_testata(tmp_path):
    # 171, 1478: «TELEFONIA(80%)», «100%» sono righe di conti
    from importers.lettore.colonne import _norm_testata
    assert _norm_testata("%Scost.") == "%" and _norm_testata("Diff.%") == "%"
    assert _norm_testata("TELEFONIA(80%)") != "%" and _norm_testata("100%") != "%"


# --- Task 2b (Fase 3): «Saldo Costi Ricavi Costi Ricavi» (1566) -----------------------------------------------------

def _testata_saldo_e_lati(parole):
    bordi = [330, 400, 470, 540, 590]
    return [_testata(x, 110, p) for x, p in zip(bordi, parole)], bordi


def test_saldo_con_costi_e_ricavi_e_una_testata_con_un_saldo(tmp_path):
    testata, bordi = _testata_saldo_e_lati(["Saldo", "Costi", "Ricavi", "Costi", "Ricavi"])
    valori = [(a, b, c, b, c) for a, b, c in zip(_A, _B, _A)]
    cols = _colonne(tmp_path, testata + _righe_dati(bordi, valori))
    # il saldo e' un saldo; le altre colonne restano valori (i totali dei mastri stanno li')
    assert [c.ruolo for c in cols][0] == "saldo"
    assert {c.ruolo for c in cols[1:]} <= {"esercizio", "mastro"}


def test_costi_e_ricavi_senza_saldo_restano_testata_di_lato(tmp_path):
    # le testate di lato delle contrapposte non dicono un ruolo: senza un «Saldo» accanto non cambiano nulla
    voci = [_testata(430, 110, "Costi"), _testata(540, 110, "Ricavi")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert {c.ruolo for c in cols} == {"esercizio"}


def test_scostamento_percentuale_con_un_decimale_non_e_un_esercizio():
    # 1642, 1750 (cifre inventate): corrente, precedente, differenza e lo scostamento relativo con un decimale
    # («13,0-»); la forma dell'importo non lo dice percentuale, l'aritmetica si'
    from decimal import Decimal as D
    from importers.lettore.colonne import _e_percentuale
    righe = [[D("870"), D("1000"), D("-130"), D("-13.0")], [D("2200"), D("2000"), D("200"), D("10.0")],
             [D("50"), D("80"), D("-30"), D("-37.5")], [D("300"), D("300"), D("0"), D("0.0")]]
    assert _e_percentuale(righe, 3, 2, 1)
    assert not _e_percentuale(righe, 0, 2, 1)


# --- Dicembre 2026: le testate che dicono il ruolo di una colonna senza una data -------------------------------------

_C = [Decimal(v) for v in ("300.00", "120.00", "4000.00", "8.00", "900.00", "50.00")]
_D = [Decimal(v) for v in ("2534.56", "1380.50", "102765.43", "19.30", "8500.00", "827.77")]


def _quattro_colonne(testata):
    bordi = [330, 410, 490, 570]
    voci = [(20, 120, "ATTIVO")] + [_testata(x, 120, t) for x, t in zip(bordi, testata)]
    return voci + _righe_dati(bordi, list(zip(_A, _B, _C, _D)))


def test_saldo_iniziale_dare_avere_saldo_finale_sono_un_periodo_solo(tmp_path):
    # «Saldo iniziale · Dare · Avere · Saldo finale» con la didascalia a sinistra: il saldo iniziale non e' l'esercizio
    # precedente e il dare non e' la colonna corrente; il saldo finale e' l'unica colonna di valori
    cols = _colonne(tmp_path, _quattro_colonne(["Saldo iniziale", "Dare", "Avere", "Saldo finale"]))
    assert [c.ruolo for c in cols] == ["iniziale", "dare", "avere", "esercizio"]


def test_saldo_dare_e_saldo_avere_sono_i_lati_dello_stesso_saldo(tmp_path):
    voci = [(30, 120, "CONTO"), (70, 120, "DESCRIZIONE"), _testata(330, 120, "SALDO DARE"),
            _testata(410, 120, "SALDO AVERE")]
    voci += _righe_dati([330, 410], [(a, None) if k % 2 else (None, b) for k, (a, b) in enumerate(zip(_A, _B))]
                        + list(zip(_C, [None] * 6)) + list(zip([None] * 6, _D)))
    cols = _colonne(tmp_path, voci)
    # i lati dello stesso saldo, mai sulla stessa riga: un saldo solo, l'avere col segno rovesciato (giro 2, lotto C)
    assert [(c.ruolo, c.saldo_di) for c in cols] == [("saldo", None), ("avere", 0)]


def test_dettaglio_accanto_alla_colonna_dell_anno(tmp_path):
    # «Importi in unita' di euro · Dettaglio · 30.09.2026»: la colonna «Dettaglio» porta le sottovoci, l'anno e' l'altra
    voci = [(20, 120, "Importi in unita' di euro"), _testata(460, 120, "Dettaglio"), _testata(535, 120, "30.09.2026")]
    voci += _righe_dati([460, 535], [(a, None) if k % 2 else (None, b) for k, (a, b) in enumerate(zip(_A, _B))]
                        + list(zip(_C, _D)))
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["dettaglio", "esercizio"]
    assert cols[1].fine == date(2026, 9, 30)


def test_una_frase_piu_in_alto_non_qualifica_la_colonna(tmp_path):
    # «... in dettaglio» in una frase sopra la tabella, e la testata vera piu' vicina agli importi: conta la testata
    voci = [(20, 60, "Stampa i clienti e i fornitori in"), _testata(330, 60, "dettaglio"),
            _testata(330, 120, "Saldo"), _testata(570, 120, "Saldo")]
    voci += _righe_dati([330, 410, 570], list(zip(_A, _B, _C)))
    cols = _colonne(tmp_path, voci)
    assert cols[0].ruolo != "dettaglio"


def test_la_valuta_accanto_alla_data_e_testata(tmp_path):
    # «Voce 31/10/2026 (€) 31/12/2025 (€)»: la valuta fra parentesi non toglie le date alle colonne
    voci = [(50, 120, "Voce"), _testata(400, 120, "31/10/2026"), _testata(430, 120, "(EUR)"),
            _testata(510, 120, "31/12/2025"), _testata(540, 120, "(EUR)")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2026, 10, 31), date(2025, 12, 31)]


# --- dicembre 2026, giro 2 (lotto C): testate abbreviate, mastri con sottoconti rientrati -----------------------------

def test_testata_abbreviata_es_corr_es_prec(tmp_path):
    # «Descrizione Es. corr. 2026 Es. prec. 2025»: le abbreviazioni sono parole di testata, gli anni stanno sopra le
    # colonne
    voci = [(50, 120, "Descrizione"), (330, 120, "Es."), (350, 120, "corr."), _testata(430, 120, "2026"),
            (440, 120, "Es."), (460, 120, "prec."), _testata(540, 120, "2025")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2026, 12, 31), date(2025, 12, 31)]
    assert [c.corrente for c in cols] == [True, False]


def test_esercizio_a_due_anni_dopo_la_sua_parola(tmp_path):
    # «ESER. 25/25 ESER. 24/24»: l'esercizio che finisce in quell'anno, come un anno nudo
    voci = [(50, 120, "DESCRIZIONE VOCE"), (370, 120, "ESER."), _testata(430, 120, "25/25"),
            (480, 120, "ESER."), _testata(540, 120, "24/24")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [date(2025, 12, 31), date(2024, 12, 31)]
    assert [c.mesi for c in cols] == [None, None]
    assert [c.corrente for c in cols] == [True, False]


def test_due_cifre_senza_la_parola_dell_esercizio_non_sono_un_periodo(tmp_path):
    # «12/25» da solo puo' essere un mese: senza «Es.»/«Eser.» davanti non e' una data
    voci = [(50, 120, "DESCRIZIONE"), _testata(430, 120, "12/25"), _testata(540, 120, "11/25")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [None, None]


def test_esercizio_a_due_anni_non_consecutivi_non_e_un_periodo(tmp_path):
    voci = [(50, 120, "DESCRIZIONE"), (370, 120, "ESER."), _testata(430, 120, "25/21"),
            (480, 120, "ESER."), _testata(540, 120, "24/27")]
    voci += _righe_dati([430, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.fine for c in cols] == [None, None]


def _mastri_con_sottoconti(gruppi):
    """Mastri a destra (x 540), conti a 440 e i loro sottoconti rientrati a 430 (dentro la stessa colonna): ogni
    gruppo e' (mastro, [(conto, [sottoconti])]); un conto negativo col meno in coda."""
    voci, y = [], 130
    for m, (nome, conti) in enumerate(gruppi):
        totale = sum(Decimal(c) for c, _ in conti)
        voci += [(50, y, f"MASTRO {nome}"), (540, y, _fmt(totale))]
        y += 14
        for k, (conto, sotto) in enumerate(conti):
            v = Decimal(conto)
            # il meno in coda sporge oltre il bordo delle cifre, allineate a 440
            coda = "-" if v < 0 else ""
            voci += [(70, y, f"CONTO {nome}.{k + 1}"),
                     (440 + fitz.get_text_length(coda, fontsize=_CORPO), y, _fmt(abs(v)) + coda)]
            y += 14
            for j, s in enumerate(sotto):
                voci += [(90, y, f"SOTTOCONTO {nome}.{k + 1}.{j + 1}"), (430, y, _fmt(Decimal(s)))]
                y += 14
    return voci


def test_mastri_su_conti_con_sottoconti_rientrati(tmp_path):
    # i sottoconti stampati qualche punto a sinistra dei conti, nella stessa colonna: la somma dei mastri si fa sul
    # livello dei conti, che la rifa'; contarli tutti la raddoppierebbe
    gruppi = [("A", [("300.00", ["100.00", "200.00"]), ("45.50", [])]),
              ("B", [("1000.00", ["400.00", "600.00"]), ("-20.00", [])]),
              ("C", [("77.70", ["77.70"]), ("12.30", ["2.30", "10.00"])]),
              ("D", [("5.00", ["5.00"])])]
    cols = _colonne(tmp_path, _mastri_con_sottoconti(gruppi))
    assert [c.ruolo for c in cols] == ["esercizio", "mastro"]
    assert [c.corrente for c in cols] == [True, False]


def test_sottoconti_rientrati_che_non_rifanno_i_mastri_non_fanno_mastri(tmp_path):
    gruppi = [("A", [("300.00", ["100.00", "200.00"]), ("45.50", [])]),
              ("B", [("1000.00", ["400.00", "600.00"]), ("20.00", [])]),
              ("C", [("77.70", ["77.70"]), ("12.30", ["2.30", "10.00"])]),
              ("D", [("5.00", ["5.00"])])]
    voci = _mastri_con_sottoconti(gruppi)
    voci = [v if v[2] != "1.020,00" else (v[0], v[1], "1.030,00") for v in voci]   # un mastro che non torna
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["esercizio", "esercizio"]


def test_saldo_dare_e_saldo_avere_sono_un_saldo_solo(tmp_path):
    # «CONTO DESCRIZIONE SALDO DARE SALDO AVERE»: un conto in una sola delle due colonne; le due colonne sono il saldo
    voci = [(30, 120, "CONTO"), (70, 120, "DESCRIZIONE"), _testata(440, 120, "SALDO DARE"),
            _testata(540, 120, "SALDO AVERE")]
    for k, v in enumerate(_A + _B):
        voci += [(50, 140 + k * 14, f"CONTO {k + 1}"), (440 if k % 2 else 540, 140 + k * 14, _fmt(v))]
    voci += [(50, 140 + 12 * 14, "TOTALE A PAREGGIO"), (440, 140 + 12 * 14, "9.999,00"),
             (540, 140 + 12 * 14, "9.999,00")]
    cols = _colonne(tmp_path, voci)
    assert [(c.ruolo, c.saldo_di) for c in cols] == [("saldo", None), ("avere", 0)]
    assert cols[0].corrente


def test_dare_e_avere_dei_movimenti_non_sono_un_saldo(tmp_path):
    # i movimenti stampano dare e avere sulla stessa riga, diversi: il saldo non e' stampato
    voci = [(30, 120, "CONTO"), (70, 120, "DESCRIZIONE"), _testata(440, 120, "SALDO DARE"),
            _testata(540, 120, "SALDO AVERE")]
    voci += _righe_dati([440, 540], list(zip(_A, _B)))
    cols = _colonne(tmp_path, voci)
    assert [c.ruolo for c in cols] == ["dare", "avere"]
    assert [c.saldo_di for c in cols] == [None, None]
