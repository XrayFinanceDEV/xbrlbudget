"""«Bilancio di verifica» e «sezioni contrapposte» fanno di un PDF un elenco a sezioni contrapposte solo
in un'intestazione, mai nella frase di una nota (dicembre 2026: uno schema di legge che citava in una nota
a pie' di pagina il bilancio di verifica da cui era costruito diventava una «contrapposte», e la sua
eccezione al modo «conti» non scattava). Documenti e cifre inventati."""
import fitz

from importers.situazione_contabile_parser import is_contrapposte_file


def _pdf(tmp_path, righe, nome):
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    for (x, y), testo in righe:
        pg.insert_text((x, y), testo, fontname="helv", fontsize=8)
    path = str(tmp_path / nome)
    doc.save(path)
    return path


_SCHEMA = [((30, 60 + i * 12), f"{k}) voce di esempio {i}   1.{i}00,00")
           for i, k in enumerate(["A", "B", "C", "D", "E"])]


def test_una_nota_a_pie_di_pagina_non_e_un_titolo(tmp_path):
    pdf = _pdf(tmp_path, [((30, 30), "STATO PATRIMONIALE")] + _SCHEMA + [
        ((30, 760), "Schema costruito dal bilancio di verifica al 30/06/2026 (stampa provvisoria, non assestata)")],
        "nota.pdf")
    assert is_contrapposte_file(pdf) is False


def test_il_titolo_in_testa_resta_un_marcatore(tmp_path):
    pdf = _pdf(tmp_path, [((30, 30), "Bilancio di verifica al 31/12/2025")] + _SCHEMA, "titolo.pdf")
    assert is_contrapposte_file(pdf) is True


def test_un_titolo_lungo_in_testa_resta_un_marcatore(tmp_path):
    pdf = _pdf(tmp_path, [((30, 30), "Stato Patrimoniale e Conto Economico a Sezioni Contrapposte - dal "
                                     "01-01-2026 al 30-09-2026")] + _SCHEMA, "lungo.pdf")
    assert is_contrapposte_file(pdf) is True


def test_una_riga_corta_in_fondo_resta_un_marcatore(tmp_path):
    pdf = _pdf(tmp_path, _SCHEMA + [((30, 700), "BILANCIO DI VERIFICA")], "corta.pdf")
    assert is_contrapposte_file(pdf) is True


def test_totale_a_pareggio_vale_ovunque(tmp_path):
    pdf = _pdf(tmp_path, _SCHEMA + [((30, 700), "TOTALE A PAREGGIO   5.000,00   5.000,00 e altro testo qui")],
               "pareggio.pdf")
    assert is_contrapposte_file(pdf) is True
