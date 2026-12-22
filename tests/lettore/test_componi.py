"""Composizione quadrata (Task 4)."""
from decimal import Decimal as D

from importers.lettore.classifica import Classe
from importers.lettore.componi import componi
from importers.lettore.foglie import Ancora, Foglia


def F(id, importo, lato="L", sezione="SP", verso=None, etichetta="Voce", percorso=None, antenati=()):
    return Foglia(id, etichetta, "", lato, sezione, D(importo), percorso, antenati, verso, None)


def C(macro, dettaglio=None):
    return Classe(macro, dettaglio, "modello")


def base():
    foglie = [F("a", 1000), F("p", 900, "R"), F("r", 100, "L", "CE", "ricavo")]
    classi = {"a": C("sp06"), "p": C("sp16"), "r": C("ce01")}
    return foglie, classi


def test_contrapposte_quadra_per_costruzione():
    foglie, classi = base()
    c = componi(foglie, classi, [])
    assert c.bs["sp06_crediti_breve"] == D("1000") and c.bs["sp16_debiti_breve"] == D("900")
    assert c.sbilancio == 0 and c.blocchi == [] and c.chiusure == []
    assert c.bs["sp13_utile_perdita"] == D("100")


def test_dettaglio_non_sbilancia():
    foglie, classi = base()
    k1 = componi(foglie, {**classi, "p": C("sp16", "sp16a")}, [])
    k2 = componi(foglie, {**classi, "p": C("sp16", "sp16b")}, [])
    assert k1.bs["sp16_debiti_breve"] == k2.bs["sp16_debiti_breve"] == D("900")
    assert k1.sbilancio == k2.sbilancio == 0


def test_senza_classe_nel_secchio_del_lato():
    c = componi([F("a", 500)], {}, [])
    assert c.bs["sp06g_crediti_altri_breve"] == D("500")
    assert c.senza_classe == D("500")


def test_arrotondamento_chiuso():
    foglie, classi = base()
    foglie[1] = F("p", "899.20", "R")
    c = componi(foglie, classi, [])
    assert len(c.chiusure) == 1 and c.chiusure[0]["motivo"] == "arrotondamento"
    assert c.chiusure[0]["importo"] == D("0.80") and c.sbilancio == 0


def test_oltre_un_euro_dichiarato():
    foglie, classi = base()
    foglie[1] = F("p", "898.50", "R")
    c = componi(foglie, classi, [])
    assert c.chiusure == [] and c.sbilancio == D("1.50")


def test_ancora_che_non_torna_e_un_blocco():
    c = componi([F("a", 400)], {"a": C("sp06")}, [Ancora("sp06", D(500), "Crediti", ("a",))])
    assert "sp06" in c.blocchi and c.scarti["sp06"] == 100


def test_rimanenze_per_natura():
    foglie = [F("x", 30, "L", "CE", "ricavo", "Rimanenze finali prodotti finiti"),
              F("y", 20, "L", "CE", "costo", "Rimanenze materie prime")]
    c = componi(foglie, {"x": C("ce04"), "y": C("ce06")}, [])
    assert c.ce["ce02_variazioni_rimanenze"] == 30 and c.ce["ce10_var_rimanenze_mat_prime"] == 20


def test_risultato_cifra_di_chiusura():
    foglie, classi = base()
    foglie.append(F("u", 100, "R", etichetta="Utile d'esercizio"))
    classi["u"] = C("sp13")
    c = componi(foglie, classi, [])
    assert c.bs["sp13_utile_perdita"] == D("100") and c.sbilancio == 0


def test_solo_sp_sp13_stampato():
    foglie = [F("a", 1000), F("p", 900, "R")]
    classi = {"a": C("sp06"), "p": C("sp16")}
    c = componi(foglie, classi, [Ancora("utile", D(100), "Utile", ())])
    assert c.sp13_da == "stampato" and c.bs["sp13_utile_perdita"] == 100 and c.sbilancio == 0


def test_senza_lato_ne_verso_fuori_dai_lati():
    f = Foglia("z", "Boh", "", "U", "SP", D(70), None, (), None, None)
    g = Foglia("w", "Boh ce", "", "U", "CE", D(30), None, (), None, None)
    c = componi([f, g], {}, [])
    assert c.senza_classe == 100 and not any(v for v in c.bs.values()) and not any(v for v in c.ce.values())


