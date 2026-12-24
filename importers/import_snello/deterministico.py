"""Deterministico prima di Qwen (Task 16, punto b).

Prima di qualunque lettura del modello, prova i parser deterministici del vecchio
importatore che il repo gia' usa per la route C/IV-CEE: se uno di loro riconosce il
documento e il suo risultato, dopo la verifica di questo percorso (le stesse regole di
``misura``/``tappa``: fondi gia' netti, nomi pieni di colonna, ``Decimal``, aggregati
coerenti), quadra con esito "ok" o "tappo", si adotta come risultato snello a zero
chiamate al modello. Se non si applica, solleva o non quadra, non si tocca nulla: il
chiamante prosegue col percorso Qwen di sempre. Mai un secondo tentativo dopo il primo
che si e' applicato (nessun sommare i due candidati).
"""
from __future__ import annotations

import re
from decimal import Decimal

from importers.import_snello.percorsi import NOMI
from importers.import_snello.verifica import misura, soglia, soglia_tappo, tappa

_C = Decimal("0.01")


def _adatta(dati: dict | None) -> dict:
    """Codici brevi (``sp03``, ``ce01``) o gia' pieni (``sp03_immob_materiali``) -> nomi
    pieni di colonna; una chiave con underscore (marcatore diagnostico del vecchio
    importatore: ``_plug_residual``, ``_unclassified_mass``, ``_netted_contra``,
    ``_skip_declared_reconcile``...) passa TALE E QUALE, mai un ``Decimal`` forzato
    (alcune sono bool o str) - stessa regola di ``_map_sc_keys`` in ``pdf_importer.py``
    (``if '_' in k: result[k] = v``), riusata qui via ``NOMI`` (percorsi.py) per non
    importare quel modulo (ciclo: pdf_importer importa import_snello). Un estrattore
    dichiara sempre le proprie chiavi diagnostiche, anche a zero: scartarle qui le
    farebbe leggere a valle come «pulito», non come «non lo so» (CLAUDE.md). Ogni
    altra chiave (totali dichiarati come ``totale_attivo``) non e' un campo sp*/ce* e
    si scarta, quella si, in silenzio."""
    if not dati:
        return {}
    out: dict = {}
    for k, v in dati.items():
        if v is None:
            continue
        if k.startswith("_"):
            out[k] = v
            continue
        pieno = k if k in NOMI.values() else NOMI.get(k)
        if pieno:
            out[pieno] = Decimal(v).quantize(_C)
    return out


def _verifica_bilancio(bs: dict, ce: dict, stampati: dict | None):
    """Le stesse regole di lean (misura/tappa/soglia). Forma sempre "bilancio": questi
    parser scrivono gia' sp13 come risultato dell'esercizio CORRENTE (mai il pregresso
    di un conto di netto) - mai l'euristica bilancio/verifica che ``importa()`` applica
    al percorso Qwen, che serve solo quando quella distinzione e' davvero incerta."""
    m = misura(bs, ce, stampati, forma="bilancio")
    s = soglia(m["attivo"])
    bs, ce, tappo, esito = tappa(bs, ce, m, s)
    return bs, ce, tappo, esito, m


def _ce_non_letto_dichiarato(bs: dict, m: dict, s: Decimal) -> bool:
    """Lo SP chiude al centesimo col risultato stampato e lo scarto CE/SP e' esattamente la
    massa che i totali stampati del conto economico dichiarano non letta
    (``_c8_risultato_stampato``: importi disegnati come grafica, budget_618/619). Una lettura
    cosi' e' vicina quanto puo' esserlo un testo che non contiene quegli importi: resta in
    gara col modello (Task 28) anche oltre la soglia, con l'avviso che la dichiara."""
    massa = bs.get("_ce_massa_non_letta")
    if massa is None:
        return False
    tol = Decimal("0.05")
    return (abs(m["scarto_sp"]) <= tol and abs(m["scarto_stampati"]) <= s
            and abs(m["scarto_ce"] - Decimal(massa)) <= tol)


def _verifica_che_non_pareggia(bs: dict, m: dict) -> dict | None:
    """Il bilancio di verifica stampa totali di sezione il cui dare (attivita' + costi) non
    pareggia l'avere (passivita' + ricavi), e lo scarto Attivo/Passivo della lettura e'
    esattamente quella differenza, col CE che torna: la contraddizione e' del documento."""
    dare, avere = bs.get("_verifica_dare"), bs.get("_verifica_avere")
    if dare is None or avere is None:
        return None
    tol = Decimal("0.05")
    differenza = Decimal(dare) - Decimal(avere)
    if abs(differenza) <= tol or abs(m["scarto_ce"]) > tol or abs(m["scarto_stampati"]) > tol:
        return None
    if abs(m["scarto_sp"] - differenza) > tol:
        return None
    return {"tipo": "verifica", "dare": str(Decimal(dare)), "avere": str(Decimal(avere)),
            "differenza": str(differenza)}


