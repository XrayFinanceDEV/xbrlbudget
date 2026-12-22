"""Task 2 (Fase 3): foglie contate una volta e ancore stampate."""
from decimal import Decimal

from importers.lettore import leggi_pdf
from importers.lettore.foglie import (_fine_finestra, _livelli_eco, _scorri, ancore, colonne_utili,
                                       foglie_contabili)
from tests.lettore.pdf_sintetico import scrivi_pdf
from tests.lettore.test_righe import _INTERI, _a_destra, _riempi
from tests.lettore.test_totali import _righe


def _prospetto_e_nota(tabella):
    prospetto = [(50, 100, "STATO PATRIMONIALE")] + _riempi(140, n=8)
    nota = [(50, 100, "NOTA INTEGRATIVA"), (50, 124, "Patrimonio netto"),
            (268, 140, "Importo"), (304, 140, "Possibilita' di utilizzazione")] + tabella
    return [prospetto, nota]


def _doc(tmp_path, voci, nome="f.pdf", pagine=None):
    p = tmp_path / nome
    scrivi_pdf(p, pagine or [voci])
    return leggi_pdf(str(p))


def _per_etichetta(foglie):
    return {f.etichetta: f for f in foglie}


def test_mastro_e_figli_contano_una_volta(tmp_path):
    doc = _doc(tmp_path, _righe(140, [("Crediti v/clienti", "300,00"), ("Cliente Rossi", "100,00"),
                                      ("Cliente Bianchi", "200,00"), ("Banca", "500,00"), ("Cassa", "50,00"),
                                      ("Totale", "850,00")]))
    foglie = foglie_contabili(doc, 0)
    assert [f.etichetta for f in foglie] == ["Cliente Rossi", "Cliente Bianchi", "Banca", "Cassa"]
    assert sum(f.importo for f in foglie) == Decimal("850.00")


def test_foglia_senza_figli_verificati_resta_foglia(tmp_path):
    # il titolo ha un importo ma i figli non sommano: nessun totale, quindi nessun doppio conteggio da evitare
    doc = _doc(tmp_path, _righe(140, [("Crediti diversi", "999,00"), ("Conto uno", "100,00"), ("Conto due", "250,00"),
                                      ("Banca", "500,00"), ("Cassa", "50,00"), ("Magazzino", "70,00")]))
    nomi = {f.etichetta for f in foglie_contabili(doc, 0)}
    assert "Conto uno" in nomi and "Conto due" in nomi


def test_percorso_legale_dall_antenato(tmp_path):
    voci = [(50, 112, "STATO PATRIMONIALE ATTIVO")]
    voci += _righe(140, [("C) ATTIVO CIRCOLANTE",), ("II - Crediti",), ("1) verso clienti esigibili entro", "300,00"),
                         ("Cliente Rossi", "100,00"), ("Cliente Bianchi", "200,00"), ("Totale crediti", "300,00")])
    doc = _doc(tmp_path, voci)
    f = _per_etichetta(foglie_contabili(doc, 0))["Cliente Rossi"]
    assert f.percorso_legale == "SPA.C.II.1.E"
    assert f.lato_sp == "A"
    assert "1) verso clienti esigibili entro" in f.antenati


def test_ancora_di_macro_voce(tmp_path):
    voci = [(50, 112, "STATO PATRIMONIALE ATTIVO")]
    voci += _righe(140, [("C) ATTIVO CIRCOLANTE",), ("II - Crediti",), ("1) verso clienti esigibili entro", "300,00"),
                         ("Cliente Rossi", "100,00"), ("Cliente Bianchi", "200,00"), ("Totale crediti", "300,00")])
    doc = _doc(tmp_path, voci)
    trovate = {a.chiave: a for a in ancore(doc, 0)}
    assert trovate["sp06"].importo == Decimal("300.00")
    ids = {f.id for f in foglie_contabili(doc, 0)}
    assert set(trovate["sp06"].foglie) == ids


def test_crediti_senza_scadenza_con_foglie_miste_non_ancorano(tmp_path):
    voci = [(50, 112, "STATO PATRIMONIALE ATTIVO")]
    voci += _righe(140, [("C) ATTIVO CIRCOLANTE",), ("II - Crediti",), ("1) verso clienti esigibili entro", "300,00"),
                         ("Cliente Rossi", "300,00"), ("1) verso clienti esigibili oltre", "100,00"),
                         ("Cliente Verdi", "100,00"), ("Totale crediti", "400,00")])
    doc = _doc(tmp_path, voci)
    assert not [a for a in ancore(doc, 0) if a.chiave in ("sp06", "sp07")]


def _contrapposte_sp():
    sx = [("Banca c/c", "110,00"), ("Clienti Rossi", "210,00"), ("Clienti Bianchi", "330,00"),
          ("Magazzino merci", "450,00"), ("Cassa", "500,00"), ("Impianti", "500,00"), ("Totale attivita", "2.100,00")]
    dx = [("Capitale sociale", "250,00"), ("Fornitori Alfa", "310,00"), ("Fornitori Beta", "420,00"),
          ("Mutuo banca", "520,00"), ("Debiti tributari", "500,00"), ("Utile d'esercizio", "100,00"),
          ("Totale passivita", "2.100,00")]
    voci = [(40, 100, "STATO PATRIMONIALE"), (40, 120, "Attivo"), (310, 120, "Passivo")]
    for k, ((a, ia), (b, ib)) in enumerate(zip(sx, dx)):
        y = 140 + 14 * k
        voci += [(40, y, a), (280, y, ia), (310, y, b), (560, y, ib)]
    return voci


def test_ancore_attivo_passivo_utile(tmp_path):
    doc = _doc(tmp_path, _contrapposte_sp())
    corrente, _ = colonne_utili(doc)
    trovate = {a.chiave: a for a in ancore(doc, corrente)}
    assert trovate["attivo"].importo == Decimal("2100.00")
    assert trovate["passivo"].importo == Decimal("2100.00")
    assert trovate["utile"].importo == Decimal("100.00")
    f = _per_etichetta(foglie_contabili(doc, corrente))
    assert f["Banca c/c"].lato_sp == "A" and f["Fornitori Alfa"].lato_sp == "P"
    assert sum(f[e].importo for e in f if f[e].lato_sp == "A") == Decimal("2100.00")
    assert set(trovate["attivo"].foglie) == {x.id for x in f.values() if x.lato_sp == "A"}


def test_righe_della_nota_escluse(tmp_path):
    tabella = []
    for k in range(4):
        y = 156 + k * 16
        tabella += [(45, y, f"Riserva {k + 1}"), (294.6, y, _INTERI[k]), (420, y, _INTERI[k + 1])]
    doc = _doc(tmp_path, None, pagine=_prospetto_e_nota(tabella))
    nomi = {f.etichetta for f in foglie_contabili(doc, 0)}
    assert nomi and all(n.startswith("Voce") for n in nomi)
    assert not any(n.startswith("Riserva") for n in nomi)


def _con_date(voci_dx=(), prima=True):
    return [(50, 100, "STATO PATRIMONIALE"), _a_destra(480, 118, "31/12/2025"), _a_destra(560, 118, "31/12/2024")]


def test_colonne_utili(tmp_path):
    doc = _doc(tmp_path, _con_date() + _riempi(140, n=8))
    assert colonne_utili(doc) == (0, 1)
    solo = _doc(tmp_path, [(50, 100, "STATO PATRIMONIALE"), (560, 118, "31/12/2025")]
                + _riempi(140, n=8, colonne=(560,)), "s.pdf")
    assert colonne_utili(solo) == (0, None)


def test_colonne_senza_data_non_si_indovinano(tmp_path):
    # due colonne di valori senza una data e senza una testata che ne dica il ruolo: la piu' a sinistra non e' la
    # corrente per posizione (dicembre 2026: il saldo iniziale, il dare, la colonna «Dettaglio» lo diventavano)
    import pytest
    from importers.lettore.foglie import ColonnaNonDeterminata

    doc = _doc(tmp_path, [(50, 100, "STATO PATRIMONIALE")] + _riempi(140, n=8))
    with pytest.raises(ColonnaNonDeterminata, match="colonna corrente non determinata"):
        colonne_utili(doc)


def test_stessa_data_su_due_colonne_vale_la_prima_delle_piu_recenti(tmp_path):
    # tre colonne, le prime due con la stessa data piu' recente (parziali e totali dello stesso periodo): la corrente
    # e' una di quelle due, mai quella piu' vecchia stampata per prima
    voci = [(50, 100, "STATO PATRIMONIALE"), _a_destra(400, 118, "31/12/2024"), _a_destra(480, 118, "31/12/2025"),
            _a_destra(560, 118, "31/12/2025")] + _riempi(140, n=8, colonne=(400, 480, 560))
    doc = _doc(tmp_path, voci)
    corrente, precedente = colonne_utili(doc)
    assert doc.colonne[corrente].fine.year == 2025 and doc.colonne[precedente].fine.year == 2024


def test_differenza_e_percentuale_mai_scelte(tmp_path):
    voci = [(50, 100, "STATO PATRIMONIALE"), _a_destra(400, 118, "31/12/2025"), _a_destra(480, 118, "31/12/2024"),
            _a_destra(560, 118, "Differenza")] + _riempi(140, n=8, colonne=(400, 480, 560))
    doc = _doc(tmp_path, voci)
    corrente, precedente = colonne_utili(doc)
    assert doc.colonne[corrente].ruolo == "esercizio" and doc.colonne[precedente].ruolo == "esercizio"


def test_fondo_negativo_e_conto_positivo(tmp_path):
    voci = _righe(140, [("Immobilizzazioni materiali", "700,00"), ("Macchinari", "1.000,00"),
                        ("(Fondo ammortamento)", "300,00"), ("Banca", "510,00"), ("Cassa", "20,00"),
                        ("Magazzino", "33,00")])
    doc = _doc(tmp_path, voci)
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert f["Macchinari"].importo == Decimal("1000.00")
    assert f["(Fondo ammortamento)"].importo == Decimal("-300.00")


def test_colonna_unica_con_marcatore_il_passivo_resta_positivo(tmp_path):
    voci = [(50, 100, "STATO PATRIMONIALE PASSIVO"), (560, 118, "31/12/2025")]
    importi = (137, 251, 389, 412, 566, 631, 704, 853, 917, 1021, 1109, 1237)
    for k in range(12):
        voci += [(50, 140 + 14 * k, f"Fornitore {k + 1}"), (540, 140 + 14 * k, f"{importi[k]},00"), (548, 140 + 14 * k, "A")]
    doc = _doc(tmp_path, voci)
    assert doc.profilo.marcatori
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert f["Fornitore 3"].lato_sp == "P" and f["Fornitore 3"].importo == Decimal("389.00")


def test_conversione_degli_enumeratori_in_percorso():
    from importers.lettore.foglie import gettoni_di_legge
    assert gettoni_di_legge("C) ATTIVO CIRCOLANTE") == ("C",)
    assert gettoni_di_legge("II - Crediti") == ("II",)
    assert gettoni_di_legge("5-bis) crediti tributari") == ("5-bis",)
    assert gettoni_di_legge("c) trattamento di fine rapporto") == ("c",)
    assert gettoni_di_legge("C.II.1) Crediti verso clienti") == ("C", "II", "1")
    assert gettoni_di_legge("Conto", "B.I.2") == ("B", "I", "2")
    assert gettoni_di_legge("I.V.A. a credito") == ()
    assert gettoni_di_legge("A. Rossi s.r.l.") == ()


def test_verso_dal_lato_sul_conto_economico_contrapposto(tmp_path):
    sx = [("Acquisti merci", "110,00"), ("Servizi", "210,00"), ("Salari", "330,00"), ("Ammortamenti", "450,00"),
          ("Interessi passivi", "500,00"), ("Utile d'esercizio", "100,00"), ("Totale a pareggio", "1.700,00")]
    dx = [("Vendite", "900,00"), ("Prestazioni", "400,00"), ("Altri ricavi", "250,00"), ("Interessi attivi", "150,00"),
          ("", ""), ("", ""), ("Totale a pareggio", "1.700,00")]
    voci = [(40, 100, "CONTO ECONOMICO"), (40, 120, "Costi"), (310, 120, "Ricavi")]
    for k, ((a, ia), (b, ib)) in enumerate(zip(sx, dx)):
        y = 140 + 14 * k
        voci += [(40, y, a), (280, y, ia)]
        if b:
            voci += [(310, y, b), (560, y, ib)]
    doc = _doc(tmp_path, voci)
    corrente, _ = colonne_utili(doc)
    f = _per_etichetta(foglie_contabili(doc, corrente))
    assert f["Salari"].verso_ce == "costo" and f["Vendite"].verso_ce == "ricavo"
    assert "Utile d'esercizio" not in f
    assert f["Vendite"].importo == Decimal("900.00")