def test_ce17_con_e_senza_verso():
    c = componi([F("a", 50, "L", "CE", "ricavo")], {"a": C("ce17")}, [])
    assert c.ce["ce17a_rivalutazioni"] == 50 and c.bs["sp13_utile_perdita"] == 50
    c = componi([F("b", 50, "L", "CE", None)], {"b": C("ce17")}, [])
    assert c.bs["sp13_utile_perdita"] == -50 and c.scelte


def test_perdita_e_riga_risultato_non_foglia():
    foglie = [F("c", 100, "L", "CE", "costo"), F("a", 100), F("p", 300, "R"),
              F("u", 100, "R", etichetta="Perdita d'esercizio")]
    c = componi(foglie, {"c": C("ce06"), "a": C("sp06"), "p": C("sp16")}, [])
    assert c.bs["sp13_utile_perdita"] == -100 and c.sbilancio == -100 and "pareggio" in c.blocchi


def test_fondo_positivo_negato():
    f = F("f", 40, percorso="SPA.B.II.1.F")
    c = componi([F("a", 100), f], {"a": C("sp03", "sp03a"), "f": C("sp03", "sp03a")}, [])
    assert c.bs["sp03_immob_materiali"] == 60


def test_rimanenze_segno_invertito():
    c = componi([F("x", 30, "L", "CE", "costo", "Rimanenze iniziali prodotti finiti")], {"x": C("ce12")}, [])
    assert c.ce["ce02_variazioni_rimanenze"] == -30


