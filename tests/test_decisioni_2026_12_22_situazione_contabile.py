"""Decisioni del proprietario 2026-12-22 nei lettori della situazione contabile (cifre e conti inventati).

- un'immobilizzazione netta negativa nel suo insieme resta negativa, dettagli compresi (prima si azzerava);
- imposte anticipate senza scadenza stampata nel conto: oltre 12 mesi, sp07f (regola D14 in ogni lettore);
- una variazione del fondo ammortamento che non nomina il cespite va sulla categoria piu' grande.
"""
from decimal import Decimal

from importers.situazione_contabile_parser import Entry, _variazione_fondo_senza_famiglia, build_iv_cee

D = Decimal


def _voci(*righe):
    return [Entry(code=f"{10000000 + i:08d}", description=d, amount=a, level=1, section=s)
            for i, (d, a, s) in enumerate(righe)]


def test_immateriali_negative_nel_loro_insieme_restano_negative():
    bs, _ = build_iv_cee(_voci(
        ("MARCHI", D("100"), "attivo"), ("F.DO AMM.TO MARCHI", D("130"), "passivo"),
        ("IMPIANTI GENERICI", D("500"), "attivo"), ("F.DO AMM.TO IMPIANTI GENERICI", D("200"), "passivo"),
        ("CASSA CONTANTI", D("230"), "attivo")))
    assert bs["sp02"] == D("-30")
    assert bs["sp02d_concessioni"] == D("-30")
    assert bs["sp03"] == D("300") and bs["sp03b_impianti_macchinari"] == D("300")
    assert bs["_netted_contra"] == D("330")


def test_immobilizzazione_positiva_come_prima():
    bs, _ = build_iv_cee(_voci(
        ("MARCHI", D("100"), "attivo"), ("F.DO AMM.TO MARCHI", D("40"), "passivo")))
    assert bs["sp02"] == D("60") and bs["sp02d_concessioni"] == D("60")


def test_imposte_anticipate_senza_scadenza_vanno_oltre():
    bs, _ = build_iv_cee(_voci(
        ("CREDITI PER IMPOSTE ANTICIPATE", D("70"), "attivo"), ("CLIENTI ITALIA", D("400"), "attivo")))
    assert bs["sp07"] == D("70") and bs["sp07f_imposte_anticipate_lungo"] == D("70")
    assert bs["sp06"] == D("400") and bs.get("sp07g_crediti_altri_lungo", D("0")) == 0


def test_imposte_anticipate_entro_restano_a_breve():
    bs, _ = build_iv_cee(_voci(("IMPOSTE ANTICIPATE ENTRO 12 MESI", D("70"), "attivo")))
    assert bs["sp06"] == D("70") and bs["sp06f_imposte_anticipate_breve"] == D("70")
    assert not bs.get("sp07")


def test_variazione_del_fondo_va_sulla_categoria_piu_grande():
    bs, _ = build_iv_cee(_voci(
        ("PROGRAMMI SOFTWARE", D("900"), "attivo"), ("IMPIANTI GENERICI", D("200"), "attivo"),
        ("VARIAZ.FONDO AMM.TO AL 30/09", D("90"), "passivo")))
    assert bs["sp02"] == D("810") and bs["sp02c_brevetti"] == D("810")
    assert bs["sp03"] == D("200")


def test_variazione_del_fondo_che_nomina_il_cespite_non_e_questa_regola():
    assert _variazione_fondo_senza_famiglia("VARIAZ.FONDO AMM.TO AL 31/10")
    assert _variazione_fondo_senza_famiglia("VAR. FONDO AMMORTAMENTO")
    assert not _variazione_fondo_senza_famiglia("VARIAZ.FONDO AMM.TO IMPIANTI")
    assert not _variazione_fondo_senza_famiglia("VARIAZIONE F.DO AMM. IMMOB. MATERIALI")
    assert not _variazione_fondo_senza_famiglia("F.DO AMM.TO MARCHI")