# --- Fix round 1 -----------------------------------------------------------------------------------------------

def _crediti_attivo(*righe):
    voci = [(50, 112, "STATO PATRIMONIALE ATTIVO")]
    return voci + _righe(140, [("C) ATTIVO CIRCOLANTE",), ("II - Crediti",), *righe])


def test_elenco_numerato_di_clienti_sono_conti_non_livelli(tmp_path):
    # «1) Rossi» sotto un padre verificato che ha gia' il livello arabo «1)» e' un conto: non sposta la voce
    voci = _crediti_attivo(("1) verso clienti esigibili entro", "613,00"), ("1) Rossi srl", "101,00"),
                           ("2) Bianchi spa", "202,00"), ("3) Verdi snc", "310,00"),
                           ("5-bis) crediti tributari", "47,00"), ("Erario c/iva", "47,00"),
                           ("Totale crediti", "660,00"))
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["1) Rossi srl"].percorso_legale == "SPA.C.II.1.E"
    assert f["2) Bianchi spa"].percorso_legale == "SPA.C.II.1.E"
    assert f["3) Verdi snc"].percorso_legale == "SPA.C.II.1.E"


def test_livelli_si_chiudono_con_il_totale(tmp_path):
    voci = _crediti_attivo(("1) verso clienti esigibili entro", "301,00"), ("Cliente Rossi", "101,00"),
                           ("Cliente Bianchi", "200,00"), ("Totale crediti", "301,00"),
                           ("Banca c/c", "517,00"), ("Cassa", "23,00"), ("Magazzino", "71,00"))
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["Cliente Rossi"].percorso_legale == "SPA.C.II.1.E"
    for nome in ("Banca c/c", "Cassa", "Magazzino"):
        assert f[nome].percorso_legale in (None, "SPA.C")      # mai il C.II.1.E del blocco chiuso


def _riga_finta(id_, etichetta, **kw):
    from importers.lettore.righe import Riga
    return Riga(id=id_, pagina=1, y=float(len(id_)), lato="U", sezione="SP", codice="", etichetta=etichetta,
                celle={}, **kw)


def test_percorso_dall_antenato_verificato_batte_quello_posizionale():
    from importers.lettore.foglie import _Percorsi, _scorri
    righe = [_riga_finta("r1", "STATO PATRIMONIALE ATTIVO", intestazione=True),
             _riga_finta("r2", "C) ATTIVO CIRCOLANTE", intestazione=True),
             _riga_finta("r3", "II - Crediti", intestazione=True),
             _riga_finta("r4", "1) verso clienti esigibili entro", totale=True),
             _riga_finta("r5", "5-bis) crediti tributari", intestazione=True),      # sposta l'outline posizionale
             _riga_finta("r6", "Cliente Rossi", padre="r4", padre_verificato=True)]
    pos = _scorri(righe)
    assert pos["r6"].livelli == ("C", "II", "5-bis")                  # il posizionale sbaglia
    assert _Percorsi(righe, pos).posizione(righe[5]).livelli == ("C", "II", "1")
    assert _Percorsi(righe, pos).posizione(righe[5]).scad == "E"


def test_costo_stampato_negativo_in_un_risultato_resta_positivo(tmp_path):
    righe = [("C) PROVENTI E ONERI FINANZIARI",), ("16) altri proventi finanziari", "300,00"),
             ("17) interessi e altri oneri finanziari", "(120,00)"),
             ("Totale proventi e oneri finanziari", "180,00"),
             ("Ricavi diversi", "710,00"), ("Costi diversi", "430,00"), ("Spese varie", "19,00"),
             ("Ammortamenti", "88,00")]
    voci = [(50, 112, "CONTO ECONOMICO")] + _righe(140, righe)
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["17) interessi e altri oneri finanziari"].importo == Decimal("120.00")
    assert f["16) altri proventi finanziari"].importo == Decimal("300.00")


def _ce_contrapposto(costi, ricavi, nome_costi_totale="Totale a pareggio"):
    voci = [(40, 100, "CONTO ECONOMICO"), (40, 120, "Costi"), (310, 120, "Ricavi")]
    for k in range(max(len(costi), len(ricavi))):
        y = 140 + 14 * k
        if k < len(costi):
            voci += [(40, y, costi[k][0]), (280, y, costi[k][1])]
        if k < len(ricavi):
            voci += [(310, y, ricavi[k][0]), (560, y, ricavi[k][1])]
    return voci


def test_utile_e_perdita_con_il_loro_segno(tmp_path):
    costi = [("Acquisti merci", "310,00"), ("Servizi", "410,00"), ("Salari", "530,00"), ("Ammortamenti", "650,00"),
             ("Interessi passivi", "500,00"), ("Totale a pareggio", "2.400,00")]
    ricavi = [("Vendite", "900,00"), ("Prestazioni", "400,00"), ("Altri ricavi", "250,00"),
              ("Interessi attivi", "150,00"), ("Perdita d'esercizio", "700,00"), ("Totale a pareggio", "2.400,00")]
    doc = _doc(tmp_path, _ce_contrapposto(costi, ricavi))
    corrente, _ = colonne_utili(doc)
    trovate = {a.chiave: a for a in ancore(doc, corrente)}
    assert trovate["utile"].importo == Decimal("-700.00")
    assert not any(f.etichetta.startswith("Perdita") for f in foglie_contabili(doc, corrente))


def test_totale_generale_chiuso_batte_la_riga_ripetuta_dopo(tmp_path):
    voci = _contrapposte_sp() + [(40, 140 + 14 * 7, "Totale attivita"), (280, 140 + 14 * 7, "9.999,00")]
    doc = _doc(tmp_path, voci)
    corrente, _ = colonne_utili(doc)
    assert {a.chiave: a for a in ancore(doc, corrente)}["attivo"].importo == Decimal("2100.00")


def test_ancora_di_macro_senza_scadenza_se_le_foglie_concordano(tmp_path):
    voci = _crediti_attivo(("1) verso clienti", "301,00"), ("Cliente Rossi", "101,00"), ("Cliente Bianchi", "200,00"),
                           ("Totale crediti", "301,00"), ("Banca c/c", "517,00"), ("Cassa", "23,00"))
    doc = _doc(tmp_path, voci)
    assert {a.chiave: a for a in ancore(doc, 0)}["sp06"].importo == Decimal("301.00")


def _contrapposte_con_precedente():
    sx = [("Banca c/c", "110,00", "100,00"), ("Clienti Rossi", "210,00", "200,00"),
          ("Clienti Bianchi", "330,00", "310,00"), ("Magazzino merci", "450,00", "400,00"),
          ("Cassa", "500,00", "450,00"), ("Impianti", "500,00", "430,00")]
    dx = [("Capitale sociale", "250,00", "240,00"), ("Fornitori Alfa", "310,00", "301,00"),
          ("Fornitori Beta", "420,00", "411,00"), ("Mutuo banca", "520,00", "512,00"),
          ("Debiti tributari", "500,00", "493,00"), ("Debiti vari", "100,00", "93,00")]
    voci = [(40, 100, "STATO PATRIMONIALE"), (40, 120, "Attivo"), (310, 120, "Passivo"),
            _a_destra(200, 129, "31/12/2025"), _a_destra(280, 129, "31/12/2024"), _a_destra(480, 129, "31/12/2025"),
            _a_destra(560, 129, "31/12/2024")]
    for k, ((a, c, p), (b, ic, ip)) in enumerate(zip(sx, dx)):
        y = 140 + 14 * k
        voci += [(40, y, a), (200, y, c), (280, y, p), (310, y, b), (480, y, ic), (560, y, ip)]
    return voci


def test_colonna_precedente_sulle_contrapposte(tmp_path):
    doc = _doc(tmp_path, _contrapposte_con_precedente())
    corrente, precedente = colonne_utili(doc)
    f = foglie_contabili(doc, precedente)
    assert sum(x.importo for x in f if x.lato_sp == "A") == Decimal("1890.00")
    assert sum(x.importo for x in f if x.lato_sp == "P") == Decimal("2050.00")


def test_righe_senza_la_colonna_dell_altro_lato_si_dichiarano(tmp_path):
    from importers.lettore.foglie import senza_colonna
    doc = _doc(tmp_path, _contrapposte_con_precedente())
    corrente, precedente = colonne_utili(doc)
    assert not senza_colonna(doc, precedente)
    # il lato destro perde la sua colonna precedente: le sue righe non spariscono in silenzio
    doc.colonne = [c for c in doc.colonne if c.indice != 3]
    mancanti = senza_colonna(doc, precedente)
    destre = {f.id for f in foglie_contabili(doc, corrente) if f.lato_sp == "P"}
    assert destre and destre <= set(mancanti)
    assert {f.lato_sp for f in foglie_contabili(doc, precedente)} == {"A"}


def test_conti_di_una_coppia_parziali_totali(tmp_path):
    from tests.lettore.test_totali import _parziali_e_totali
    doc = _doc(tmp_path, _parziali_e_totali())
    corrente, _ = colonne_utili(doc)
    assert doc.profilo.coppie
    nomi = {f.etichetta: f.importo for f in foglie_contabili(doc, corrente)}
    assert nomi["Crediti verso privati"] == Decimal("98180.13")
    assert "1) Crediti verso clienti" not in nomi            # la voce dei totali non e' foglia: i suoi conti si contano


# --- Fix round 2: F3-9, un percorso o e' ben formato o e' None ------------------------------------------------

def test_validatore_accetta_le_famiglie_di_lettere_dello_schema():
    from importers.lettore.foglie import percorso_valido
    for p in ("CE.B.9.a", "CE.B.9.b", "CE.B.9.c", "CE.B.9.e", "CE.B.10.a", "CE.B.10.d", "SPA.C.II.1.E",
              "SPA.B.III.2.O", "SPP.D.4.E", "SPP.A.IV", "SPA.C.II", "CE.B.7", "SPP.E", "SPA.C.II.5-bis.O"):
        assert percorso_valido(p), p


def test_validatore_rifiuta_i_percorsi_mal_formati():
    from importers.lettore.foglie import percorso_valido
    for p in ("SPA.C.1", "SPA.C.II.1.a", "SPA.C.II.1.a.E", "CE.C.16.a", "SPP.E.O", "SPA.C.II.1.2", "SPP.A.4",
              "SPA.B.II.1.E", "XX.A.1", "SPA", "CE.B.9.A"):
        assert not percorso_valido(p), p


def test_mastro_senza_numero_non_perde_il_romano(tmp_path):
    # probe 1: «1) Rossi» sotto un mastro senza enumeratore non e' un livello C.1
    voci = _crediti_attivo(("Crediti v/clienti", "300,00"), ("1) Rossi srl", "100,00"), ("2) Bianchi spa", "200,00"),
                           ("Banca c/c", "517,00"), ("Cassa", "23,00"), ("Magazzino", "71,00"))
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["1) Rossi srl"].percorso_legale is None and f["2) Bianchi spa"].percorso_legale is None


def test_elenco_con_lettere_di_clienti_non_e_un_livello(tmp_path):
    # probe 2 (F3-10): «a) Rossi» sotto «1) verso clienti» (gia' sp06a) e' un conto: tiene il percorso della voce
    voci = _crediti_attivo(("1) verso clienti", "300,00"), ("a) Rossi srl", "100,00"), ("b) Bianchi spa", "200,00"),
                           ("Banca c/c", "517,00"), ("Cassa", "23,00"), ("Magazzino", "71,00"))
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["a) Rossi srl"].percorso_legale == "SPA.C.II.1" and f["b) Bianchi spa"].percorso_legale == "SPA.C.II.1"


def test_arabo_posizionale_senza_romano_sopra_e_none(tmp_path):
    # probe 3: nessun padre verificato (nessuna somma stampata) e nessun romano sopra l'arabo
    voci = [(50, 112, "STATO PATRIMONIALE ATTIVO")] + _righe(140, [
        ("C) ATTIVO CIRCOLANTE",), ("1) Rossi srl", "101,00"), ("2) Bianchi spa", "217,00"),
        ("Banca c/c", "519,00"), ("Cassa", "23,00"), ("Magazzino", "71,00"), ("Impianti", "37,00")])
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["1) Rossi srl"].percorso_legale is None


