"""Schema di legge generico: le regole del giro 2 di dicembre (lotto B), su dati inventati.

- colonne: i numeri sparsi nelle descrizioni non fanno una colonna; con due anni in testata gli
  esercizi sono le colonne datate; lo stesso importo due volte su ogni riga e' una colonna sola;
  "Saldo iniziale | Dare | Avere | Saldo finale" ha un esercizio solo, il saldo finale; la cella
  di una colonna di percentuali e la parola "Euro" della didascalia non sono importi;
- righe: la testata ripetuta si toglie anche dalla pagina senza voci di legge; i filetti a
  caratteri e il testo verticale del margine non sono righe; la didascalia rimasta a meta' frase
  continua nella riga sotto; la parola spaziata "T O T A L E" si ricompatta;
- struttura: i conti d'ordine stanno fuori dal prospetto; la prima voce di un lato o del conto
  economico apre la sezione che il documento non intitola; il dettaglio coi segni stampati
  (parentesi, segno della sezione, decine di righe a zero), la testa che somma alla riga, il
  sottogruppo senza enumeratore col suo subtotale, la sezione straordinaria a zero, la sezione
  finanziaria stampata col solo saldo.

Run: python -m pytest tests/test_schema_legge_generico_giro2.py -v
"""
import os
import sys
from decimal import Decimal as D

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from importers import schema_legge_generico as G  # noqa: E402
from importers import xbrl_reso_parser as reso  # noqa: E402


def _r(didascalia, *valori):
    return reso._Riga(didascalia, [D(v) for v in valori], 0)


def _w(testo, x1, y=100.0, larghezza=30.0):
    """Una parola di ``get_text("words")``: bordo destro x1."""
    return (x1 - larghezza, y - 4, x1, y + 4, testo, 0, 0, 0)


def _giudica(grezze, n_col=1, anni=None):
    righe, colonne, anni_letti = G._righe_da_grezze(grezze, n_col, anni or {})
    with fitz.open() as doc:
        doc.new_page()
        return G._giudica(doc, righe, colonne, anni_letti, tabelle_nota=[])


# --------------------------------------------------------------------------------------
# Colonne
# --------------------------------------------------------------------------------------

def test_i_numeri_sparsi_nelle_descrizioni_non_sono_una_colonna():
    righe = [[_w("CONTO", 100), _w(n, x), _w("1.000,00", 400)]
             for n, x in (("1234", 190), ("55", 196), ("2023", 205), ("77", 214))]
    assert G._colonne_pagina(righe) == [400]


def test_una_colonna_allineata_resta_colonna():
    righe = [[_w("voce", 100), _w("1.000,00", 400 + d)] for d in (0, 0.5, 1, 0.2)]
    assert len(G._colonne_pagina(righe)) == 1


def test_con_due_anni_in_testata_gli_esercizi_sono_le_colonne_datate():
    assert G._ruoli_datati([0, 2, 3, 4], {1: 2026, 2: 2026, 3: 2025}) == [2, 3]
    # senza due anni diversi decide l'ordine, come sempre
    assert G._ruoli_datati([0, 2, 3], {2: 2026}) == [0, 2, 3]


def test_lo_stesso_importo_due_volte_su_ogni_riga_e_una_colonna_sola():
    gemelle = [(0, f"voce {k}", [D(k * 10), D(k * 10)]) for k in range(1, 6)]
    assert G._colonne_gemelle(gemelle)
    diverse = gemelle + [(0, "altra", [D(7), D(8)])]
    assert not G._colonne_gemelle(diverse)
    assert not G._colonne_gemelle([(0, "zero", [D(0), D(0)])] * 6)


def test_la_testata_coi_movimenti_dice_la_colonna_del_saldo_finale():
    testata = [_w("ATTIVO", 60), _w("Saldo", 290), _w("iniziale", 330), _w("Dare", 410),
               _w("Avere", 490), _w("Saldo", 540), _w("finale", 570)]
    assert G._testata_movimenti(" ".join(str(w[4]) for w in testata))
    assert G._bordo_saldo_finale([[_w("riga", 60)], testata]) == 570
    assert G._bordo_saldo_finale([[_w("Esercizio", 400), _w("2025", 450)]]) is None


