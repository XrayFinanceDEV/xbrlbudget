"""Il confine fra le due sezioni contrapposte non taglia una didascalia (giro di dicembre 2026, causa
«subtotali-sommati-alle-foglie»). I titoli dei gruppi senza codice del lato destro cominciano piu' a sinistra
dei codici: il confine stimato sul centro dei codici mandava la prima parola a sinistra, «Totale ricavi»
diventava «ricavi», non era piu' riconosciuto come totale e i ricavi si contavano due volte. PDF sintetico,
importi e nomi inventati."""
import fitz

from importers.detail_enrichment import collect_source_rows

_FONT = fitz.Font("helv")


def _a_destra(page, x, y, testo):
    page.insert_text((x - _FONT.text_length(testo, fontsize=9), y), testo, fontsize=9)


def _documento(path):
    doc = fitz.open()
    p = doc.new_page(width=845, height=595)
    p.insert_text((35, 60), "Attività", fontsize=9)
    p.insert_text((432, 60), "Passività", fontsize=9)
    sinistra = [(None, "Immobilizzazioni", "300,00"), ("1010001", "Impianti", "200,00"),
                ("1010002", "Attrezzature", "100,00"), (None, "Crediti", "120,00"),
                ("1020001", "Clienti Italia", "70,00"), ("1020002", "Clienti estero", "50,00"),
                (None, "Totale attivo", "420,00")]
    destra = [(None, "Patrimonio netto", "250,00"), ("2010001", "Capitale sociale", "150,00"),
              ("2010002", "Riserva legale", "100,00"), (None, "Debiti a breve termine", "170,00"),
              ("2020001", "Fornitori Italia", "120,00"), ("2020002", "Erario c/ritenute", "50,00"),
              (None, "Totale passivo", "420,00")]
    y = 80
    for (cs, ds, vs), (cd, dd, vd) in zip(sinistra, destra):
        if cs:
            p.insert_text((42, y), cs, fontsize=9)
            p.insert_text((90, y), ds, fontsize=9)
        else:
            p.insert_text((35, y), ds, fontsize=9)
        _a_destra(p, 400, y, vs)
        if cd:
            p.insert_text((462, y), cd, fontsize=9)
            p.insert_text((504, y), dd, fontsize=9)
        else:
            p.insert_text((447, y), dd, fontsize=9)
        _a_destra(p, 800, y, vd)
        y += 20
    doc.save(str(path))
    doc.close()


def test_il_confine_non_taglia_le_didascalie_dei_gruppi(tmp_path):
    path = tmp_path / "contrapposte.pdf"
    _documento(path)
    righe = collect_source_rows(str(path))
    sinistra = [r.text for r in righe if r.side == "L"]
    destra = [r.text for r in righe if r.side == "R"]
    assert any(t.startswith("Patrimonio netto") for t in destra), destra
    assert any(t.startswith("Totale passivo") for t in destra), destra
    assert any(t.startswith("Debiti a breve termine") for t in destra), destra
    # nessuna parola del lato destro resta attaccata in coda a una riga del lato sinistro
    assert not any(t.endswith(("Patrimonio", "Totale", "Debiti")) for t in sinistra), sinistra


def test_pagina_senza_due_lati_resta_a_sezione_unica():
    """Un confine che cade dentro le descrizioni e, spostato all'inizio della didascalia, non lascia alcun
    importo a sinistra: la pagina ha un lato solo (le pagine di soli costi di una contrapposta)."""
    from importers.detail_enrichment import _PAGINA_A_SEZIONE_UNICA, _confine_fuori_dalle_didascalie
    from importers.situazione_contabile_parser import _be_cluster_physical_rows

    parole = []
    for k, (codice, descrizione, importo) in enumerate((("3.1.1", "CONSULENZE TECNICHE ESTERNE", "1.000,00"),
                                                         ("3.1.2", "MANUTENZIONI ORDINARIE", "250,00"))):
        y0 = 100 + 14 * k
        x = 34.0
        for testo in [codice] + descrizione.split():
            larghezza = _FONT.text_length(testo, fontsize=9)
            parole.append((x, y0, x + larghezza, y0 + 9, testo, 0, 0, 0))
            x += larghezza + 2.3
        parole.append((354.0, y0, 390.0, y0 + 9, importo, 0, 0, 0))
    confine = parole[2][0] + 5      # dentro la seconda parola della descrizione
    esito = _confine_fuori_dalle_didascalie(parole, confine, _be_cluster_physical_rows)
    assert esito is _PAGINA_A_SEZIONE_UNICA