def test_lettera_di_scadenza_non_e_un_livello(tmp_path):
    voci = _crediti_attivo(("5-bis) crediti tributari", "700,00"), ("a) Erario esigibili entro", "300,00"),
                           ("b) Erario esigibili oltre", "400,00"), ("Banca c/c", "517,00"), ("Cassa", "23,00"),
                           ("Magazzino", "71,00"))
    f = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert f["a) Erario esigibili entro"].percorso_legale == "SPA.C.II.5-bis.E"
    assert f["b) Erario esigibili oltre"].percorso_legale == "SPA.C.II.5-bis.O"


def test_lettera_che_non_divide_la_voce_si_toglie_e_la_base_deve_valere(tmp_path):
    from importers.lettore.foglie import _Posizione, _percorso
    r = _riga_finta("x", "a) altri")
    r.sezione = "CE"
    assert _percorso(r, _Posizione(None, ("B", "7", "a"), None))[0] == "CE.B.7"          # lettera senza significato
    assert _percorso(r, _Posizione(None, ("C", "16", "b"), None))[0] == "CE.C.16"
    assert _percorso(r, _Posizione(None, ("B", "9", "a"), None))[0] == "CE.B.9.a"        # lettera che divide: resta
    assert _percorso(r, _Posizione(None, ("A", "1", "a"), None))[0] == "CE.A.1"
    r2 = _riga_finta("y", "a) x")
    assert _percorso(r2, _Posizione("A", ("C", "1", "a"), None)) == (None, None)         # la base non vale: None


# --- Task 2b (Fase 3): lato dal saldo, costi stampati col meno, due tabelle affiancate -----------------------------

def test_saldo_con_segno_decide_il_lato_senza_titoli(tmp_path):
    # 1566: colonna «Saldo», nessun titolo di lato: il dare (positivo) e' attivo, l'avere (negativo) passivo
    voci = [(50, 100, "STATO PATRIMONIALE al 30/09/2026"), (500 - 28, 120, "Saldo")]
    dati = [("Banca", "1.000,00"), ("Cassa", "50,00"), ("Fornitori", "700,00-"), ("Capitale", "350,00-"),
            ("Clienti", "200,00"), ("Riserve", "200,00-")]
    for k, (e, v) in enumerate(dati):
        voci += [(50, 140 + k * 14, e), (500, 140 + k * 14, v)]
    doc = _doc(tmp_path, voci)
    assert [c.ruolo for c in doc.colonne] == ["saldo"]
    foglie = _per_etichetta(foglie_contabili(doc, colonne_utili(doc)[0]))
    assert {foglie[e].lato_sp for e in ("Banca", "Cassa", "Clienti")} == {"A"}
    assert {foglie[e].lato_sp for e in ("Fornitori", "Capitale", "Riserve")} == {"P"}
    assert foglie["Fornitori"].importo == Decimal("700.00")


def test_saldo_senza_negativi_non_dice_il_lato(tmp_path):
    # 1561: importi assoluti (la lettera D/A e' nell'etichetta): tutto positivo non vuol dire «tutto attivo»
    voci = [(50, 100, "STATO PATRIMONIALE"), (500 - 28, 120, "Saldo")]
    for k, e in enumerate(("Banca", "Cassa", "Fornitori", "Capitale")):
        voci += [(50, 140 + k * 14, e), (500, 140 + k * 14, "1.000,00")]
    doc = _doc(tmp_path, voci)
    assert {f.lato_sp for f in foglie_contabili(doc, colonne_utili(doc)[0])} == {None}


def test_lettera_dare_avere_dopo_il_saldo_decide_il_lato(tmp_path):
    # 1561: importi assoluti, ma ogni saldo e' seguito dalla sua lettera in una colonna propria (10 pt dopo): D e'
    # attivo, A passivo, e l'importo arriva positivo sul suo lato
    voci = [(50, 100, "STATO PATRIMONIALE"), (500 - 28, 120, "Saldo")]
    dati = [("Banca", "1.000,00", "D"), ("Cassa", "50,00", "D"), ("Clienti", "200,00", "D"), ("Magazzino", "33,00", "D"),
            ("Erario", "20,00", "D"), ("Ratei", "10,00", "D"), ("Brevetti", "90,00", "D"), ("Impianti", "300,00", "D"),
            ("Fornitori", "700,00", "A"), ("Capitale", "350,00", "A"), ("Riserve", "200,00", "A"),
            ("Debiti tributari", "155,00", "A")]
    for k, (e, v, m) in enumerate(dati):
        voci += [(50, 140 + k * 14, e), (500, 140 + k * 14, v), (510, 140 + k * 14, m)]
    doc = _doc(tmp_path, voci)
    assert doc.profilo.marcatori == frozenset({0})
    foglie = _per_etichetta(foglie_contabili(doc, colonne_utili(doc)[0]))
    assert {foglie[e].lato_sp for e, _, m in dati if m == "D"} == {"A"}
    assert {foglie[e].lato_sp for e, _, m in dati if m == "A"} == {"P"}
    assert foglie["Fornitori"].importo == Decimal("700.00") and foglie["Banca"].importo == Decimal("1000.00")


def test_costi_stampati_col_meno_arrivano_positivi(tmp_path):
    # 1470: tutto il conto economico stampa i costi tra parentesi: e' la convenzione del documento (F3-1: segno normale)
    voci = [(50, 100, "CONTO ECONOMICO"), _a_destra(480, 112, "31/12/2025"), _a_destra(560, 112, "31/12/2024")]
    righe = [("A) Valore della produzione", None), ("1) Ricavi delle vendite e delle prestazioni", "9.000,00")]
    righe += [("B) Costi della produzione", None)] + [(f"7) Per servizi {k}", f"({(k + 1) * 100},00)".replace(
        "(100,00)", "(1.100,00)")) for k in range(6)]
    for k, (e, v) in enumerate(righe):
        voci.append((50, 140 + k * 14, e))
        if v:
            voci.append((480, 140 + k * 14, v))
            voci.append((560, 140 + k * 14, v))
    doc = _doc(tmp_path, voci)
    costi = [f for f in foglie_contabili(doc, colonne_utili(doc)[0]) if f.etichetta.startswith("7) Per servizi")]
    assert costi and all(f.importo > 0 for f in costi)


def test_due_tabelle_affiancate_non_hanno_l_attivo_a_sinistra(tmp_path):
    # 1426: a sinistra uno stato patrimoniale con attivo e passivo uno sotto l'altro, a destra il conto economico:
    # L non e' l'attivo e R non e' il passivo; il lato viene dai titoli come su una colonna unica
    sinistra = [("STATO PATRIMONIALE ATTIVO", "800,00"), ("B) Immobilizzazioni", "300,00"),
                ("I - Immobilizzazioni immateriali", "300,00"), ("C) Attivo circolante", "500,00"),
                ("I - Rimanenze", "500,00"), ("STATO PATRIMONIALE PASSIVO", "800,00"),
                ("A) Patrimonio netto", "600,00"), ("I - Capitale", "600,00"), ("D) Debiti", "200,00"),
                ("7) Debiti verso fornitori", "200,00")]
    destra = [("A) Valore della produzione", "900,00"), ("1) Ricavi delle vendite", "900,00"),
              ("B) Costi della produzione", "80,00"), ("6) Per materie prime", "50,00"), ("7) Per servizi", "30,00"),
              ("9) Per il personale", "10,00"), ("Differenza A - B", "820,00"), ("17) Interessi", "5,00"),
              ("20) Imposte", "3,00"), ("21) Utile dell'esercizio", "812,00")]
    voci = [(40, 100, "STATO PATRIMONIALE - Schema"), (320, 100, "CE - Schema Ridotto")]
    for k, ((a, va), (b, vb)) in enumerate(zip(sinistra, destra)):
        y = 140 + k * 14
        voci += [(40, y, a), (270, y, va), (320, y, b), (560, y, vb)]
    doc = _doc(tmp_path, voci)
    assert doc.profilo.confine is not None and not doc.contrapposto
    foglie = _per_etichetta(foglie_contabili(doc, 0))
    assert foglie["I - Immobilizzazioni immateriali"].lato_sp == "A" and foglie["I - Rimanenze"].lato_sp == "A"
    assert foglie["I - Capitale"].lato_sp == "P" and foglie["7) Debiti verso fornitori"].lato_sp == "P"
    assert foglie["6) Per materie prime"].sezione == "CE" and foglie["6) Per materie prime"].lato_sp is None


# --- Task 2b, fix round 1 ------------------------------------------------------------------------------------------

def _ce_con_costi(valori_costi, totale):
    voci = [(50, 100, "CONTO ECONOMICO"), (50, 124, "B) Costi della produzione"), _a_destra(480, 112, "31/12/2025"),
            _a_destra(560, 112, "31/12/2024")]
    righe = [(f"7) Per servizi {k}", v) for k, v in enumerate(valori_costi)]
    righe.append(("Totale 7) Per servizi", totale))
    for k, (e, v) in enumerate(righe):
        voci += [(50, 140 + k * 14, e), (480, 140 + k * 14, v), (560, 140 + k * 14, v)]
    return voci


def test_ancora_dei_costi_ha_il_segno_delle_sue_foglie(tmp_path):
    # costi tra parentesi; la foglia arriva positiva e l'ancora della macro-voce con lei (non negativa contro positiva)
    doc = _doc(tmp_path, _ce_con_costi([f"({v},00)" for v in (130, 270, 410, 570, 690, 850)], "(2.920,00)"))
    col = colonne_utili(doc)[0]
    foglie = [f for f in foglie_contabili(doc, col) if f.etichetta.startswith("7) Per servizi")]
    ancora = next(a for a in ancore(doc, col) if a.chiave.startswith("ce"))
    assert sum(f.importo for f in foglie) == ancora.importo == Decimal("2920.00")


def test_un_costo_negativo_fra_i_positivi_resta_negativo(tmp_path):
    # sotto soglia (1 su 6) non c'e' convenzione: e' uno storno e resta com'e'
    doc = _doc(tmp_path, _ce_con_costi(["130,00", "270,00", "410,00", "(50,00)", "690,00", "850,00"], "2.300,00"))
    costi = {f.etichetta: f.importo for f in foglie_contabili(doc, colonne_utili(doc)[0])
             if f.etichetta.startswith("7) Per servizi")}
    assert costi["7) Per servizi 3"] == Decimal("-50.00") and costi["7) Per servizi 0"] == Decimal("130.00")


def test_contrapposte_tipata_male_con_titoli_di_lato_tiene_i_lati(tmp_path):
    # L titolata ATTIVO, R titolata PASSIVO, profilo non contrapposto: i lati restano quelli fisici
    sinistra = [("ATTIVO", "800,00"), ("B) Immobilizzazioni", "300,00"), ("I - Immobilizzazioni immateriali", "300,00"),
                ("C) Attivo circolante", "500,00"), ("I - Rimanenze", "500,00"), ("II - Crediti", "500,00")]
    destra = [("PASSIVO", "800,00"), ("A) Patrimonio netto", "600,00"), ("I - Capitale", "600,00"),
              ("D) Debiti", "200,00"), ("7) Debiti verso fornitori", "200,00"), ("E) Ratei", "100,00")]
    voci = [(40, 100, "STATO PATRIMONIALE")]
    for k, ((a, va), (b, vb)) in enumerate(zip(sinistra, destra)):
        y = 140 + k * 14
        voci += [(40, y, a), (270, y, va), (320, y, b), (560, y, vb)]
    doc = _doc(tmp_path, voci)
    assert not doc.contrapposto       # il profilo la tipa come schema: e' il caso da proteggere
    foglie = _per_etichetta(foglie_contabili(doc, colonne_utili(doc)[0]))
    assert foglie["I - Immobilizzazioni immateriali"].lato_sp == "A"
    assert foglie["I - Rimanenze"].lato_sp == "A"
    assert foglie["I - Capitale"].lato_sp == "P"
    assert foglie["7) Debiti verso fornitori"].lato_sp == "P"


def test_lato_dal_saldo_si_dichiara_con_un_avviso(tmp_path):
    voci = [(50, 100, "STATO PATRIMONIALE al 30/09/2026"), (500 - 28, 120, "Saldo")]
    for k, (e, v) in enumerate([("Banca", "1.000,00"), ("Cassa", "50,00"), ("Fornitori", "700,00-"),
                                ("Capitale", "350,00-")]):
        voci += [(50, 140 + k * 14, e), (500, 140 + k * 14, v)]
    doc = _doc(tmp_path, voci)
    foglie_contabili(doc, colonne_utili(doc)[0])
    assert any("dal segno del saldo" in a and a.startswith("4 righe") for a in doc.tutti_gli_avvisi())


