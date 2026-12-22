"""Classificazione in due passi (Task 3): Qwen sempre finto."""
from decimal import Decimal

from importers.llm_provider import ContestoEccessivo, LLMProviderError, RispostaTroncata
from importers.lettore import classifica as c
from importers.lettore.foglie import Ancora, Foglia


def F(id, etichetta="Crediti vari", lato="L", sezione="SP", percorso=None, verso=None, antenati=(), lato_sp=None):
    return Foglia(id, etichetta, "", lato, sezione, Decimal(10), percorso, antenati, verso, lato_sp)


class Finto:
    def __init__(self, risposta):
        self.risposta, self.chiamate = risposta, []

    def __call__(self, system, messaggi, schema, *, max_tokens, timeout):
        self.chiamate.append((messaggi, schema))
        if isinstance(self.risposta, Exception):
            raise self.risposta
        r = self.risposta
        if callable(r):
            r = r(len(self.chiamate))
        return {i: r for i in schema["properties"]} if isinstance(r, str) else r


def test_percorso_legale_senza_modello():
    finto = Finto("sp06")
    out = c.classifica_macro([F("a", percorso="SPA.C.II.1.E"), F("b", percorso="SPA.B.II.1")], chiama_json=finto)
    assert finto.chiamate == []
    assert out["a"].fonte == "legale" and out["a"].macro == "sp06"