def test_la_percentuale_e_la_parola_euro_lontana_non_entrano_negli_importi():
    riga = [_w("Ricavi", 60), _w("1.000", 400), _w("1.000", 470), _w("-", 530), _w("99%", 565)]
    assert G._coda_importi(riga) == 1
    riga = [_w("Differenza", 80), _w("di", 100), _w("Euro", 130), _w("0,00", 450), _w("€", 460, larghezza=6)]
    assert [str(w[4]) for w in riga[:G._coda_importi(riga)]] == ["Differenza", "di", "Euro"]


# --------------------------------------------------------------------------------------
# Righe
# --------------------------------------------------------------------------------------

def test_il_testo_verticale_del_margine_non_e_una_riga():
    with fitz.open() as doc:
        pagina = doc.new_page()
        pagina.insert_text((100, 100), "Ricavi 1.000", fontsize=9)
        pagina.insert_text((20, 400), "Stampato con tecnologia", fontsize=9, rotate=90)
        parole = [str(w[4]) for r in G._righe_pagina(pagina) for w in r]
    assert "Ricavi" in parole and "Stampato" not in parole and "tecnologia" not in parole


def test_i_filetti_a_caratteri_non_sono_parole():
    assert G._FILETTO.match("===============") and G._FILETTO.match("---------")
    assert not G._FILETTO.match("-") and not G._FILETTO.match("1.000")


def test_la_parola_spaziata_si_ricompatta():
    assert G._ricompatta_spaziato("T O T A L E D) DEBITI") == "TOTALE D) DEBITI"
    assert G._ricompatta_spaziato("T O T A L E P A S S I V O") == "TOTALE PASSIVO"
    assert G._ricompatta_spaziato("Totalecrediti") == "Totalecrediti"
    assert G._forma("T O T A L E D) DEBITI") == "Totale DEBITI"
    assert G._forma("T O T A L E P A S S I V O") == "Totale passivo"


def test_la_differenza_abbreviata_differ_e_il_subtotale_calcolato():
    assert G._forma("DIFFER. TRA VALORE E COSTI DELLA PRODUZIONE (A-B)") == \
        "Differenza tra valore e costi della produzione"
    assert G._forma("23) Risultati d'esercizio") == "Utile (perdita) dell'esercizio"


def test_la_didascalia_a_meta_frase_continua_nella_riga_sotto():
    grezze = [(0, "C) TRATTAMENTO DI FINE RAPPORTO DI", [D(50)]),
              (0, "LAVORO SUBORDINATO", [None]),
              (0, "Riserve da condono:", [None])]
    out = G._unisci_a_capo(grezze[:2])
    assert out == [(0, "C) TRATTAMENTO DI FINE RAPPORTO DI LAVORO SUBORDINATO", [D(50)])]
    # una riga che finisce coi due punti e' un titolo, non il seguito
    assert len(G._unisci_a_capo([(0, "Differenza da arrotondamento di", [D(0)]), grezze[2]])) == 2
    # la parola spaziata non finisce con la congiunzione "o"
    assert len(G._unisci_a_capo([(0, "T O T A L E P A S S I V O", [D(9)]),
                                 (0, "CONTI D'ORDINE", [None])])) == 2


# --------------------------------------------------------------------------------------
# Dettaglio
# --------------------------------------------------------------------------------------

def test_il_dettaglio_coi_segni_vale_anche_cambiato_di_segno_e_senza_le_righe_a_zero():
    bersaglio = [D(300), D(-40)]
    valori = [[D(500), D(100)], [D(800), D(60)]] + [[D(0), D(0)]] * 12
    assert G._scompone(bersaglio, valori, D(0))


def test_le_righe_fra_parentesi_si_sottraggono():
    corsa = [_r("Materie prime", 700, 600), _r("Semilavorati", 400, 450), _r("(Sconti su acquisti)", 100, 50)]
    corsa += [_r(f"conto a zero {k}", 0, 0) for k in range(10)]
    assert G._scompone_tra_parentesi([D(1000), D(1000)], corsa, D(0))
    assert not G._scompone_tra_parentesi([D(1200), D(1100)], corsa, D(0))