# --- Task 2c (Fase 3): voci che ripetono i propri conti, titolo di lato col suo totale ---------------------------

def _attivo_con_catena():
    """1440 in piccolo: «I.» vale 875 come il suo unico sottogruppo con importo («7) Altre», che non stampa il proprio:
    i conti stanno sotto «Costo storico»/«Fondo»), e l'altro sottogruppo somma zero: nessun totale chiude «I.»."""
    return _righe(140, [("STATO PATRIMONIALE ATTIVO", "5.000,00"), ("B) Immobilizzazioni", "875,00"),
                        ("I. Immobilizzazioni immateriali", "875,00"), ("1) Costi di impianto", ""),
                        (60, "Costo storico", "1.283,80"), (70, "Costi di impianto", "1.283,80"),
                        (60, "Fondo ammortamento", "-1.283,80"), (70, "F.amm. costi di impianto", "-1.283,80"),
                        ("7) Altre", ""), (60, "Costo storico", "3.500,00"), (70, "Migliorie su beni di terzi", "3.500,00"),
                        (60, "Fondo ammortamento", "-2.625,00"), (70, "F.amm. migliorie", "-2.625,00"),
                        ("C) Attivo circolante", "4.125,00"), (70, "Banca", "3.000,00"), (70, "Cassa", "1.125,00")])


def test_voce_di_pari_importo_sopra_i_suoi_conti_non_e_una_foglia(tmp_path):
    # 1440: senza questa regola «I.» e il titolo del lato restano foglie accanto ai conti, e l'attivo esce doppio
    doc = _doc(tmp_path, _attivo_con_catena())
    foglie = foglie_contabili(doc, 0)
    assert sorted(f.etichetta for f in foglie) == sorted(["Costi di impianto", "F.amm. costi di impianto",
                                                          "Migliorie su beni di terzi", "F.amm. migliorie", "Banca",
                                                          "Cassa"])
    assert sum(f.importo for f in foglie) == Decimal("5000.00")


def test_voce_il_cui_importo_non_e_la_somma_dei_conti_resta_foglia(tmp_path):
    # i conti sotto «I.» sommano 875, ma la voce dice 900: non e' il loro riepilogo, nessuna massa si toglie
    voci = [(x, y, "900,00" if t == "875,00" and k < 10 else t) for k, (x, y, t) in enumerate(_attivo_con_catena())]
    nomi = {f.etichetta for f in foglie_contabili(_doc(tmp_path, voci), 0)}
    assert "I. Immobilizzazioni immateriali" in nomi


def test_voci_sorelle_di_pari_importo_restano_due_foglie(tmp_path):
    # due voci dello stesso livello con lo stesso importo non sono una catena: la seconda chiude la prima
    voci = _righe(140, [("STATO PATRIMONIALE ATTIVO", ""), ("B) Immobilizzazioni", "500,00"),
                        ("C) Attivo circolante", "500,00"), ("D) Ratei e risconti", "70,00"),
                        ("E) Altre voci", "31,00"), ("F) Altre voci due", "13,00"), ("G) Altre voci tre", "7,00")])
    nomi = {f.etichetta for f in foglie_contabili(_doc(tmp_path, voci), 0)}
    assert {"B) Immobilizzazioni", "C) Attivo circolante"} <= nomi


def test_verso_dal_totale_attraverso_una_catena_di_un_solo_membro(tmp_path):
    # Giro di dicembre 2026 (cifre inventate): i ricavi stampati dopo i costi sotto il titolo «RICAVI», che li somma,
    # e poi «TOTALE RICAVI» con lo stesso importo. La catena «TOTALE RICAVI» -> «RICAVI» ha un solo membro (resta
    # un'ipotesi per le somme), ma per il verso vale come il padre: senza, i ricavi restavano senza verso.
    voci = [(50, 100, "CONTO ECONOMICO")] + _righe(140, [
        ("Materie prime", "1.100,00"), ("Servizi vari", "2.300,00"),
        ("TOTALE COSTI", "3.400,00"),
        ("RICAVI", "9.500,00"), ("Vendite prodotti", "9.000,00"), ("Fitti attivi", "500,00"),
        ("TOTALE RICAVI", "9.500,00")])
    doc = _doc(tmp_path, voci)
    foglie = _per_etichetta(f for f in foglie_contabili(doc, 0) if f.sezione == "CE")
    assert {foglie[e].verso_ce for e in ("Vendite prodotti", "Fitti attivi")} == {"ricavo"}
    assert "RICAVI" not in foglie


def test_quadro_di_riepilogo_in_calce_non_da_foglie(tmp_path):
    # Giro di dicembre 2026 (cifre inventate): l'elenco a colonna unica chiude con un quadro «RISULTATO D'ESERCIZIO»
    # che ripete i totali dei prospetti (ATTIVO, PASSIVO, UTILE STATO PATRIMONIALE, COSTI, RICAVI, UTILE CONTO
    # ECONOMICO). Sono ripetizioni di totali stampati, mai conti: contate, non avevano sezione e il pareggio non si
    # poteva verificare.
    voci = [(50, 100, "STATO PATRIMONIALE")] + _righe(130, [
        ("Cassa", "1.000,00"), ("Banca", "500,00"), ("TOTALE ATTIVO", "1.500,00"),
        ("Capitale sociale", "1.000,00"), ("Debiti v/fornitori", "200,00"), ("TOTALE PASSIVO", "1.200,00"),
        ("UTILE STATO PATRIMONIALE", "300,00")]) + [(50, 250, "CONTO ECONOMICO")] + _righe(270, [
        ("Servizi vari", "700,00"), ("TOTALE COSTI", "700,00"), ("UTILE CONTO ECONOMICO", "300,00"),
        ("Vendite prodotti", "1.000,00"), ("TOTALE RICAVI", "1.000,00")]) + [(50, 360, "RISULTATO D'ESERCIZIO")] \
        + _righe(380, [("ATTIVO", "1.500,00"), ("PASSIVO", "1.200,00"), ("UTILE STATO PATRIMONIALE", "300,00"),
                       ("COSTI", "700,00"), ("RICAVI", "1.000,00"), ("UTILE CONTO ECONOMICO", "300,00")])
    doc = _doc(tmp_path, voci)
    etichette = [f.etichetta for f in foglie_contabili(doc, 0)]
    assert {"PASSIVO", "ATTIVO"}.isdisjoint(etichette)
    assert {"Cassa", "Banca", "Capitale sociale", "Debiti v/fornitori", "Servizi vari"} <= set(etichette)


def test_titolo_di_lato_ristampato_col_totale_non_e_una_foglia(tmp_path):
    # Giro di dicembre 2026 (cifre inventate): «ATTIVO 1.500,00» in testa alla pagina col totale dell'attivo che il
    # documento stampa anche in fondo: e' una ripetizione, contata triplicava l'attivo.
    pagina1 = [(50, 100, "STATO PATRIMONIALE"), (50, 116, "ATTIVO"), (400, 116, "1.500,00")] + _righe(140, [
        ("Impianti", "700,00"), ("Fondo ammortamento impianti", "-200,00"), ("Clienti", "400,00")])
    pagina2 = [(50, 116, "ATTIVO"), (400, 116, "1.500,00")] + _righe(140, [
        ("Cassa", "100,00"), ("Banca", "500,00"), ("TOTALE ATTIVO", "1.500,00")])
    doc = _doc(tmp_path, None, pagine=[pagina1, pagina2])
    etichette = [f.etichetta for f in foglie_contabili(doc, 0)]
    assert "ATTIVO" not in etichette
    assert {"Impianti", "Clienti", "Cassa", "Banca"} <= set(etichette)


def test_risultato_col_nome_del_prospetto_e_la_riga_del_risultato():
    from importers.lettore.foglie import e_riga_del_risultato
    assert e_riga_del_risultato("UTILE STATO PATRIMONIALE")
    assert e_riga_del_risultato("Perdita conto economico")
    assert not e_riga_del_risultato("Utile su cambi")


def _due_titoli(passivo):
    return _righe(140, [("STATO PATRIMONIALE ATTIVO", "1.500,00"), ("Banca", "1.000,00"), ("Cassa", "500,00"),
                        ("STATO PATRIMONIALE PASSIVO", passivo), ("Capitale", "1.000,00"), ("Fornitori", "500,00")])


def test_titolo_di_lato_con_importo_uguale_all_altro_e_un_totale(tmp_path):
    # «STATO PATRIMONIALE ATTIVO» e «... PASSIVO» con lo stesso importo, senza righe «Totale»: attivo = passivo
    doc = _doc(tmp_path, _due_titoli("1.500,00"))
    col = colonne_utili(doc)[0]
    an = {a.chiave: a.importo for a in ancore(doc, col)}
    assert an["attivo"] == Decimal("1500.00") and an["passivo"] == Decimal("1500.00")


def test_titolo_di_lato_con_importo_diverso_dall_altro_non_e_un_totale(tmp_path):
    doc = _doc(tmp_path, _due_titoli("1.200,00"))
    assert not {a.chiave for a in ancore(doc, colonne_utili(doc)[0])} & {"attivo", "passivo"}


# --- Task 2c, fix round 1 ---------------------------------------------------------------------------------------

def test_un_totale_chiuso_fra_la_voce_e_i_conti_chiude_la_finestra(tmp_path):
    # «B) Crediti vari» e' seguita da «Totale altri» (chiuso) e poi da conti di un'altra voce: la finestra dei suoi
    # conti finisce al totale
    voci = _righe(140, [("B) Crediti vari", "300,00"), ("Conto a", "120,00"), ("Conto b", "180,00"),
                        ("Totale crediti", "300,00"), ("Conto c", "100,00"), ("Conto d", "200,00")])
    doc = _doc(tmp_path, voci)
    righe = doc.righe_del_prospetto()
    pos = _scorri(righe, doc.contrapposto)
    livello = _livelli_eco(righe)
    k = next(i for i, r in enumerate(righe) if r.etichetta == "B) Crediti vari")
    t = next(i for i, r in enumerate(righe) if r.etichetta == "Totale crediti")
    assert righe[t].totale
    assert _fine_finestra(righe, pos, livello, k) == t


def test_nome_con_iniziale_romana_non_e_un_livello_di_legge(tmp_path):
    # «V. ROSSI» fra i conti di una voce arabica non e' il livello V; «I.» sotto «B)» e «II.» dopo «I.» si'
    voci = _righe(140, [("B) Immobilizzazioni", "700,00"), ("I. Immateriali", "400,00"), ("4) Crediti diversi", "350,00"),
                        ("Cliente alfa", "100,00"), ("V. ROSSI", "200,00"), ("Cliente beta", "50,00"),
                        ("II. Materiali", "300,00"), ("Impianti", "300,00")])
    doc = _doc(tmp_path, voci)
    righe = doc.righe_del_prospetto()
    livello = _livelli_eco(righe)
    per = {righe[k].etichetta: v for k, v in livello.items()}
    assert "V. ROSSI" not in per
    assert per["I. Immateriali"] == 1 and per["II. Materiali"] == 1


def test_titolo_ancora_non_e_anche_foglia(tmp_path):
    # sonda 2900 su 1500: il titolo (1500) non e' il riepilogo dei suoi conti (900 + 500) ma e' l'ancora (= passivo)
    voci = _righe(140, [("STATO PATRIMONIALE ATTIVO", "1.500,00"), ("Banca", "900,00"), ("Cassa", "500,00"),
                        ("STATO PATRIMONIALE PASSIVO", "1.500,00"), ("Capitale", "1.000,00"), ("Fornitori", "500,00")])
    doc = _doc(tmp_path, voci)
    col = colonne_utili(doc)[0]
    foglie = foglie_contabili(doc, col)
    assert "STATO PATRIMONIALE ATTIVO" not in {f.etichetta for f in foglie}
    assert sum(f.importo for f in foglie if f.lato_sp == "A") == Decimal("1400.00")
    assert {a.chiave: a.importo for a in ancore(doc, col)}["attivo"] == Decimal("1500.00")


def test_titolo_a_zero_non_e_un_ancora(tmp_path):
    voci = _righe(140, [("STATO PATRIMONIALE ATTIVO", "0,00"), ("Banca", "900,00"), ("Cassa", "500,00"),
                        ("STATO PATRIMONIALE PASSIVO", "0,00"), ("Capitale", "1.000,00"), ("Fornitori", "400,00")])
    doc = _doc(tmp_path, voci)
    assert not {a.chiave for a in ancore(doc, colonne_utili(doc)[0])} & {"attivo", "passivo"}