_ETICHETTA_RISULTATO = re.compile(r"(?:utile|perdita|eccedenza|avanzo|disavanzo)\b")
_TOLLERANZA_RISULTATI = Decimal("0.05")


def _importo_it(v: Decimal) -> str:
    return f"{abs(v):,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")


def risultati_del_documento(file_path: str) -> dict | None:
    """I due risultati d'esercizio che una situazione contabile stampa, quando differiscono: quello dello stato
    patrimoniale (totale attivita' - totale passivita', il passivo stampato senza il risultato, che sta accanto al
    pareggio) e quello del conto economico (totale ricavi - totale costi). Ciascuno conta solo se il documento lo
    stampa anche su una riga di risultato («Eccedenza (Utile)», «Utile d'esercizio», «Perdita ...»), entro 80
    caratteri dall'etichetta: dal testo, mai dal modello. None se manca un totale, se coincidono o se uno dei due non
    e' stampato come risultato (decisione del proprietario 2026-12-22, n. 3: «utile SP diverso da utile CE, entrambi
    letti dal testo»)."""
    try:
        import unicodedata

        from importers.pdf_extractor_llm import _declared_control_totals, _extract_full_text
        t = _declared_control_totals(file_path)
        a, p, c, r = (t.get(k) for k in ("attivo", "passivo", "costi", "ricavi"))
        if a is None or p is None or c is None or r is None:
            return None
        u_sp, u_ce = Decimal(a) - Decimal(p), Decimal(r) - Decimal(c)
        if abs(u_sp - u_ce) <= _TOLLERANZA_RISULTATI or not u_sp or not u_ce:
            return None
        testo = _extract_full_text(file_path).lower()
        testo = "".join(ch for ch in unicodedata.normalize("NFKD", testo) if not unicodedata.combining(ch))
    except Exception:
        return None

    def stampato(v: Decimal) -> bool:
        importo = _importo_it(v)
        return any(importo in testo[m.end(): m.end() + 80] for m in _ETICHETTA_RISULTATO.finditer(testo))

    if not (stampato(u_sp) and stampato(u_ce)):
        return None
    return {"sp": u_sp.quantize(_C), "ce": u_ce.quantize(_C)}


def _risultati_che_non_coincidono(m: dict, risultati: dict | None) -> dict | None:
    """Il documento stampa nello stato patrimoniale un risultato diverso da quello del conto economico
    (``risultati_del_documento``) e la lettura lo riproduce al centesimo: sp13 e' il risultato del conto economico,
    il CE torna, e lo scarto Attivo/Passivo e' esattamente la differenza fra i due risultati. La contraddizione e' del
    documento (decisione del proprietario 2026-12-22, n. 3): si importa com'e', con l'avviso coi due risultati."""
    if not risultati:
        return None
    tol = _TOLLERANZA_RISULTATI
    sp, ce = Decimal(risultati["sp"]), Decimal(risultati["ce"])
    if abs(m["scarto_ce"]) > tol or abs(Decimal(m["sp13"]) - ce) > tol:
        return None
    if abs(m["scarto_sp"] - (sp - ce)) > tol:
        return None
    return {"tipo": "risultato", "sp": str(sp), "ce": str(ce), "differenza": str(abs(sp - ce).quantize(_C))}


def _voci_che_il_documento_non_stampa(m: dict, gruppi: list[dict] | None) -> dict | None:
    """Il documento stampa un gruppo dello stato patrimoniale piu' alto delle voci che elenca (i ratei e i risconti,
    che il prospetto non ha: ``prospetto_analisi``), e lo scarto Attivo/Passivo della lettura e' esattamente quella
    massa, col CE che torna: ne' una rilettura ne' un tappo la trovano. Si importa com'e', con l'avviso che nomina i
    gruppi: li completa l'utente (stessa regola dei costi della produzione non dettagliati, 2026-11-23)."""
    if not gruppi:
        return None
    mancano = {"attivo": Decimal(0), "passivo": Decimal(0)}
    for g in gruppi:
        mancano[g["lato"]] += Decimal(g["mancano"])
    tol = soglia_tappo()        # importi in euro interi: gli arrotondamenti delle voci
    if abs(m["scarto_ce"]) > tol or abs(m["scarto_sp"] - (mancano["passivo"] - mancano["attivo"])) > tol:
        return None
    return {"tipo": "voci_non_stampate", "gruppi": gruppi}


