"""Un bilancio di verifica col piano dei conti a codici puntati a segmenti corti («7.1.3.20») e il lato del saldo
in una colonna «SEGNO» D/A e' un elenco di conti (giro di dicembre 2026, causa «elenco-conti-non-riconosciuto»):
finiva «non riconosciuto», senza alcuna lettura. Testi e importi inventati."""
from importers.bilancio_classifier import ROUTE_TRIAL, ROUTE_UNSUPPORTED, classify_bilancio


def _verifica(con_segno=True, n=40):
    righe = ["CONTO", "ANAGRA", "SALDO", "SEGNO" if con_segno else "NOTE"]
    for k in range(n):
        classe = 1 + k % 4
        righe += [f"{classe}.2.{k % 7}.{10 + k}", f"CONTO DI PROVA {k}",
                  f"{1000 + 37 * k},{k % 100:02d}" + (" D" if classe in (1, 3) else " A") * con_segno]
    return "\n".join(righe) + "\n"


def test_codici_puntati_corti_con_colonna_segno_sono_un_elenco_di_conti():
    c = classify_bilancio(text=_verifica())
    assert c.route == ROUTE_TRIAL, c
    assert c.signals["dotted_corto"] >= 30 and c.signals["segno_da"] >= 30


def test_senza_lato_del_saldo_non_basta():
    c = classify_bilancio(text=_verifica(con_segno=False))
    assert c.route == ROUTE_UNSUPPORTED, c


def test_importi_con_le_migliaia_non_sono_codici():
    testo = "\n".join(f"1.234.{100 + k}" for k in range(40))
    c = classify_bilancio(text=testo)
    assert c.signals["dotted_corto"] == 0