def test_con_un_totale_attivo_il_titolo_non_fa_da_ancora(tmp_path):
    voci = _righe(140, [("STATO PATRIMONIALE ATTIVO", "1.400,00"), ("Banca", "900,00"), ("Cassa", "500,00"),
                        ("Totale attivo", "1.400,00"), ("STATO PATRIMONIALE PASSIVO", "1.400,00"),
                        ("Capitale", "1.000,00"), ("Fornitori", "400,00"), ("Totale passivo", "1.400,00")])
    doc = _doc(tmp_path, voci)
    col = colonne_utili(doc)[0]
    ancora_attivo = [a for a in ancore(doc, col) if a.chiave == "attivo"]
    assert len(ancora_attivo) == 1
    r = next(r for r in doc.righe if r.id == ancora_attivo[0].riga)
    assert r.etichetta == "Totale attivo"


def test_totale_generale_con_la_lettera_non_e_un_livello_di_legge():
    # «A) TOTALE STATO PATRIMONIALE - ATTIVO» e' il totale di un lato, non la voce A (crediti verso soci): i totali
    # di sezione verificati sotto di lui («C) TOTALE ATTIVO CIRCOLANTE») tengono la propria lettera
    from importers.lettore.foglie import _Percorsi, _scorri
    righe = [_riga_finta("r01", "C) ATTIVO CIRCOLANTE", intestazione=True),
             _riga_finta("r02", "I) RIMANENZE", padre="r04", padre_verificato=True),
             _riga_finta("r03", "IV) DISPONIBILITA' LIQUIDE", padre="r04", padre_verificato=True),
             _riga_finta("r04", "C) TOTALE ATTIVO CIRCOLANTE", totale=True, padre="r05", padre_verificato=True),
             _riga_finta("r05", "A) TOTALE STATO PATRIMONIALE - ATTIVO", totale=True)]
    perc = _Percorsi(righe, _scorri(righe))
    assert perc.posizione(righe[1]).livelli == ("C", "I")
    assert perc.posizione(righe[2]).livelli == ("C", "IV")


def test_romano_col_punto_e_un_livello_solo_da_totale_sotto_una_lettera():
    # «II. Crediti» totale sotto «C)» e' il livello II; «V. ROSSI» fra i conti di «1) verso clienti» resta un conto
    from importers.lettore.foglie import _Percorsi, _scorri
    righe = [_riga_finta("r1", "C) Attivo circolante", totale=True),
             _riga_finta("r2", "II. Crediti", totale=True, padre="r1", padre_verificato=True),
             _riga_finta("r3", "1) verso clienti", totale=True, padre="r2", padre_verificato=True),
             _riga_finta("r4", "V. ROSSI", padre="r3", padre_verificato=True)]
    perc = _Percorsi(righe, _scorri(righe))
    assert perc.posizione(righe[2]).livelli == ("C", "II", "1")
    assert perc.posizione(righe[3]).livelli == ("C", "II", "1")


def test_entro_oltre_esercizio_successivo_e_una_scadenza():
    from importers.lettore.foglie import _scadenza
    assert _scadenza(["- entro esercizio successivo"]) == "E"
    assert _scadenza(["- oltre l'esercizio successivo"]) == "O"


def test_conto_sotto_romano_col_punto_e_scadenza_a_trattino_prende_il_percorso():
    # «CREDITI V/SOCI» sotto «5-quater) verso altri / - entro esercizio successivo»: crediti verso altri, non la voce A
    from importers.lettore.foglie import _Percorsi, _percorso, _scorri
    righe = [_riga_finta("r1", "STATO PATRIMONIALE ATTIVO", intestazione=True),
             _riga_finta("r2", "C) Attivo circolante", totale=True),
             _riga_finta("r3", "II. Crediti", totale=True, padre="r2", padre_verificato=True),
             _riga_finta("r4", "5-quater) verso altri", totale=True, padre="r3", padre_verificato=True),
             _riga_finta("r5", "- entro esercizio successivo", totale=True, padre="r4", padre_verificato=True),
             _riga_finta("r6", "Crediti v/soci", padre="r5", padre_verificato=True)]
    perc = _Percorsi(righe, _scorri(righe))
    assert _percorso(righe[5], perc.posizione(righe[5]))[0] == "SPA.C.II.5-quater.E"


def test_outline_posizionale_col_romano_col_punto_in_sequenza():
    # senza padre verificato la riga ripiega sull'outline posizionale: «II. Crediti» dopo «I. Rimanenze» sotto «C)»
    # e' il livello II; «V. ROSSI» fuori sequenza no
    righe = [_riga_finta("r0", "STATO PATRIMONIALE ATTIVO", intestazione=True),
             _riga_finta("r1", "C) Attivo circolante", intestazione=True),
             _riga_finta("r2", "I. Rimanenze", totale=True),
             _riga_finta("r3", "II. Crediti", totale=True),
             _riga_finta("r4", "1) verso clienti", totale=True),
             _riga_finta("r5", "V. ROSSI", totale=True),
             _riga_finta("r6", "Cliente alfa")]
    pos = _scorri(righe)
    assert pos["r3"].livelli == ("C", "II") and pos["r4"].livelli == ("C", "II", "1")
    assert pos["r5"].livelli == ("C", "II", "1")          # «V.» fuori sequenza non e' il livello V


def test_la_ripartizione_entro_oltre_non_chiude_la_voce_sopra():
    # «- entro esercizio successivo» e' un totale senza numero stampato sopra i suoi conti: divide la voce per
    # scadenza, non la chiude; i conti sotto restano in «1) verso clienti»
    righe = [_riga_finta("r0", "STATO PATRIMONIALE ATTIVO", intestazione=True),
             _riga_finta("r1", "C) Attivo circolante", intestazione=True),
             _riga_finta("r2", "I. Rimanenze", totale=True),
             _riga_finta("r3", "II. Crediti", totale=True),
             _riga_finta("r4", "1) verso clienti", totale=True),
             _riga_finta("r5", "- entro esercizio successivo", totale=True),
             _riga_finta("r6", "Cliente alfa")]
    pos = _scorri(righe)
    assert pos["r6"].livelli == ("C", "II", "1") and pos["r6"].scad == "E"


def test_romano_col_punto_che_salta_un_numero_vale_se_e_una_voce_di_legge():
    # «III.» assente (attivita' finanziarie a zero): «IV. Disponibilita' liquide» dopo «II.» e' il livello IV,
    # «V. ROSSI» no (sotto C) dell'attivo non esiste una voce V)
    righe = [_riga_finta("r0", "STATO PATRIMONIALE ATTIVO", intestazione=True),
             _riga_finta("r1", "C) Attivo circolante", intestazione=True),
             _riga_finta("r3", "II. Crediti", totale=True),
             _riga_finta("r4", "1) verso clienti", totale=True),
             _riga_finta("r5", "IV. Disponibilita' liquide", totale=True),
             _riga_finta("r6", "Cassa"),
             _riga_finta("r7", "V. ROSSI", totale=True)]
    pos = _scorri(righe)
    assert pos["r6"].livelli == ("C", "IV")
    assert pos["r7"].livelli == ("C", "IV")


def test_mastro_di_una_catena_nel_contesto_anche_se_non_verificato(tmp_path):
    # un mastro con un solo conto dello stesso importo e' una catena: padre non verificato, quindi fuori dagli
    # antenati; il suo titolo resta il contesto che dice la natura del conto (Task 11)
    righe = [(110, "46", "ALTRI DEBITI VERSO FORNITORI", "600,00"), (130, "4610000250", "Fatture da ricevere", "600,00"),
             (110, "48", "DEBITI VARI", "550,00"), (130, "4880000500", "Debiti v/amministratori", "500,00"),
             (130, "4880000750", "Caparre ricevute", "50,00")]
    voci = []
    for k, (x, codice, etichetta, importo) in enumerate(righe):
        voci += [(40, 140 + k * 14, codice), (x, 140 + k * 14, etichetta), (480, 140 + k * 14, importo)]
    doc = _doc(tmp_path, voci)
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert f["Fatture da ricevere"].antenati == ()
    assert f["Fatture da ricevere"].mastri[-1] == "ALTRI DEBITI VERSO FORNITORI"


def _attivo_con_voce_e_totale_sotto(tmp_path):
    voci = [(50, 112, "Stato Patrimoniale - Attivo")] + _righe(140, [
        ("B.I.3 Diritti di brevetto", "900,00"), ("Totale B.I Immobilizzazioni immateriali", "900,00"),
        ("B.II.3 Attrezzature industriali", "7.400,00"), ("B.II.4 Altri beni", "2.600,00"),
        ("Totale B.II Immobilizzazioni materiali", "10.000,00"),
        ("C.IV.1 Depositi bancari", "1.000,00"), ("C.IV.3 Denaro in cassa", "50,00"),
        ("Totale C.IV Disponibilita' liquide", "1.050,00"), ("TOTALE ATTIVO", "11.950,00")])
    return _doc(tmp_path, voci)


def test_voce_che_somma_solo_un_totale_stampato_sotto_resta_foglia(tmp_path):
    # 1407: la catena di un solo importo letta a rovescio, la voce «somma» il suo «Totale B.I» stampato sotto. Il
    # totale e' una riga di controllo e la voce un totale: nessuno dei due e' foglia, e la massa sparisce
    doc = _attivo_con_voce_e_totale_sotto(tmp_path)
    per = {r.etichetta: r for r in doc.righe}
    voce, totale = per["B.I.3 Diritti di brevetto"], per["Totale B.I Immobilizzazioni immateriali"]
    voce.totale, voce.figli, totale.totale, totale.figli = True, {0: (totale.id,)}, False, {}
    totale.padre, totale.padre_verificato = voce.id, False
    foglie = foglie_contabili(doc, 0)
    assert _per_etichetta(foglie)["B.I.3 Diritti di brevetto"].importo == Decimal("900.00")
    assert sum(f.importo for f in foglie) == Decimal("11950.00")
    assert not any(a.riga == voce.id for a in ancore(doc, 0))     # la sua somma non prova niente: non e' un'ancora
    assert any("B.I.3 Diritti di brevetto" in a and "non e' un'ancora" in a for a in doc.avvisi)


def test_voce_con_figli_solo_dove_vale_zero_resta_foglia(tmp_path):
    # 1445: un conto a zero nel precedente «somma» due conti di pari importo e segno opposto su quella colonna
    # (+x - x = 0 dovunque): nel corrente non ha figli, e toglierlo perde la sua massa
    voci = [(50, 112, "Stato Patrimoniale - Attivo")] + _righe(140, [
        ("Imm. immateriali in corso", "800,00", "0,00"), ("Altre immobilizzazioni", "1.500,00", "1.500,00"),
        ("F.do amm. altre immobilizzazioni", "-1.500,00", "-1.500,00"), ("Banca", "200,00", "300,00"),
        ("Cassa", "100,00", "200,00"), ("TOTALE ATTIVO", "1.100,00", "500,00")])
    doc = _doc(tmp_path, voci)
    per = {r.etichetta: r for r in doc.righe}
    conto = per["Imm. immateriali in corso"]
    conto.totale, conto.figli = True, {1: (per["Altre immobilizzazioni"].id, per["F.do amm. altre immobilizzazioni"].id)}
    foglie = foglie_contabili(doc, 0)
    assert _per_etichetta(foglie)["Imm. immateriali in corso"].importo == Decimal("800.00")
    assert sum(f.importo for f in foglie) == Decimal("1100.00")


def test_totale_coi_figli_che_portano_la_colonna_resta_fuori(tmp_path):
    # il caso di sempre: un totale con figli solo nel precedente che nel corrente hanno un importo resta un totale
    voci = [(50, 112, "Stato Patrimoniale - Attivo")] + _righe(140, [
        ("Crediti verso clienti", "300,00", "250,00"), ("Cliente Rossi", "100,00", "100,00"),
        ("Cliente Bianchi", "200,00", "150,00"), ("Banca", "500,00", "400,00"), ("TOTALE ATTIVO", "800,00", "650,00")])
    doc = _doc(tmp_path, voci)
    per = {r.etichetta: r for r in doc.righe}
    mastro = per["Crediti verso clienti"]
    mastro.totale, mastro.figli = True, {1: (per["Cliente Rossi"].id, per["Cliente Bianchi"].id)}
    nomi = [f.etichetta for f in foglie_contabili(doc, 0)]
    assert "Crediti verso clienti" not in nomi and "Cliente Rossi" in nomi