def test_la_testa_che_somma_alla_riga_e_il_suo_dettaglio_e_la_sorella_resta():
    righe = [_r("20) Imposte sul reddito dell'esercizio"),
             _r("Imposte correnti", 1000, 800),
             _r("IRES di competenza", 760, 600),
             _r("IRAP di competenza", 240, 200),
             _r("Imposte relative ad esercizi precedenti", 0, 50),
             _r("Totale delle imposte sul reddito dell'esercizio", 1000, 850)]
    out = [r.didascalia for r in G._togli_dettaglio_conti(righe)]
    assert "IRES di competenza" not in out and "IRAP di competenza" not in out
    assert "Imposte relative ad esercizi precedenti" in out
    # una sola riga uguale alla voce non basta: puo' essere una sorella
    assert G._testa_che_somma([D(10)], [_r("sorella", 10), _r("altra", 5)], D(0)) == 0


def test_le_righe_tutte_a_zero_sotto_una_voce_con_importo_si_tolgono():
    righe = [_r("IX - Utile (perdita) dell'esercizio", 70), _r("Acconti su dividendi", 0),
             _r("Copertura parziale perdita", 0), _r("Totale patrimonio netto", 70)]
    assert [r.didascalia for r in G._togli_dettaglio_conti(righe)] == [
        "IX - Utile (perdita) dell'esercizio", "Totale patrimonio netto"]


def test_sotto_righe_tutte_a_zero_va_via_anche_il_totale_che_ripete_la_voce():
    """"VI - Altre riserve 3", il suo elenco a zero (la riga che porta l'importo e' andata persa col
    salto pagina), "Totale altre riserve 3": il totale rimasto chiudeva il patrimonio netto e la
    "VII" dopo restava senza sezione (``didascalia_non_collocabile``). Un totale con un altro
    importo o un altro nome resta: e' un controllo, non una ripetizione."""
    testa = [_r("VI - Altre riserve, distintamente indicate", 3), _r("Riserva straordinaria", 0),
             _r("Varie altre riserve", 0)]
    coda = [_r("VII - Riserva per operazioni di copertura dei flussi finanziari attesi", 0)]
    lette = G._togli_dettaglio_conti(testa + [_r("Totale altre riserve", 3)] + coda)
    assert [r.didascalia[:3] for r in lette] == ["VI ", "VII"]
    for totale in (_r("Totale altre riserve", 5), _r("Totale patrimonio netto", 3)):
        assert totale in G._togli_dettaglio_conti(testa + [totale] + coda)


def test_il_sottogruppo_senza_enumeratore_perde_titolo_e_subtotale():
    righe = [_r("VI - Altre riserve, distintamente indicate"),
             _r("Riserva straordinaria", 5),
             _r("Riserve da condono fiscale:"),
             _r("Riserva da condono ex lege", 0),
             _r("Totale riserve da condono fiscale:", 0),
             _r("Varie altre riserve", 20),
             _r("Totale altre riserve, distintamente indicate", 25)]
    out = [r.didascalia for r in G._sottogruppi_senza_enumeratore(righe, D(0))]
    assert "Riserve da condono fiscale:" not in out and "Totale riserve da condono fiscale:" not in out
    assert "Varie altre riserve" in out
    # un subtotale che non e' la somma delle sue righe resta (decidera' il totale stampato)
    righe[4] = _r("Totale riserve da condono fiscale:", 3)
    assert len(G._sottogruppi_senza_enumeratore(righe, D(0))) == len(righe)


def test_la_sezione_straordinaria_a_zero_si_toglie_e_con_importi_resta():
    righe = [_r("Conto economico"), _r("E) Proventi e oneri straordinari"), _r("20) proventi"),
             _r("plusvalenze", 0), _r("21) oneri"), _r("minusvalenze", 0),
             _r("Risultato prima delle imposte", 10)]
    assert [r.didascalia for r in G._straordinari_a_zero(righe)] == ["Conto economico",
                                                                     "Risultato prima delle imposte"]
    righe[3] = _r("plusvalenze", 4)
    assert G._straordinari_a_zero(righe) == righe


