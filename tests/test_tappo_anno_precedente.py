"""L'anno precedente di un lettore deterministico che riproduce i totali stampati: uno scarto entro il tappo
(arrotondamenti del documento) si chiude dichiarato come per l'anno corrente, e l'avviso lo dice (cifre inventate)."""
from decimal import Decimal as D

from importers.import_pdf.verdetti import _avvisi_tappo_snello
from importers.import_snello import deterministico


def _esito_con_precedente(cassa_precedente):
    return {"prior_bs": {"sp09_disponibilita_liquide": D(cassa_precedente), "sp11_capitale": D("1000"),
                         "sp13_utile_perdita": D("0")},
            "prior_ce": {"ce01_ricavi_vendite": D("500"), "ce06_servizi": D("500")}}


def test_scarto_di_pochi_euro_chiuso_e_dichiarato():
    esito = _esito_con_precedente("1002")
    deterministico._precedente_con_tappo("schema_legge_generico", esito)
    assert esito["tappo_precedente"]["campo"] == "sp16g_altri_debiti_breve"
    assert D(esito["tappo_precedente"]["importo"]) == D("2")
    assert esito["prior_bs"]["sp16g_altri_debiti_breve"] == D("2")
    assert esito["prior_bs"]["_plug_residual"] == D("2")


def test_anno_precedente_in_pari_o_oltre_il_tappo_non_si_tocca():
    for cassa in ("1000", "1500"):
        esito = _esito_con_precedente(cassa)
        prima = dict(esito["prior_bs"])
        deterministico._precedente_con_tappo("schema_legge_generico", esito)
        assert "tappo_precedente" not in esito
        assert esito["prior_bs"] == prima


def test_avviso_anche_con_anno_corrente_in_pari():
    report = {"esito": "ok", "tappo": {"corrente": None,
                                       "precedente": {"soglia": "10.00", "campo": "sp16g_altri_debiti_breve",
                                                      "importo": "2.00"}}}
    avvisi = _avvisi_tappo_snello(report)
    assert len(avvisi) == 1 and "esercizio precedente" in avvisi[0]