def test_arabo_fuori_dalla_sua_lettera_del_ce_non_e_un_livello(tmp_path):
    # 1553 (prospetto reso da XBRL): «5) da altri» sotto «C) 16) a)» e' l'elenco dei debitori, non la voce A.5: preso
    # come livello manda il provento finanziario fra gli altri ricavi (CE.C.5 -> ce04)
    voci = [(50, 112, "CONTO ECONOMICO")] + _righe(140, [
        ("A) Valore della produzione",), ("1) Ricavi delle vendite e delle prestazioni", "1.000,00"),
        ("Totale valore della produzione", "1.000,00"), ("C) Proventi e oneri finanziari",),
        ("16) Altri proventi finanziari",), ("a) da crediti iscritti nelle immobilizzazioni",),
        ("5) da altri", "80,00"), ("d) proventi diversi dai precedenti",), ("5) da altri", "18,00"),
        ("17) Interessi e altri oneri finanziari",), ("e) verso altri", "40,00")])
    doc = _doc(tmp_path, voci)
    foglie = foglie_contabili(doc, 0)
    da_altri = [f for f in foglie if f.etichetta == "5) da altri"]
    assert [f.percorso_legale for f in da_altri] == ["CE.C.16", "CE.C.16"]
    assert _per_etichetta(foglie)["1) Ricavi delle vendite e delle prestazioni"].percorso_legale == "CE.A.1"
    assert _per_etichetta(foglie)["e) verso altri"].percorso_legale == "CE.C.17"


def test_validatore_rifiuta_un_arabo_del_ce_fuori_dalla_sua_lettera():
    from importers.lettore.foglie import percorso_valido
    assert not percorso_valido("CE.C.5") and not percorso_valido("CE.A.9") and not percorso_valido("CE.B.16")
    assert percorso_valido("CE.C.16") and percorso_valido("CE.B.9.a") and percorso_valido("CE.C.17-bis")


def test_proventi_da_consolidato_fiscale_si_sottraggono_dalle_imposte(tmp_path):
    # 1553: «Totale delle imposte» = correnti + anticipate - proventi da consolidato. Senza la regola il totale non si
    # verifica, i tre conti restano costi positivi e l'utile composto si sposta di due volte il provento
    voci = [(50, 112, "CONTO ECONOMICO")] + _righe(140, [
        ("A) Valore della produzione",), ("1) Ricavi delle vendite", "1.000,00"), ("5) Altri ricavi", "200,00"),
        ("Totale valore della produzione", "1.200,00"), ("B) Costi della produzione",), ("7) Per servizi", "700,00"),
        ("8) Godimento beni di terzi", "400,00"), ("Totale costi della produzione", "1.100,00"),
        ("Risultato prima delle imposte", "100,00"), ("20) Imposte sul reddito",),
        ("a) Imposte correnti", "300,00"), ("d) Imposte anticipate", "50,00"),
        ("f) Proventi (oneri) da consolidato fiscale", "600,00"), ("Totale delle imposte sul reddito", "-250,00"),
        ("21) Utile (perdita) dell'esercizio", "350,00")])
    doc = _doc(tmp_path, voci)
    imposte = {f.etichetta: f.importo for f in foglie_contabili(doc, 0) if f.percorso_legale == "CE.20"}
    assert imposte["f) Proventi (oneri) da consolidato fiscale"] == Decimal("-600.00")
    assert sum(imposte.values()) == Decimal("-250.00")


def test_arabo_in_avanti_senza_la_sua_lettera_va_al_modello(tmp_path):
    # «B)» non stampata: «6) per materie prime» sotto «A)» non e' A.6 ne' la voce A.1 di prima (un costo fra i
    # ricavi, 2x il suo importo): il percorso resta senza risposta e la classe la da' il modello
    voci = [(50, 112, "CONTO ECONOMICO")] + _righe(140, [
        ("A) Valore della produzione",), ("1) Ricavi delle vendite e delle prestazioni", "1.000,00"),
        ("6) Per materie prime, sussidiarie e merci", "400,00"), ("7) Per servizi", "300,00"),
        ("8) Per godimento di beni di terzi", "120,00"), ("14) Oneri diversi di gestione", "30,00")])
    foglie = _per_etichetta(foglie_contabili(_doc(tmp_path, voci), 0))
    assert foglie["1) Ricavi delle vendite e delle prestazioni"].percorso_legale == "CE.A.1"
    assert foglie["6) Per materie prime, sussidiarie e merci"].percorso_legale is None
    assert foglie["7) Per servizi"].percorso_legale is None


def test_totale_con_figli_scartati_da_r18_sulla_corrente_non_diventa_foglia(tmp_path):
    # R18: il gruppo della corrente e quello del precedente hanno figli diversi, il padre non e' verificato; ma sulla
    # corrente il totale ha i suoi figli, che sono foglie: contarlo accanto a loro raddoppierebbe la massa
    voci = [(50, 112, "Stato Patrimoniale - Attivo")] + _righe(140, [
        ("Crediti verso clienti", "300,00", "250,00"), ("Cliente Rossi", "100,00", "100,00"),
        ("Cliente Bianchi", "200,00", "150,00"), ("Banca", "500,00", "400,00"), ("TOTALE ATTIVO", "800,00", "650,00")])
    doc = _doc(tmp_path, voci)
    per = {r.etichetta: r for r in doc.righe}
    mastro, rossi, bianchi = per["Crediti verso clienti"], per["Cliente Rossi"], per["Cliente Bianchi"]
    mastro.totale, mastro.figli = True, {0: (rossi.id, bianchi.id), 1: (rossi.id,)}
    for f in (rossi, bianchi):
        f.padre, f.padre_verificato = mastro.id, False
    foglie = foglie_contabili(doc, 0)
    assert "Crediti verso clienti" not in [f.etichetta for f in foglie]
    assert sum(f.importo for f in foglie) == Decimal("800.00")


# --- Fase 5, Task 3 (F5): un totale di mastro senza conti stampati sotto porta la massa ---

def _verifica_compatta(clienti_coi_conti=False, codice_esteri="0202"):
    """La stampa compatta di 1325/1401: un mastro col suo totale, e mastri stampati solo col titolo e il totale."""
    voci = [(15, 100, "SITUAZIONE PATRIMONIALE"), (15, 114, "ATTIVITA'")]
    righe = [("0101", "BANCHE", None, None), ("01010001", "BANCA ALFA", None, "1.000,00"),
             ("01010002", "BANCA BETA", None, "500,00"), (None, None, "Totale BANCHE:", "1.500,00"),
             ("0201", "CLIENTI ITALIA", None, None)]
    if clienti_coi_conti:
        righe += [("02010001", "ROSSI SPA", None, "2.000,00"), ("02010002", "BIANCHI SRL", None, "345,67")]
    righe += [(None, None, "Totale CLIENTI ITALIA:", "2.345,67"), (codice_esteri, "CLIENTI ESTERI", None, None),
              (None, None, "Totale CLIENTI ESTERI:", "654,33"), (None, None, "TOTALE ATTIVITA'", "4.500,00")]
    for k, (codice, nome, totale, importo) in enumerate(righe):
        y = 130 + 14 * k
        if codice:
            voci += [(15, y, codice), (147, y, nome)]
        if totale:
            voci.append((272, y, totale))
        if importo:
            voci.append((532, y, importo))
    return voci


def test_totale_di_mastro_senza_conti_sotto_e_una_foglia(tmp_path):
    doc = _doc(tmp_path, _verifica_compatta())
    corrente, _ = colonne_utili(doc)
    foglie = foglie_contabili(doc, corrente)
    importi = {f.etichetta: f.importo for f in foglie}
    assert importi.get("Totale CLIENTI ITALIA:") == Decimal("2345.67")
    assert importi.get("Totale CLIENTI ESTERI:") == Decimal("654.33")
    assert "Totale BANCHE:" not in importi      # coi conti sotto resta un totale: mastro OPPURE foglie
    assert sum(f.importo for f in foglie) == Decimal("4500.00")


def test_totale_di_mastro_coi_conti_sotto_resta_un_totale(tmp_path):
    doc = _doc(tmp_path, _verifica_compatta(clienti_coi_conti=True))
    corrente, _ = colonne_utili(doc)
    nomi = {f.etichetta for f in foglie_contabili(doc, corrente)}
    assert "Totale CLIENTI ITALIA:" not in nomi and {"ROSSI SPA", "BIANCHI SRL"} <= nomi


def test_totale_di_mastro_sotto_un_titolo_col_codice_in_lettere(tmp_path):
    # 1401: «CLIENTI EST CLIENTI ESTERI» / «Totale CLIENTI ESTERI:»
    doc = _doc(tmp_path, _verifica_compatta(codice_esteri="CLIENTI EST"))
    corrente, _ = colonne_utili(doc)
    importi = {f.etichetta: f.importo for f in foglie_contabili(doc, corrente)}
    assert importi.get("Totale CLIENTI ESTERI:") == Decimal("654.33")


def test_totale_di_sezione_sotto_il_suo_titolo_non_e_una_foglia(tmp_path):
    # 615: il titolo «RICAVI» e «TOTALE RICAVI» chiudono la sezione, non un mastro senza conti
    voci = [(15, 100, "CONTO ECONOMICO"), (15, 114, "COSTI"), (147, 128, "ACQUISTI MERCI"), (532, 128, "700,00"),
            (147, 142, "SERVIZI"), (532, 142, "300,00"), (272, 156, "TOTALE COSTI"), (532, 156, "1.000,00"),
            (15, 170, "RICAVI"), (272, 184, "TOTALE RICAVI"), (532, 184, "1.200,00")]
    doc = _doc(tmp_path, voci)
    corrente, _ = colonne_utili(doc)
    assert "TOTALE RICAVI" not in {f.etichetta for f in foglie_contabili(doc, corrente)}


def test_totale_di_una_voce_di_legge_sotto_il_suo_titolo_non_e_una_foglia(tmp_path):
    # 682: «VI - Altre riserve» / «Totale altre riserve» in uno schema: non e' il mastro compatto di un gestionale
    voci = [(15, 100, "STATO PATRIMONIALE PASSIVO"), (15, 114, "A) PATRIMONIO NETTO"), (15, 128, "I - Capitale"),
            (532, 128, "10.000,00"), (15, 142, "VI - Altre riserve"), (272, 156, "Totale altre riserve"),
            (532, 156, "2.500,00"), (15, 170, "IX - Utile (perdita) dell'esercizio"), (532, 170, "1.000,00"),
            (272, 184, "Totale patrimonio netto"), (532, 184, "13.500,00")]
    doc = _doc(tmp_path, voci)
    corrente, _ = colonne_utili(doc)
    assert "Totale altre riserve" not in {f.etichetta for f in foglie_contabili(doc, corrente)}


def test_totale_sotto_una_voce_che_finisce_col_suo_nome_non_e_una_foglia(tmp_path):
    # 682: «Varie altre riserve 1 1» (importi nell'etichetta) sopra «Totale altre riserve», che somma le righe sopra
    voci = [(15, 100, "STATO PATRIMONIALE PASSIVO"), (147, 114, "Riserva straordinaria"), (532, 114, "2.499,00"),
            (147, 128, "Varie altre riserve 1"), (272, 142, "Totale altre riserve"), (532, 142, "2.500,00"),
            (147, 156, "Capitale sociale"), (532, 156, "10.000,00"), (147, 170, "Fornitori"), (532, 170, "800,00")]
    doc = _doc(tmp_path, voci)
    corrente, _ = colonne_utili(doc)
    assert "Totale altre riserve" not in {f.etichetta for f in foglie_contabili(doc, corrente)}


# --- Fase 5, Task 4 (F2): la colonna corrente di un lato con una colonna spuria ---

from datetime import date as _date  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from importers.lettore import leggi_importo  # noqa: E402
from importers.lettore.colonne import Colonna  # noqa: E402
from importers.lettore.foglie import _colonna_della_riga  # noqa: E402
from importers.lettore.righe import Documento, Riga  # noqa: E402


def _col(i, lato, ruolo="esercizio", fine=None, corrente=False):
    return Colonna(i, 100.0 + 100 * i, lato, ruolo, fine, None, 12 if fine else None, corrente)


def _doc_colonne(colonne, celle_per_lato):
    """`celle_per_lato`: lato -> lista di insiemi di indici di colonna, una riga ciascuno."""
    righe = []
    for lato, righe_lato in celle_per_lato.items():
        for k, indici in enumerate(righe_lato):
            righe.append(Riga(id=f"p1r{k}{lato}", pagina=1, y=float(k), lato=lato, sezione="SP", codice="",
                              etichetta=f"conto {lato}{k}", celle={i: leggi_importo("100,00") for i in indici}))
    return Documento(righe, colonne, True, [], SimpleNamespace(coppie={}, marcatori=set(), negativi=set()))