def _esito(nome: str, bs_raw: dict, ce_raw: dict, stampati_raw: dict | None, *,
           documento: str | None = None, voci_non_stampate: list[dict] | None = None) -> dict:
    """Il cancello di adozione di ogni lettore deterministico. ``documento`` (il percorso del PDF) solo per i lettori
    di elenchi di conti: serve a riconoscere i due risultati stampati che si contraddicono
    (``risultati_del_documento``), letti solo quando la lettura non quadra. ``voci_non_stampate``: i gruppi che il
    documento stampa piu' alti delle loro voci (``_voci_che_il_documento_non_stampa``)."""
    bs, ce = _adatta(bs_raw), _adatta(ce_raw)
    if not bs or not ce:
        # Il candidato non ha restituito nulla: e' "vuoto", non "oltre soglia" (Task 25: la
        # diagnostica non deve far pensare a una quadratura mancata dove non c'e' stata lettura).
        return {"adottato": False, "parser": nome, "esito": "vuoto"}
    stampati = {k: v for k, v in (stampati_raw or {}).items() if v is not None} or None
    bs, ce, tappo, esito, m = _verifica_bilancio(bs, ce, stampati)
    massa = Decimal(bs.get("_unclassified_mass", 0) or 0)
    s = soglia(m["attivo"])
    if esito not in ("ok", "tappo"):
        if esito == "vuoto":
            return {"adottato": False, "parser": nome, "esito": "vuoto"}
        contraddizione = _verifica_che_non_pareggia(bs, m) or _voci_che_il_documento_non_stampa(m, voci_non_stampate)
        if contraddizione is None and documento and massa <= s:
            contraddizione = _risultati_che_non_coincidono(m, risultati_del_documento(documento))
        if contraddizione and massa <= s:
            # il documento si contraddice da solo e la lettura lo riproduce al centesimo:
            # ne' una rilettura ne' un tappo possono aiutare (decisione del proprietario,
            # 2026-10-02/06): si importa com'e', squadrato, con l'avviso che cita i totali
            return {"adottato": True, "parser": nome, "esito": "squadrato", "bs": bs, "ce": ce,
                    "tappo": None, "misura": m, "causa": "documento_sbilanciato",
                    "contraddizioni": [contraddizione]}
        if massa > s:
            # Task 28 fix 1: la massa non classificata si controlla PRIMA - una lettura di cui
            # non ci si fida non e' mai un ripiego, sbilanciata o no.
            return {"adottato": False, "parser": nome, "esito": "massa_non_classificata",
                    "unclassified_mass": str(massa.quantize(_C))}
        out = {"adottato": False, "parser": nome, "esito": "oltre_soglia"}
        # Task 28 (fix 2): ripiego solo per una lettura VICINA - il peggiore scarto entro la
        # soglia relativa (il vecchio limite del tappo, max(100 euro, 0,1% dell'attivo)). Una
        # lettura lontana non prende il posto del ripiego sull'importatore vecchio.
        peggiore = max(abs(m["scarto_sp"]), abs(m["scarto_ce"]), abs(m["scarto_stampati"]))
        if peggiore <= s or _ce_non_letto_dichiarato(bs, m, s):
            # SENZA tappo (tappa() non l'ha toccata); vuoto/errore/reso falliti non portano nulla.
            out["lettura"] = {"bs": bs, "ce": ce, "misura": m}
        return out
    # Ruling (a), Task 18 (2026-09-27): quadrare da solo non basta piu'. Un candidato
    # bilanciato la cui massa non classificata (dichiarata dal parser sottostante, mai un
    # hardcoded zero) supera la STESSA soglia che verifica.tappa() usa per lo scarto
    # (max(100 euro, 0,1% dell'attivo)) non si adotta: e' un fallback che ha gia' contato la
    # massa una volta (il foglio quadra), ma quella massa puo' comunque attraversare un
    # aggregato (ce05 finito in ce06, personale in ce08d, sp03 in sp03d, ce02/ce03 in ce10 -
    # banco TM-BUSINESS 589/590, 2026-09-27: Qwen li classificava bene in ~23s, il
    # deterministico invece li dichiarava "puliti" a zero chiamate). La massa resta
    # dichiarata (mai scartata), solo non best-effort-adottata: il chiamante prosegue col
    # percorso Qwen di oggi, invariato.
    if massa > s:
        return {"adottato": False, "parser": nome, "esito": "massa_non_classificata",
                "unclassified_mass": str(massa.quantize(_C))}
    return {"adottato": True, "parser": nome, "esito": esito, "bs": bs, "ce": ce,
            "tappo": tappo, "misura": m}



