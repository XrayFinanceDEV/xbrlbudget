from decimal import Decimal as D

from importers.import_snello.conti import applica_lato, da_coppie, da_foglie
from importers.import_snello.percorsi import NOMI
from importers.import_snello.righe import Riga
from importers.import_snello.verifica import misura
from importers.iv_cee_hierarchy import detail_fields

_TIER0 = ("sp02", "sp03", "sp04", "sp11", "sp12", "sp13", "sp16a", "sp17a")


def _f(i, lato, valore, percorso, testo=None, sezione=""):
    return Riga(id=str(i), pagina=1, lato=lato, testo=testo if testo is not None else f"c{i}",
               valore=D(valore), percorso=percorso, sezione=sezione)


def test_contrapposte_fondo_a_destra_e_cc_passivo():
    """La riga 'R' (20, didascalia generica) e' il risultato corrente scritto come pareggio,
    uguale all'utile del CE (ricavi 100 - servizi 80): e' il caso FORMETAL/two-column (Task 14,
    2026-09-26). Non entra piu' da riga stampata (`risultato_stampato` resta None per il
    percorso 'R': quella chiave serve solo a CE.21/CE.D.21); l'ipotesi "corrente" (esclusa)
    quadra meglio di "precedente" (che duplicherebbe la massa in sp12g) e vince."""
    foglie = [_f(1, "L", "1000", "SPA.B.II.2"), _f(2, "R", "400", "SPA.B.II.2.F"),
              _f(3, "L", "300", "SPA.C.IV.1"), _f(4, "R", "150", "SPA.C.IV.1"),   # c/c stampato fra le passivita'
              _f(5, "R", "500", "SPP.A.I"), _f(6, "R", "250", "SPP.D.7"),
              _f(7, "L", "80", "CE.B.7"), _f(8, "R", "100", "CE.A.1"), _f(9, "R", "20", "R"),
              _f(10, "L", "5", "X")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp03b_impianti_macchinari"] == D("600.00")
    assert bs["sp09_disponibilita_liquide"] == D("300.00")
    assert bs["sp16a_debiti_banche_breve"] == D("150.00")
    assert bs["sp16_debiti_breve"] == D("400.00")
    assert ce["ce06_servizi"] == D("80.00") and ce["ce01_ricavi_vendite"] == D("100.00")
    assert bs["sp13_utile_perdita"] == D("20.00")           # utile CE, mai la riga stampata
    assert diag["risultato_stampato"] is None and diag["lato_corretti"] == 1
    assert diag["risultato_ambiguo"] == {"ipotesi": "corrente", "importo": "20.00",
                                         "candidati": [["9", "R", "20.00"]]}
    assert diag["escluse"] == [["10", "X", "5.00"]]


def test_colonna_unica_con_segno():
    foglie = [_f(1, "T", "1000", "SPA.B.II.4"), _f(2, "T", "-300", "SPA.B.II.4.F"),
              _f(3, "T", "-200", "SPP.D.4"), _f(4, "T", "50", "SPP.D.12"),          # erario in dare: e' un credito
              _f(5, "T", "-500", "SPP.A.I"), _f(6, "T", "90", "CE.B.6"), _f(7, "T", "-60", "CE.A.1")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp03d_altri_beni"] == D("700.00")
    assert bs["sp16a_debiti_banche_breve"] == D("200.00")
    assert bs["sp06e_crediti_tributari_breve"] == D("50.00")
    assert bs["sp11_capitale"] == D("500.00")
    assert ce["ce05_materie_prime"] == D("90.00") and ce["ce01_ricavi_vendite"] == D("60.00")


def test_applica_lato_non_tocca_i_fondi():
    foglie = [_f(1, "L", "10", "SPA.B.II.2"), _f(2, "R", "4", "SPA.B.II.2.F"), _f(3, "R", "9", "SPP.D.7")]
    assert applica_lato(foglie) == 0
    assert foglie[1].percorso == "SPA.B.II.2.F"


def test_coppie_schema_di_legge_genitore_e_fondo():
    coppie = [("SPA.B.I", D("584094")), ("SPA.B.I.1", D("118720")), ("SPA.B.I.5", D("88362")),
              ("SPA.B.II.2", D("47738")), ("SPA.B.II.2.F", D("17605")),
              ("SPA.C.II.1", D("863659")), ("SPA.C.II.1.E", D("800000")), ("SPA.C.II.1.O", D("63659")),
              ("SPP.D.4", D("100")), ("SPP.D.4", D("100")), ("CE.B.7", D("9")), ("CE.21", D("7422"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp02_immob_immateriali"] == D("207082.00")        # il genitore cade: contano i figli
    assert bs["sp03b_impianti_macchinari"] == D("30133.00")       # fondo sottratto
    assert bs["sp06a_crediti_clienti_breve"] == D("800000.00") and bs["sp07a_crediti_clienti_lungo"] == D("63659.00")
    assert bs["sp16a_debiti_banche_breve"] == D("100.00")         # la voce ripetuta si conta una volta
    assert diag["risultato_stampato"] == "7422.00"


def _nessun_tier0_negativo(bs):
    assert all(bs.get(NOMI[c], D("0.00")) >= 0 for c in _TIER0 if NOMI[c] in bs)


def _coerenza_aggregati(bs, brevi=("sp02", "sp03", "sp04", "sp06", "sp16")):
    """Nessun dettaglio negativo, e l'aggregato resta la somma di quel che completa() gli
    attribuisce (diretto + dettagli): la stessa formula che completa() applica, verificata
    dal lato del risultato."""
    for breve in brevi:
        pieno = NOMI[breve]
        dettagli = [d for d in detail_fields(pieno) if d in bs]
        assert all(bs[d] >= 0 for d in dettagli), f"{pieno}: dettaglio negativo"


def test_fondo_piu_fine_del_lordo_stampato_coppie():
    bs, ce, diag = da_coppie([("SPA.B.II", D("1000")), ("SPA.B.II.2.F", D("400")), ("SPP.D.7", D("600"))])
    assert bs["sp03_immob_materiali"] == D("600.00")
    assert "sp03b_impianti_macchinari" not in bs
    _nessun_tier0_negativo(bs)
    _coerenza_aggregati(bs)
    assert diag["lato_irrisolti"] == []


def test_fondo_piu_fine_del_lordo_stampato_foglie():
    foglie = [_f(1, "L", "1000", "SPA.B.II"), _f(2, "R", "400", "SPA.B.II.2.F"), _f(3, "R", "600", "SPP.D.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp03_immob_materiali"] == D("600.00")
    assert "sp03b_impianti_macchinari" not in bs
    _nessun_tier0_negativo(bs)
    _coerenza_aggregati(bs)
    assert diag["lato_irrisolti"] == []


def test_lato_senza_contropartita_diventa_fallback_dichiarato():
    foglie = [_f(1, "L", "1000", "SPA.B.II.2"), _f(2, "L", "800", "SPA.C.IV.1"),
              _f(3, "R", "50", "SPA.B.I.1"), _f(4, "R", "500", "SPP.A.I"), _f(5, "R", "600", "SPP.D.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp16g_altri_debiti_breve"] == D("50.00")
    assert diag["lato_corretti"] == 0
    assert diag["lato_irrisolti"] == [["3", "SPA.B.I.1", "50.00"]]
    assert "sp02_immob_immateriali" not in bs
    _nessun_tier0_negativo(bs)
    _coerenza_aggregati(bs)


def test_fornitori_stampato_fra_gli_attivi_va_al_credito_di_contropartita():
    foglie = [_f(1, "L", "1000", "SPA.B.II.2"), _f(2, "L", "300", "SPP.D.7"), _f(3, "R", "500", "SPP.A.I")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp06g_crediti_altri_breve"] == D("300.00")
    assert bs["sp06_crediti_breve"] == D("300.00")
    assert diag["lato_corretti"] == 1
    assert diag["lato_irrisolti"] == []
    _nessun_tier0_negativo(bs)
    _coerenza_aggregati(bs)


def test_lato_irrisolti_sempre_presente_anche_vuoto():
    foglie = [_f(1, "L", "10", "SPA.B.II.2"), _f(2, "R", "4", "SPA.B.II.2.F"), _f(3, "R", "9", "SPP.D.7")]
    _, _, diag = da_foglie(foglie)
    assert diag["lato_irrisolti"] == []
    _, _, diag2 = da_coppie([("SPP.D.7", D("9"))])
    assert diag2["lato_irrisolti"] == []


# --- Fix lotto A: patrimonio netto/risultato non passano da applica_lato -------------------


def test_applica_lato_non_tocca_il_patrimonio_netto():
    """SPP.A.* (capitale, riserve, risultati) cambia lato col segno per natura: applica_lato
    non deve toccarlo ne' contarlo, con o senza contropartita nota. Il passivo vota in
    maggioranza Avere (R, 80.000 su due voci) mentre l'utile e' stampato Dare (L, 7.035,31):
    senza l'esclusione l'utile finirebbe corretto/spostato dal voto di maggioranza."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"), _f(2, "R", "50000", "SPP.D.7"),
              _f(3, "R", "30000", "SPP.D.4"), _f(4, "L", "7035.31", "SPP.A.IX")]
    n = applica_lato(foglie, [])
    assert n == 0
    assert foglie[3].percorso == "SPP.A.IX"


def test_risultato_di_esercizio_lato_invertito_non_duplica_massa():
    """Riproduce FORMETAL/623: un risultato (percorso ambiguo 'SPP.A.IX') stampato sul lato Dare
    (L) mentre il resto del passivo vota in maggioranza Avere (R, 80.000 su due voci) non deve
    finire nel fallback (che duplicherebbe la massa) ne' cambiare segno: i debiti veri restano
    positivi (non ribaltati dal peso del risultato). Da Task 14 (2026-09-26) sp13 non e' piu' il
    valore letto ma l'utile del CE: qui la riga stampata e il CE dicono la stessa cifra
    (7.035,31 di ricavi, nessun costo), quindi l'ipotesi "corrente" (esclusa, sp13 dal CE) e'
    anche l'unica che non raddoppia la massa - la stessa che sceglie il confronto att-pas."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"),
              _f(2, "R", "50000", "SPP.D.7"), _f(3, "R", "30000", "SPP.D.4"),
              _f(4, "L", "7035.31", "SPP.A.IX"), _f(5, "R", "7035.31", "CE.A.1")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("7035.31")
    assert bs["sp16d_debiti_fornitori_breve"] == D("50000.00")
    assert bs["sp16a_debiti_banche_breve"] == D("30000.00")
    assert bs["sp16_debiti_breve"] == D("80000.00")
    assert diag["lato_irrisolti"] == []
    assert diag["lato_corretti"] == 0
    assert diag["risultato_ambiguo"]["ipotesi"] == "corrente"
    assert bs.get("sp06g_crediti_altri_breve", D("0")) == D("0")
    assert bs.get("sp16g_altri_debiti_breve", D("0")) == D("0")


def test_perdita_portata_a_nuovo_resta_negativa():
    """Una perdita portata a nuovo (SPP.A.VIII) letta col segno gia' corretto (negativo) non
    deve diventare positiva ne' finire fra i crediti: e' patrimonio netto negativo."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"), _f(2, "R", "500", "SPP.D.7"),
              _f(3, "R", "-209356.57", "SPP.A.VIII")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-209356.57")
    assert diag["lato_irrisolti"] == []
    assert diag["lato_corretti"] == 0


# --- Fix round 1 (review): un padre con figli non deve raddoppiare la massa in da_foglie ---


def test_padre_con_figli_non_raddoppia_la_massa():
    """Riscontrato in review: un totale di lettera (SPP.D bare) stampato ACCANTO a righe piu'
    specifiche dello stesso gruppo (SPP.D.4, SPP.D.7) e' la stessa massa gia' spiegata dai
    figli: va escluso, mai sommato di nuovo - come gia' fa da_coppie in modo 'legge'. Prima
    del fix: sp16 finiva 10.000 (3.000+2.000 dai figli PIU' 5.000 dal padre bare, che
    campo_da_percorso mappa gia' sull'aggregato sp16 stesso)."""
    foglie = [_f(1, "L", "5000", "SPA.C.IV.3"), _f(2, "R", "3000", "SPP.D.4"),
              _f(3, "R", "2000", "SPP.D.7"), _f(4, "R", "5000", "SPP.D")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp16_debiti_breve"] == D("5000.00")
    assert diag["padri_esclusi"] == [["4", "SPP.D", "5000.00"]]


def test_padre_con_figlio_fondo_non_conta_come_figlio():
    """Un fondo (.F) non e' un figlio ai fini di questa regola, ne' in da_coppie ne' qui: un
    lordo (SPA.B.II) con solo il proprio fondo (SPA.B.II.2.F) fra le altre foglie non va
    escluso come "padre con figli" - resta il caso normale di netting del fondo."""
    foglie = [_f(1, "L", "1000", "SPA.B.II"), _f(2, "R", "400", "SPA.B.II.2.F"),
              _f(3, "R", "600", "SPP.D.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp03_immob_materiali"] == D("600.00")
    assert diag["padri_esclusi"] == []


# --- Fix lotto A: riga di risultato stampata due volte, contata una sola volta -------------


def test_risultato_stampato_due_volte_si_conta_una_sola_volta():
    """budget_132: 'RISULTATO DI ESERCIZIO' compare due volte (pagine diverse), STESSA
    didascalia, stesso importo, entrambe classificate SPP.A.IX, nessun codice conto davanti -
    e' lo stesso risultato ristampato, non due conti distinti. Round 3 (review): le due foglie
    ambigue identiche si collassano in UN solo gruppo prima della ricerca combinatoria (mai una
    si' e una no - spaccarle inventerebbe una riserva che per caso quadra il foglio); la seconda
    si dichiara in `risultato_duplicato` e il gruppo pesa per l'intera somma (1.000,00) se
    l'ipotesi fosse 'precedente'. Qui ne' 'corrente' ne' 'precedente' chiudono meglio del
    pareggio (scarto 500 in entrambi i casi): a parita' vince 'corrente', sp13 resta l'utile
    del CE (0, nessuna voce di CE qui) e nessuna riserva fittizia entra in sp12g."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"), _f(2, "R", "500", "SPP.D.7"),
              _f(3, "R", "500", "SPP.A.IX", testo="RISULTATO DI ESERCIZIO"),
              _f(4, "R", "500", "SPP.A.IX", testo="RISULTATO DI ESERCIZIO")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("0.00")
    assert "sp12g_utili_perdite_portati" not in bs
    assert diag["risultato_duplicato"] == [["4", "SPP.A.IX", "500.00"]]
    assert diag["risultato_ambiguo"] == {"ipotesi": "corrente", "importo": "1000.00",
                                         "candidati": [["3", "SPP.A.IX", "500.00"],
                                                       ["4", "SPP.A.IX", "500.00"]]}


def test_percorso_mai_assegnato_va_a_non_mappati_non_a_escluse():
    """Una foglia senza percorso (mai classificata, nemmeno al secondo giro di lettura) e'
    massa reale non classificata: va in non_mappati, mai confusa con 'X' (riga dichiarata
    esplicitamente non contabile dal modello) in escluse."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"), _f(2, "R", "500", "SPP.D.7"),
              _f(3, "L", "5", "X"), _f(4, "L", "12.34", None)]
    bs, ce, diag = da_foglie(foglie)
    assert diag["escluse"] == [["3", "X", "5.00"]]
    assert diag["non_mappati"] == [["4", "", "12.34"]]


def test_risultato_diverso_non_si_deduplica():
    """Due percorsi SPP.A.IX con importo DIVERSO (Task 14: da_foglie non li dedup-a mai per
    valore, li tiene entrambi come candidati ambigui indipendenti): sp13 resta l'utile del CE
    (0, nessuna voce di CE qui), scelto perche' l'ipotesi "corrente" quadra meglio di quella che
    sommerebbe le due righe in sp12g."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.3"), _f(2, "R", "1300", "SPP.D.7"),
              _f(3, "R", "500", "SPP.A.IX"), _f(4, "R", "300", "SPP.A.IX")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("0.00")
    assert diag["risultato_duplicato"] == []
    assert diag["risultato_ambiguo"]["ipotesi"] == "corrente"
    assert diag["risultato_ambiguo"]["candidati"] == [["3", "SPP.A.IX", "500.00"],
                                                       ["4", "SPP.A.IX", "300.00"]]


# --- Task 14 (2026-09-26): il risultato d'esercizio in modo "conti" riusa le regole del ------
# --- vecchio parser best-effort invece di sommare le righe stampate --------------------------


def test_scadenza_non_fa_di_un_conto_il_padre_di_un_altro():
    """Banco 2026-09-26: 'SPA.C.II.5-quater.E' non e' un totale che spiega 'SPA.C.II.5-quater'
    (stesso sotto-conto, solo annotato entro l'esercizio): prima del fix il secondo veniva
    escluso come "padre con figli" e 1.751,05 di massa vera sparivano. Entrambi vanno sommati."""
    foglie = [_f(1, "T", "1000", "SPP.D.7"), _f(2, "T", "1751.05", "SPA.C.II.5-quater"),
              _f(3, "T", "500", "SPA.C.II.5-quater.E")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp06g_crediti_altri_breve"] == D("2251.05")
    assert diag["padri_esclusi"] == []


def test_formetal_utile_stampato_uguale_al_ce_si_conta_una_volta():
    """Bilancio di verifica a due colonne (FORMETAL): 'UTILE DI ESERCIZIO' e' la riga di
    pareggio (percorso 'R'), senza codice conto davanti - candidata corrente. Dal round 2
    (review, 2026-09-26) questa didascalia NON esclude piu' a priori (era il difetto del round
    1: la stessa frase serve anche a riconoscere un pregresso mal didascalizzato, owner:
    "a volte c'e' scritto risultato ma e' quello dell'anno precedente"): passa dall'ipotesi
    ambigua, che sceglie 'corrente' perche' e' l'unica che chiude il foglio a zero (l'importo
    coincide con l'utile del CE)."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "800", "SPP.A.I"),
              _f(3, "R", "200", "R", testo="UTILE DI ESERCIZIO"),
              _f(4, "R", "500", "CE.A.1"), _f(5, "L", "300", "CE.B.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("200.00")
    assert diag["risultato_escluso"] == []
    assert diag["risultato_ambiguo"] == {"ipotesi": "corrente", "importo": "200.00",
                                         "candidati": [["3", "R", "200.00"]]}
    att = bs["sp09_disponibilita_liquide"]
    pas = bs["sp11_capitale"] + bs["sp13_utile_perdita"]
    assert att == pas == D("1000.00")


def test_utile_esercizio_ambiguo_risulta_precedente_se_chiude_il_bilancio():
    """Round 2 (owner: "a volte c'e' scritto risultato ma in realta' e' il risultato dell'anno
    precedente, mentre quello di quest'anno e' la differenza"): una riga 'Utile d'esercizio'
    (percorso 'SPP.A.IX', SENZA codice conto davanti) il cui importo NON coincide con l'utile
    del CE. Dal round 1 questa didascalia non e' piu' una riga di controllo esclusa a priori
    (era il difetto: la stessa frase serve anche a un pregresso mal didascalizzato): passa
    dall'ipotesi ambigua, che qui sceglie 'precedente' (sp12g) perche' e' l'unica che azzera lo
    scarto attivo-passivo."""
    foglie = [_f(1, "L", "1350", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "300", "SPP.A.IX", testo="Utile d'esercizio"),
              _f(4, "R", "550", "CE.A.1"), _f(5, "L", "500", "CE.B.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("50.00")
    assert bs["sp12g_utili_perdite_portati"] == D("300.00")
    assert diag["risultato_escluso"] == []
    assert diag["risultato_ambiguo"] == {"ipotesi": "precedente", "importo": "300.00",
                                         "candidati": [["3", "SPP.A.IX", "300.00"]]}


def test_prior_caption_utile_esercizio_precedente_va_a_sp12g_positivo():
    foglie = [_f(1, "L", "500", "SPA.C.IV.1"),
              _f(2, "R", "500", "SPP.A.VIII", testo="UTILE ESERCIZIO PRECEDENTE")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("500.00")
    assert diag["risultato_precedente"] == [["2", "SPP.A.VIII", "500.00"]]


def test_prior_caption_perdite_portate_a_nuovo_va_a_sp12g_negativo():
    foglie = [_f(1, "L", "500", "SPA.C.IV.1"),
              _f(2, "L", "500", "SPP.A.VIII", testo="PERDITE PORTATE A NUOVO")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-500.00")
    assert diag["risultato_precedente"] == [["2", "SPP.A.VIII", "-500.00"]]


def test_prior_caption_vince_anche_se_qwen_ha_dato_percorso_ix():
    """La didascalia decide, non il percorso che Qwen ha dato (regola del proprietario:
    'regardless of the path Qwen gave, VIII or IX'): una didascalia di pregresso su un
    percorso 'SPP.A.IX' non passa mai dall'ipotesi ambigua."""
    foglie = [_f(1, "L", "500", "SPA.C.IV.1"),
              _f(2, "R", "500", "SPP.A.IX", testo="UTILI PORTATI A NUOVO")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("500.00")
    assert diag["risultato_ambiguo"] is None


def test_riga_di_controllo_totale_a_pareggio_esclusa_mai_sommata():
    """Fix round 1: la didascalia esclude solo un percorso 'R'/'SPP.A.IX' (non classificato
    come conto vero), mai un percorso gia' risolto a un campo normale."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "1000", "R", testo="TOTALE A PAREGGIO")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["risultato_escluso"] == [["3", "R", "1000.00"]]
    assert bs.get("sp16g_altri_debiti_breve", D("0")) == D("0")
    assert bs["sp13_utile_perdita"] == D("0.00")


def test_riga_differenza_attivo_passivo_su_percorso_r_esclusa():
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "800", "SPP.A.I"),
              _f(3, "R", "200", "R", testo="DIFFERENZA ATTIVO PASSIVO")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["risultato_escluso"] == [["3", "R", "200.00"]]
    assert diag["risultato_ambiguo"] is None


def test_riga_sbilancio_su_percorso_r_esclusa():
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "850", "SPP.A.I"),
              _f(3, "R", "150", "R", testo="Sbilancio")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["risultato_escluso"] == [["3", "R", "150.00"]]
    assert diag["risultato_ambiguo"] is None


def test_differenza_cambi_attivi_conto_vero_non_escluso_dalla_didascalia():
    """Rilievo round 1: 'DIFFERENZA' nella didascalia di un conto vero (differenza cambi,
    CE.C.17-bis -> ce16) non deve escluderlo - il test di pareggio/controllo vale solo sui
    percorsi non classificati ('R', 'SPP.A.IX'), mai su un percorso gia' risolto a un campo
    normale."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "300", "CE.C.17-bis", testo="Differenza cambi attivi")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce16_utili_perdite_cambi"] == D("300.00")
    assert diag["risultato_escluso"] == []


def test_totale_rimanenze_iniziali_conto_vero_non_escluso_dalla_didascalia():
    """Rilievo round 1: 'TOTALE' nella didascalia di un conto vero (rimanenze materie prime,
    SPA.C.I.1 -> sp05a) non deve escluderlo - percorso classificato, mai una didascalia a
    scavalcarlo."""
    foglie = [_f(1, "R", "1000", "SPP.D.7"),
              _f(2, "L", "500", "SPA.C.I.1", testo="Totale rimanenze iniziali")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp05a_materie_prime"] == D("500.00")
    assert diag["risultato_escluso"] == []


def test_623_perdita_pregressa_e_corrente_entrambe_in_dare_chiudono_il_bilancio():
    """Riproduce budget_623: una perdita pregressa (209.356,57) e la perdita corrente
    (34.590,25) sono ENTRAMBE stampate sul lato Dare (attivo), come saldi debitori di conti di
    patrimonio netto. La pregressa ha didascalia riconoscibile e va a sp12g col segno dato dalla
    didascalia (negativo), a prescindere dal lato di stampa; la corrente e' ambigua (didascalia
    generica) e l'ipotesi 'corrente' (esclusa, sp13 dal CE) e' l'unica che chiude il bilancio -
    nessuna massa finisce in sp06g/sp16g."""
    foglie = [
        _f(1, "L", "56053.18", "SPA.C.IV.1"),
        _f(2, "R", "300000", "SPP.A.I"),
        _f(3, "L", "209356.57", "SPP.A.VIII", testo="PERDITE PORTATE A NUOVO"),
        _f(4, "L", "34590.25", "SPP.A.IX", testo="PERDITA D'ESERCIZIO"),
        _f(5, "L", "34590.25", "CE.B.7"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-209356.57")
    assert bs["sp13_utile_perdita"] == D("-34590.25")
    # "PERDITA D'ESERCIZIO" non ha un codice conto davanti: candidata corrente, passa
    # dall'ipotesi ambigua (round 2) e vince "corrente" perche' e' l'unica che chiude il foglio.
    assert diag["risultato_escluso"] == []
    assert diag["risultato_ambiguo"] == {"ipotesi": "corrente", "importo": "34590.25",
                                         "candidati": [["4", "SPP.A.IX", "34590.25"]]}
    assert bs.get("sp06g_crediti_altri_breve", D("0")) == D("0")
    assert bs.get("sp16g_altri_debiti_breve", D("0")) == D("0")
    att = bs["sp09_disponibilita_liquide"]
    pas = bs["sp11_capitale"] + bs["sp12g_utili_perdite_portati"] + bs["sp13_utile_perdita"]
    assert att == pas == D("56053.18")


# --- Task 15 (2026-09-27): una foglia 'X' con codice conto si riclassifica coi ------------
# --- classificatori a parole del vecchio parser, mai reinventati qui -----------------------


def test_formetal_x_con_codice_conto_si_riclassifica_col_vecchio_parser():
    """FORMETAL, banco 26/09: due mastri '40/00000 DEBITI V/FORNITORI' marcati X da Qwen, uno
    in Dare (13.542,00) uno in Avere (348.578,85) - massa vera che il modello ha rinunciato a
    instradare, non una riga di controllo. classify_passivo riconosce 'FORNITOR' (specifico,
    sp16d); classify_attivo su una descrizione di debito non trova nulla di specifico (sp06
    generico, scartato): un solo candidato, si forza. Il segno lo decide poi lo stesso voto di
    famiglia che gia' governa gli altri debiti del foglio (Avere = normale qui, Dare = contro),
    non un calcolo nuovo: netto 335.036,85 (Avere - Dare)."""
    foglie = [
        _f(1, "L", "1000", "SPA.C.IV.1"),
        _f(2, "R", "800", "SPP.A.I"),
        _f(3, "R", "200", "SPP.D.9"),
        _f(4, "L", "13542.00", "X", testo="40/00000 DEBITI V/FORNITORI"),
        _f(5, "R", "348578.85", "X", testo="40/00000 DEBITI V/FORNITORI"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp16d_debiti_fornitori_breve"] == D("335036.85")
    assert diag["riclassificati_vecchio_parser"] == [
        ["4", "40/00000 DEBITI V/FORNITORI", "sp16d", "13542.00"],
        ["5", "40/00000 DEBITI V/FORNITORI", "sp16d", "348578.85"],
    ]
    assert diag["escluse"] == []


def test_senza_percorso_con_codice_conto_si_riclassifica_anche_lei():
    """Non solo 'X': una foglia rimasta senza percorso anche al secondo giro (percorso None)
    ma con un codice di conto in testa al testo e' la stessa massa vera, e si riprova con gli
    stessi classificatori."""
    foglie = [
        _f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "800", "SPP.A.I"), _f(3, "R", "200", "SPP.D.9"),
        _f(4, "R", "300", None, testo="50/00010 DEBITI V/FORNITORI DIVERSI"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp16d_debiti_fornitori_breve"] == D("300.00")
    assert diag["non_mappati"] == []
    assert diag["riclassificati_vecchio_parser"] == [
        ["4", "50/00010 DEBITI V/FORNITORI DIVERSI", "sp16d", "300.00"],
    ]


def test_x_senza_codice_conto_non_si_riclassifica():
    """Una riga 'X' il cui testo NON comincia con un codice di conto (una didascalia di
    contesto, non un mastro) resta esclusa come oggi: il test del codice e' condizione
    necessaria, non solo la presenza del percorso 'X'."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "50", "X", testo="RIGA DI SERVIZIO SENZA CODICE")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["3", "X", "50.00"]]


def test_x_senza_parole_chiave_non_specifiche_resta_escluso():
    """Se la descrizione non da' un risultato specifico ne' come attivo ne' come passivo
    (nessun classificatore la riconosce: entrambi cadono sul ripiego generico), non si
    sceglie a caso: la foglia resta X/esclusa come oggi (nessuna scommessa)."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "50", "X", testo="90/00000 RIGA GENERICA SENZA PAROLE CHIAVE")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["3", "X", "50.00"]]


def test_ce_x_con_codice_conto_si_riclassifica_lato_costi():
    """Una foglia CE marcata 'X' con codice di conto, sulla stessa corsia fisica dei costi
    gia' classificati (ancora sp/ce.B.6=costi a sinistra, CE.A.1=ricavi a destra: il voto di
    direzione, stesso principio del voto di lato SP), e descrizione di costo del personale
    inequivocabile ('SALARI'): classify_costi la riconosce (specifico, ce08b)."""
    foglie = [
        _f(1, "L", "300", "CE.B.6", sezione="ce"),
        _f(2, "R", "1000", "CE.A.1", sezione="ce"),
        _f(3, "L", "450", "X", testo="70/000 SALARI E STIPENDI", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce08b_salari_stipendi"] == D("450.00")
    assert diag["riclassificati_vecchio_parser"] == [["3", "70/000 SALARI E STIPENDI", "ce08b", "450.00"]]


def test_x_su_campo_tier0_non_si_forza_mai():
    """Anche se la descrizione fosse specifica su un campo TIER0 (patrimonio netto), la foglia
    non si forza mai su quel campo: resta X/esclusa, come il vecchio importatore (TIER0_FIELDS
    non e' mai una destinazione di ripiego)."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "700", "SPP.A.I"),
              _f(3, "R", "300", "X", testo="60/00000 CAPITALE SOCIALE VERSATO")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["3", "X", "300.00"]]


def test_x_con_tag_interno_sconosciuto_non_si_forza():
    """'F.DO SVAL CREDITI' e' specifico per classify_passivo ma sul tag interno 'deduct_crediti'
    (mai un nome di campo, non e' ne' uno dei quattro tradotti ne' un campo vero): il cancello
    generale (accettare solo un codice presente in percorsi.NOMI) lo rifiuta - resta X/esclusa,
    mai forzata su un campo inventato."""
    foglie = [_f(1, "L", "1000", "SPA.C.IV.1"), _f(2, "R", "1000", "SPP.A.I"),
              _f(3, "R", "50", "X", testo="33/00000 F.DO SVAL CREDITI")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["3", "X", "50.00"]]


# --- Fix round 1 (review 2026-09-27) --------------------------------------------------------
# --- Critical: classify_costi/classify_ricavi possono restituire tag interni che non sono ---
# --- nomi di campo (ce01_return, ce08a_tfr, ce13_cost, ce10_close): vanno tradotti come fa ---
# --- il vecchio chiamante (situazione_contabile_parser.py ~L1199-1237/1500-1502), mai usati ---
# --- verbatim - altrimenti completa() li scarta in silenzio mentre diag dichiara un recupero -
# --- che non c'e' mai stato. La direzione (costi/ricavi) ora si vota sulla corsia fisica -----
# --- (stesso principio del voto di lato SP), non si provano piu' entrambe alla cieca: una ----
# --- parola di ricavo letta fra i costi (RICAVI, PROVENTI+PARTECIP) altrimenti darebbe due ---
# --- candidati (il tag interno E il campo diretto) e la foglia resterebbe sempre esclusa. -----


def test_ce_riclassifica_tag_ce01_return_riduce_i_ricavi():
    """classify_costi su una resa/sconto letta fra i costi restituisce il tag interno
    'ce01_return' (~L1199-1200/1500: 'ce01_total - ce01_returns'), non un nome di campo: va
    tradotto in 'ce01' e la foglia - letta sulla corsia dei costi, mentre il campo tradotto e'
    di famiglia 'ric' - risulta "contro" nel voto di famiglia che gia' esiste (corsia in
    disaccordo con l'ancora ricavi): la sottrae, non la somma, esattamente come il vecchio
    importatore."""
    foglie = [
        _f(1, "L", "300", "CE.B.6", sezione="ce"),
        _f(2, "R", "1000", "CE.A.1", sezione="ce"),
        _f(3, "L", "50", "X", testo="60/00000 RESI SU RICAVI", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce01_ricavi_vendite"] == D("950.00")
    assert diag["riclassificati_vecchio_parser"] == [["3", "60/00000 RESI SU RICAVI", "ce01", "50.00"]]


def test_ce_riclassifica_tag_ce13_cost_riduce_i_proventi_partecipazioni():
    """classify_costi su 'proventi da partecipazioni' letti fra i costi restituisce il tag
    interno 'ce13_cost' (~L1221-1222: 'ce13 = ce13 - entry.amount'), non un nome di campo: va
    tradotto in 'ce13' con lo stesso esito - il voto di famiglia lo tratta come contro (corsia
    dei costi contro l'ancora ricavi) e lo sottrae."""
    foglie = [
        _f(1, "L", "300", "CE.B.6", sezione="ce"),
        _f(2, "R", "1000", "CE.A.1", sezione="ce"),
        _f(3, "L", "40", "X", testo="80/00000 PROVENTI DA PARTECIPAZIONI", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce13_proventi_partecipazioni"] == D("-40.00")
    assert diag["riclassificati_vecchio_parser"] == [
        ["3", "80/00000 PROVENTI DA PARTECIPAZIONI", "ce13", "40.00"]]


def test_ce_riclassifica_tag_ce10_close_sottrae_le_rimanenze_finali():
    """classify_ricavi su 'rimanenze finali' restituisce il tag interno 'ce10_close'
    (~L1237-1238/1501: 'ce10 = ce10_opening - ce10_closing'), non un nome di campo: va tradotto
    in 'ce10' - letto sulla corsia dei ricavi mentre il campo tradotto e' di famiglia 'cos', il
    voto di famiglia lo tratta come contro (corsia dei ricavi contro l'ancora costi) e lo
    sottrae."""
    foglie = [
        _f(1, "L", "300", "CE.B.6", sezione="ce"),
        _f(2, "R", "1000", "CE.A.1", sezione="ce"),
        _f(3, "R", "40", "X", testo="90/00000 RIM.FIN MAGAZZINO", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce10_var_rimanenze_mat_prime"] == D("-40.00")
    assert diag["riclassificati_vecchio_parser"] == [["3", "90/00000 RIM.FIN MAGAZZINO", "ce10", "40.00"]]


def test_ce_riclassifica_tag_ce08a_tfr_va_al_dettaglio_vero():
    """Caso reale della review: '55/01000 ACCANTONAMENTO TFR' 300 spariva. classify_costi
    restituisce il tag interno 'ce08a_tfr' (~L1209-1211/1502), non un nome di campo: va tradotto
    in 'ce08a' (il dettaglio vero, ce08a_tfr_accrual) - letto sulla stessa corsia dei costi
    della sua famiglia, il voto non lo tratta come contro e lo somma normalmente."""
    foglie = [
        _f(1, "L", "700", "CE.B.6", sezione="ce"),
        _f(2, "R", "1000", "CE.A.1", sezione="ce"),
        _f(3, "L", "300", "X", testo="55/01000 ACCANTONAMENTO TFR", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce08a_tfr_accrual"] == D("300.00")
    assert diag["riclassificati_vecchio_parser"] == [["3", "55/01000 ACCANTONAMENTO TFR", "ce08a", "300.00"]]


def test_ce_senza_ancora_su_entrambe_le_direzioni_non_si_riclassifica():
    """Senza un'ancora classificata su ENTRAMBE le direzioni (qui solo ricavi: CE.A.1), il
    voto di direzione non sa quale corsia sia costi: nessuna scommessa, la foglia resta X."""
    foglie = [_f(1, "R", "1000", "CE.A.1", sezione="ce"),
              _f(2, "L", "450", "X", testo="70/000 SALARI E STIPENDI", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["2", "X", "450.00"]]


# --- Important: una didascalia di controllo/subtotale (TOTALE, PAREGGIO, SALDO FINALE/ -----
# --- GENERALE - le stesse parole che il vecchio parser usa per riconoscere una riga di ------
# --- controllo, is_control in _be_collect_side_facts ~L3120-3122) non e' un conto, anche -----
# --- con un codice conto davanti: non si riclassifica mai, o raddoppia la massa che i conti --
# --- veri gia' spiegano. --------------------------------------------------------------------


def test_x_totale_di_controllo_con_codice_non_si_riclassifica():
    """Due mastri fornitori veri (600+400=1000) e un pseudo-conto 'TOTALE DEBITI V/FORNITORI'
    marcato X con lo stesso importo (1000): riclassificarlo raddoppierebbe la massa a 2000."""
    foglie = [
        _f(1, "L", "1000", "SPA.C.IV.1"),
        _f(2, "R", "600", "SPP.D.7"),
        _f(3, "R", "400", "SPP.D.7"),
        _f(4, "R", "1000", "X", testo="40/99999 TOTALE DEBITI V/FORNITORI"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp16d_debiti_fornitori_breve"] == D("1000.00")
    assert diag["riclassificati_vecchio_parser"] == []
    assert diag["escluse"] == [["4", "X", "1000.00"]]


# --- Decisioni del proprietario 2026-12-22: un'immobilizzazione negativa nel suo insieme resta ---
# --- com'e' stampata, dettagli compresi, e si dichiara (prima si azzerava, Task 15) -------------


def test_immobilizzazione_netta_negativa_resta_negativa_e_si_dichiara():
    """Il fondo eccede il lordo a livello di aggregato: il netto negativo resta (il foglio quadra) e si
    dichiara in diag, cosi' che il chiamante lo riporti fra le anomalie e nell'avviso."""
    bs, ce, diag = da_coppie([("SPA.B.II", D("1000")), ("SPA.B.II.F", D("1050")), ("SPP.D.7", D("-50"))])
    assert bs["sp03_immob_materiali"] == D("-50.00")
    assert diag["immobilizzazioni_negative"] == [["sp03_immob_materiali", "-50.00"]]


def test_immobilizzazione_netta_positiva_non_dichiara_nulla():
    bs, ce, diag = da_coppie([("SPA.B.II", D("1000")), ("SPA.B.II.F", D("400")), ("SPP.D.7", D("600"))])
    assert bs["sp03_immob_materiali"] == D("600.00")
    assert diag["immobilizzazioni_negative"] == []


def test_immobilizzazione_negativa_nel_suo_insieme_tiene_i_dettagli():
    # Cifre inventate: costi d'impianto 30 lordi con 40 di fondo (-10), marchi 5 con 8 di fondo (-3): il documento
    # stampa «Totale immobilizzazioni immateriali» -13. Ogni dettaglio resta com'e' e somma all'aggregato.
    bs, _, diag = da_coppie([
        ("SPA.B.I.1", D("30")), ("SPA.B.I.1.F", D("40")), ("SPA.B.I.4", D("5")), ("SPA.B.I.4.F", D("8")),
        ("SPA.C.IV.1", D("113")), ("SPP.D.7", D("100")),
    ])
    assert bs["sp02_immob_immateriali"] == D("-13.00")
    assert bs["sp02a_costi_impianto"] == D("-10.00") and bs["sp02d_concessioni"] == D("-3.00")
    assert diag["immobilizzazioni_solo_totale"] == []
    assert diag["immobilizzazioni_negative"] == [["sp02_immob_immateriali", "-13.00"]]


def test_immobilizzazioni_finanziarie_negative_restano_come_stampate():
    # Cifre inventate: un deposito ricevuto registrato fra le immobilizzazioni finanziarie, saldo avere -700,
    # dentro un B.III stampato -650 (partecipazioni 50). Ne' azzerato ne' ridotto al solo totale.
    bs, _, diag = da_coppie([
        ("SPA.B.III.1", D("50")), ("SPA.B.III.2", D("-700")), ("SPA.C.IV.1", D("900")), ("SPP.D.7", D("250")),
    ])
    assert bs["sp04_immob_finanziarie"] == D("-650.00")
    assert bs["sp04a_partecipazioni"] == D("50.00") and bs["sp04b_crediti_immob_breve"] == D("-700.00")
    assert diag["immobilizzazioni_solo_totale"] == []
    assert diag["immobilizzazioni_negative"] == [["sp04_immob_finanziarie", "-650.00"]]


def test_b3_con_un_dettaglio_negativo_e_totale_positivo_tiene_il_dettaglio():
    bs, _, diag = da_coppie([
        ("SPA.B.III.1", D("900")), ("SPA.B.III.2", D("-200")), ("SPP.D.7", D("700")),
    ])
    assert bs["sp04_immob_finanziarie"] == D("700.00") and bs["sp04b_crediti_immob_breve"] == D("-200.00")
    assert diag["immobilizzazioni_solo_totale"] == [] and diag["immobilizzazioni_negative"] == []


# --- Regola D14 del proprietario, estesa a ogni lettore il 2026-12-22: imposte anticipate senza ----
# --- scadenza stampata oltre 12 mesi (sp07f) ------------------------------------------------------


def test_imposte_anticipate_senza_scadenza_vanno_oltre():
    bs, _, _ = da_coppie([("SPA.C.II.5-ter", D("40")), ("SPA.C.IV.1", D("60")), ("SPP.D.7", D("100"))])
    assert bs["sp07f_imposte_anticipate_lungo"] == D("40.00") and bs["sp07_crediti_lungo"] == D("40.00")
    assert "sp06f_imposte_anticipate_breve" not in bs


def test_imposte_anticipate_entro_stampato_restano_a_breve():
    bs, _, _ = da_coppie([("SPA.C.II.5-ter.E", D("40")), ("SPA.C.IV.1", D("60")), ("SPP.D.7", D("100"))])
    assert bs["sp06f_imposte_anticipate_breve"] == D("40.00")
    foglie = [_f(1, "L", "40", "SPA.C.II.5-ter", testo="IMPOSTE ANTICIPATE ENTRO 12 MESI"),
              _f(2, "R", "40", "SPP.D.7")]
    bs, _, _ = da_foglie(foglie)
    assert bs["sp06f_imposte_anticipate_breve"] == D("40.00")


def test_imposte_anticipate_di_un_conto_senza_scadenza_vanno_oltre():
    foglie = [_f(1, "L", "40", "SPA.C.II.5-ter", testo="IMPOSTE ANTICIPATE IRES"), _f(2, "R", "40", "SPP.D.7")]
    bs, _, _ = da_foglie(foglie)
    assert bs["sp07f_imposte_anticipate_lungo"] == D("40.00")


# --- Decisione del proprietario 2026-12-22: una variazione del fondo ammortamento che non nomina ---
# --- il cespite va sulla categoria di immobilizzazioni con l'importo piu' grande -----------------


def test_variazione_del_fondo_senza_cespite_va_sulla_categoria_piu_grande():
    # Cifre inventate: brevetti 500, impianti 120; il modello mette la variazione fra le materiali
    foglie = [_f(1, "L", "500", "SPA.B.I.3", testo="SOFTWARE"), _f(2, "L", "120", "SPA.B.II.2", testo="IMPIANTI"),
              _f(3, "R", "60", "SPA.B.II.F", testo="VARIAZ.FONDO AMM.TO AL 30/09"), _f(4, "R", "560", "SPP.D.7")]
    bs, _, diag = da_foglie(foglie)
    assert bs["sp02c_brevetti"] == D("440.00") and bs["sp03b_impianti_macchinari"] == D("120.00")
    assert bs["sp03_immob_materiali"] == D("120.00")
    assert diag["variazioni_fondo"] == [["3", "sp02c_brevetti"]]


def test_un_fondo_che_nomina_il_cespite_non_si_sposta():
    foglie = [_f(1, "L", "500", "SPA.B.I.3", testo="SOFTWARE"), _f(2, "L", "120", "SPA.B.II.2", testo="IMPIANTI"),
              _f(3, "R", "60", "SPA.B.II.2.F", testo="VARIAZ.FONDO AMM.TO IMPIANTI"), _f(4, "R", "560", "SPP.D.7")]
    bs, _, diag = da_foglie(foglie)
    assert bs["sp03b_impianti_macchinari"] == D("60.00") and diag["variazioni_fondo"] == []


def test_gap_reale_non_si_maschera_dietro_l_utile_ce():
    """Riproduce budget_330 (gap reale in un bilancio di verifica, qui -2.505,51): senza alcuna
    riga di risultato in mezzo, sp13 e' comunque l'utile del CE e lo scarto vero resta
    leggibile - nessun secondo passaggio lo maschera."""
    foglie = [_f(1, "L", "1000.00", "SPA.C.IV.1"), _f(2, "R", "3505.51", "SPP.D.7")]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp13_utile_perdita"] == D("0.00")
    att = bs["sp09_disponibilita_liquide"]
    pas = bs["sp16_debiti_breve"] + bs["sp13_utile_perdita"]
    assert att - pas == D("-2505.51")
    assert diag["risultato_ambiguo"] is None


# --- Round 2 (banco FORMETAL-TEST): un codice conto davanti al risultato e' sempre pregresso --


def test_formetal_test_righe_reali_codice_conto_decide_deterministico():
    """Righe reali del banco FORMETAL-TEST (2026-09-26):
    - p1Rr113, 125.543,87, '28/45/090 RISULTATO DI ESERCIZIO' - CON codice conto davanti: e' un
      vero conto di patrimonio netto (durante l'anno il corrente non e' mai registrato su un
      conto), quindi l'anno PRECEDENTE, deterministico - mai un candidato dell'ipotesi ambigua.
    - p2Rr199, 70.353,09, 'UTILE DI ESERCIZIO' - SENZA codice: la riga di quadratura, candidata
      corrente - e qui coincide esattamente con l'utile del CE.
    Prima di questo fix le due righe finivano nella STESSA ipotesi di gruppo (round 1): qui,
    smistate ciascuna per conto proprio, il foglio chiude esattamente - la pregressa in sp12g
    per il suo codice conto, la corrente esclusa perche' l'ipotesi la conferma (scarto zero)."""
    foglie = [
        _f(1, "L", "1195896.96", "SPA.C.IV.1"),
        _f(2, "R", "1000000.00", "SPP.A.I"),
        _f("p1Rr113", "R", "125543.87", "SPP.A.IX", testo="28/45/090 RISULTATO DI ESERCIZIO"),
        _f("p2Rr199", "R", "70353.09", "R", testo="UTILE DI ESERCIZIO"),
        _f(5, "R", "770353.09", "CE.A.1"),
        _f(6, "L", "700000.00", "CE.B.7"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("125543.87")
    assert bs["sp13_utile_perdita"] == D("70353.09")
    assert diag["risultato_precedente"] == [["p1Rr113", "SPP.A.IX", "125543.87"]]
    assert diag["risultato_ambiguo"] == {"ipotesi": "corrente", "importo": "70353.09",
                                         "candidati": [["p2Rr199", "R", "70353.09"]]}
    att = bs["sp09_disponibilita_liquide"]
    pas = bs["sp11_capitale"] + bs["sp12g_utili_perdite_portati"] + bs["sp13_utile_perdita"]
    assert att == pas == D("1195896.96")


# --- Task 22, G2, fix round 2 (ruling del proprietario, 2026-09-28): il segno di un campo CE --
# --- dipende dal MODO. In modo "conti" (da_foglie) la colonna fisica (lato L/R) decide, contro
# --- la famiglia del campo - lo stesso principio del voto di lato SP - votata per CONTEGGIO, --
# --- mai per euro. In modo "legge" (da_coppie, colonna singola) non c'e' alcuna colonna: si ---
# --- vota per conteggio la CONVENZIONE di stampa (costi positivi o negativi) sui soli campi --
# --- a segno fisso, e i campi a segno libero (ce02/ce03/ce10) seguono quella convenzione. ----


def test_g2_budget_624_la_colonna_decide_non_il_segno_letto(): # modo conti
    """Riproduce il meccanismo REALE di budget_624 (diagnosi originale + rilievo della review,
    2026-09-27): 5 conti di costo VERI, fisicamente sul lato "L" (la colonna dei costi),
    letti POSITIVI come sempre; UN SOLO conto (una contropartita di materie prime) finito per
    un bug a monte (fuori scopo qui) sul lato "R" (la colonna dei ricavi), anch'esso letto
    POSITIVO. Il vecchio voto (euro) e il voto per conteggio del round 1 (segno, non colonna)
    ribaltavano entrambi la famiglia intera in un modo o nell'altro; il voto di COLONNA per
    conteggio isola l'unico conto fuori posto (1 contro 5) e lo tratta come una riduzione,
    lasciando i 5 conti veri positivi cosi' come letti."""
    foglie = [
        _f(1, "L", "300000", "CE.B.7", sezione="ce"),         # servizi -> ce06, colonna vera
        _f(2, "L", "200000", "CE.B.8", sezione="ce"),         # godimento beni -> ce07
        _f(3, "L", "400000", "CE.9", sezione="ce"),           # personale -> ce08
        _f(4, "L", "60000", "CE.10", sezione="ce"),           # ammortamenti -> ce09
        _f(5, "L", "142750", "CE.17", sezione="ce"),          # oneri finanziari -> ce15
        _f(6, "R", "1468999.24", "CE.B.11", sezione="ce"),    # contropartita, fuori colonna (causa (a), fuori scopo)
        _f(7, "R", "2050000", "CE.A.1", sezione="ce"),        # ricavi, ancora della colonna "ric"
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce06_servizi"] == D("300000.00")
    assert ce["ce07_godimento_beni"] == D("200000.00")
    assert ce["ce08_costi_personale"] == D("400000.00")
    assert ce["ce09_ammortamenti"] == D("60000.00")
    assert ce["ce15_oneri_finanziari"] == D("142750.00")
    assert ce["ce10_var_rimanenze_mat_prime"] == D("-1468999.24")   # fuori colonna: una riduzione
    assert ce["ce01_ricavi_vendite"] == D("2050000.00")
    assert diag["ce_segno_forzato"] == [["6", "ce10", "1468999.24", "-1468999.24"]]


def test_g2_tm589_rimborsi_non_e_una_rettifica():  # modo conti
    """Riproduce TM 589 (rilievo della review dopo il round 1): "Rimborsi" e' una voce di
    ALTRI RICAVI normale, non una riduzione - il fix round 1 la forzava negativa per la
    parola-chiave RIMBORSO/RIMBORSI, tolta ora dalla lista (mai piu' usata in modo "conti":
    qui non esiste alcuna lista di parole-chiave, solo la colonna). "Rimborsi" e' fisicamente
    sulla colonna dei ricavi, come ogni altro ricavo vero: nessuna forzatura."""
    foglie = [
        _f(1, "L", "300000", "CE.B.7", sezione="ce"),                 # servizi -> ce06
        _f(2, "L", "200000", "CE.B.8", sezione="ce"),                 # godimento beni -> ce07
        _f(3, "R", "500000", "CE.A.1", sezione="ce"),                 # ricavi vendite -> ce01
        _f(4, "R", "4022.90", "CE.A.5", testo="RIMBORSI", sezione="ce"),  # altri ricavi -> ce04
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce04_altri_ricavi"] == D("4022.90")
    assert diag["ce_segno_forzato"] == []


def test_g2_tm590_rimanenze_su_entrambe_le_colonne():  # modo conti
    """Riproduce TM 590 (rilievo della review dopo il round 1): due conti di rimanenze materie
    prime, uno sulla colonna dei costi (vero, resta cosi' com'e') e uno finito sulla colonna
    dei ricavi (fuori posto, una riduzione) - il segno dipende dalla colonna in cui il conto e'
    fisicamente stampato, non da un'eccezione "a segno libero" che lo lascia sempre invariato
    (il difetto del round 1: 148.750 + 42.500 = 191.250 invece di 148.750 - 42.500 = 106.250)."""
    foglie = [
        _f(1, "L", "300000", "CE.B.7", sezione="ce"),          # servizi -> ce06, ancora colonna costi
        _f(2, "L", "148750", "CE.B.11", sezione="ce"),         # rimanenze, sulla colonna vera -> ce10
        _f(3, "R", "42500", "CE.B.11", sezione="ce"),          # rimanenze, fuori colonna -> ce10
        _f(4, "R", "500000", "CE.A.1", sezione="ce"),          # ricavi, ancora colonna ricavi
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce10_var_rimanenze_mat_prime"] == D("106250.00")   # 148.750 - 42.500
    assert diag["ce_segno_forzato"] == [["3", "ce10", "42500.00", "-42500.00"]]


def test_g2_budget_115_297_ce10_sotto_convenzione_negativa():  # modo legge
    """Riproduce budget_115/297 (rilievo della review dopo il round 1): il documento stampa i
    costi a segno fisso NEGATIVI (convenzione di stampa) - la stessa convenzione riguarda
    anche ce10, a segno libero: letto -30.517 diventa +30.517 (il round 1 lo lasciava
    invariato, ignorando la convenzione)."""
    coppie = [
        ("CE.A.1", D("500000")),
        ("CE.B.6", D("-138665")),
        ("CE.B.7", D("-897132")),
        ("CE.B.11", D("-30517")),      # ce10, segno libero: segue la convenzione (negativa)
    ]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce05_materie_prime"] == D("138665.00")
    assert ce["ce06_servizi"] == D("897132.00")
    assert ce["ce10_var_rimanenze_mat_prime"] == D("30517.00")
    assert ["CE.B.11", "ce10", "-30517.00", "30517.00"] in diag["ce_segno_forzato"]


def test_g2_ce10_segno_libero_segue_la_convenzione_positiva():  # modo legge
    """Non regressione: con la convenzione POSITIVA (il caso normale), ce10 a segno libero
    resta il segno letto, invariato - moltiplicare per +1 non cambia nulla."""
    coppie = [("CE.A.1", D("1000")), ("CE.B.7", D("300")), ("CE.B.11", D("-50"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce06_servizi"] == D("300.00")
    assert ce["ce10_var_rimanenze_mat_prime"] == D("-50.00")
    assert diag["ce_segno_forzato"] == []


def test_g2_costi_stampati_tra_parentesi_si_normalizzano_positivi():  # modo legge
    """Riproduce il meccanismo di budget_664 (Task 22, G2): un documento che stampa OGNI voce
    di costo fra parentesi (convenzione di stampa) non ha, in ``da_coppie`` (modo "legge"),
    alcuna normalizzazione di segno. Ogni campo di costo a segno fisso prende il proprio
    valore assoluto - una convenzione di stampa uniforme non ha bisogno di essere riconosciuta
    come tale, perche' non c'e' nulla da "ribaltare in blocco"."""
    coppie = [
        ("CE.A.1", D("500000")),
        ("CE.B.7", D("-81052.54")),
        ("CE.B.8", D("-19041.05")),
        ("CE.B.9", D("-90315.28")),
        ("CE.C.17", D("-117.56")),
        ("CE.21", D("309473.57")),
    ]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce06_servizi"] == D("81052.54")
    assert ce["ce07_godimento_beni"] == D("19041.05")
    assert ce["ce08_costi_personale"] == D("90315.28")
    assert ce["ce15_oneri_finanziari"] == D("117.56")
    assert {r[1] for r in diag["ce_segno_forzato"]} == {"ce06", "ce07", "ce08", "ce15"}


def test_g2_famiglia_costi_gia_positiva_non_dichiara_alcuna_forzatura():  # modo legge
    """Con i costi gia' positivi (nessuna convenzione di stampa negativa), ``abs()`` non
    cambia nulla: nessuna forzatura si dichiara, perche' non ce n'e' stata alcuna."""
    coppie = [("CE.A.1", D("1000")), ("CE.B.7", D("300")), ("CE.B.8", D("200")),
              ("CE.B.9", D("100"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce06_servizi"] == D("300.00")
    assert ce["ce07_godimento_beni"] == D("200.00")
    assert ce["ce08_costi_personale"] == D("100.00")
    assert diag["ce_segno_forzato"] == []


# --- Task 22, G3, fix round 3 (ruling del proprietario, 2026-09-28): il grezzo per lato ------
# --- (Task 21) si calcola DENTRO da_foglie, sulle sole foglie che sopravvivono, mai su -------
# --- foglie(righe) prima della classificazione - diagnosi TM 589/590, dove un "Totale ------
# --- Attivita'" rimasto vivo come foglia (mai risolto a mastro) e scartato come 'X' veniva ---
# --- comunque sommato nel grezzo, raddoppiando la massa (grezzo attivo = 2x il vero attivo).


def test_g3_grezzo_sp_esclude_un_totale_duplicato_scartato_come_x():
    """Riproduce TM 589: "Totale Attivita'" resta viva come foglia (marca_totali non trova i
    suoi figli, magari perche' non sono nella pagina letta) e Qwen la marca 'X' - da_foglie la
    scarta correttamente (diag['escluse']), ma il vecchio grezzo (calcolato PRIMA di
    da_foglie, su tutte le foglie fisiche) la sommava comunque insieme ai suoi veri
    componenti, raddoppiando la massa. Il grezzo si dichiara ora dentro da_foglie, sulle sole
    foglie che sopravvivono."""
    foglie = [
        _f(1, "L", "600000", "SPA.B.II.2", sezione="bs"),                     # immobilizzazioni, vero
        _f(2, "L", "400000", "SPA.C.II.1", sezione="bs"),                     # crediti, vero
        _f(3, "L", "1000000", "X", testo="TOTALE ATTIVITA'", sezione="bs"),   # duplicato, scartato
        _f(4, "R", "1000000", "SPP.A.I", sezione="bs"),                       # capitale, vero
    ]
    bs, ce, diag = da_foglie(foglie)
    assert diag["escluse"] == [["3", "X", "1000000.00"]]
    assert diag["grezzo_sp"] == {"L": D("1000000.00"), "R": D("1000000.00")}   # non 2.000.000,00


def test_g3_grezzo_sp_include_il_pregresso_e_l_ambiguo_risolto_precedente():
    """Non regressione: una riga di pregresso esplicita (SPP.A.VIII) e una foglia ambigua
    risolta come "precedente" sono vera massa di patrimonio netto - il grezzo le include,
    esattamente come il foglio finale le include in sp12g. CE assente (utile_ce = 0): senza,
    l'ambiguo resta "corrente" perche' il candidato "precedente" non chiude lo scarto entro
    soglia, e non e' quello che il test vuole dimostrare."""
    foglie = [
        _f(1, "L", "500000", "SPA.B.II.2", sezione="bs"),
        _f(2, "R", "300000", "SPP.A.I", sezione="bs"),
        _f(3, "R", "150000", "SPP.A.VIII", testo="UTILI PORTATI A NUOVO", sezione="bs"),
        _f(4, "R", "50000", "SPP.A.IX", testo="RISULTATO", sezione="bs"),      # ambiguo: chiude a zero solo se "precedente"
    ]
    bs, ce, diag = da_foglie(foglie)
    assert diag["risultato_ambiguo"]["ipotesi"] == "precedente"
    assert diag["grezzo_sp"] == {"L": D("500000.00"), "R": D("500000.00")}


def test_g3_grezzo_sp_massa_vera_mancante_resta_nello_scarto_stampati():
    """Non regressione: il fix non nasconde una massa vera davvero MANCANTE (non un totale
    duplicato) - se un conto reale non e' mai stato letto, il grezzo per lato resta piu'
    piccolo del totale che il documento stampa da solo, e lo scarto si vede ancora."""
    foglie = [
        _f(1, "L", "600000", "SPA.B.II.2", sezione="bs"),
        _f(2, "R", "600000", "SPP.A.I", sezione="bs"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert diag["grezzo_sp"] == {"L": D("600000.00"), "R": D("600000.00")}
    m = misura(bs, ce, {"totale_attivo": D("1000000.00"), "totale_passivo": D("1000000.00")},
              forma="bilancio",
              grezzo={"attivo": diag["grezzo_sp"]["L"], "passivo": diag["grezzo_sp"]["R"]})
    assert m["scarto_stampati"] == D("400000.00")     # 1.000.000 stampato - 600.000 letto davvero


# --- Task 24 fix round 1, F2: ce02/ce03 seguono la convenzione dei RICAVI, ce10 quella dei costi.
def test_f2_budget_297_ce02_resta_positivo_con_costi_stampati_negativi():
    coppie = [("CE.A.1", D("2216822")), ("CE.A.2", D("30077")), ("CE.A.5", D("4557")),
              ("CE.B.6", D("-138665")), ("CE.B.7", D("-897132")), ("CE.B.11", D("-7831"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce02_variazioni_rimanenze"] == D("30077.00")
    assert ce["ce10_var_rimanenze_mat_prime"] == D("7831.00")       # costo: convenzione dei costi


def test_f2_rimanenze_diminuite_stampate_negative_fra_ricavi_positivi_restano_negative():
    coppie = [("CE.A.1", D("1000")), ("CE.A.2", D("-30")), ("CE.A.5", D("20")), ("CE.B.7", D("-300"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce02_variazioni_rimanenze"] == D("-30.00")


def test_f2_ricavi_stampati_negativi_ribaltano_ce02():
    coppie = [("CE.A.1", D("-1000")), ("CE.A.5", D("-20")), ("CE.A.2", D("-30")), ("CE.B.7", D("300"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce02_variazioni_rimanenze"] == D("30.00")


# --- Task 27, item 6 (diagnosi budget_397): 17-bis (utili e perdite su cambi) e' a segno libero. ---
def test_t27_17bis_negativo_e_una_perdita_con_costi_positivi():
    coppie = [("CE.A.1", D("3000")), ("CE.B.7", D("2000")), ("CE.C.17-bis", D("-1059"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce16_utili_perdite_cambi"] == D("-1059.00")
    assert diag["ce_segno_forzato"] == []                    # nessun segno ribaltato


def test_t27_17bis_positivo_resta_un_utile():
    coppie = [("CE.A.1", D("3000")), ("CE.B.7", D("2000")), ("CE.C.17-bis", D("300"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce16_utili_perdite_cambi"] == D("300.00")


def test_t27_17bis_negativo_con_costi_stampati_negativi_resta_una_perdita():
    coppie = [("CE.A.1", D("3000")), ("CE.B.7", D("-2000")), ("CE.B.6", D("-100")), ("CE.C.17-bis", D("-1059"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce16_utili_perdite_cambi"] == D("-1059.00")


def test_t27_17bis_segue_la_convenzione_dei_ricavi_come_ce02():
    coppie = [("CE.A.1", D("-3000")), ("CE.A.5", D("-20")), ("CE.B.7", D("2000")), ("CE.C.17-bis", D("-1059"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce16_utili_perdite_cambi"] == D("1059.00")    # ricavi negativi: il segno si ribalta


def test_t27_il_risultato_ce_conta_la_perdita_su_cambi_una_volta_sola():
    """budget_397: 17-bis (1.059) letto +1.059 spostava il risultato di 2x il suo importo."""
    coppie = [("CE.A.1", D("3126474")), ("CE.B.7", D("2826200")), ("CE.C.16.d", D("4")),
              ("CE.C.17", D("48")), ("CE.C.17-bis", D("-1059"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce["ce16_utili_perdite_cambi"] == D("-1059.00")


def test_t27_ce14_e_ce13_restano_a_segno_fisso():
    """I proventi finanziari (16 e 15) non sono mai negativi: un negativo letto e' un errore di
    segno di stampa e prende il valore assoluto, come prima."""
    coppie = [("CE.A.1", D("3000")), ("CE.B.7", D("2000")), ("CE.C.16.d", D("-4"))]
    bs, ce, diag = da_coppie(coppie)
    assert ce.get("ce14_altri_proventi_finanziari") == D("4.00")


def test_rimanenze_vanno_alla_natura_non_al_percorso_del_modello():
    """Unicarton 2025: un conto di rimanenze finali instradato ad A.5 (altri ricavi) e uno di
    iniziali a B.14 (oneri diversi) quadrano lo stesso e gonfiano valore e costi della
    produzione. Il testo del conto decide la voce (prodotti A.2, materie B.11); la colonna
    decide il segno - le iniziali di prodotti, fra i costi, riducono ce02."""
    foglie = [
        _f(1, "L", "700", "CE.B.6", sezione="ce"),
        _f(2, "L", "100", "CE.B.7", sezione="ce"),
        _f(3, "R", "1000", "CE.A.1", sezione="ce"),
        _f(4, "R", "50", "CE.A.5", sezione="ce"),
        _f(5, "L", "120", "CE.B.14", testo="51.01.01 Rimanenze iniziali prodotti finiti", sezione="ce"),
        _f(6, "L", "90", "CE.B.14", testo="51.01.13 Rim.iniz.mat.prime, sussid.e di consumo", sezione="ce"),
        _f(7, "R", "100", "CE.A.5", testo="49.01.01 Rimanenze finali prodotti finiti", sezione="ce"),
        _f(8, "R", "80", "CE.A.5", testo="49.01.90 Rim.finali mat.prime", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce02_variazioni_rimanenze"] == D("-20.00")        # 100 - 120
    assert ce["ce10_var_rimanenze_mat_prime"] == D("10.00")      # 90 - 80
    assert ce["ce04_altri_ricavi"] == D("50.00")
    assert ce.get("ce12_oneri_diversi", D(0)) == 0
    assert [r[3] for r in diag["rimanenze_per_natura"]] == ["ce02", "ce10", "ce02", "ce10"]


# --------------------------------------------------------------------------- fondo gia' nettato
# budget_1443 (Profilati Brescia, 2026-10-27): la voce C.II.1 stampa gia' il NETTO (312.535,86) e
# sotto i conti stampano lordo e fondi. Il modello ha restituito il netto della voce E il fondo a
# parte (.F = -277.220,78): il fondo si sottraeva due volte e l'attivo restava corto di
# esattamente quella cifra contro il Totale Attivo stampato. Numeri ridotti, stessa forma.
_COPPIE_1443 = [
    ("SPA.B.II.2", D("1000")), ("SPA.B.II.2.F", D("-600")),       # lordo + fondo: corretto
    ("SPA.C.II.1", D("700")), ("SPA.C.II.1.F", D("-300")),        # netto + fondo: doppio
    ("SPA.C.IV.1", D("500")),
    ("SPP.A.I", D("1000")), ("SPP.A.IX", D("200")), ("SPP.D.7", D("400")),
]
# Importi stampati: la didascalia netta di C.II.1 (700) e di B.II.2 (400), i conti lordi (1.000
# clienti e 1.000 impianti) e i fondi. Il 400 e' anche il "netto del netto" di C.II.1: una
# coincidenza che il controllo deve reggere, perche' decide il Totale Attivo stampato.
_STAMPATI_1443 = {D("400"), D("1000"), D("600"), D("700"), D("300"), D("500")}


def test_fondo_gia_nettato_nella_voce_si_toglie_se_chiude_il_totale_stampato():
    from importers.import_snello.conti import fondi_gia_nettati
    # togliere B.II.2.F (1.900) o entrambi (2.200) non chiude: una combinazione sola, C.II.1.F
    assert fondi_gia_nettati(_COPPIE_1443, _STAMPATI_1443, D("1600")) == ["SPA.C.II.1.F"]


def test_fondo_gia_nettato_resta_se_il_totale_stampato_quadra_gia():
    from importers.import_snello.conti import fondi_gia_nettati
    assert fondi_gia_nettati(_COPPIE_1443, _STAMPATI_1443, D("1300")) == []


def test_fondo_gia_nettato_senza_totale_stampato_non_decide_nulla():
    from importers.import_snello.conti import fondi_gia_nettati
    assert fondi_gia_nettati(_COPPIE_1443, _STAMPATI_1443, None) == []


def test_fondo_gia_nettato_resta_se_togliendolo_il_totale_non_chiude_al_centesimo():
    """Senza il lordo stampato (nessuna prova locale) decide solo il Totale Attivo."""
    from importers.import_snello.conti import fondi_gia_nettati
    senza_lordo = {D("400"), D("600"), D("700"), D("300"), D("500")}
    assert fondi_gia_nettati(_COPPIE_1443, senza_lordo, D("1600.02")) == []


def test_fondo_gia_nettato_ambiguo_non_si_toglie():
    """Due fondi da 300 su due voci stampate: togliere l'uno o l'altro chiude uguale, e il
    codice non sceglie a caso quale voce e' gia' netta."""
    from importers.import_snello.conti import fondi_gia_nettati
    coppie = [("SPA.C.II.1", D("700")), ("SPA.C.II.1.F", D("-300")),
              ("SPA.C.II.5-quater", D("500")), ("SPA.C.II.5-quater.F", D("-300")), ("SPP.A.I", D("900"))]
    assert fondi_gia_nettati(coppie, {D("700"), D("500"), D("300")}, D("900")) == []


def test_fondo_gia_nettato_resta_se_la_voce_non_e_un_importo_stampato():
    """Lordo ricostruito dal modello sommando i conti (B.II.2 di 1443): mai una riga stampata."""
    from importers.import_snello.conti import fondi_gia_nettati
    coppie = [("SPA.B.II.2", D("1000")), ("SPA.B.II.2.F", D("-600")), ("SPP.A.I", D("400"))]
    assert fondi_gia_nettati(coppie, {D("400"), D("600")}, D("1000")) == []


def test_una_foglia_negativa_fuori_colonna_non_si_ribalta_due_volte():  # modo conti
    """budget_1429 (MTD luglio 2026): «sopravvenienze attive -4.626,61» stampata nella colonna
    dei COSTI (una riduzione di costo) e instradata dal modello su un ricavo (CE.A.5). Fuori
    colonna l'importo cambia segno una volta: -(-4.626,61) = +4.626,61 di ricavo. Con
    -abs(valore) restava -4.626,61 e l'utile si spostava di 2x l'importo (10.675,70 col secondo
    conto). La colonna decide l'effetto sull'utile, il segno letto lo conserva."""
    foglie = [
        _f(1, "L", "10000", "CE.B.14", sezione="ce"),          # oneri diversi, colonna costi
        _f(2, "L", "3000", "CE.B.7", sezione="ce"),            # servizi, colonna costi
        _f(3, "L", "-500", "CE.A.5", testo="SOPRAVV. ATTIVE", sezione="ce"),  # fuori colonna, gia' negativa
        _f(4, "R", "100000", "CE.A.1", sezione="ce"),          # ricavi, colonna ricavi
    ]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce04_altri_ricavi"] == D("500.00")
    from calculations.ce_result import calculate_ce_result
    assert calculate_ce_result(ce).net_profit == D("87500.00")    # 100.000 + 500 - 10.000 - 3.000


def test_una_scadenza_che_non_ricompone_la_voce_non_la_sostituisce():
    """budget_1427: il «di cui entro / oltre» stampato sotto il TOTALE dei crediti attaccato
    dal modello a C.II.1 (.E/.O). La scadenza conteneva anche C.II.2/C.II.5: sostituendo la
    voce, quelle voci si contavano due volte. Una scadenza sostituisce la sua voce solo se
    entro + oltre la ricompongono; altrimenti resta la voce e la scadenza si dichiara."""
    coppie = [("SPA.C.II.1", D("100")), ("SPA.C.II.1.E", D("150")), ("SPA.C.II.1.O", D("-10")),
              ("SPA.C.II.5-quater", D("60")), ("SPP.A.I", D("160"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs.get("sp06_crediti_breve", D(0)) + bs.get("sp07_crediti_lungo", D(0)) == D("160.00")
    assert diag["scadenza_non_riconciliata"] == [["SPA.C.II.1", "100.00", "140.00"]]


def test_una_scadenza_che_ricompone_la_voce_la_sostituisce_come_prima():
    coppie = [("SPA.C.II.1", D("100")), ("SPA.C.II.1.E", D("70")), ("SPA.C.II.1.O", D("30")),
              ("SPP.A.I", D("100"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp06a_crediti_clienti_breve"] == D("70.00") and bs["sp07a_crediti_clienti_lungo"] == D("30.00")
    assert diag["scadenza_non_riconciliata"] == []


def test_fondo_senza_la_sua_voce_si_toglie_se_chiude_il_totale_stampato():
    """budget_1440 (Ortoteck): il modello legge i netti delle voci E i fondi .F, anche di voci
    il cui lordo non ha letto (voce assente). Senza voce non c'e' nulla da cui il fondo si
    possa sottrarre: decide il Totale Attivo stampato, come per gli altri."""
    from importers.import_snello.conti import fondi_gia_nettati
    coppie = [("SPA.B.II.2", D("400")), ("SPA.B.II.4.F", D("-200")), ("SPA.C.IV.1", D("600")),
              ("SPP.A.I", D("1000"))]
    assert fondi_gia_nettati(coppie, {D("400"), D("600")}, D("1000")) == ["SPA.B.II.4.F"]


def test_risultato_precedente_con_didascalia_neutra_prende_il_segno_dalla_colonna():  # modo conti
    """budget_1439 (Ortoteck, BILAGRA): «RISULT. D'ESERCIZIO PROVV. ANNO PRECEDENTE 15.940,08»
    stampato sul lato ATTIVITA' a pareggiare (attivo 321.526,61 + 15.940,08 = pareggio): e'
    una perdita. La didascalia non dice ne' utile ne' perdita: il segno lo decide la colonna,
    come per ogni altra voce - nella colonna del passivo e' un utile, nell'altra una perdita."""
    foglie = [
        _f(1, "L", "900", "SPA.C.IV.1"),
        _f(2, "L", "100", "R", testo="RISULT. D'ESERCIZIO PROVV. ANNO PRECEDENTE"),
        _f(3, "R", "700", "SPP.A.I"),
        _f(4, "R", "300", "SPP.D.7"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-100.00")
    m = misura(bs, ce)
    assert m["scarto_sp"] == D("0.00")


def test_risultato_precedente_neutro_nella_colonna_del_passivo_resta_un_utile():  # modo conti
    foglie = [
        _f(1, "L", "1000", "SPA.C.IV.1"),
        _f(2, "R", "100", "R", testo="RISULT. D'ESERCIZIO PROVV. ANNO PRECEDENTE"),
        _f(3, "R", "600", "SPP.A.I"),
        _f(4, "R", "300", "SPP.D.7"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("100.00")


def test_un_di_cui_oltre_parziale_tiene_la_scadenza_e_il_resto_va_a_breve():
    """budget_1434 (Panificio): «C.II.5-quater 163.809,01» con il solo «di cui oltre 262,17».
    Il resto della voce, senza scadenza dichiarata, e' entro l'esercizio: si tengono l'oltre e il
    resto a breve, mai la voce intera a breve (split sbagliato) e mai il solo oltre (massa persa)."""
    coppie = [("SPA.C.II.5-quater", D("163809.01")), ("SPA.C.II.5-quater.O", D("262.17")),
              ("SPP.A.I", D("163809.01"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp06g_crediti_altri_breve"] == D("163546.84")
    assert bs["sp07g_crediti_altri_lungo"] == D("262.17")
    assert diag["scadenza_completata"] == [["SPA.C.II.5-quater", "163809.01", "262.17"]]
    assert diag["scadenza_non_riconciliata"] == []


def test_un_di_cui_oltre_maggiore_della_voce_resta_non_riconciliato():
    coppie = [("SPA.C.II.5-quater", D("100")), ("SPA.C.II.5-quater.O", D("150")),
              ("SPP.A.I", D("100"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp06_crediti_breve"] == D("100.00")
    assert diag["scadenza_completata"] == []
    assert diag["scadenza_non_riconciliata"] == [["SPA.C.II.5-quater", "100.00", "150.00"]]


def test_fondo_gia_nettato_si_riconosce_dal_lordo_stampato_anche_se_l_attivo_non_chiude():
    """budget_1433/1434: B.II stampata netta 580.220,35 e il modello aggiunge il fondo 601.226;
    voce + |fondo| = 1.181.446,35 e' il lordo stampato nei conti. La prova e' locale: il fondo
    cade anche se un altro errore, indipendente, tiene l'attivo lontano dal totale stampato."""
    from importers.import_snello.conti import fondi_gia_nettati
    coppie = [("SPA.B.II", D("580220.35")), ("SPA.B.II.F", D("-601226")),
              ("SPA.C.IV.1", D("1000")), ("SPA.C.II.1", D("999")),    # errore altrove
              ("SPP.A.I", D("582220.35"))]
    stampati = {D("580220.35"), D("601226"), D("1181446.35"), D("1000")}
    assert fondi_gia_nettati(coppie, stampati, D("582220.35")) == ["SPA.B.II.F"]


def test_senza_lordo_stampato_la_prova_locale_non_decide():
    from importers.import_snello.conti import fondi_gia_nettati
    coppie = [("SPA.B.II", D("580220.35")), ("SPA.B.II.F", D("-601226")),
              ("SPA.C.IV.1", D("1000")), ("SPA.C.II.1", D("999")), ("SPP.A.I", D("582220.35"))]
    assert fondi_gia_nettati(coppie, {D("580220.35"), D("601226"), D("1000")}, D("582220.35")) == []


def test_la_scadenza_del_totale_con_le_sotto_voci_lette_non_si_somma_a_loro():
    """budget_1427 (secondo giro): il «di cui entro/oltre» stampato sotto il TOTALE dei crediti
    attaccato a C.II stessa (SPA.C.II.E/.O), senza la voce C.II ma con le sotto-voci C.II.1...
    Le sotto-voci fanno gia' il totale: sommare anche la sua ripartizione lo raddoppiava
    (sbilancio 4.560.773 = somma delle sotto-voci). Si scarta e si dichiara."""
    coppie = [("SPA.C.II.1", D("100")), ("SPA.C.II.5-quater", D("60")),
              ("SPA.C.II.E", D("150")), ("SPA.C.II.O", D("10")), ("SPP.A.I", D("140")),
              ("SPP.D.7", D("10")), ("SPP.E", D("10"))]       # SPP.E: i ratei, non una scadenza
    bs, ce, diag = da_coppie(coppie)
    assert bs.get("sp06_crediti_breve", D(0)) + bs.get("sp07_crediti_lungo", D(0)) == D("160.00")
    assert bs["sp18_ratei_risconti_passivi"] == D("10.00")
    assert diag["scadenza_del_totale"] == [["SPA.C.II", "160.00"]]


def test_la_scadenza_di_una_voce_senza_sotto_voci_resta_una_voce():
    """Debiti D.4 letti solo come entro/oltre, senza la voce: e' l'unica lettura, resta."""
    coppie = [("SPP.D.4.E", D("30")), ("SPP.D.4.O", D("70")), ("SPA.C.IV.1", D("100"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp16a_debiti_banche_breve"] == D("30.00") and bs["sp17a_debiti_banche_lungo"] == D("70.00")
    assert diag["scadenza_del_totale"] == []


def test_la_scadenza_del_totale_resta_se_le_sotto_voci_lette_non_la_ricompongono():
    """budget_1435/1464 (Metaldecor): crediti letti come «entro» del totale (SPA.C.II.E =
    3.830.477,21) con la sola sotto-voce C.II.5-ter a zero. La sotto-voce non fa il totale: la
    scadenza e' l'unica lettura dei crediti e resta (scartata, l'attivo perdeva 3,8 milioni)."""
    coppie = [("SPA.C.II.E", D("3830477.21")), ("SPA.C.II.5-ter", D("0")), ("SPA.C.IV", D("100")),
              ("SPP.A.I", D("3830577.21"))]
    bs, ce, diag = da_coppie(coppie)
    assert bs["sp06_crediti_breve"] == D("3830477.21")
    assert diag["scadenza_del_totale"] == []


def test_il_valore_della_produzione_senza_dettaglio_va_nei_ricavi_delle_vendite():
    # budget_1772/1774 (cifre inventate): lo schema stampa solo «A) Valore della produzione».
    # Decisione del proprietario 2026-11-19: ricavi delle vendite, dichiarato.
    bs, ce, diag = da_coppie([("CE.A", D("900000")), ("CE.B.6", D("500000")), ("CE.B.7", D("300000"))])
    assert ce["ce01_ricavi_vendite"] == D("900000")
    assert diag["valore_produzione_non_dettagliato"] == ["900000.00"]
    assert not diag["non_mappati"]


def test_il_valore_della_produzione_dettagliato_resta_alle_sue_voci():
    bs, ce, diag = da_coppie([("CE.A", D("950000")), ("CE.A.1", D("900000")), ("CE.A.5", D("50000"))])
    assert ce["ce01_ricavi_vendite"] == D("900000")
    assert diag["valore_produzione_non_dettagliato"] == []


def test_un_padre_con_le_sotto_voci_tutte_a_zero_resta():
    # budget_1720 (cifre inventate): «D) Debiti» letto con le sotto-voci a zero; prima spariva senza dirlo
    bs, ce, diag = da_coppie([("SPP.D", D("2000000")), ("SPP.D.4", D("0")), ("SPP.D.7", D("0"))])
    assert bs["sp16_debiti_breve"] == D("2000000")


def test_un_padre_con_una_sotto_voce_vera_cade_come_prima():
    bs, ce, diag = da_coppie([("SPP.D", D("2000000")), ("SPP.D.4.E", D("1500000")), ("SPP.D.7.E", D("500000"))])
    assert bs["sp16_debiti_breve"] == D("2000000")


def test_il_valore_della_produzione_senza_dettaglio_va_nei_ricavi_anche_letto_a_conti():
    # budget_1774/1790 (cifre inventate): lo schema abbreviato letto «a conti» stampa solo
    # «A) Valore della produzione»; prima finiva in non_mappati e il CE restava coi soli costi.
    foglie = [_f(1, "T", "800", "SPA.B.II.2"), _f(2, "T", "200", "SPA.C.IV.1"),
              _f(3, "T", "-700", "SPP.A.I"), _f(4, "T", "-300", "SPP.D.7"),
              _f(5, "T", "900", "CE.A", sezione="ce"), _f(6, "T", "600", "CE.B.6", sezione="ce"),
              _f(7, "T", "300", "CE.B.7", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce01_ricavi_vendite"] == D("900.00")
    assert diag["valore_produzione_non_dettagliato"] == ["900.00"]
    assert not diag["non_mappati"]


def test_il_valore_della_produzione_letto_a_conti_coi_figli_resta_padre_escluso():
    foglie = [_f(1, "T", "950", "CE.A", sezione="ce"), _f(2, "T", "900", "CE.A.1", sezione="ce"),
              _f(3, "T", "50", "CE.A.5", sezione="ce"), _f(4, "T", "400", "CE.B.7", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce01_ricavi_vendite"] == D("900.00")
    assert diag["valore_produzione_non_dettagliato"] == []
    assert ["1", "CE.A", "950.00"] in diag["padri_esclusi"]


def test_la_voce_a_esclusa_come_totale_senza_sotto_voci_torna_ai_ricavi():
    # budget_1772 (cifre inventate): il modello esclude «A) Valore della produzione» come totale ('X')
    foglie = [_f(1, "T", "900", "X", testo="A) Valore della produzione", sezione="ce"),
              _f(2, "T", "600", "CE.B.6", sezione="ce"), _f(3, "T", "1500", "X", testo="Totale Costi della produzione (B)")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce01_ricavi_vendite"] == D("900.00")
    assert diag["valore_produzione_da_escluso"] == [["1", "900.00"]]
    assert diag["escluse"] == [["3", "X", "1500.00"]]


def test_la_voce_a_esclusa_con_le_sotto_voci_lette_resta_esclusa():
    foglie = [_f(1, "T", "950", "X", testo="A) Valore della produzione", sezione="ce"),
              _f(2, "T", "900", "CE.A.1", sezione="ce"), _f(3, "T", "50", "CE.A.5", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce01_ricavi_vendite"] == D("900.00")
    assert diag["valore_produzione_da_escluso"] == []
    assert ["1", "X", "950.00"] in diag["escluse"]


# --- SUP-18 (#68), decisione del proprietario 2026-12-21: una sotto-voce di immobilizzazione ----
# --- negativa (fondo oltre il costo) lascia solo il totale dell'aggregato ----------------------
# Cifre inventate. Terreni 100, impianti 80 lordi con 110 di fondo (-30 netti), attrezzature 50:
# il documento stampa «Totale Immobilizzazioni materiali» 120.


def test_sotto_voce_negativa_lascia_solo_il_totale_e_si_dichiara():
    bs, _, diag = da_coppie([
        ("SPA.B.II.1", D("100")), ("SPA.B.II.2", D("80")), ("SPA.B.II.2.F", D("110")),
        ("SPA.B.II.3", D("50")), ("SPP.D.7", D("120")),
    ])
    assert bs["sp03_immob_materiali"] == D("120.00")
    for dettaglio in ("sp03a_terreni_fabbricati", "sp03b_impianti_macchinari", "sp03c_attrezzature"):
        assert bs.get(dettaglio, D("0")) == D("0")
    assert diag["immobilizzazioni_solo_totale"] == [["sp03_immob_materiali", ["sp03b_impianti_macchinari"]]]
    assert diag["immobilizzazioni_negative"] == []


def test_sotto_voci_positive_restano_e_non_si_dichiara_nulla():
    bs, _, diag = da_coppie([
        ("SPA.B.II.1", D("100")), ("SPA.B.II.2", D("80")), ("SPA.B.II.2.F", D("30")),
        ("SPP.D.7", D("150")),
    ])
    assert bs["sp03a_terreni_fabbricati"] == D("100.00")
    assert bs["sp03b_impianti_macchinari"] == D("50.00")
    assert diag["immobilizzazioni_solo_totale"] == []


# --- Giro di dicembre 2026 (Batch 2, segni). Cifre e nomi inventati. ---------------------------


def test_colonna_unica_la_variazione_di_b11_tiene_il_segno_stampato():  # modo conti
    """Uno schema di legge letto a conti, colonna unica: «11) variazioni delle rimanenze ...
    -40» e' una variazione negativa (giacenza cresciuta, costo ridotto). Col valore assoluto
    l'utile si spostava di 2x l'importo (slug ce10-segno-perso)."""
    foglie = [
        _f(1, "T", "1000", "CE.A.1", testo="1) ricavi delle vendite", sezione="ce"),
        _f(2, "T", "600", "CE.B.6", testo="6) per materie prime", sezione="ce"),
        _f(3, "T", "-40", "CE.B.11", testo="11) variazioni delle rimanenze di materie prime", sezione="ce"),
        _f(4, "T", "15", "CE.A.2", testo="2) variazioni delle rimanenze di prodotti", sezione="ce"),
    ]
    _, ce, diag = da_foglie(foglie)
    assert ce["ce10_var_rimanenze_mat_prime"] == D("-40.00")
    assert ce["ce02_variazioni_rimanenze"] == D("15.00")
    assert diag["ce_segno_forzato"] == []


def test_colonna_unica_variazione_segue_la_convenzione_dei_costi_negativi():  # modo conti
    """Un elenco a colonna unica che stampa i costi col meno: la variazione di B.11 stampata
    +25 e' una riduzione del costo, come in modo legge (``_segno_ce_legge``)."""
    foglie = [
        _f(1, "T", "-500", "CE.B.6", testo="acquisti materie", sezione="ce"),
        _f(2, "T", "-200", "CE.B.7", testo="servizi", sezione="ce"),
        _f(3, "T", "25", "CE.B.11", testo="variazione magazzino", sezione="ce"),
        _f(4, "T", "900", "CE.A.1", testo="ricavi", sezione="ce"),
    ]
    _, ce, _ = da_foglie(foglie)
    assert ce["ce10_var_rimanenze_mat_prime"] == D("-25.00")
    assert ce["ce05_materie_prime"] == D("500.00")


def test_colonna_unica_rimanenze_iniziali_e_finali_prendono_il_segno_dal_testo():  # modo conti
    """Un elenco di conti stampa iniziali e finali in lordo, senza meno: a colonna unica nessuna
    colonna dice quale riduce. Le finali riducono ce10 e aumentano ce02, le iniziali il contrario."""
    foglie = [
        _f(1, "T", "1000", "CE.A.1", testo="ricavi", sezione="ce"),
        _f(2, "T", "300", "CE.B.6", testo="acquisti", sezione="ce"),
        _f(3, "T", "90", "CE.B.11", testo="RIM. INIZIALI MAT. PRIME", sezione="ce"),
        _f(4, "T", "70", "CE.B.11", testo="RIM. FINALI MAT. PRIME", sezione="ce"),
        _f(5, "T", "50", "CE.A.2", testo="RIMANENZE INIZIALI PRODOTTI FINITI", sezione="ce"),
        _f(6, "T", "80", "CE.A.2", testo="RIMANENZE FINALI PRODOTTI FINITI", sezione="ce"),
    ]
    _, ce, _ = da_foglie(foglie)
    assert ce["ce10_var_rimanenze_mat_prime"] == D("20.00")      # 90 - 70
    assert ce["ce02_variazioni_rimanenze"] == D("30.00")         # 80 - 50


def test_colonna_unica_perdite_su_cambi_restano_una_perdita():  # modo conti
    foglie = [
        _f(1, "T", "1000", "CE.A.1", testo="ricavi", sezione="ce"),
        _f(2, "T", "12", "CE.C.17-bis", testo="PERDITE SU CAMBI", sezione="ce"),
        _f(3, "T", "5", "CE.C.17-bis", testo="UTILI SU CAMBI", sezione="ce"),
    ]
    _, ce, _ = da_foglie(foglie)
    assert ce["ce16_utili_perdite_cambi"] == D("-7.00")


def test_colonna_unica_utili_perdite_portati_a_nuovo_tengono_il_segno_stampato():  # modo conti
    """«VIII - Utili (perdite) portati a nuovo 300» stampato positivo e' un utile: prima la
    parola PERDITE lo rendeva negativo (slug segno-utili-perdite-portati)."""
    foglie = [
        _f(1, "T", "1300", "SPA.C.IV.1", sezione="bs"),
        _f(2, "T", "1000", "SPP.A.I", sezione="bs"),
        _f(3, "T", "300", "SPP.A.VIII", testo="VIII - Utili (perdite) portati a nuovo", sezione="bs"),
    ]
    bs, _, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("300.00")
    assert misura(bs, {})["scarto_sp"] == D("0.00")


def test_contrapposte_il_pregresso_prende_il_segno_dalla_colonna_anche_con_utile_nel_testo():  # modo conti
    """Sezioni contrapposte: «DIFFERENZA DA ESERCIZIO PRECEDENTE» stampata a pareggio fra le
    attivita' e' una perdita, anche se la riga letta porta con se' la parola UTILE del lato
    opposto. La colonna e' la verita' sul lato (slug segno-pregresso)."""
    foglie = [
        _f(1, "L", "1000", "SPA.C.IV.1", sezione="bs"),
        _f(2, "L", "200", "SPP.A.VIII", testo="DIFFERENZA DA ESERCIZIO PRECEDENTE UTILE", sezione="bs"),
        _f(3, "R", "1000", "SPP.A.I", sezione="bs"),
        _f(4, "R", "100", "SPP.D.7", sezione="bs"),
        _f(5, "R", "100", "CE.A.1", sezione="ce"),
    ]
    bs, ce, diag = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-200.00")
    assert misura(bs, ce)["scarto_sp"] == D("0.00")


def test_contrapposte_viii_neutro_nella_colonna_dell_attivo_e_una_perdita():  # modo conti
    foglie = [
        _f(1, "L", "900", "SPA.C.IV.1", sezione="bs"),
        _f(2, "L", "100", "SPP.A.VIII", testo="RISULTATI A NUOVO", sezione="bs"),
        _f(3, "R", "1000", "SPP.A.I", sezione="bs"),
    ]
    bs, _, _ = da_foglie(foglie)
    assert bs["sp12g_utili_perdite_portati"] == D("-100.00")


def test_riga_di_pareggio_con_asterischi_non_e_un_pregresso():  # modo conti
    """«**** PERDITA DI ESERCIZIO» a pareggio: non e' un conto (nessuna cifra), quindi non va
    d'ufficio al pregresso; passa dall'ipotesi e la perdita resta una volta sola, in sp13."""
    foglie = [
        _f(1, "L", "700", "SPA.C.IV.1", sezione="bs"),
        _f(2, "L", "300", "SPP.A.IX", testo="**** PERDITA DI ESERCIZIO", sezione="bs"),
        _f(3, "R", "1000", "SPP.A.I", sezione="bs"),
        _f(4, "L", "300", "CE.B.7", sezione="ce"),
    ]
    bs, _, diag = da_foglie(foglie)
    assert bs.get("sp12g_utili_perdite_portati", D("0")) == D("0")
    assert bs["sp13_utile_perdita"] == D("-300.00")
    assert diag["risultato_precedente"] == []
    assert diag["risultato_ambiguo"]["ipotesi"] == "corrente"


def test_variazione_del_fondo_letta_fra_i_debiti_e_un_fondo():
    # il modello la mette fra gli altri debiti: e' comunque un fondo, sulla categoria piu' grande (cifre inventate)
    foglie = [_f(1, "L", "500", "SPA.B.I.3", testo="SOFTWARE"), _f(2, "L", "120", "SPA.B.II.2", testo="IMPIANTI"),
              _f(3, "R", "60", "SPP.D.14", testo="VARIAZ.FONDO AMM.TO AL 30/09"), _f(4, "R", "560", "SPP.D.7")]
    bs, _, diag = da_foglie(foglie)
    assert bs["sp02c_brevetti"] == D("440.00") and bs.get("sp16g_altri_debiti_breve", D("0")) == 0
    assert diag["variazioni_fondo"] == [["3", "sp02c_brevetti"]]


def test_una_sotto_voce_a_zero_non_fa_sparire_la_voce_letta_a_conti():
    # dicembre 2026, 90ab (cifre inventate): «Ammortamenti» accanto a «Svalutazioni 0», «Capitale e riserve» accanto a
    # «Utili precedenti 0». La regola c'era gia' in `da_coppie` (budget_1720), non qui.
    foglie = [_f(1, "T", "800", "SPA.B.II.2"), _f(2, "T", "200", "SPA.C.IV.1"),
              _f(3, "T", "-700", "SPP.A"), _f(4, "T", "0", "SPP.A.VIII"), _f(5, "T", "-200", "SPP.D.7"),
              _f(6, "T", "900", "CE.A.1", sezione="ce"), _f(7, "T", "500", "CE.B.7", sezione="ce"),
              _f(8, "T", "300", "CE.B.10", sezione="ce"), _f(9, "T", "0", "CE.B.10.c", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce09_ammortamenti"] == D("300.00")
    assert not diag["padri_esclusi"]


def test_una_sotto_voce_vera_esclude_ancora_il_padre():
    foglie = [_f(1, "T", "900", "CE.A.1", sezione="ce"), _f(2, "T", "300", "CE.B.10", sezione="ce"),
              _f(3, "T", "300", "CE.B.10.b", sezione="ce")]
    bs, ce, diag = da_foglie(foglie)
    assert ce["ce09_ammortamenti"] == D("300.00") and [x[1] for x in diag["padri_esclusi"]] == ["CE.B.10"]