def test_lato_senza_corrente_legge_la_colonna_dello_stesso_ruolo(tmp_path):
    # 229: a sinistra il saldo datato; a destra una colonna spuria («516,46» dalle descrizioni) e il saldo vero
    colonne = [_col(0, "L", "saldo", _date(2025, 12, 31), True), _col(1, "R"), _col(2, "R", "saldo")]
    doc = _doc_colonne(colonne, {"L": [{0}] * 20, "R": [{1, 2}] * 3 + [{2}] * 17})
    destra = [r for r in doc.righe if r.lato == "R"][0]
    assert _colonna_della_riga(doc, 0, destra) == 2


def test_lato_senza_corrente_legge_la_colonna_che_domina(tmp_path):
    # 1430: a destra una colonna di pochi valori (un riepilogo) accanto a quella degli importi, stesso ruolo
    colonne = [_col(0, "L", fine=_date(2026, 7, 31), corrente=True), _col(1, "R"), _col(2, "R")]
    doc = _doc_colonne(colonne, {"L": [{0}] * 20, "R": [{1}] * 5 + [{2}] * 20})
    destra = [r for r in doc.righe if r.lato == "R"][0]
    assert _colonna_della_riga(doc, 0, destra) == 2


def test_due_colonne_piene_senza_data_restano_senza_scelta(tmp_path):
    # corrente e precedente non datati sull'altro lato: indovinare sarebbe leggere l'anno sbagliato
    colonne = [_col(0, "L", fine=_date(2025, 12, 31), corrente=True), _col(1, "R"), _col(2, "R")]
    doc = _doc_colonne(colonne, {"L": [{0}] * 20, "R": [{1, 2}] * 18 + [{2}] * 2})
    destra = [r for r in doc.righe if r.lato == "R"][0]
    assert _colonna_della_riga(doc, 0, destra) is None


def test_colonna_dei_soli_totali_non_e_mai_la_corrente(tmp_path):
    # 1456: a sinistra la colonna dei soli totali (4 celle) e quella dei saldi; la data solo sopra la destra
    colonne = [_col(0, "L"), _col(1, "L"), _col(2, "R", fine=_date(2026, 9, 30), corrente=True)]
    doc = _doc_colonne(colonne, {"L": [{0}] * 3 + [{1}] * 40, "R": [{2}] * 30})
    assert colonne_utili(doc) == (1, None)
    destra = [r for r in doc.righe if r.lato == "R"][0]
    assert _colonna_della_riga(doc, 1, destra) == 2


# --- Fase 5, Task 5 (F17): «Eccedenza esercizio precedente» e' un conto del patrimonio netto, non un controllo ---

def _riga_sola(etichetta, sezione="SP"):
    return Riga(id="p1r1U", pagina=1, y=1.0, lato="U", sezione=sezione, codice="", etichetta=etichetta,
                celle={0: leggi_importo("12.345,00")})


def test_eccedenza_dell_esercizio_precedente_e_un_conto():
    from importers.lettore.foglie import _e_controllo
    assert not _e_controllo(_riga_sola("Eccedenza esercizio precedente"))
    assert not _e_controllo(_riga_sola("ECCEDENZA ESERCIZI PRECEDENTI"))
    assert _e_controllo(_riga_sola("Eccedenza attivo"))
    assert _e_controllo(_riga_sola("ECCEDENZA RICAVI", "CE"))


# --- Fase 5, Task 5 (F16): «di cui» che ripartiscono esattamente la voce sono le sue foglie ---

def _debiti_con_di_cui(oltre="18.000,00"):
    voci = [(50, 112, "STATO PATRIMONIALE PASSIVO")]
    voci += _righe(140, [("A) PATRIMONIO NETTO",), ("I - Capitale", "10.000,00"), ("D) DEBITI",),
                         ("4) Debiti verso banche", "30.000,00"), ("di cui esigibili entro", "12.000,00"),
                         ("di cui esigibili oltre", oltre), ("7) Debiti verso fornitori", "5.000,00"),
                         ("Totale debiti", "35.000,00"), ("TOTALE PASSIVO", "45.000,00")])
    return voci


def test_di_cui_che_ripartiscono_la_voce_sono_foglie(tmp_path):
    # 1427: «4) Debiti verso banche» chiude su «di cui entro» + «di cui oltre»: la massa la portano i due «di cui»
    doc = _doc(tmp_path, _debiti_con_di_cui())
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert f["di cui esigibili entro"].importo + f["di cui esigibili oltre"].importo == Decimal("30000.00")
    assert "4) Debiti verso banche" not in f
    assert sum(x.importo for x in f.values() if x.lato_sp == "P") == Decimal("45000.00")


def test_di_cui_che_non_ripartiscono_la_voce_restano_controlli(tmp_path):
    # un solo «di cui», o due che non sommano alla voce: sottoinsiemi, la voce resta la foglia
    doc = _doc(tmp_path, _debiti_con_di_cui(oltre="15.000,00"))
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert "di cui esigibili entro" not in f and f["4) Debiti verso banche"].importo == Decimal("30000.00")


# --- Fase 5, Task 5 (F9 + F11): testata dei costi stampata negativa, riga di legge fusa con la voce madre ---

def _ce_testata_negativa():
    voci = [(50, 112, "CONTO ECONOMICO")]
    voci += _righe(140, [("A) Valore della produzione", "1.500,00"), ("1) Ricavi delle vendite", "1.200,00"),
                         ("5) Altri ricavi e proventi", "300,00"), ("B) Costi della produzione", "(1.000,00)"),
                         ("6) Materie prime", "600,00"), ("7) Servizi", "300,00"),
                         ("14) Oneri diversi di gestione", "100,00"), ("Differenza A - B", "500,00"),
                         ("C) Proventi e oneri finanziari - 17) Interessi", "(50,00)"),
                         ("Risultato prima delle imposte", "450,00"), ("20) Imposte sul reddito", "(100,00)"),
                         ("UTILE D'ESERCIZIO", "350,00")])
    return voci


def test_testata_dei_costi_negativa_chiude_sui_figli_positivi(tmp_path):
    # 1434, 1433, 1464: «B) Costi della produzione» stampata fra parentesi sopra i costi positivi
    doc = _doc(tmp_path, _ce_testata_negativa())
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert "B) Costi della produzione" not in f
    assert all(f[e].verso_ce == "costo" for e in ("6) Materie prime", "7) Servizi", "14) Oneri diversi di gestione"))


def test_riga_di_legge_fusa_con_la_voce_madre_e_una_foglia(tmp_path):
    # 1434, 1433: «C) Proventi e oneri finanziari - 17) Interessi» e' la voce 17, non un risultato
    doc = _doc(tmp_path, _ce_testata_negativa())
    f = _per_etichetta(foglie_contabili(doc, 0))
    interessi = f["C) Proventi e oneri finanziari - 17) Interessi"]
    assert interessi.verso_ce == "costo" and interessi.importo == Decimal("50.00")
    ricavi = sum(x.importo for x in f.values() if x.verso_ce == "ricavo")
    costi = sum(x.importo for x in f.values() if x.verso_ce == "costo")
    assert ricavi - costi == Decimal("350.00")


def test_ripartizione_entro_oltre_12_mesi_con_la_lettera(tmp_path):
    # Fase 5: «4) Debiti verso banche» / «a) Entro 12 mesi» / «b) Oltre 12 mesi» coi conti sotto
    voci = [(50, 112, "STATO PATRIMONIALE PASSIVO")]
    voci += _righe(140, [("D) DEBITI",), ("4) Debiti verso banche", "9.000,00"), (60, "a) Entro 12 mesi", "1.000,00"),
                         (80, "BANCA C/ANTICIPI", "1.000,00"), (60, "b) Oltre 12 mesi", "8.000,00"),
                         (80, "MUTUO PASSIVO", "5.000,00"), (80, "FINANZIAMENTO AUTO", "3.000,00"),
                         ("Totale debiti", "9.000,00")])
    doc = _doc(tmp_path, voci)
    f = _per_etichetta(foglie_contabili(doc, 0))
    assert f["MUTUO PASSIVO"].percorso_legale.endswith(".O") and f["FINANZIAMENTO AUTO"].percorso_legale.endswith(".O")
    assert f["BANCA C/ANTICIPI"].percorso_legale.endswith(".E")


def test_esercizio_coi_totali_di_lato_opposti_e_un_saldo(tmp_path):
    # 1642 (cifre inventate): nessuna testata «Saldo», ma «TOT ATTIVO» positivo e «TOT PASSIVO» uguale e negativo:
    # la colonna e' dare - avere, e il segno decide il lato
    voci = [(50, 100, "STATO PATRIMONIALE al 30/06/2026")]
    dati = [("1 ATTIVO", None), ("Banca", "1.000,00"), ("Clienti", "250,00"), ("TOT ATTIVO", "1.250,00"),
            ("2 PASSIVO", None), ("Fornitori", "900,00-"), ("Capitale", "350,00-"), ("TOT PASSIVO", "1.250,00-")]
    for k, (e, v) in enumerate(dati):
        voci += [(50, 140 + k * 14, e)] + ([(500, 140 + k * 14, v)] if v else [])
    doc = _doc(tmp_path, voci)
    foglie = _per_etichetta(foglie_contabili(doc, colonne_utili(doc)[0]))
    assert {foglie[e].lato_sp for e in ("Banca", "Clienti")} == {"A"}
    assert {foglie[e].lato_sp for e in ("Fornitori", "Capitale")} == {"P"}
    assert foglie["Fornitori"].importo == Decimal("900.00")


def test_codice_di_struttura_del_gestionale_porta_la_voce():
    # 1753: «AB000000 B IMMOBILIZZAZIONI», «AB010400 4 Concessioni…», «AC020502 5-bis crediti tributari»
    from importers.lettore.foglie import gettoni_di_legge
    assert gettoni_di_legge("B IMMOBILIZZAZIONI", "AB000000") == ("B",)
    assert gettoni_di_legge("II CREDITI", "AC020000") == ("II",)
    assert gettoni_di_legge("Concessioni, licenze, marchi", "AB010400 4") == ("4",)
    assert gettoni_di_legge("5-bis Crediti tributari", "AC020502") == ("5-bis",)
    assert gettoni_di_legge("in imprese controllanti", "EC001500c") == ("c",)
    # senza il codice di struttura l'enumeratore nudo non vale («A Rossi», «I.V.A.»)
    assert gettoni_di_legge("B IMMOBILIZZAZIONI", "") == ()
    assert gettoni_di_legge("B IMMOBILIZZAZIONI", "15/0005/1711") == ()


def test_codice_puntato_del_prospetto_porta_la_voce():
    # 1764/1540/1331: «1.B.2.1 Terreni e fabbricati», «2.D.4 Debiti verso banche», «3.B.9.a Salari e stipendi»
    from importers.lettore.foglie import gettoni_di_legge
    assert gettoni_di_legge("1.B.2.1 Terreni e fabbricati") == ("B", "II", "1")
    assert gettoni_di_legge("1.C.2.5quater Crediti verso altri") == ("C", "II", "5-quater")
    assert gettoni_di_legge("2.A.9 Utile (perdita) dell'esercizio") == ("A", "IX")
    assert gettoni_di_legge("2.D.4 Debiti verso banche") == ("D", "4")
    assert gettoni_di_legge("3.A.5.2 Ricavi e proventi diversi") == ("A", "5")      # sotto-numero non di legge
    assert gettoni_di_legge("3.B.9.a Salari e stipendi") == ("B", "9", "a")
    assert gettoni_di_legge("Partecipazioni in altre imprese", "1.B.3.1.dbis") == ("B", "III", "1")
    # i codici dei conti non sono codici di legge
    assert gettoni_di_legge("Terreni edificabili", "05.01.01") == ()
    assert gettoni_di_legge("Clienti", "11.03.01") == ()
    assert gettoni_di_legge("1 ATTIVO") == ()


def test_un_totale_col_codice_di_un_conto_non_chiude_la_voce_di_legge():
    from importers.lettore.foglie import _codice_di_conto
    assert _codice_di_conto("15/0005/1711")
    assert not _codice_di_conto("AC020504")
    assert not _codice_di_conto("")