# Nome pubblico del cancello di adozione: lo usa anche il percorso del lettore (importers/lettore/percorso.py).
esito = _esito


def _precedente_con_tappo(nome: str, esito: dict) -> None:
    """L'anno precedente di un lettore che riproduce i totali stampati colonna per colonna (reso XBRL, schema
    di legge generico) passa dalla stessa verifica dell'anno corrente: uno scarto entro il tappo (10 euro,
    arrotondamenti del documento) si chiude dichiarato (``tappo_precedente``), come per l'anno corrente.
    Prima l'anno precedente si salvava squadrato di pochi euro senza avviso (dicembre 2026). Oltre il
    tappo nulla cambia: la lettura resta quella del lettore."""
    if not esito.get("prior_bs") or not esito.get("prior_ce"):
        return
    prova = _esito(nome, esito["prior_bs"], esito["prior_ce"], None)
    if prova.get("adottato") and prova.get("esito") == "tappo" and prova.get("tappo"):
        esito["prior_bs"], esito["prior_ce"] = dict(prova["bs"]), prova["ce"]
        esito["prior_bs"]["_plug_residual"] = (Decimal(esito["prior_bs"].get("_plug_residual", 0) or 0)
                                               + Decimal(prova["tappo"].get("importo", 0) or 0))
        esito["tappo_precedente"] = prova["tappo"]


def _prova_xbrl_reso(file_path: str) -> dict | None:
    """Il PDF reso da un XBRL depositato (Task 25): tassonomia nel piede di pagina, prospetti come
    elenco di righe, totali stampati che il lettore deve riprodurre al centesimo
    (``xbrl_reso_parser``: nessuna tolleranza, nessun tappo). None se il documento non e' di
    questa famiglia. Un candidato che non chiude e' rifiutato nominando il controllo fallito
    (``rifiuto``) e la ricerca prosegue come prima; uno che chiude passa comunque dalle STESSE
    regole di adozione degli altri (``_esito``), e porta con se' l'anno precedente e i dettagli
    letti dal prospetto e dalla nota (nessuna lettura del modello, mai)."""
    from importers.xbrl_reso_parser import estrai, riconosci

    if not riconosci(file_path):
        return None
    candidato = estrai(file_path)
    if candidato is None:
        return None
    if not candidato["adottabile"]:
        return {"adottato": False, "parser": "xbrl_reso_parser", "esito": "oltre_soglia",
                "rifiuto": candidato["rifiuto"]}
    esito = _esito("xbrl_reso_parser", candidato["bs"], candidato["ce"], candidato["stampati"])
    esito["dettagli"] = candidato["dettagli"]
    esito["ignoti"] = candidato["ignoti"]
    if esito["adottato"] and candidato["prior_bs"] is not None:
        esito["prior_bs"] = _adatta(candidato["prior_bs"])
        esito["prior_ce"] = _adatta(candidato["prior_ce"])
        _precedente_con_tappo("xbrl_reso_parser", esito)
    esito["prior_stato"] = candidato["prior_stato"]
    if len(candidato["anni"]) > 1:
        esito["anno_precedente"] = candidato["anni"][1]
    if candidato.get("prior_rifiuto"):
        esito["prior_rifiuto"] = candidato["prior_rifiuto"]
    return esito


def _prova_schema_codici(file_path: str) -> dict | None:
    """Schema di legge con il percorso come codice di riga ("1.B.2", "3.B.9.a", budget_1331):
    None se il documento non e' di questa famiglia; altrimenti le stesse regole di adozione
    degli altri lettori, sui totali di attivo e passivo stampati."""
    from importers.schema_codici_parser import estrai

    letto = estrai(file_path)
    if letto is None:
        return None
    esito = _esito("schema_codici", letto["bs"], letto["ce"], letto.get("stampati"))
    if esito["adottato"]:
        prior_bs, prior_ce = letto.get("prior_bs"), letto.get("prior_ce")
        if prior_bs and prior_ce:
            precedente = _esito("schema_codici", prior_bs, prior_ce, letto.get("prior_stampati"))
            if precedente["adottato"] and precedente["esito"] == "ok":
                esito["prior_bs"], esito["prior_ce"] = precedente["bs"], precedente["ce"]
                esito["prior_stato"] = "letto"
            else:
                esito["prior_stato"] = "scartato"
        else:
            esito["prior_stato"] = "assente"
    return esito


