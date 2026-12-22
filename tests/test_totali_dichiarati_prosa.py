"""Il totale di controllo stampato viene dal prospetto, mai da una frase.

Contesto (2026-12-22, giro1d): ogni bilancio micro (art. 2435-ter) ripete nella nota le soglie
«Totale dell'attivo dello stato patrimoniale: 175.000 euro;». Il marcatore «totale dell'attivo»
la prendeva per il totale attivo (il piu' grande vince), e il controllo diceva che al bilancio
mancava una parte dell'attivo. Numeri inventati.

Run: python -m pytest tests/test_totali_dichiarati_prosa.py -v
"""
from decimal import Decimal as D

from importers.pdf_extractor_llm import _declared_control_totals

PROSPETTO = """Stato patrimoniale
Attivo
C) Attivo circolante 61.200
Totale attivo 61.200
Passivo
Totale passivo 61.200
"""

NOTA = """La societa' rientra nei limiti dell'art. 2435-ter:
1. totale dell'attivo dello stato patrimoniale: 175.000 euro;
2. ricavi delle vendite e delle prestazioni: 350.000 euro;
"""


def test_la_soglia_della_nota_non_e_il_totale_attivo():
    totali = _declared_control_totals("", text=PROSPETTO + NOTA)
    assert totali["attivo"] == D("61200")
    assert totali["passivo"] == D("61200")


def test_il_totale_coi_due_punti_sul_rigo_del_prospetto_resta():
    totali = _declared_control_totals("", text="Totale attivo: 61.200\nTotale passivo: 61.200 €\n")
    assert totali["attivo"] == D("61200")
    assert totali["passivo"] == D("61200")