def test_il_risultato_d_esercizio_non_e_la_voce_sopra_gli_oneri(tmp_path):
    # 1753 (cifre inventate): «21) Utile» chiude come differenza anche il totale dei proventi e oneri finanziari; il
    # suo «21» non deve togliere ai conti degli interessi la voce 17
    righe = [("CONTO ECONOMICO", None), ("A) Valore della produzione", None), ("1) Ricavi delle vendite", "1.000,00"),
             ("Totale valore della produzione", "1.000,00"), ("B) Costi della produzione", None),
             ("7) Per servizi", "600,00"), ("Totale costi della produzione", "600,00"),
             ("C) Proventi e oneri finanziari", None), ("16) TOTALE altri proventi finanziari", "20,00"),
             ("17) interessi e altri oneri finanziari", None),
             ("INTERESSI BANCA ROSSI", "70,00"), ("SPESE BANCA BIANCHI", "30,00"),
             ("17) TOTALE interessi e altri oneri finanziari", "100,00"),
             ("TOTALE PROVENTI E ONERI FINANZIARI", "-80,00"),
             ("A-B+C TOTALE RISULTATO PRIMA DELLE IMPOSTE", "320,00"),
             ("20) Imposte sul reddito dell'esercizio", "90,00"),
             ("21) Utile (perdite) dell'esercizio", "230,00")]
    voci = []
    for k, (e, v) in enumerate(righe):
        voci += [(50, 120 + k * 14, e)] + ([(500, 120 + k * 14, v)] if v else [])
    doc = _doc(tmp_path, voci)
    foglie = _per_etichetta(foglie_contabili(doc, colonne_utili(doc)[0]))
    assert foglie["INTERESSI BANCA ROSSI"].percorso_legale == "CE.C.17"
    assert foglie["INTERESSI BANCA ROSSI"].verso_ce == "costo"


def test_un_mastro_di_perdite_e_costi_d_esercizio_non_e_il_risultato():
    # budget_1645: il mastro «PERDITE E COSTI VARI D'ESERCIZIO» diventava l'ancora dell'utile, col suo importo negato
    from importers.lettore.foglie import e_riga_del_risultato
    assert not e_riga_del_risultato("! 990     PERDITE E COSTI VARI D'ESERCIZIO!")
    assert not e_riga_del_risultato("PROVENTI DIVERSI DELL'ESERCIZIO E UTILE SU CAMBI")
    assert e_riga_del_risultato("Utile d'esercizio")
    assert e_riga_del_risultato("Perdita dell'esercizio")
    assert e_riga_del_risultato("21) Utile (perdita) dell'esercizio")


def test_un_conto_del_ce_con_perdita_o_utile_nel_nome_non_e_il_risultato():
    from dataclasses import replace
    # 1764 (cifre inventate): «53.01.15 Risarcim.danni perdita prodotti» e' un ricavo, non la riga del risultato
    from importers.lettore.foglie import _e_controllo
    conto = Riga(id="p1r1U", pagina=1, y=1.0, lato="U", sezione="CE", codice="53.01.15",
                 etichetta="Risarcim.danni perdita prodotti/sinistri", celle={0: leggi_importo("1.234,00")})
    assert not _e_controllo(conto)
    assert not _e_controllo(replace(conto, codice="4210", etichetta="Utile su cambi"))
    # la voce di legge col suo codice d'impaginazione resta un controllo, e senza codice la parola basta come prima
    assert _e_controllo(replace(conto, codice="4308", etichetta="C) Proventi e oneri finanziari"))
    assert _e_controllo(replace(conto, codice="", etichetta="Differenza tra valore e costi della produzione"))
    assert _e_controllo(replace(conto, codice="53.01.99", etichetta="Totale proventi diversi"))


def test_verso_dal_totale_stampato_del_blocco_su_colonna_unica(tmp_path):
    # Situazione economica a colonna unica: un conto di costo con saldo avere stampato fra i ricavi («Acqua» sotto
    # «TOTALE RICAVI», 1705) e' un ricavo: il totale stampato lo somma li'. Cifre inventate.
    voci = [(50, 100, "CONTO ECONOMICO")] + _righe(140, [
        ("Materie prime", "1.100,00"), ("Servizi vari", "2.300,00"), ("Personale", "3.050,00"),
        ("TOTALE COSTI", "6.450,00"),
        ("Vendite prodotti", "9.000,00"), ("Fitti attivi", "500,00"), ("Acqua", "40,00"),
        ("TOTALE RICAVI", "9.540,00")])
    doc = _doc(tmp_path, voci)
    foglie = _per_etichetta(f for f in foglie_contabili(doc, 0) if f.sezione == "CE")
    assert {foglie[e].verso_ce for e in ("Materie prime", "Servizi vari", "Personale")} == {"costo"}
    assert {foglie[e].verso_ce for e in ("Vendite prodotti", "Fitti attivi", "Acqua")} == {"ricavo"}
    assert foglie["Acqua"].importo == Decimal("40.00")


# --- dicembre 2026, giro 2 (lotto C) -----------------------------------------------------------------------------------

def _due_colonne(valori_a, valori_b):
    voci = [(50, 100, "STATO PATRIMONIALE")]
    for k, (a, b) in enumerate(zip(valori_a, valori_b)):
        y = 140 + k * 14
        voci.append((50, y, f"Voce {k + 1}"))
        voci += [(x, y, v) for x, v in ((480, a), (560, b)) if v is not None]
    return voci


_STESSI = ["1.234,56", "500,00", "98.765,43", "12,30", "4.500,00", "777,77"]


def test_colonne_che_stampano_gli_stessi_numeri_sono_un_valore(tmp_path):
    # «Rettifiche · Importazione · Differenza» con la differenza sempre zero: lo stesso numero su ogni riga, quindi un
    # valore solo e nessun esercizio precedente
    doc = _doc(tmp_path, _due_colonne(_STESSI, _STESSI))
    assert colonne_utili(doc) == (0, None)


def test_colonne_quasi_uguali_restano_non_determinate(tmp_path):
    import pytest
    from importers.lettore.foglie import ColonnaNonDeterminata

    diversi = _STESSI[:3] + ["13,30"] + _STESSI[4:]
    with pytest.raises(ColonnaNonDeterminata):
        colonne_utili(_doc(tmp_path, _due_colonne(_STESSI, diversi), "d.pdf"))
    # un importo in una sola delle due colonne: puo' essere un esercizio che non l'aveva, non si sceglie
    with pytest.raises(ColonnaNonDeterminata):
        colonne_utili(_doc(tmp_path, _due_colonne(_STESSI, _STESSI[:5] + [None]), "s.pdf"))


def test_saldo_dare_e_saldo_avere_letti_come_un_saldo(tmp_path):
    # «SALDO DARE · SALDO AVERE»: ogni conto in una delle due colonne secondo il suo lato; le foglie e i totali generali
    # col segno normale del loro lato, il passivo come l'attivo
    from tests.lettore.test_righe import _a_destra

    voci = [(50, 100, "STATO PATRIMONIALE"), (30, 120, "CONTO"), (70, 120, "DESCRIZIONE"),
            _a_destra(480, 120, "SALDO DARE"), _a_destra(560, 120, "SALDO AVERE")]
    conti = [("Impianti", "800,00", None), ("Crediti verso clienti", "150,00", None), ("Banca", "50,00", None),
             ("TOTALE ATTIVITA'", "1.000,00", None), ("Capitale sociale", None, "600,00"),
             ("Debiti verso fornitori", None, "250,00"), ("Debiti tributari", None, "100,00"),
             ("TOTALE PASSIVITA'", None, "950,00"), ("UTILE DI ESERCIZIO", None, "50,00"),
             ("TOTALE A PAREGGIO", "1.000,00", "1.000,00")]
    for k, (nome, dare, avere) in enumerate(conti):
        y = 140 + k * 14
        voci.append((50, y, nome))
        voci += [(x, y, v) for x, v in ((480, dare), (560, avere)) if v is not None]
    doc = _doc(tmp_path, voci)
    assert colonne_utili(doc) == (0, None)
    foglie = _per_etichetta(foglie_contabili(doc, 0))
    assert (foglie["Banca"].lato_sp, foglie["Banca"].importo) == ("A", Decimal("50.00"))
    assert (foglie["Debiti verso fornitori"].lato_sp, foglie["Debiti verso fornitori"].importo) == \
        ("P", Decimal("250.00"))
    generali = {a.chiave: a.importo for a in ancore(doc, 0) if a.chiave in ("attivo", "passivo")}
    assert generali == {"attivo": Decimal("1000.00"), "passivo": Decimal("950.00")}


# --- Decisioni del proprietario 2026-12-22 (lotto F, cifre inventate) -------------------------------------------

def _elenco_di_conti(tmp_path, conti):
    voci = [(50, 100, "STATO PATRIMONIALE")]
    for k, (nome, importo) in enumerate(conti):
        y = 140 + k * 14
        voci.append((50, y, nome))
        if importo is not None:
            voci.append((480, y, importo))
    return _doc(tmp_path, voci)


def test_subtotale_ad_asterischi_che_non_somma_non_e_una_foglia(tmp_path):
    # n. 5: «20/05/**» stampa 999,00 ma i suoi conti sommano 350,00 (conti provvisori non stampati): si ignora
    doc = _elenco_di_conti(tmp_path, [
        ("10/05/001 IMPIANTI", "800,00"), ("10/05/002 MACCHINARI", "200,00"), ("10/05/** IMMOBILIZZAZIONI", "1.000,00"),
        ("20/05/001 BANCA ALFA", "100,00"), ("20/05/002 BANCA BETA", "250,00"), ("20/05/** DEPOSITI BANCARI", "999,00"),
        ("22/05/001 CASSA", "50,00"), ("22/05/** DENARO IN CASSA", "50,00")])
    nomi = {f.etichetta for f in foglie_contabili(doc, 0)}
    assert "BANCA ALFA" in nomi and "BANCA BETA" in nomi and "CASSA" in nomi
    assert not any("DEPOSITI" in n or "IMMOBILIZZAZIONI" in n for n in nomi)


def test_conti_d_ordine_fuori_dal_prospetto(tmp_path):
    # n. 6: sotto il titolo «CONTI D'ORDINE» nessuna foglia, fino al titolo del conto economico
    doc = _elenco_di_conti(tmp_path, [("Impianti", "830,00"), ("Banca", "170,00"), ("Capitale", "610,00"),
                                      ("Fornitori", "390,00"), ("CONTI D'ORDINE", None),
                                      ("Fideiussioni prestate", "700,00"), ("Beni di terzi", "300,00"),
                                      ("CONTO ECONOMICO", None), ("Vendite", "900,00"), ("Servizi", "100,00")])
    nomi = {f.etichetta for f in foglie_contabili(doc, 0)}
    assert {"Impianti", "Banca", "Vendite", "Servizi"} <= nomi
    assert not nomi & {"Fideiussioni prestate", "Beni di terzi"}


def test_conti_d_ordine_col_titolo_a_cavallo_dei_due_lati(tmp_path):
    # n. 6: sulle sezioni contrapposte il titolo sta a cavallo del confine e le righe lo spezzano («CONTI» a sinistra,
    # «D'ORDINE» a destra): prima la garanzia, a un solo lato, era una foglia senza sezione
    sx = [("Impianti", "830,00"), ("Crediti verso clienti", "420,00"), ("Banca", "170,00"), ("Cassa", "35,00")]
    dx = [("Capitale sociale", "610,00"), ("Debiti verso fornitori", "390,00"), ("Debiti tributari", "155,00"),
          ("Utile d'esercizio", "300,00")]
    p1 = [(40, 100, "STATO PATRIMONIALE"), (40, 120, "Attivita'"), (310, 120, "Passivita'")]
    for k, ((a, ia), (b, ib)) in enumerate(zip(sx, dx)):
        y = 140 + 14 * k
        p1 += [(40, y, a), (280, y, ia), (310, y, b), (560, y, ib)]
    p1 += [(40, 196, "Totale attivita'"), (280, 196, "1.455,00"), (310, 196, "Totale passivita'"),
           (560, 196, "1.455,00")]
    p2 = [(250, 100, "CONTI D'ORDINE"), (40, 120, "Attivita'"), (310, 120, "Passivita'"),
          (40, 140, "Fideiussioni prestate"), (280, 140, "700,00"), (40, 154, "Totale attivita'"),
          (280, 154, "700,00"), (310, 154, "Totale passivita'")]
    doc = _doc(tmp_path, None, pagine=[p1, p2])
    corrente, _ = colonne_utili(doc)
    nomi = {f.etichetta for f in foglie_contabili(doc, corrente)}
    assert {"Impianti", "Banca", "Debiti tributari"} <= nomi
    assert "Fideiussioni prestate" not in nomi