def _prova_schema_etichette(file_path: str) -> dict | None:
    """Schema di legge col percorso nell'etichetta ("Situazione contabile riclassificata
    dettagliata": "B.I.2) Costi di sviluppo", BILAQ, detail_riclass): None se il documento non
    e' di questa famiglia; un anno il cui totale stampato non torna e' rifiutato nominando quel
    totale; altrimenti le stesse regole di adozione degli altri lettori."""
    from importers.schema_etichette_parser import estrai

    letto = estrai(file_path)
    if letto is None:
        return None
    if letto.get("bs") is None or letto.get("ce") is None:
        return {"adottato": False, "parser": "schema_etichette", "esito": "oltre_soglia",
                "rifiuto": letto.get("rifiuto")}
    esito = _esito("schema_etichette", letto["bs"], letto["ce"], letto.get("stampati"))
    if esito["adottato"]:
        prior_bs, prior_ce = letto.get("prior_bs"), letto.get("prior_ce")
        if prior_bs and prior_ce:
            precedente = _esito("schema_etichette", prior_bs, prior_ce, letto.get("prior_stampati"))
            if precedente["adottato"] and precedente["esito"] == "ok":
                esito["prior_bs"], esito["prior_ce"] = precedente["bs"], precedente["ce"]
                esito["prior_stato"] = "letto"
            else:
                esito["prior_stato"] = "scartato"
        else:
            esito["prior_stato"] = "assente"
            if letto.get("prior_rifiuto"):
                esito["prior_rifiuto"] = letto["prior_rifiuto"]
    return esito


def _prova_standard_ivcee(file_path: str) -> dict | None:
    """Schema di legge a colonne comparative, o compatto a colonna unica (Task 23):
    ``has_comparative_ivcee_columns`` falso non significa piu' "non provarci" - vuol
    dire solo che il documento non ha due colonne affiancate, e il modulo ha gia' un
    ramo compatto (``_parse_compact_balance``/``_parse_compact_income``, dietro
    ``extract_standard_ivcee_balances``/``_income``) che quel caso lo tenta comunque,
    con la stessa garanzia "il totale stampato decide" e gli stessi controlli
    incrociati. Se anche il ramo compatto non riconosce il documento (nessuna
    "stato patrimoniale"/incrocio a colonna singola), i due extract tornano
    ``None`` e qui si ritorna ``None``: mai bloccare situazione_contabile_parser
    per un documento che questo parser non ha nemmeno provato a leggere."""
    from importers.standard_ivcee_parser import (
        extract_standard_ivcee_balances,
        extract_standard_ivcee_income,
        has_comparative_ivcee_columns,
    )

    comparativo = has_comparative_ivcee_columns(file_path)
    bs_raw, prior_bs_raw = extract_standard_ivcee_balances(file_path)
    ce_raw, prior_ce_raw = extract_standard_ivcee_income(file_path)
    if bs_raw is None or ce_raw is None:
        if not comparativo:
            return None
        return {"adottato": False, "parser": "standard_ivcee_parser", "esito": "vuoto"}
    stampati = {"totale_attivo": bs_raw.get("totale_attivo"),
                "totale_passivo": bs_raw.get("totale_passivo")}
    esito = _esito("standard_ivcee_parser", bs_raw, ce_raw, stampati)
    if esito["adottato"] and comparativo:
        _con_precedente(esito, prior_bs_raw, prior_ce_raw)
    return esito


def _con_precedente(esito: dict, prior_bs_raw: dict | None, prior_ce_raw: dict | None) -> None:
    """La colonna comparativa del parser standard accompagna l'anno corrente adottato (#60).

    Stesse regole dell'anno corrente (``_esito``), ma solo un esito "ok": un tappo sull'anno
    precedente non avrebbe dove essere dichiarato (``_plug_residual`` e' dell'anno corrente),
    quindi un precedente che chiude solo col tappo si scarta, e lo si dice. Il precedente non
    letto (layout che non lo separa dallo scostamento) resta "assente": l'avviso all'utente lo
    aggiunge ``pdf_importer`` per ogni percorso."""
    if prior_bs_raw is None or prior_ce_raw is None:
        esito["prior_stato"] = "assente"
        return
    stampati = {"totale_attivo": prior_bs_raw.get("totale_attivo"),
                "totale_passivo": prior_bs_raw.get("totale_passivo")}
    precedente = _esito("standard_ivcee_parser", prior_bs_raw, prior_ce_raw, stampati)
    if precedente["adottato"] and precedente["esito"] == "ok":
        esito["prior_bs"], esito["prior_ce"] = precedente["bs"], precedente["ce"]
        esito["prior_stato"] = "letto"
    else:
        esito["prior_stato"] = "scartato"
        esito["prior_rifiuto"] = {"controllo": precedente["esito"],
                                  **({"unclassified_mass": precedente["unclassified_mass"]}
                                     if "unclassified_mass" in precedente else {})}