def test_enum_ristretto_al_lato():
    finto = Finto("X")
    c.classifica_macro([F("a", lato="L"), F("b", "Debiti diversi", lato="R")], chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert "sp16" not in p["a"]["enum"] and "sp06" in p["a"]["enum"]
    assert "sp06" not in p["b"]["enum"] and "sp16" in p["b"]["enum"]


def test_risposta_fuori_lato_scartata():
    out = c.classifica_macro([F("a")], chiama_json=Finto("sp16"))
    assert out["a"].macro is None and out["a"].fonte == "nessuna"


def test_cache_una_domanda_per_etichetta():
    finto = Finto("sp06")
    out = c.classifica_macro([F("a"), F("b")], chiama_json=finto)
    assert len(finto.chiamate[0][1]["properties"]) == 1
    assert out["a"].macro == out["b"].macro == "sp06"
    cache = {}
    c.classifica_macro([F("a")], chiama_json=finto, cache=cache)
    n = len(finto.chiamate)
    out = c.classifica_macro([F("b")], chiama_json=finto, cache=cache)
    assert len(finto.chiamate) == n and out["b"].macro == "sp06"
    assert c.classifica_macro([F("z")], chiama_json=finto, cache={})["z"].macro == "sp06"
    assert len(finto.chiamate) == n + 1


def test_voti_maggioranza():
    finto = Finto(lambda n: ["sp06", "sp06", "sp07"][n - 1] if n <= 3 else "sp06")
    prec = {"a": c.Classe("sp05", None, "modello")}
    out = c.rivota([F("a")], prec, chiama_json=finto)
    assert out["a"].macro == "sp06" and out["a"].fonte == "voto" and len(out["a"].voti) == 3
    assert prec["a"].macro == "sp05"


def test_voti_senza_maggioranza():
    finto = Finto(lambda n: ["sp06", "sp07", "sp05"][n - 1])
    out = c.rivota([F("a")], {"a": c.Classe("sp08", None, "modello")}, chiama_json=finto)
    assert out["a"].macro == "sp08" and out["a"].fonte == "voto"
    assert sorted(out["a"].voti) == ["sp05", "sp06", "sp07"]


def test_dettaglio_dentro_la_macro():
    f = F("a", "Banca c/c", lato="R")
    classi = {"a": c.Classe("sp16", None, "modello")}
    c.classifica_dettagli([f], classi, chiama_json=Finto("sp16b"))
    assert classi["a"].dettaglio == "sp16b" and classi["a"].macro == "sp16"
    classi = {"a": c.Classe("sp16", None, "modello")}
    c.classifica_dettagli([f], classi, chiama_json=Finto("sp17a"))
    assert classi["a"].dettaglio is None


def test_macro_senza_dettagli_non_chiede():
    finto = Finto("altri")
    c.classifica_dettagli([F("a")], {"a": c.Classe("sp09", None, "modello")}, chiama_json=finto)
    assert finto.chiamate == []


def test_passo_2_per_ogni_macro_con_dettagli():
    # decisione del proprietario 2026-11-09: dettagli massimi, non solo i KPI
    finto = Finto("sp05d")
    classi = {"a": c.Classe("sp05", None, "modello")}
    c.classifica_dettagli([F("a", "Merci c/rimanenze")], classi, chiama_json=finto)
    enum = finto.chiamate[0][1]["properties"]["a"]["enum"]
    assert set(enum) == {"sp05a", "sp05b", "sp05c", "sp05d", "sp05e", "altri"}
    assert classi["a"].dettaglio == "sp05d" and classi["a"].macro == "sp05"


def test_dettaglio_altri_solo_se_ignoto():
    classi = {"a": c.Classe("sp12", None, "modello")}
    c.classifica_dettagli([F("a", "Riserva varia", lato="R")], classi, chiama_json=Finto("altri"))
    assert classi["a"].dettaglio is None


def test_dettaglio_del_percorso_legale_tenuto():
    finto = Finto("altri")
    out = c.classifica_macro([F("a", percorso="SPA.C.II.5-bis"), F("b", "Erario", lato="R", percorso="SPP.D.12")],
                             chiama_json=finto)
    assert out["a"].fonte == "legale" and out["a"].macro == "sp06" and out["a"].dettaglio == "sp06e"
    assert out["b"].dettaglio == "sp16e"
    c.classifica_dettagli([F("a", percorso="SPA.C.II.5-bis")], out, chiama_json=finto)
    assert finto.chiamate == [] and out["a"].dettaglio == "sp06e"


def test_percorso_legale_senza_dettaglio_chiede_il_passo_2():
    finto = Finto("sp06a")
    out = c.classifica_macro([F("a", "Clienti Rossi", percorso="SPA.C.II")], chiama_json=_mai_c)
    assert out["a"].fonte == "legale" and out["a"].dettaglio is None
    c.classifica_dettagli([F("a", "Clienti Rossi", percorso="SPA.C.II")], out, chiama_json=finto)
    assert out["a"].dettaglio == "sp06a" and out["a"].fonte == "legale"


def test_fondo_chiede_il_dettaglio_del_bene():
    finto = Finto("sp03b")
    classi = {"a": c.Classe("sp03", None, "modello", rettifica="SPA.B.II.F")}
    c.classifica_dettagli([F("a", "Fondo amm. impianti", lato="R")], classi, chiama_json=finto)
    assert "sp03b" in finto.chiamate[0][1]["properties"]["a"]["enum"]
    assert classi["a"].dettaglio == "sp03b" and classi["a"].rettifica == "SPA.B.II.F"


def _mai_c(*a, **k):
    raise AssertionError("il modello non va chiamato")


def test_errore_del_modello():
    d = {}
    out = c.classifica_macro([F("a")], chiama_json=Finto(LLMProviderError("giu'")), diagnostica=d)
    assert out["a"].macro is None and out["a"].fonte == "errore" and d["foglie_errore"] == 1
    out = c.rivota([F("a")], out, chiama_json=Finto(LLMProviderError("giu'")))
    assert out["a"].macro is None


def _deterministico(schema_msgs_risposta):
    """Risponde solo dal contenuto del prompt: stesso prompt, stessa risposta."""
    visti = []

    def fa(system, messaggi, schema, *, max_tokens, timeout):
        testo = messaggi[0]["content"]
        visti.append(testo)
        risp = schema_msgs_risposta(testo)
        return {i: risp for i in schema["properties"]}
    fa.visti = visti
    return fa


def test_voti_con_prompt_diversi():
    fa = _deterministico(lambda t: "sp07" if "oggi sommano" in t else "sp06")
    a = Ancora("sp06", Decimal(100), "Crediti", ("a",))
    out = c.rivota([F("a", antenati=("Crediti",)), F("b", antenati=("Crediti",))], {}, chiama_json=fa,
                   ancora=a, somma=Decimal(90))
    assert len(set(fa.visti)) == 3
    assert any("sp06 = 100" in t and "90" in t for t in fa.visti)
    assert out["a"].macro == "sp06" and out["a"].fonte == "voto"
    assert not any("10" == x for x in fa.visti)   # nessun importo di foglia nel prompt


def test_antenato_distingue_la_cache():
    finto = Finto("sp06")
    c.classifica_macro([F("a", "Altri", antenati=("Crediti",)), F("b", "Altri", antenati=("Rimanenze",))],
                       chiama_json=finto)
    assert len(finto.chiamate[0][1]["properties"]) == 2


def test_oltre_sessanta_foglie_due_blocchi():
    finto = Finto("sp06")
    out = c.classifica_macro([F(f"f{i}", f"Voce {i}") for i in range(61)], chiama_json=finto)
    assert len(finto.chiamate) == 2 and all(o.macro == "sp06" for o in out.values())
    assert sorted(len(m[1]["properties"]) for m in finto.chiamate) == [1, 60]
    assert all(set(m[1]["required"]) == set(m[1]["properties"]) for m in finto.chiamate)


def test_troncata_si_dimezza():
    chiamate = []

    def fa(system, messaggi, schema, *, max_tokens, timeout):
        chiamate.append(len(schema["properties"]))
        if len(schema["properties"]) > 2:
            raise RispostaTroncata("tagliata")
        return {i: "sp06" for i in schema["properties"]}
    d = {}
    out = c.classifica_macro([F(f"f{i}", f"Voce {i}") for i in range(4)], chiama_json=fa, diagnostica=d)
    assert all(o.macro == "sp06" and o.fonte == "modello" for o in out.values())
    assert chiamate == [4, 2, 2] and d["dimezzamenti"] == 1 and d["foglie_errore"] == 0


def test_troncata_persistente_errore():
    def fa(system, messaggi, schema, *, max_tokens, timeout):
        raise ContestoEccessivo("troppo")
    out = c.classifica_macro([F("a"), F("b", "Altro")], chiama_json=fa)
    assert {o.fonte for o in out.values()} == {"errore"}


def test_x_in_maggioranza_nei_voti():
    out = c.rivota([F("a")], {"a": c.Classe("sp06", None, "modello")}, chiama_json=Finto("X"))
    assert out["a"].macro is None and out["a"].fonte == "voto"


def test_lato_u_con_lato_sp():
    finto = Finto("X")
    c.classifica_macro([F("a", lato="U", lato_sp="A"), F("b", "Debiti", lato="U", lato_sp="P"),
                        F("u", "Ignoto", lato="U")], chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert "sp16" not in p["a"]["enum"] and "sp06" not in p["b"]["enum"]
    assert "sp06" in p["u"]["enum"] and "sp16" in p["u"]["enum"]


def test_percorso_legale_del_lato_sbagliato_va_al_modello():
    finto = Finto("sp06")
    out = c.classifica_macro([F("a", lato="R", percorso="SPA.C.II.1.E")], chiama_json=finto)
    assert len(finto.chiamate) == 1 and out["a"].macro is None   # sp06 non e' ammessa sul lato R


def test_rivota_non_tocca_legale_ne_aliasing():
    classi = {"a": c.Classe("sp06", "sp06a", "legale"), "b": c.Classe("sp05", None, "modello")}
    finto = Finto("sp07")
    out = c.rivota([F("a"), F("b", "Altro")], classi, chiama_json=finto)
    assert out["a"].macro == "sp06" and out["a"].fonte == "legale" and out["b"].macro == "sp07"
    out["a"].dettaglio = "zz"
    assert classi["a"].dettaglio == "sp06a" and classi["b"].macro == "sp05"


def test_rivota_aggiorna_la_cache():
    cache = {}
    foglia = F("a")
    c.rivota([foglia], {"a": c.Classe("sp05", None, "modello")}, chiama_json=Finto("sp07"), cache=cache)
    assert list(cache.values()) == ["sp07"]


def test_prompt_dettaglio_nomina_la_macro():
    visti = []

    def fa(system, messaggi, schema, *, max_tokens, timeout):
        visti.append(messaggi[0]["content"])
        return {i: "altri" for i in schema["properties"]}
    c.classifica_dettagli([F("a", "Banca", lato="R")], {"a": c.Classe("sp16", None, "modello")}, chiama_json=fa)
    assert "voce: sp16" in visti[0]


# --- Task 9: «X» solo per cio' che non e' un conto ----------------------------------------------------------------

def test_contesto_dice_il_lato_dello_stato_patrimoniale():
    # il modello vede «attivo»/«passivo», non solo la colonna fisica: un debito in dare fra le attivita' e' un conto
    finto = Finto("sp06")
    c.classifica_macro([F("a", "Fornitori esteri", lato="L"), F("b", "Clienti", lato="R"),
                        F("u", "Banca", lato="U", lato_sp="A")], chiama_json=finto)
    testo = finto.chiamate[0][0][0]["content"]
    riga = {r.split(" | ")[0]: r for r in testo.splitlines() if " | " in r}
    assert "attivo" in riga["a"] and "passivo" in riga["b"] and "attivo" in riga["u"]


def test_prompt_riserva_x_alle_righe_che_non_sono_conti():
    p = c.PROMPT_MACRO.lower()
    assert "lato invertito" in p and "voce ammessa piu' vicina" in p
    assert "non un'intestazione" in p      # una riga col nome della voce e un importo e' il conto di quella voce


def test_lato_opposto_solo_rettifiche_nell_enum():
    finto = Finto("X")
    c.classifica_macro([F("a", "Fondo amm. impianti", lato="R"), F("b", "Perdite a nuovo", lato="L")], chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert "sp03.F" in p["a"]["enum"] and "sp03" not in p["a"]["enum"] and "sp12g.N" not in p["a"]["enum"]
    assert "sp12g.N" in p["b"]["enum"] and "sp12" not in p["b"]["enum"] and "sp03.F" not in p["b"]["enum"]


def test_fondo_dal_modello_si_netta_sul_bene():
    out = c.classifica_macro([F("a", "Fondo amm. impianti", lato="R")], chiama_json=Finto("sp03.F"))
    assert out["a"].macro == "sp03" and out["a"].rettifica == "SPA.B.II.F" and out["a"].dettaglio is None
    out = c.classifica_macro([F("a", "Fondo sval. crediti", lato="R")], chiama_json=Finto("sp06.F"))
    assert out["a"].macro == "sp06" and out["a"].dettaglio == "sp06a" and out["a"].rettifica == "SPA.C.II.1.F"
    out = c.classifica_macro([F("a", "Perdite a nuovo", lato="L")], chiama_json=Finto("sp12g.N"))
    assert out["a"].macro == "sp12" and out["a"].dettaglio == "sp12g" and out["a"].rettifica == "SPP.A.VIII"


def test_rettifica_dal_lato_sbagliato_scartata():
    out = c.classifica_macro([F("a", "Impianti", lato="L")], chiama_json=Finto("sp03.F"))
    assert out["a"].macro is None and out["a"].fonte == "nessuna"


def test_voto_tiene_la_rettifica():
    f = F("a", "Fondo amm. impianti", lato="R")
    out = c.rivota([f], {"a": c.Classe(None, None, "nessuna")}, chiama_json=Finto("sp03.F"))
    assert out["a"].macro == "sp03" and out["a"].rettifica == "SPA.B.II.F" and out["a"].fonte == "voto"


# --- scadenza dei debiti (Task 11): senza prova stampata a breve, con «oltre»/«medio-lungo» oltre -----------------

def _M(macro, fonte="modello", dettaglio=None):
    return c.Classe(macro, dettaglio, fonte)


def test_debito_senza_scadenza_stampata_torna_a_breve():
    foglie = [F("a", "FINANZIAMENTI PASSIVI BANCA 2", lato="R"), F("b", "MUTUO PASSIVO", lato="R")]
    out, scelte = c.scadenza_dei_debiti(foglie, {"a": _M("sp17"), "b": _M("sp16")})
    assert out["a"].macro == "sp16" and out["b"].macro == "sp16"
    assert any("a" in s for s in scelte) and not any(s.endswith(": b") for s in scelte)


def test_debito_con_oltre_nell_etichetta_o_nel_mastro_va_oltre():
    foglie = [F("a", "Erario c/iva oltre 12 mesi", lato="R"),
              F("b", "Debiti v/INPS", lato="R", antenati=("DEBITI", "DEBITI PREVID./ASSIC. OLTRE 12 M")),
              F("c", "BANCA C/FINANZIAMENTO (LUNGO TERMINE)", lato="R"),
              F("d", "Banca X", lato="R", antenati=("MUTUI A MEDIO/LUNGO TERMINE",))]
    out, _ = c.scadenza_dei_debiti(foglie, {k: _M("sp16") for k in "abcd"})
    assert all(out[k].macro == "sp17" for k in "abcd")


def test_etichetta_del_conto_vince_sul_mastro_e_interessi_a_breve():
    foglie = [F("a", "Deb.v/INPS entro 12 mesi", lato="R", antenati=("DEBITI OLTRE 12 MESI",)),
              F("b", "Interessi maturati", lato="R", antenati=("MUTUI A MEDIO/LUNGO TERMINE",)),
              F("c", "UNICREDIT C/FINANZIAMENTO A BREVE", lato="R")]
    out, _ = c.scadenza_dei_debiti(foglie, {k: _M("sp17") for k in "abc"})
    assert all(out[k].macro == "sp16" for k in "abc")


def test_scadenza_non_tocca_legale_altre_macro_ne_dettaglio_gia_detto():
    foglie = [F("a", "Debiti verso banche", lato="R", percorso="SPP.D.4.O"), F("b", "Fornitori", lato="R"),
              F("c", "Banca oltre 12 mesi", lato="R")]
    classi = {"a": _M("sp17", "legale", "sp17a"), "b": _M("sp18"), "c": _M("sp16", dettaglio="sp16a")}
    out, _ = c.scadenza_dei_debiti(foglie, classi)
    assert out["a"].macro == "sp17" and out["b"].macro == "sp18"
    assert out["c"].macro == "sp17" and out["c"].dettaglio == "sp17a"     # stessa lettera dall'altra parte
    assert classi["c"].macro == "sp16"                                    # le classi del chiamante non si mutano


def _FM(id, etichetta, mastri, lato="R"):
    return Foglia(id, etichetta, "", lato, "SP", Decimal(10), None, (), None, None, mastri)


def test_il_mastro_non_verificato_entra_nel_contesto_del_modello():
    finto = Finto("sp16")
    c.classifica_macro([_FM("a", "FATTURE DA RICEVERE", ("SP", "ALTRI DEBITI VERSO FORNITORI"))], chiama_json=finto)
    assert "sotto: SP > ALTRI DEBITI VERSO FORNITORI" in finto.chiamate[0][0][0]["content"]


def test_scadenza_dal_mastro_non_verificato():
    out, _ = c.scadenza_dei_debiti([_FM("a", "Debiti v/INPS", ("DEBITI", "DEBITI PREVIDENZIALI OLTRE 12 MESI"))],
                                   {"a": _M("sp16")})
    assert out["a"].macro == "sp17"


def test_imposte_anticipate_senza_scadenza_oltre():
    # D14 del proprietario: imposte anticipate senza scadenza stampata -> oltre 12 mesi (sp07f), anche dal percorso
    foglie = [F("a", "5-ter) Imposte anticipate", percorso="SPA.C.II.5-ter"),
              F("b", "Imposte anticipate entro 12 mesi"), F("c", "Crediti per imposte anticipate"),
              F("d", "Imposte anticipate", percorso="SPA.C.II.5-ter.E")]
    classi = {"a": _M("sp06", "legale", "sp06f"), "b": _M("sp06", dettaglio="sp06f"),
              "c": _M("sp06", dettaglio="sp06f"), "d": _M("sp06", "legale", "sp06f")}
    out, scelte = c.imposte_anticipate_oltre(foglie, classi)
    assert (out["a"].macro, out["a"].dettaglio) == ("sp07", "sp07f") and out["c"].dettaglio == "sp07f"
    assert out["b"].dettaglio == "sp06f" and out["d"].dettaglio == "sp06f" and len(scelte) == 2


def test_prompt_porta_le_regole_di_classificazione_del_proprietario():
    # regole del 2026-10-28 e 2026-11-04 che il modello non sa da solo: natura, non nome del mastro del gestionale
    m, d = c.PROMPT_MACRO.lower(), c.PROMPT_DETTAGLIO.lower()
    assert "amministratori" in m and "somministrato" in m and "depositi cauzionali" in m
    assert "conto capitale" in m and "beni di terzi" in m and "fondi pensione" in m
    assert "conti correnti bancari" in d and "carte di credito" in d and "acconti" in d and "controllanti" in d and "fatture da ricevere" in d
    assert "materiali" in d and "rivalutazione" in d and "merci" in d


def test_rettifica_dell_altro_lato_solo_per_un_conto_che_lo_dice():
    # una banca in avere fra le passivita' e' un debito verso banche, non un «fondo» che netta i crediti: l'enum
    # offre le rettifiche solo a un conto che si dice fondo/ammortamento/svalutazione (o perdite, azioni proprie)
    finto = Finto("X")
    c.classifica_macro([F("a", "Banca Alfa S.p.A.", lato="R"), F("b", "F/AMM.COSTI IMPIANTO", lato="R"),
                        F("c", "Crediti verso clienti", lato="R"), F("d", "Perdite portate a nuovo", lato="L"),
                        F("e", "Prelevamenti soci", lato="L"), F("f", "-F.Amm.ord.Consul Alfa", lato="R")],
                       chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert "sp06.F" not in p["a"]["enum"] and "sp06.F" not in p["c"]["enum"] and "sp16" in p["a"]["enum"]
    assert "sp02.F" in p["b"]["enum"] and "sp02.F" in p["f"]["enum"]
    assert "sp12g.N" in p["d"]["enum"] and "sp12g.N" not in p["e"]["enum"]


def test_scadenza_con_le_sigle_ee_oe_del_gestionale():
    foglie = [_FM("a", "Finanziamento banca n. 1", ("DEBITI", "DEBITI VERSO BANCHE (OE)")),
              _FM("b", "Finanziamento banca (EE) n. 2", ("DEBITI", "DEBITI VERSO BANCHE (OE)"))]
    out, _ = c.scadenza_dei_debiti(foglie, {"a": _M("sp16"), "b": _M("sp17")})
    assert out["a"].macro == "sp17" and out["b"].macro == "sp16"


def test_fondi_che_sono_debiti_non_sono_contro_conti():
    # «DEBITI V/FONDI PENSIONE», il fondo TFR, un fondo rischi stanno nel passivo: nessun «.F» nell'enum
    finto = Finto("X")
    c.classifica_macro([F("a", "DEBITI V/FONDI PENSIONE", lato="R"), F("b", "Fondo T.F.R.", lato="R"),
                        F("c", "Fondo rischi e oneri", lato="R"), F("d", "Debiti v/amm.ri", lato="R"),
                        F("e", "F.do amm.fabbricati", lato="R"), F("f", "FONDO SVALUTAZIONE CREDITI", lato="R"),
                        F("g", "Ammortamenti accumulati impianti", lato="R"), F("h", "F/AMM.COSTI IMPIANTO", lato="R"),
                        F("i", "F/DO RISCHI SU CREDITI TASSATO", lato="R"), F("j", "-F.Amm.ord.Consul Alfa", lato="R")],
                       chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert all("sp03.F" not in p[k]["enum"] for k in "abcd")
    assert all("sp03.F" in p[k]["enum"] for k in "efghij")     # «rischi su crediti» e' la svalutazione crediti


def test_fondo_con_virgola_o_punti_doppi_e_un_contro_conto():
    # giro4 di dicembre: «F,DO AMM.» e «F..DO AMM.» non erano riconosciuti come fondo, il modello li metteva nel
    # passivo (nel capitale) e immobilizzazioni e netto restavano gonfiati dello stesso importo, a bilancio quadrato
    finto = Finto("X")
    c.classifica_macro([F("a", "F,DO AMM. AUTOCARRI E SIMILI", lato="R"),
                        F("b", "F..DO AMM. AUTOVETTURE, MOTOCICL", lato="R"),
                        F("c", "F , DI AMM. ATTREZZATURE", lato="R")],
                       chiama_json=finto)
    p = finto.chiamate[0][1]["properties"]
    assert all("sp03.F" in p[k]["enum"] for k in "abc")


def test_testa_del_fondo_con_virgola_o_punti_doppi_si_toglie():
    from importers.lettore._ereditati import FONDO_AMM_HEAD_RE
    assert FONDO_AMM_HEAD_RE.sub("", "F,DO AMM. AUTOCARRI", count=1) == "AUTOCARRI"
    assert FONDO_AMM_HEAD_RE.sub("", "F..DO AMM. AUTOVETTURE", count=1) == "AUTOVETTURE"
    assert FONDO_AMM_HEAD_RE.sub("", "F.DO AMM.TO IMPIANTI", count=1) == "IMPIANTI"


# --- Fase 5, Task 6: la scadenza stampata, completa e anche sui crediti ---

def test_scadenza_stampata_nelle_forme_dei_gestionali():
    assert c.scadenza_stampata("MUTUI MEDIO LUNGO TERMIN") == "O"           # troncato dalla colonna
    assert c.scadenza_stampata("Finanziamenti medio-lungo") == "O"
    assert c.scadenza_stampata("DEBITI V/BANCHE >12 MESI") == "O"
    assert c.scadenza_stampata("Debiti v/banche > 12 mesi") == "O"
    assert c.scadenza_stampata("Crediti oltre l'esercizio successivo") == "O"
    assert c.scadenza_stampata("Crediti diversi (OE)") == "O"
    assert c.scadenza_stampata("Debiti < 12 mesi") == "E"
    assert c.scadenza_stampata("Prestiti a breve termin") == "E"
    assert c.scadenza_stampata("Crediti (EE)") == "E"
    assert c.scadenza_stampata("Crediti verso clienti") is None


def test_scadenza_abbreviata_o_troncata_dalla_colonna():
    # P1.1 di OMNI (budget_700, situazione a sezioni contrapposte): sei finanziamenti «OLTRE» finivano tutti a breve
    assert c.scadenza_stampata("FINANZ. BANCA ALFA OLTRE ESERC. SUCC.") == "O"
    assert c.scadenza_stampata("BANCA BETA FINANZ. OLTRE L'ESERC. SU") == "O"
    assert c.scadenza_stampata("BANCA GAMMA C/FINANZ. OLTRE ESERC.") == "O"
    assert c.scadenza_stampata("BANCA ALFA FINANZ.N.12345678 OLTRE") == "O"
    assert c.scadenza_stampata("BANCA DELTA FINANZ. ENTRO ESERC. SUCC") == "E"
    assert c.scadenza_stampata("BANCA GAMMA C/FINANZ. ENTRO ESERCIZIO") == "E"
    assert c.scadenza_stampata("BANCA ALFA FINANZ.N.12345678 ENTRO") == "E"
    assert c.scadenza_stampata("CENTRO DI COSTO") is None
    assert c.scadenza_stampata("UTILE ESERCIZIO PRECEDENTE") is None
    assert c.scadenza_stampata("OLTRE SERVIZI SRL") is None


def test_credito_senza_scadenza_stampata_entro_e_con_oltre_oltre():
    foglie = [F("a", "Crediti v/clienti"), F("b", "Crediti diversi (OE)"), F("c", "Depositi a garanzia oltre 12 mesi"),
              F("d", "Cliente Rossi", antenati=("CREDITI V/CLIENTI >12 MESI",))]
    classi = {"a": _M("sp07", dettaglio="sp07a"), "b": _M("sp06"), "c": _M("sp06"), "d": _M("sp06")}
    out, scelte = c.scadenza_dei_crediti(foglie, classi)
    assert (out["a"].macro, out["a"].dettaglio) == ("sp06", "sp06a")
    assert out["b"].macro == "sp07" and out["c"].macro == "sp07" and out["d"].macro == "sp07"
    assert len(scelte) == 4 and classi["a"].macro == "sp07"     # copie, scelte dichiarate


def test_scadenza_dei_crediti_non_tocca_legale_rettifiche_ne_altre_macro():
    foglie = [F("a", "Crediti", percorso="SPA.C.II.1.O"), F("b", "Fondo svalutazione crediti", lato="R"),
              F("c", "Cassa")]
    classi = {"a": _M("sp07", "legale", "sp07a"), "b": c.Classe("sp07", None, "modello", rettifica="SPA.C.II.F"),
              "c": _M("sp09")}
    out, scelte = c.scadenza_dei_crediti(foglie, classi)
    assert out == classi and scelte == []


# --- Fase 5, Task 7: le regole del proprietario nelle istruzioni (interruttore IMPORT_REGOLE_NEL_PROMPT) ---

from importers.lettore import regole_proprietario as rp  # noqa: E402


class _Sistema(Finto):
    def __call__(self, system, messaggi, schema, *, max_tokens, timeout):
        self.sistemi = getattr(self, "sistemi", []) + [system]
        return super().__call__(system, messaggi, schema, max_tokens=max_tokens, timeout=timeout)


def _costo():
    return F("a", "Sopravvenienze passive", lato="U", sezione="CE", verso="costo")


def test_regole_spente_prompt_e_classi_di_prima(monkeypatch):
    monkeypatch.setenv("IMPORT_REGOLE_NEL_PROMPT", "0")
    finto = _Sistema("ce12")
    c.classifica_macro([_costo()], chiama_json=finto)
    assert finto.sistemi == [c.PROMPT_MACRO]
    assert "ce19" in finto.chiamate[0][1]["properties"]["a"]["enum"]


def test_regole_accese_nel_prompt_senza_la_frase_contraria_a_p6(monkeypatch):
    monkeypatch.setenv("IMPORT_REGOLE_NEL_PROMPT", "1")
    finto = _Sistema("ce12")
    c.classifica_macro([_costo()], chiama_json=finto)
    sistema = finto.sistemi[0]
    assert rp.FRASE_CONTRARIA_A_P6 in c.PROMPT_MACRO and rp.FRASE_CONTRARIA_A_P6 not in sistema
    assert rp.FRASE_SENZA_FORNITORE in sistema       # il fornitore a saldo dare resta un saldo a lato invertito
    assert all(f"({sigla})" in sistema for sigla, _ in rp.REGOLE_MACRO)
    assert sistema.rstrip().endswith("Rispondi solo con un JSON {id: codice}.")
    enum = finto.chiamate[0][1]["properties"]["a"]["enum"]
    assert "ce18" not in enum and "ce19" not in enum and "ce12" in enum      # D6


def test_regole_accese_nel_prompt_dei_dettagli(monkeypatch):
    monkeypatch.setenv("IMPORT_REGOLE_NEL_PROMPT", "1")
    finto = _Sistema("sp16b")
    f = F("a", "Debiti v/soci", lato="R")
    classi = {"a": _M("sp16")}
    c.classifica_dettagli([f], classi, chiama_json=finto)
    assert all(f"({sigla})" in finto.sistemi[0] for sigla, _ in rp.REGOLE_DETTAGLIO)
    assert classi["a"].dettaglio == "sp16b"


def test_regole_senza_nomi_di_clienti_ne_importi():
    import re
    testo = " ".join(t for _, t in rp.REGOLE_MACRO + rp.REGOLE_DETTAGLIO)
    assert not re.search(r"\d{1,3}\.\d{3}|\d+,\d{2}", testo)
    assert not re.search(r"\b(?:S\.?R\.?L|S\.?P\.?A)\b", testo, re.I)


# --- Fase 5, Task 8: il codice del conto come contesto della domanda e nella chiave della cache ---

def _FC(id, etichetta, codice, mastri=("SP", "DEBITI")):
    return Foglia(id, etichetta, codice, "R", "SP", Decimal(10), None, (), None, None, mastri)


def test_codice_del_conto_nel_contesto_e_nella_cache(monkeypatch):
    monkeypatch.setenv("IMPORT_REGOLE_NEL_PROMPT", "1")
    finto = Finto("sp16")
    c.classifica_macro([_FC("a", "Diversi", "2601001"), _FC("b", "Diversi", "4901003")], chiama_json=finto)
    testo = finto.chiamate[0][0][0]["content"]
    assert "codice: 2601001" in testo and "codice: 4901003" in testo     # due domande, non una


def test_codice_spento_una_domanda_per_nome_e_mastro(monkeypatch):
    monkeypatch.setenv("IMPORT_REGOLE_NEL_PROMPT", "0")
    finto = Finto("sp16")
    c.classifica_macro([_FC("a", "Diversi", "2601001"), _FC("b", "Diversi", "4901003")], chiama_json=finto)
    testo = finto.chiamate[0][0][0]["content"]
    assert "codice:" not in testo and len(finto.chiamate[0][1]["properties"]) == 1


def test_regole_accese_per_default(monkeypatch):
    monkeypatch.delenv("IMPORT_REGOLE_NEL_PROMPT", raising=False)
    assert rp.accese()
    finto = _Sistema("ce12")
    c.classifica_macro([_costo()], chiama_json=finto)
    assert finto.sistemi[0] == rp.prompt_macro(c.PROMPT_MACRO)


def test_scadenza_con_l_esercizio_troncato_in_coda():
    # «MUTUO IPOT.123 ES.OLTRE ES» (1705): «ES» in coda e' l'esercizio
    assert c.scadenza_stampata("MUTUO IPOT.123 ES.OLTRE ES") == "O"
    assert c.scadenza_stampata("FIN.BANCA ALFA OLTRE ES.") == "O"
    assert c.scadenza_stampata("MUTUO IPOT.123 ES.ENTRO ES") == "E"
    assert c.scadenza_stampata("FORNITORI ESTERI ES") is None
    assert c.scadenza_stampata("OLTRE ESPOSIZIONE") is None


def test_risultato_di_un_esercizio_precedente_e_netto_senza_modello():
    # Giro di dicembre 2026: «DIFFERENZA DA ESERCIZIO PRECEDENTE» stampata fra le attivita' (una perdita non ancora
    # destinata) non aveva nell'enum il netto in diminuzione e restava senza classe. Il nome la decide: utili
    # (perdite) portati a nuovo, dal lato della colonna.
    finto = Finto("X")
    out = c.classifica_macro([F("a", "DIFFERENZA DA ESERCIZIO PRECEDENTE", lato="L"),
                              F("p", "Utili esercizi precedenti", lato="R"),
                              F("i", "Imposte esercizio precedente", lato="R"),
                              F("k", "Sopravvenienze esercizi precedenti", lato="R", sezione="CE", verso="ricavo")],
                             chiama_json=finto)
    assert (out["a"].macro, out["a"].dettaglio, out["a"].rettifica, out["a"].fonte) == \
        ("sp12", "sp12g", "SPP.A.VIII", "regola")
    assert (out["p"].macro, out["p"].dettaglio, out["p"].rettifica) == ("sp12", "sp12g", None)
    chiesti = set(finto.chiamate[0][1]["properties"])
    assert chiesti == {"i", "k"}
    # un voto sui blocchi che non tornano non la tocca
    rivotate = c.rivota([F("a", "DIFFERENZA DA ESERCIZIO PRECEDENTE", lato="L")], out, chiama_json=Finto("sp06"))
    assert rivotate["a"].fonte == "regola"


def test_variazione_del_fondo_senza_cespite_e_un_fondo_senza_modello():
    # Decisione del proprietario 2026-12-22: «VARIAZ.FONDO AMM.TO» dal passivo e' un fondo delle immobilizzazioni (la
    # categoria la sceglie `componi`); una che nomina il cespite, o dall'attivo, resta al modello.
    finto = Finto("X")
    out = c.classifica_macro([F("v", "VARIAZ.FONDO AMM.TO AL 30/09", lato="R"),
                              F("n", "VARIAZ.FONDO AMM.TO IMPIANTI", lato="R"),
                              F("a", "VARIAZ.FONDO AMM.TO AL 30/09", lato="L")], chiama_json=finto)
    assert (out["v"].macro, out["v"].rettifica, out["v"].fonte) == ("sp03", "SPA.B.II.F", "regola")
    assert set(finto.chiamate[0][1]["properties"]) == {"n", "a"}