def test_solo_sp_utile_stampato_non_e_un_falso_blocco():
    foglie = [F("a", 1000), F("p", 900, "R")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16")}, [Ancora("utile", D(100), "Utile", ())])
    assert c.sp13_da == "stampato" and c.scarti["utile"] == 0 and c.blocchi == []


# --- Task 9: la riga del risultato che non e' il risultato di questo periodo ----------------------------------

def test_risultato_di_un_altro_esercizio_nelle_riserve():
    # «Utile d'esercizio» 1.500 nel passivo, ma il CE del periodo da' 1.000: e' l'utile dell'esercizio prima, non
    # destinato, un conto del patrimonio netto (riserva), non la cifra di chiusura
    foglie = [F("a", 11500), F("p", 9000, "R"), F("u", 1500, "R", etichetta="Utile d'esercizio"),
              F("r", 1000, "L", "CE", "ricavo")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16"), "u": C("sp13"), "r": C("ce01")}, [])
    assert c.bs["sp13_utile_perdita"] == 1000 and c.bs["sp12g_utili_perdite_portati"] == 1500 and c.sbilancio == 0
    assert any("u" in s for s in c.scelte)


def test_riga_utile_nuda_e_il_risultato():
    # «Utile» fra i costi, a pareggio: e' il risultato, non un costo
    foglie = [F("a", 140), F("p", 100, "R"), F("r", 100, "R", "CE", "ricavo"), F("c", 60, "L", "CE", "costo"),
              F("u", 40, "L", "CE", "costo", "Utile")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16"), "r": C("ce01"), "c": C("ce06")}, [])
    assert c.bs["sp13_utile_perdita"] == 40 and c.sbilancio == 0 and c.senza_classe == 0


def R(macro, percorso, dettaglio=None):
    return Classe(macro, dettaglio, "modello", rettifica=percorso)


def test_fondo_sul_passivo_si_netta_sul_cespite_e_il_foglio_quadra():
    # stampato lordo: attivo 1.600 = passivo 1.600 (il fondo sta nella colonna del passivo)
    foglie = [F("i", 1000, etichetta="Impianti"), F("c", 600, etichetta="Cassa"),
              F("f", 400, "R", etichetta="Fondo amm. impianti"), F("d", 1200, "R", etichetta="Debiti")]
    classi = {"i": C("sp03"), "c": C("sp09"), "f": R("sp03", "SPA.B.II.F"), "d": C("sp16")}
    ancore = [Ancora("attivo", D(1600), "r1", ("i", "c")), Ancora("passivo", D(1600), "r2", ("f", "d"))]
    k = componi(foglie, classi, ancore)
    assert k.bs["sp03_immob_materiali"] == D(600)
    assert k.sbilancio == 0 and k.blocchi == [] and k.chiusure == []
    assert k.rettifiche == D(400)          # attivo e passivo scendono entrambi di 400
    assert k.scarti["attivo"] == 0 and k.scarti["passivo"] == 0
    assert k.senza_classe == 0


def test_perdite_portate_a_nuovo_nell_attivo_in_diminuzione_del_netto():
    foglie = [F("c", 900, etichetta="Crediti"), F("p", 100, etichetta="Perdite a nuovo"),
              F("k", 300, "R", etichetta="Capitale"), F("d", 700, "R", etichetta="Debiti")]
    classi = {"c": C("sp06"), "p": R("sp12", "SPP.A.VIII", "sp12g"), "k": C("sp11"), "d": C("sp16")}
    k = componi(foglie, classi, [Ancora("attivo", D(1000), "r1", ("c", "p"))])
    assert k.bs["sp12g_utili_perdite_portati"] == D(-100)
    assert k.sbilancio == 0 and k.rettifiche == D(100) and k.scarti["attivo"] == 0


def test_fondo_nel_dettaglio_del_bene():
    foglie = [F("i", 1000, etichetta="Impianti"), F("f", 400, "R", etichetta="Fondo amm. impianti"),
              F("d", 600, "R", etichetta="Debiti")]
    classi = {"i": C("sp03", "sp03b"), "f": R("sp03", "SPA.B.II.F", "sp03b"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03b_impianti_macchinari"] == D(600) and k.sbilancio == 0


def test_fondo_oltre_il_cespite_resta_negativo_e_dichiarato_come_conti():
    # stessa regola dell'importatore (decisione del proprietario 2026-12-22): l'immobilizzazione negativa nel suo
    # insieme resta com'e', dettaglio compreso, e si dichiara; il foglio quadra
    foglie = [F("i", 300, etichetta="Impianti"), F("c", 700, etichetta="Cassa"),
              F("f", 500, "R", etichetta="Fondo amm. impianti"), F("d", 500, "R", etichetta="Debiti")]
    classi = {"i": C("sp03", "sp03b"), "c": C("sp09"), "f": R("sp03", "SPA.B.II.F", "sp03b"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03_immob_materiali"] == D(-200) and k.bs["sp03b_impianti_macchinari"] == D(-200)
    assert k.negative == [["sp03_immob_materiali", "-200.00"]]
    assert k.sbilancio == 0 and "pareggio" not in k.blocchi


def test_dettaglio_non_kpi_tenuto():
    foglie = [F("a", 300, etichetta="Erario c/IVA"), F("b", 700, etichetta="Clienti"), F("p", 1000, "R")]
    k = componi(foglie, {"a": C("sp06", "sp06e"), "b": C("sp06", "sp06a"), "p": C("sp16")}, [])
    assert k.bs["sp06e_crediti_tributari_breve"] == D(300) and k.bs["sp06_crediti_breve"] == D(1000)
    assert k.sbilancio == 0


def test_fondo_segue_il_cespite_anche_se_il_modello_dice_altro():
    # F3-16, caso 1531: il modello nomina il fondo degli immateriali, il cespite e' fra i materiali
    foglie = [F("i", 1000, etichetta="LAV. STR. SU BENI DI TERZI"), F("c", 500, etichetta="Cassa"),
              F("f", 600, "R", etichetta="F/AMM. LAV. STR. SU BENI DI TERZ"), F("d", 900, "R", etichetta="Debiti")]
    classi = {"i": C("sp03", "sp03d"), "c": C("sp09"), "f": R("sp02", "SPA.B.I.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03_immob_materiali"] == D(400) and k.bs["sp03d_altri_beni"] == D(400)
    assert "sp02_immob_immateriali" not in k.bs or k.bs["sp02_immob_immateriali"] == 0
    assert k.sbilancio == 0 and k.rettifiche == D(600)
    assert any("abbinato" in s and "f" in s for s in k.scelte)
    assert classi["f"].macro == "sp02"          # la classe del modello non si muta


def test_fondo_senza_cespite_tiene_la_classe_e_si_dichiara():
    foglie = [F("b", 1000, etichetta="Brevetti"), F("f", 300, "R", etichetta="F.do amm. automezzi"),
              F("d", 700, "R", etichetta="Debiti")]
    k = componi(foglie, {"b": C("sp02"), "f": R("sp03", "SPA.B.II.F"), "d": C("sp16")}, [])
    assert k.bs["sp03_immob_materiali"] == D(-300)    # fondo senza il suo cespite: negativo com'e', dichiarato
    assert k.negative == [["sp03_immob_materiali", "-300.00"]]
    assert any("senza cespite" in s for s in k.scelte)


def test_fondo_oltre_il_cespite_della_categoria_non_si_abbina():
    foglie = [F("i", 100, etichetta="Impianti generici"), F("m", 2000, etichetta="Mobili e arredi"),
              F("f", 500, "R", etichetta="F.do amm. impianti generici"), F("d", 1600, "R", etichetta="Debiti")]
    k = componi(foglie, {"i": C("sp02"), "m": C("sp03"), "f": R("sp03", "SPA.B.II.F"), "d": C("sp16")}, [])
    assert k.bs["sp03_immob_materiali"] == D(1500) and k.bs["sp02_immob_immateriali"] == D(100)
    assert any("senza cespite" in s for s in k.scelte)


def test_fondo_negativo_senza_cespite_non_solleva():
    foglie = [F("c", 100, etichetta="Cassa"), F("f", -50, "R", etichetta="F.do amm. attrezzature"),
              F("d", 50, "R", etichetta="Debiti")]
    k = componi(foglie, {"c": C("sp09"), "f": R("sp03", "SPA.B.II.F"), "d": C("sp16")}, [])
    assert any("senza cespite" in s for s in k.scelte)


def test_fondo_abbinato_per_etichetta_prima_che_per_famiglia():
    # «F/AMM.COSTI IMPIANTO» cadrebbe fra gli impianti per famiglia: l'etichetta abbreviata nomina il suo cespite
    foglie = [F("a", 300, etichetta="COSTI DI IMPIANTO"), F("b", 900, etichetta="IMPIANTI GENERICI"),
              F("s", 200, etichetta="LIC.ZA USO SOFTWARE TEMPO INDET."),
              F("fa", 300, "R", etichetta="F/AMM.COSTI IMPIANTO"), F("fs", 150, "R", etichetta="F/AMM.LIC. D'USO SOF. A TEM. IND"),
              F("d", 950, "R", etichetta="Debiti")]
    classi = {"a": C("sp02", "sp02a"), "b": C("sp03", "sp03b"), "s": C("sp02", "sp02c"),
              "fa": R("sp03", "SPA.B.II.F"), "fs": R("sp03", "SPA.B.II.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp02_immob_immateriali"] == D(50) and k.bs["sp03_immob_materiali"] == D(900)
    assert "sp02a_costi_impianto" not in k.bs or k.bs["sp02a_costi_impianto"] == 0
    assert k.bs["sp02c_brevetti"] == D(50) and k.sbilancio == 0


def test_fondo_a_trattino_con_ordinario_e_parita_per_copertura():
    foglie = [F("c", 400, etichetta="-Consulenza Alfa"), F("a", 300, etichetta="-Attrezzature L Gamma"),
              F("b", 500, etichetta="-Attrez. Cred Imp+Gamma"),
              F("fc", 400, "R", etichetta="-F.Amm.ord.Consul Alfa"), F("fa", 300, "R", etichetta="-F.Amm.ord.Attr L Gamma"),
              F("d", 500, "R", etichetta="Debiti")]
    classi = {"c": C("sp02", "sp02b"), "a": C("sp03", "sp03c"), "b": C("sp02", "sp02g"),
              "fc": R("sp03", "SPA.B.II.F"), "fa": R("sp02", "SPA.B.I.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp02b_costi_sviluppo"] == 0 and k.bs["sp03c_attrezzature"] == 0
    assert k.bs["sp02g_altre_immob_imm"] == D(500) and k.sbilancio == 0


def test_fondo_segue_il_cespite_anche_nel_secchio_altri():
    # il cespite senza dettaglio (passo 2 «altri») sta nel secchio della macro: il suo fondo si netta li', non
    # sull'aggregato, altrimenti il secchio resta lordo e l'aggregato porta il fondo come valore diretto
    foglie = [F("o", 500, etichetta="ONERI PLURIENNALI"), F("s", 200, etichetta="SOFTWARE"),
              F("fo", 500, "R", etichetta="FONDO AMMORTAMENTO ONERI PLURIENNALI"),
              F("fs", 100, "R", etichetta="FONDO AMMORTAMENTO SOFTWARE"), F("d", 100, "R", etichetta="Debiti")]
    classi = {"o": C("sp02"), "s": C("sp02", "sp02b"), "fo": R("sp02", "SPA.B.I.F"), "fs": R("sp02", "SPA.B.I.F"),
              "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp02g_altre_immob_imm"] == 0 and k.bs["sp02b_costi_sviluppo"] == D(100)
    assert k.bs["sp02_immob_immateriali"] == D(100) and k.sbilancio == 0


# --- saldi negativi (Task 11, regola D12 del proprietario): un saldo negativo fra le attivita' e' un debito ----------

def test_credito_negativo_fra_i_debiti_e_il_foglio_quadra():
    foglie = [F("a", 1000, etichetta="Clienti"), F("n", -100, etichetta="Crediti verso altri entro"),
              F("p", 900, "R", etichetta="Fornitori")]
    classi = {"a": C("sp06", "sp06a"), "n": C("sp06", "sp06g"), "p": C("sp16", "sp16d")}
    ancore = [Ancora("attivo", D(900), "r1", ("a", "n")), Ancora("sp06", D(900), "r2", ("a", "n")),
              Ancora("passivo", D(900), "r3", ("p",)), Ancora("sp16", D(900), "r4", ("p",))]
    k = componi(foglie, classi, ancore)
    assert k.bs.get("sp06g_crediti_altri_breve", 0) == 0 and k.bs["sp06_crediti_breve"] == D(1000)
    assert k.bs["sp16g_altri_debiti_breve"] == D(100) and k.bs["sp16_debiti_breve"] == D(1000)
    assert k.sbilancio == 0 and k.blocchi == [] and k.spostati == D(100)
    assert all(s == 0 for s in k.scarti.values())
    assert any("saldo negativo" in s and s.endswith(": n") for s in k.scelte)


def test_saldi_negativi_per_natura_banca_erario_e_debito_fra_i_crediti():
    foglie = [F("c", 1000, etichetta="Cassa"), F("b", -200, etichetta="Banca X c/c"),
              F("t", -50, etichetta="Erario c/IVA"), F("d", -30, "R", etichetta="Fornitori c/anticipi"),
              F("p", 780, "R", etichetta="Debiti")]
    classi = {"c": C("sp09"), "b": C("sp09"), "t": C("sp06", "sp06e"), "d": C("sp16", "sp16d"), "p": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp16a_debiti_banche_breve"] == D(200) and k.bs["sp16e_debiti_tributari_breve"] == D(50)
    assert k.bs["sp09_disponibilita_liquide"] == D(1000) and k.bs["sp06g_crediti_altri_breve"] == D(30)
    assert k.bs.get("sp16d_debiti_fornitori_breve", 0) == 0 and k.sbilancio == 0


def test_fondo_negativo_fra_le_attivita_non_e_un_debito():
    foglie = [F("a", 1000, etichetta="Clienti"), F("f", -100, etichetta="F.do svalutazione crediti"),
              F("p", 900, "R", etichetta="Debiti")]
    k = componi(foglie, {"a": C("sp06", "sp06a"), "f": C("sp06", "sp06a"), "p": C("sp16")}, [])
    assert k.bs["sp06a_crediti_clienti_breve"] == D(900) and k.spostati == 0


def test_rimanenze_di_commesse_in_a3():
    foglie = [F("i", 500, "L", "CE", "costo", "RIMANENZE INIZIALI COMMESSE IN LAVORAZIONE"),
              F("f", 200, "R", "CE", "ricavo", "RIMANENZE FINALI COMMESSE IN LAVORAZIONE"),
              F("r", 1000, "R", "CE", "ricavo", "Ricavi")]
    c = componi(foglie, {"i": C("ce06"), "f": C("ce04"), "r": C("ce01")}, [])
    assert c.ce["ce03_lavori_interni"] == -300 and c.ce.get("ce02_variazioni_rimanenze", 0) == 0


def test_conto_del_netto_che_il_modello_chiama_risultato_resta_nel_netto():
    # il modello manda «Utili portati a nuovo» su sp13: non e' la riga del risultato, e se non ne vale l'importo e'
    # un conto del patrimonio netto (sp12g), mai una massa persa che sbilancia il foglio
    foglie = [F("a", 11500), F("p", 9000, "R"), F("n", 1500, "R", etichetta="Utili portati a nuovo"),
              F("x", 1000, "R", etichetta="Risultato in corso"), F("r", 1000, "L", "CE", "ricavo")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16"), "n": C("sp13"), "x": C("sp13"), "r": C("ce01")}, [])
    assert c.bs["sp12g_utili_perdite_portati"] == 1500 and c.bs["sp13_utile_perdita"] == 1000
    assert c.sbilancio == 0


def test_saldo_negativo_dentro_una_voce_positiva_resta_nettato():
    # una nota di credito da ricevere fra i fornitori rettifica la voce, che resta positiva: nessuno spostamento.
    # La banca negativa invece e' un debito verso banche anche se la cassa tiene positiva la liquidita' (D2)
    foglie = [F("c", 1000, etichetta="Cassa"), F("b", -300, etichetta="Banca c/c"),
              F("f", 800, "R", etichetta="Fornitori"), F("n", -100, "R", etichetta="Fornitori c/note credito da ricevere")]
    classi = {"c": C("sp09"), "b": C("sp09"), "f": C("sp16", "sp16d"), "n": C("sp16", "sp16d")}
    k = componi(foglie, classi, [])
    assert k.bs["sp16d_debiti_fornitori_breve"] == D(700) and k.bs.get("sp06g_crediti_altri_breve", 0) == 0
    assert k.bs["sp09_disponibilita_liquide"] == D(1000) and k.bs["sp16a_debiti_banche_breve"] == D(300)
    assert k.sbilancio == 0 and k.spostati == D(300)


def test_debiti_negativi_all_attivo_per_natura():
    # revisione Task 11: un debito a saldo dare il cui campo esce negativo e' un credito, per natura: tributario ->
    # sp06e, banca -> liquidita' (sp09), oltre 12 mesi come entro, il resto -> sp06g
    foglie = [F("c", 1000, etichetta="Cassa"),
              F("t", -50, "R", etichetta="Erario c/IVA"), F("l", -40, "R", etichetta="Erario c/IVA rateizzata oltre"),
              F("b", -30, "R", etichetta="Banca c/finanziamento"), F("g", -20, "R", etichetta="Debiti diversi"),
              F("p", 1140, "R", etichetta="Fornitori")]
    classi = {"c": C("sp09"), "t": C("sp16", "sp16e"), "l": C("sp17", "sp17e"), "b": C("sp16", "sp16a"),
              "g": C("sp17", "sp17g"), "p": C("sp16", "sp16d")}
    k = componi(foglie, classi, [])
    assert k.bs["sp06e_crediti_tributari_breve"] == D(90) and k.bs["sp09_disponibilita_liquide"] == D(1030)
    assert k.bs["sp06g_crediti_altri_breve"] == D(20)
    assert k.bs.get("sp16e_debiti_tributari_breve", 0) == 0 and k.bs.get("sp17_debiti_lungo", 0) == 0
    assert k.sbilancio == 0 and k.spostati == D(140)


def test_credito_tributario_negativo_fra_i_debiti_tributari():
    foglie = [F("c", 1000, etichetta="Cassa"), F("t", -70, etichetta="Erario c/acconti"),
              F("p", 930, "R", etichetta="Debiti")]
    k = componi(foglie, {"c": C("sp09"), "t": C("sp06", "sp06e"), "p": C("sp16", "sp16g")}, [])
    assert k.bs["sp16e_debiti_tributari_breve"] == D(70) and k.bs.get("sp06e_crediti_tributari_breve", 0) == 0
    assert k.sbilancio == 0


def test_fondo_abbinato_per_etichetta_anche_col_codice_del_conto_nell_etichetta():
    # budget_1645 (importi inventati): il codice stampato dentro l'etichetta e' diverso fra fondo e cespite, e non
    # deve impedire l'abbinamento per nome
    foglie = [F("i", 400, etichetta="! 101012 IMPIANTI !"), F("s", 900, etichetta="! 104001 SPESE DI COSTITUZIONE E IMPIANTO!"),
              F("fi", 400, "R", etichetta="! ! 207012 FONDO AMMORTAMENTO IMPIANTI ! !"),
              F("fs", 850, "R", etichetta="! ! 207021 FONDO AMM.TO SPESE DI COSTITUZIO! !"), F("d", 50, "R", etichetta="Debiti")]
    classi = {"i": C("sp03", "sp03b"), "s": C("sp02", "sp02a"),
              "fi": R("sp03", "SPA.B.II.F"), "fs": R("sp02", "SPA.B.I.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03b_impianti_macchinari"] == 0 and k.bs["sp02_immob_immateriali"] == D(50)
    assert not k.negative and k.sbilancio == 0


def test_fondo_per_famiglia_resta_nella_macro_del_modello_se_ci_sta():
    # la famiglia degli impianti comprende un immateriale piu' grande («costituzione e impianto»): il fondo che il
    # modello mette fra i materiali si netta sugli impianti materiali, che lo contengono
    foglie = [F("i", 400, etichetta="IMPIANTI"), F("s", 900, etichetta="SPESE DI COSTITUZIONE E IMPIANTO"),
              F("fi", 400, "R", etichetta="F.DO AMM. MACCHINARI"), F("d", 900, "R", etichetta="Debiti")]
    classi = {"i": C("sp03", "sp03b"), "s": C("sp02", "sp02a"), "fi": R("sp03", "SPA.B.II.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03_immob_materiali"] == 0 and k.bs["sp02_immob_immateriali"] == D(900)
    assert k.sbilancio == 0


def test_fondo_per_famiglia_sul_dettaglio_che_la_famiglia_nomina():
    # Giro di dicembre 2026 (cifre inventate): i cespiti della famiglia «altri beni» stanno su due dettagli (il
    # modello mette «Impianti telefonici» negli impianti). Il fondo, che non nomina un cespite (una sigla storpiata),
    # va sul dettaglio della sua famiglia che lo contiene, non sull'aggregato: col fondo sull'aggregato il dettaglio
    # restava lordo e la gerarchia di sp03 non tornava su un foglio che quadra.
    foglie = [F("m", 500, etichetta="Macchine ufficio elettroniche"), F("t", 800, etichetta="Impianti telefonici"),
              F("f", 300, "R", etichetta="Fondo amm.to macc.uff. eltr."), F("d", 1000, "R", etichetta="Debiti")]
    classi = {"m": C("sp03", "sp03d"), "t": C("sp03", "sp03b"), "f": R("sp03", "SPA.B.II.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp03d_altri_beni"] == D(200) and k.bs["sp03b_impianti_macchinari"] == D(800)
    assert k.bs["sp03_immob_materiali"] == D(1000) and k.sbilancio == 0


def test_un_solo_risultato_del_periodo_anche_se_due_righe_stanno_nella_soglia():
    # la soglia di adozione (0,1% dell'attivo: 1.000 qui) e' piu' larga della distanza fra l'utile dell'esercizio
    # (400) e gli utili portati a nuovo (600) che il modello manda anch'essi su sp13: il risultato del periodo e' la
    # riga piu' vicina, l'altra e' un conto del netto. Contarle entrambe perdeva i 600 e il passivo restava corto.
    # Cifre inventate.
    foglie = [F("a", 1000000), F("p", 999000, "R"),
              F("n", 600, "R", etichetta="Utili (perdite) portati a nuovo"),
              F("u", 400, "R", etichetta="Utile (perdita) dell'esercizio"),
              F("r", 400, "L", "CE", "ricavo")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16"), "n": C("sp13"), "r": C("ce01")}, [])
    assert c.bs["sp13_utile_perdita"] == 400 and c.bs["sp12g_utili_perdite_portati"] == 600
    assert c.sbilancio == 0 and c.blocchi == []
    assert any("n" in s and "sp12g" in s for s in c.scelte)


def test_il_risultato_stampato_due_volte_resta_uno():
    # l'aggregato «A.IX) Utile (Perdita) dell'esercizio» col meno e il suo dettaglio «A.IX.2) (Perdita d'esercizio)»
    # valgono entrambi il risultato: sono la stessa cifra, nessuna delle due va negli utili portati a nuovo.
    # Cifre inventate.
    foglie = [F("a", 1000000), F("p", 1000300, "R"),
              F("g", -300, "R", etichetta="A.IX) Utile (Perdita) dell'esercizio"),
              F("d", 300, "R", etichetta="A.IX.2) (Perdita d'esercizio)"),
              F("c", 300, "L", "CE", "costo")]
    c = componi(foglie, {"a": C("sp06"), "p": C("sp16"), "c": C("ce06")}, [])
    assert c.bs["sp13_utile_perdita"] == -300 and c.bs.get("sp12g_utili_perdite_portati", 0) == 0
    assert c.sbilancio == 0


def test_il_totale_che_somma_le_sue_sotto_voci_controlla_la_macro():
    # 1764 (cifre inventate): «1.C.4 Disponibilita'» 1.600 = «1.C.4.1 Depositi» 1.200 + «1.C.4.3 Cassa» 400, tutte sp09;
    # l'ultima stampata (la cassa) faceva da controllo di tutte le liquidita'
    foglie = [F("d", 1200), F("c", 400), F("p", 1600, "R")]
    classi = {"d": C("sp09"), "c": C("sp09"), "p": C("sp16")}
    ancore = [Ancora("sp09", D(1600), "tot", ("d", "c")), Ancora("sp09", D(1200), "dep", ("d",)),
              Ancora("sp09", D(400), "cassa", ("c",))]
    c = componi(foglie, classi, ancore)
    assert c.scarti["sp09"] == 0 and "sp09" not in c.blocchi


def test_due_totali_della_stessa_macro_che_non_si_sommano_restano_nell_ordine_stampato():
    # oneri finanziari e imposte stampati col segno opposto in due righe: non sono padre e figlio
    foglie = [F("i", 300, "L", "CE", "costo"), F("a", 1000), F("p", 700, "R")]
    classi = {"i": C("ce15"), "a": C("sp06"), "p": C("sp16")}
    ancore = [Ancora("ce15", D(300), "tot", ("i",)), Ancora("ce15", D(-300), "c", ("i",))]
    c = componi(foglie, classi, ancore)
    assert c.scarti["ce15"] == D(-600)


def test_variazione_del_fondo_senza_cespite_va_sulla_categoria_piu_grande():
    # Decisione del proprietario 2026-12-22 (cifre inventate): software 500, impianti 120; la variazione del fondo
    # che non nomina il cespite va sulla categoria con l'importo piu' grande della colonna
    foglie = [F("s", 500, etichetta="SOFTWARE"), F("i", 120, etichetta="IMPIANTI"),
              F("v", 60, "R", etichetta="VARIAZ.FONDO AMM.TO AL 30/09"), F("d", 560, "R", etichetta="Debiti")]
    classi = {"s": C("sp02", "sp02c"), "i": C("sp03", "sp03b"), "v": R("sp03", "SPA.B.II.F"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp02c_brevetti"] == D(440) and k.bs["sp03b_impianti_macchinari"] == D(120)
    assert k.sbilancio == 0
    assert any("categoria piu' grande" in s and "v" in s for s in k.scelte)


def test_immobilizzazioni_finanziarie_negative_restano_come_stampate():
    # Decisione del proprietario 2026-12-22 (cifre inventate): un deposito a saldo avere fra le immobilizzazioni
    # finanziarie resta negativo, non passa all'altro lato e non si azzera
    foglie = [F("dep", -700, etichetta="Depositi cauzionali"), F("c", 900, etichetta="Cassa"),
              F("d", 200, "R", etichetta="Debiti")]
    classi = {"dep": C("sp04", "sp04b"), "c": C("sp09"), "d": C("sp16")}
    k = componi(foglie, classi, [])
    assert k.bs["sp04_immob_finanziarie"] == D(-700) and k.bs["sp04b_crediti_immob_breve"] == D(-700)
    assert k.negative == [["sp04_immob_finanziarie", "-700.00"]] and k.sbilancio == 0