def _prova_schema_con_dettaglio(file_path: str) -> dict | None:
    """Schema di legge con dettaglio conti (Task 24; budget_313, budget_352): le macro voci si
    leggono dalle sole didascalie con importo, le righe con codice conto non entrano mai nella
    lettura (``extract_ivcee_didascalie``). Stesse regole di adozione dei parser standard (lo
    stesso ``_esito``: quadratura entro soglia e massa non classificata sotto soglia), nessuna
    nuova. None se il documento non porta righe-conto (non e' questa famiglia: lo leggono i
    parser di sempre); non adottato se le didascalie non chiudono sui totali stampati."""
    from importers.standard_ivcee_parser import _MIN_ACCOUNT_ROWS, extract_ivcee_didascalie

    bs_raw, ce_raw, conti = extract_ivcee_didascalie(file_path)
    if conti < _MIN_ACCOUNT_ROWS:
        return None
    if bs_raw is None or ce_raw is None:
        return {"adottato": False, "parser": "schema_legge_con_dettaglio", "esito": "vuoto",
                "conti_esclusi": conti}
    stampati = {"totale_attivo": bs_raw.get("totale_attivo"),
                "totale_passivo": bs_raw.get("totale_passivo")}
    esito = _esito("schema_legge_con_dettaglio", bs_raw, ce_raw, stampati)
    esito["conti_esclusi"] = conti
    return esito


def _prova_situazione_contabile(file_path: str, ocr_text: str | None) -> dict | None:
    """Bilancio di verifica / situazione contabile (AGO, DEPI, TeamSystem, contrapposte,
    a colonna unica...): None se il documento non e' nemmeno riconosciuto come tale,
    altrimenti l'esito di questo solo estrattore (che al suo interno sceglie da solo,
    come fa oggi la route C, quale dei suoi sotto-formati applicare)."""
    from importers.situazione_contabile_parser import (
        extract_situazione_contabile,
        is_contrapposte_file,
        is_situazione_contabile,
    )

    testo = ocr_text
    if not testo:
        import fitz
        try:
            with fitz.open(file_path) as documento:
                testo = "\n".join(pagina.get_text() for pagina in documento)
        except Exception:
            testo = ""
    if not (is_situazione_contabile(testo) or is_contrapposte_file(file_path)):
        return None
    bs_raw, ce_raw, _, _ = extract_situazione_contabile(
        file_path, return_prior=True, text_override=testo or None)
    if not bs_raw or not ce_raw:
        return {"adottato": False, "parser": "situazione_contabile_parser", "esito": "vuoto"}
    return _esito("situazione_contabile_parser", bs_raw, ce_raw, None, documento=file_path)


def _tentativo_classico(file_path: str, ocr_text: str | None = None) -> dict:
    """Prova, in ordine, un solo parser deterministico applicabile: il primo che si
    applica decide (mai i due sommati, mai un secondo tentativo dopo il primo). Ritorna
    sempre un dict con almeno ``adottato``/``parser``/``esito``; ``esito`` pubblico e'
    uno tra "ok"/"tappo" (adottato) o "non_applicabile"/"errore"/"oltre_soglia"/
    "massa_non_classificata" (non adottato) - mai una terza via. Su "massa_non_classificata"
    il dict porta anche ``unclassified_mass`` (stringa Decimal): la massa non scompare, solo
    non basta a se stessa per l'adozione (ruling a, Task 18)."""
    # Ordine (Task 24): parser standard, poi lo schema di legge con dettaglio conti, poi la
    # situazione contabile. Il parser standard che SI APPLICA ma non quadra chiude la ricerca
    # come prima (mai due candidati sommati); lo schema con dettaglio entra solo quando il
    # parser standard non ha adottato, e se anch'esso non adotta la ricerca prosegue esattamente
    # come prima verso la situazione contabile: un bilancio di verifica vero non ha didascalie
    # di legge con importo e non lo vede mai.
    try:
        codici = _prova_schema_codici(file_path)
    except Exception:
        codici = None
    if codici is not None and codici["adottato"]:
        return codici
    try:
        etichette = _prova_schema_etichette(file_path)
    except Exception:
        etichette = None
    if etichette is not None and etichette["adottato"]:
        return etichette
    try:
        standard = _prova_standard_ivcee(file_path)
    except Exception:
        return {"adottato": False, "parser": "standard_ivcee_parser", "esito": "errore"}
    if standard is not None and standard["adottato"]:
        return standard
    try:
        con_dettaglio = _prova_schema_con_dettaglio(file_path)
    except Exception:
        con_dettaglio = None
    if con_dettaglio is not None and con_dettaglio["adottato"]:
        return con_dettaglio
    # Un parser standard che non ha letto nulla ("vuoto": colonne comparative viste in un
    # bilancio di verifica, STB 30/06/2026) non si e' applicato: la ricerca prosegue verso
    # la situazione contabile, che quel documento lo legge e lo quadra.
    if standard is not None and standard.get("esito") != "vuoto":
        return standard
    try:
        esito = _prova_situazione_contabile(file_path, ocr_text)
    except Exception:
        return {"adottato": False, "parser": "situazione_contabile_parser", "esito": "errore"}
    if esito is not None:
        return esito
    if standard is not None:
        return standard
    return {"adottato": False, "parser": None, "esito": "non_applicabile"}


