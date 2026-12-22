"""Schema di legge generico: le varianti di gestionale del giro di produzione di dicembre 2026.

Contesto (2026-12-22, giro1d, lotto 4): tre copie di uno stesso «BILANCIO CEE» a colonna unica e
uno schema «IV Direttiva» di uno studio, rifiutati dal lettore e finiti al modello con
sbilanci di milioni. Le regole, tutte generali:
- «T - Totale passivo»: la sigla col trattino davanti al totale non e' la didascalia;
- «Varie altre riserve 20» seguita da «a) altre riserve 19» e «b) Arrotondamento all'euro 1»:
  le lettere sono la scomposizione della riga, si sommano le lettere OPPURE la riga;
- «14) oneri diversi 40» con le sue lettere, poi «Totale costi della produzione»: il totale del
  titolo pendente si emette prima del totale della sezione che lo contiene;
- il codice completo della voce al posto dell'enumeratore («B.I.3», «C.II.5-bis», «B.9.a»,
  «C.16.d», «D.4»), con le voci mancanti («9)», «16)») aperte come intestazioni;
- «di cui esigibili oltre l'esercizio successivo» sotto una voce con importo: la sua scadenza;
- un debito stampato negativo e' un credito (regole D2/D12/D15 del proprietario, come il
  lettore): attivo e passivo salgono della stessa massa;
- una data seguita dalla virgola in testata e' una frase, non l'anno di una colonna.

Numeri e nomi inventati.

Run: python -m pytest tests/test_schema_legge_generico_gestionali.py -v
"""
from decimal import Decimal as D
from types import SimpleNamespace

from importers import schema_legge_generico as generico
from importers import xbrl_reso_parser as reso
from importers.mineru_adapter import MinerUCell, MinerURow, MinerUTable


def _tabella(righe, pagina=0):
    rows = tuple(
        MinerURow(cells=tuple(MinerUCell(text=t, row=i, column=j, page=pagina)
                              for j, t in enumerate(r)), page=pagina, source_block_id=f"b{i}")
        for i, r in enumerate(righe))
    return MinerUTable(html="", caption="", page=pagina, rows=rows)


INTESTAZIONE = ["", "31-12-2025"]

SP = _tabella([
    INTESTAZIONE,
    ["Stato patrimoniale"],
    ["Attivo"],
    ["B) Immobilizzazioni"],
    ["I - Immobilizzazioni immateriali"],
    ["B.I.3 Diritti di brevetto industriale", "300"],
    ["Totale B.I Immobilizzazioni immateriali", "300"],
    ["Totale immobilizzazioni", "300"],
    ["C) Attivo circolante"],
    ["II - Crediti"],
    ["C.II.5-bis Crediti tributari", "200"],
    ["di cui esigibili oltre l'esercizio successivo", "50"],
    ["Totale crediti", "200"],
    ["IV - Disponibilità liquide"],
    ["1) depositi bancari e postali", "1.500"],
    ["Totale disponibilità liquide", "1.500"],
    ["Totale attivo circolante", "1.700"],
    ["Totale attivo", "2.000"],
    ["Passivo"],
    ["A) Patrimonio netto"],
    ["I - Capitale", "1.000"],
    ["VI - Altre riserve, distintamente indicate"],
    ["Riserva straordinaria", "80"],
    ["Varie altre riserve", "20"],
    ["a) altre riserve", "19"],
    ["b) Arrotondamento all'euro", "1"],
    ["Totale altre riserve", "100"],
    ["IX - Utile (perdita) dell'esercizio", "150"],
    ["Totale patrimonio netto", "1.250"],
    ["D) Debiti"],
    ["D.4 Debiti verso banche", "900"],
    ["di cui esigibili oltre l'esercizio successivo", "600"],
    ["D.12 Debiti tributari", "-150"],
    ["Totale debiti", "750"],
    ["T - Totale passivo", "2.000"],
])

CE = _tabella([
    INTESTAZIONE,
    ["Conto economico"],
    ["A) Valore della produzione"],
    ["1) ricavi delle vendite e delle prestazioni", "1.000"],
    ["5) altri ricavi e proventi"],
    ["contributi in conto esercizio", "30"],
    ["altri", "70"],
    ["a) altri", "69"],
    ["b) Arrotondamento all'euro", "1"],
    ["Totale altri ricavi e proventi", "100"],
    ["Totale valore della produzione", "1.100"],
    ["B) Costi della produzione"],
    ["7) per servizi", "500"],
    ["B.9.a Salari e stipendi", "200"],
    ["B.9.b Oneri sociali", "60"],
    ["Totale B.9 Costi per il personale", "260"],
    ["14) oneri diversi di gestione", "40"],
    ["a) oneri diversi di gestione", "40"],
    ["b) Arrotondamento all'euro", ""],
    ["Totale costi della produzione", "800"],
    ["Differenza tra valore e costi della produzione (A - B)", "300"],
    ["C) Proventi e oneri finanziari"],
    ["C.16.d Proventi diversi dai precedenti", "10"],
    ["C.17 Interessi e altri oneri finanziari", "60"],
    ["Totale proventi e oneri finanziari (16 - 17)", "-50"],
    ["Risultato prima delle imposte (A - B + - C + - D)", "250"],
    ["20) Imposte sul reddito dell'esercizio", "100"],
    ["21) Utile (perdita) dell'esercizio", "150"],
], pagina=1)

TESTO = ("Stato patrimoniale Attivo B) Immobilizzazioni C) Attivo circolante Passivo "
         "Conto economico A) Valore della produzione")