def test_la_sezione_finanziaria_col_solo_saldo_va_sulla_voce_del_suo_segno():
    righe = [_r("Conto economico"), _r("C) Proventi e oneri finanziari", -30, 12),
             _r("Risultato prima delle imposte", 70, 80)]
    out = G._sezioni_finanziarie_nette(righe)
    valori = {r.didascalia.split(" (")[0]: [int(v) for v in r.valori] for r in out}
    assert valori["16) altri proventi finanziari"] == [0, 12]
    assert valori["17) interessi e altri oneri finanziari"] == [30, 0]
    assert valori["Totale proventi e oneri finanziari"] == [-30, 12]
    # con le sue sotto-voci la sezione resta com'e'
    con_voci = [righe[0], _r("C) Proventi e oneri finanziari", -30), _r("17) interessi", 30)]
    assert G._sezioni_finanziarie_nette(con_voci) == con_voci


# --------------------------------------------------------------------------------------
# Struttura, fino all'adozione
# --------------------------------------------------------------------------------------

_SP_SENZA_TITOLI = [
    (0, "STATO PATRIMONIALE", [None]),
    (0, "A) Crediti verso soci per versamenti dovuti", [None]),
    (0, "Parte richiamata", [D(0)]),
    (0, "Totale crediti verso soci", [D(0)]),
    (0, "B) Immobilizzazioni", [None]),
    (0, "II - Immobilizzazioni materiali", [D(100)]),
    (0, "Totale immobilizzazioni", [D(100)]),
    (0, "ATTIVO", [D(100)]),
    (0, "A) Patrimonio netto", [None]),
    (0, "I - Capitale", [D(80)]),
    (0, "IX - Utile (perdita) dell'esercizio", [D(20)]),
    (0, "Totale patrimonio netto", [D(100)]),
    (0, "PASSIVO", [D(100)]),
]
_CE = [
    (1, "A) Valore della produzione", [None]),
    (1, "1) ricavi delle vendite e delle prestazioni", [D(50)]),
    (1, "Totale valore della produzione", [D(50)]),
    (1, "B) Costi della produzione", [None]),
    (1, "7) per servizi", [D(30)]),
    (1, "Totale costi della produzione", [D(30)]),
    (1, "Differenza tra valore e costi della produzione", [D(20)]),
    (1, "Risultato prima delle imposte", [D(20)]),
    (1, "21) Utile (perdita) dell'esercizio", [D(20)]),
]


def test_la_prima_voce_di_un_lato_apre_il_lato_che_il_documento_non_intitola():
    righe, _, _ = G._righe_da_grezze(_SP_SENZA_TITOLI + [(1, "CONTO ECONOMICO", [None])] + _CE, 1, {})
    didascalie = [r.didascalia for r in righe]
    assert didascalie[:3] == ["Stato patrimoniale", "Attivo", "A) Crediti verso soci per versamenti dovuti"]
    assert didascalie.index("Passivo") == didascalie.index("A) Patrimonio netto") - 1
    candidato = _giudica(_SP_SENZA_TITOLI + [(1, "CONTO ECONOMICO", [None])] + _CE)
    assert candidato["adottabile"], candidato["rifiuto"]


def test_i_conti_d_ordine_stanno_fuori_e_la_sezione_a_apre_il_conto_economico():
    grezze = _SP_SENZA_TITOLI + [
        (0, "CONTI D'ORDINE", [None]),
        (0, "Fideiussioni", [D(0)]),
        (0, "T O T A L E CONTI D'ORDINE", [D(0)]),
    ] + _CE
    righe, _, _ = G._righe_da_grezze(grezze, 1, {})
    didascalie = [r.didascalia for r in righe]
    assert "Fideiussioni" not in didascalie
    assert didascalie.index("Conto economico") == didascalie.index("A) Valore della produzione") - 1
    assert _giudica(grezze)["adottabile"]