def _prova_fonti(file_path: str) -> dict | None:
    """Le prove incrociate sui totali stampati del vecchio importatore che non chiamano alcun
    modello (``extract_deterministic_source_candidates``: percorsi di legge, subtotali di legge,
    mastri fisici AGO). Prima di questo l'importatore non le provava, e un documento che il
    vecchio importatore leggeva a zero chiamate andava al modello. Stesse regole di adozione."""
    from importers.source_reconciliation import extract_deterministic_source_candidates

    candidati = extract_deterministic_source_candidates(file_path)
    if not candidati or candidati[0][0] is None or candidati[0][1] is None:
        return None
    metodo = (candidati[0][2] or {}).get("method", "") if len(candidati[0]) > 2 else ""
    nome = "fonti_ago" if "ago" in str(metodo) else "fonti_legge"
    esito = _esito(nome, candidati[0][0], candidati[0][1], None, documento=file_path)
    if esito["adottato"]:
        if len(candidati) > 1 and candidati[1][0] is not None and candidati[1][1] is not None:
            precedente = _esito(nome, candidati[1][0], candidati[1][1], None)
            if precedente["adottato"] and precedente["esito"] == "ok":
                esito["prior_bs"], esito["prior_ce"] = precedente["bs"], precedente["ce"]
                esito["prior_stato"] = "letto"
            else:
                esito["prior_stato"] = "scartato"
        else:
            esito["prior_stato"] = "assente"
    return esito


def _prova_schema_generico(file_path: str) -> dict | None:
    """Lo schema di legge di un gestionale qualunque (``schema_legge_generico``): stessa forma e
    stesse regole del PDF reso da XBRL - ogni totale stampato riprodotto, poi ``_esito``."""
    from importers.schema_legge_generico import estrai

    candidato = estrai(file_path)
    if candidato is None:
        return None
    if not candidato["adottabile"]:
        return {"adottato": False, "parser": "schema_legge_generico", "esito": "oltre_soglia",
                "rifiuto": candidato["rifiuto"]}
    esito = _esito("schema_legge_generico", candidato["bs"], candidato["ce"], candidato["stampati"])
    esito["avvisi"] = list(candidato.get("avvisi") or [])
    esito["conti_sospetti"] = list(candidato.get("conti_sospetti") or [])
    esito["da_rivedere"] = list(candidato.get("da_rivedere") or [])
    esito["ignoti"] = candidato.get("ignoti")
    esito["prior_stato"] = candidato.get("prior_stato")
    if esito["adottato"] and candidato.get("prior_bs") is not None:
        esito["prior_bs"] = _adatta(candidato["prior_bs"])
        esito["prior_ce"] = _adatta(candidato["prior_ce"])
        _precedente_con_tappo("schema_legge_generico", esito)
    if len(candidato.get("anni") or []) > 1:
        esito["anno_precedente"] = candidato["anni"][1]
    if candidato.get("prior_rifiuto"):
        esito["prior_rifiuto"] = candidato["prior_rifiuto"]
    return esito