def _letto(*tabelle):
    return generico.estrai_da_mineru(SimpleNamespace(tables=tabelle, full_text=TESTO))


def test_lo_schema_del_gestionale_si_adotta_con_ogni_totale_al_centesimo():
    letto = _letto(SP, CE)
    assert letto["adottabile"], letto.get("rifiuto")


def test_la_sigla_col_trattino_davanti_al_totale_non_e_la_didascalia():
    assert generico._forma("T - Totale passivo") == "Totale passivo"
    assert generico._forma("A - Totale attivo") == "Totale attivo"
    # una didascalia qualunque col trattino resta com'e'
    assert generico._forma("Riserva - quota indisponibile") == "Riserva - quota indisponibile"


def test_le_lettere_che_scompongono_la_riga_non_si_contano_due_volte():
    letto = _letto(SP, CE)
    assert letto["bs"]["sp12e_altre_riserve"] == D("100")      # 80 + 19 + 1, non 120
    assert letto["ce"]["ce04_altri_ricavi"] == D("100")        # 30 + 69 + 1, non 170


def test_le_lettere_che_non_tornano_restano_tutte():
    righe = [reso._Riga("Varie altre riserve", [D(20)], 0),
             reso._Riga("a) altre riserve", [D(18)], 0),
             reso._Riga("b) Arrotondamento all'euro", [D(1)], 0)]
    assert generico._lettere_che_ripetono_la_riga(righe) == righe


def test_il_titolo_pendente_si_chiude_prima_del_totale_della_sezione():
    letto = _letto(SP, CE)
    assert letto["ce"]["ce12_oneri_diversi"] == D("40")
    assert letto["ce"]["ce06_servizi"] == D("500")


def test_il_codice_completo_della_voce_trova_la_sua_voce():
    letto = _letto(SP, CE)
    bs, ce = letto["bs"], letto["ce"]
    assert bs["sp02c_brevetti"] == D("300")
    # "B.9.a" senza un "9)" stampato sopra: la lettera sta sotto il personale
    assert ce["ce08b_salari_stipendi"] == D("200")
    assert ce["ce08c_oneri_sociali"] == D("60")
    # "C.16.d" senza il "16)": proventi finanziari
    assert ce["ce14_altri_proventi_finanziari"] == D("10")
    assert ce["ce15_oneri_finanziari"] == D("60")


def test_un_codice_che_non_scende_di_livello_non_e_un_codice():
    assert generico._codice_puntato("B.I.3 Diritti") == ([("L", "B"), ("R", "I"), ("N", "3")], "Diritti")
    assert generico._codice_puntato("E.ON Energia") is None
    assert generico._codice_puntato("A.s.d. Sportiva") is None


def test_il_di_cui_oltre_sotto_la_voce_e_la_sua_scadenza():
    letto = _letto(SP, CE)
    bs = letto["bs"]
    assert bs["sp16a_debiti_banche_breve"] == D("300")
    assert bs["sp17a_debiti_banche_lungo"] == D("600")
    assert bs["sp07e_crediti_tributari_lungo"] == D("50")


def test_il_di_cui_sotto_un_totale_resta_un_memo():
    righe = [reso._Riga("Totale debiti", [D(900)], 0)]
    assert not generico._di_cui_scadenza(righe, "di cui esigibili oltre l'esercizio successivo", [D(600)])
    assert righe == [reso._Riga("Totale debiti", [D(900)], 0)]


def test_un_di_cui_piu_grande_della_voce_resta_un_memo():
    righe = [reso._Riga("4) debiti verso banche", [D(100)], 0)]
    assert not generico._di_cui_scadenza(righe, "di cui esigibili oltre l'esercizio successivo", [D(600)])


def test_un_debito_stampato_negativo_e_un_credito():
    letto = _letto(SP, CE)
    bs = letto["bs"]
    assert bs.get("sp16e_debiti_tributari_breve", D(0)) == D(0)
    assert bs["sp06e_crediti_tributari_breve"] == D("300")    # 150 entro + 150 dal debito
    assert bs["sp06_crediti_breve"] == D("300")
    assert bs["sp16_debiti_breve"] == D("300")
    # attivo e passivo salgono della stessa massa, e i totali stampati con loro
    assert letto["stampati"]["totale_attivo"] == D("2150")
    assert letto["stampati"]["totale_passivo"] == D("2150")
    assert letto["saldi_negativi"]["corrente"] == [
        {"da": "sp16e_debiti_tributari_breve", "a": "sp06e_crediti_tributari_breve", "importo": "150.00"}]


def test_un_saldo_positivo_non_si_sposta():
    bs = {"sp16_debiti_breve": D(10), "sp16e_debiti_tributari_breve": D(10)}
    assert generico._sposta_saldi_negativi(bs) == (bs, D(0), [])


def test_una_data_seguita_dalla_virgola_in_testata_e_una_frase():
    # (x0, y0, x1, y1, parola): la frase sopra le colonne, poi l'intestazione vera
    righe = [
        [(100, 50, 150, 60, "Situazione"), (152, 50, 200, 60, "al"), (292, 50, 337, 60, "31/10/2026,"),
         (340, 50, 360, 60, "con"), (402, 50, 444, 60, "31/12/2025")],
        [(406, 100, 442, 110, "31/10/2026"), (497, 100, 533, 110, "31/12/2025")],
    ]
    assert generico._anni_intestazione(righe, [453.0, 544.0]) == {0: 2026, 1: 2025}