def _prova_prospetto_sintetico(file_path: str) -> dict | None:
    """Prospetto CEE sintetico a una colonna, con le voci di legge appiattite
    (``prospetto_sintetico``): ogni totale stampato riprodotto, il totale di una voce senza
    dettaglio nel sotto-campo "altri" della sua famiglia (le approssimazioni stanno nel report),
    poi ``_esito``. None se il documento non e' di questa famiglia."""
    from importers.prospetto_sintetico import estrai

    letto = estrai(file_path)
    if letto is None:
        return None
    if letto.get("bs") is None:
        return {"adottato": False, "parser": "prospetto_sintetico", "esito": "oltre_soglia",
                "rifiuto": letto.get("rifiuto")}
    esito = _esito("prospetto_sintetico", letto["bs"], letto["ce"], letto["stampati"])
    esito["approssimazioni"] = letto["approssimazioni"]
    esito["prior_stato"] = "assente"
    return esito


def _prova_prospetto_analisi(file_path: str) -> dict | None:
    """Il prospetto aggregato di una «Analisi di bilancio» di Formula Finance (``prospetto_analisi``), da solo o in
    coda al report intero. L'anno precedente passa dallo stesso cancello e si tiene solo se quadra senza tappo: uno
    sbilancio dichiarato non avrebbe dove stare sulla colonna comparativa."""
    from importers.prospetto_analisi import estrai

    letto = estrai(file_path)
    if letto is None:
        return None
    nome = "prospetto_analisi"
    if letto.get("bs") is None:
        return {"adottato": False, "parser": nome, "esito": "oltre_soglia", "rifiuto": letto.get("rifiuto")}
    esito = _esito(nome, letto["bs"], letto["ce"], letto["stampati"], voci_non_stampate=letto["voci_non_stampate"])
    esito["approssimazioni"] = letto["approssimazioni"]
    esito["prior_stato"] = "assente"
    prima = letto["precedente"]
    if prima is not None:
        esito["anno_precedente"] = prima["anno"]
        prova = (_esito(nome, prima["bs"], prima["ce"], prima["stampati"]) if "bs" in prima
                 else {"esito": prima["rifiuto"]["controllo"]})
        if prova.get("adottato") and prova["esito"] == "ok":
            esito["prior_bs"], esito["prior_ce"], esito["prior_stato"] = prova["bs"], prova["ce"], "letto"
        else:
            esito["prior_stato"], esito["prior_rifiuto"] = "scartato", {"controllo": prova["esito"]}
    return esito


# Dopo i lettori di sempre, che non hanno adottato: le prove incrociate e lo schema di legge
# generico. Vengono DOPO, cosi' un documento che i lettori di sempre adottano resta letto
# esattamente come prima.
_ULTIMI_LETTORI = (_prova_fonti, _prova_schema_generico, _prova_prospetto_sintetico, _prova_prospetto_analisi)


def tentativo(file_path: str, ocr_text: str | None = None) -> dict:
    esito = _tentativo(file_path, ocr_text)
    if esito["adottato"]:
        return esito
    for prova in _ULTIMI_LETTORI:
        try:
            altro = prova(file_path)
        except Exception as exc:
            altro = {"adottato": False, "parser": prova.__name__, "esito": "errore",
                     "errore": f"{type(exc).__name__}: {exc}"}
        if altro is not None and altro["adottato"]:
            altro["prima"] = {k: esito[k] for k in ("parser", "esito") if k in esito}
            return altro
        if altro is not None:
            esito.setdefault("altri_lettori", []).append(
                {k: altro[k] for k in ("parser", "esito", "rifiuto", "errore") if k in altro})
    return esito


def _tentativo(file_path: str, ocr_text: str | None = None) -> dict:
    """Come ``_tentativo_classico``, preceduto dal lettore del PDF reso da XBRL (Task 25): se il
    documento e' di quella famiglia ed e' adottabile si adotta, senza provare nient'altro (nessun
    secondo candidato sommato). Altrimenti la ricerca prosegue ESATTAMENTE come prima; un
    candidato riconosciuto ma non adottato lascia il suo motivo nel risultato (``xbrl_reso``),
    mai un silenzio. ``esito`` pubblico: oltre ai valori dichiarati sopra, "vuoto" per un
    candidato che non ha restituito nulla."""
    try:
        reso = _prova_xbrl_reso(file_path)
    except Exception as exc:
        # il ripiego resta, ma un difetto del lettore non deve essere invisibile
        reso = {"adottato": False, "parser": "xbrl_reso_parser", "esito": "errore",
                "errore": f"{type(exc).__name__}: {exc}"}
    if reso is not None and reso["adottato"]:
        return reso
    esito = _tentativo_classico(file_path, ocr_text)
    if reso is not None:
        esito = {**esito, "xbrl_reso": {k: reso[k] for k in ("esito", "rifiuto", "unclassified_mass", "errore") if k in reso}}
    return esito
