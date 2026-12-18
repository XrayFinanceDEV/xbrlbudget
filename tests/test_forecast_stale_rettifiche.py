"""#67: una rettifica salvata dopo il calcolo rende superato il previsionale, e si dichiara.

Prima di questa correzione `forecast_staleness` confrontava la generazione solo con le
ipotesi salvate: `PUT /years/{year}/adjustments` riscrive SP e CE dei bilanci da cui il
motore parte, ma non tocca né lo scenario né le ipotesi, quindi Proiezione, CE/SP Prev.,
Rendiconto e Report restavano sui numeri di prima senza un avviso, e il promote copiava
una proiezione calcolata sul bilancio vecchio.

Decisione del proprietario (2026-12-18): solo avviso, mai rigenerazione automatica.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

from backend.app.api.v1 import financial_years as fy_api
from backend.app.schemas.adjustments import AdjustmentsUpdate
from backend.app.services.forecast_freshness import forecast_freshness
from database import models
from tests.e2e_kit import memory_sessions, seed_base_year
from tests.test_forecast_stale import (
    INFRA_ROW, USER, _analysis, _infrannuale, _istante, _save, _save_infra, _scenario,
)


def _fogli(db, fy):
    def _vals(row, prefix):
        return {c.name: float(getattr(row, c.name) or 0) for c in row.__table__.columns
                if c.name.startswith(prefix)}
    return _vals(fy.balance_sheet, "sp"), _vals(fy.income_statement, "ce")


def _rettifica(db, company_id, fy_id, *, period_months=None, sposta=0.0):
    """Salva le rettifiche dell'anno come fa la tab: i due fogli interi.

    `sposta` riclassifica quell'importo dalla cassa alle attività finanziarie non
    immobilizzate: il totale dell'attivo non cambia, la guardia anti-regressione passa.
    """
    fy = db.get(models.FinancialYear, fy_id)
    bs, ce = _fogli(db, fy)
    bs["sp09_disponibilita_liquide"] -= sposta
    bs["sp08_attivita_finanziarie"] += sposta
    return fy_api.save_adjustments(
        company_id, fy.year, AdjustmentsUpdate(balance_sheet=bs, income_statement=ce),
        period_months=period_months, user_id=USER, db=db,
    )


def test_budget_rettifica_dell_anno_base_dopo_il_calcolo_rende_superato_il_previsionale():
    engine, sessions = memory_sessions()
    try:
        with sessions() as db:
            company_id, fy_id = seed_base_year(db, user_id=USER)
            sc = _scenario(db, company_id)
            assert _save(db, company_id, sc.id)["forecast_generated"] is True
            assert _analysis(db, company_id, sc.id)["forecast_stale"] is False

            _rettifica(db, company_id, fy_id, sposta=100.0)

            out = _analysis(db, company_id, sc.id)
            assert out["forecast_stale"] is True
            assert out["forecast_stale_reasons"] == ["rettifiche"]
            assert _istante(out["sources_updated_at"]) > _istante(out["forecast_updated_at"])

            # Il Business plan lo dice con il motivo giusto.
            from backend.app.services.final_report_service import assemble_final_report
            report = assemble_final_report(db, company_id, sc.id)
            stale = [d for d in report.diagnostics if d.code == "forecast_stale"]
            assert stale and "rettifiche" in stale[0].message

            # La via d'uscita è rigenerare.
            assert _save(db, company_id, sc.id)["forecast_generated"] is True
            out = _analysis(db, company_id, sc.id)
            assert out["forecast_stale"] is False
            assert out["forecast_stale_reasons"] == []
    finally:
        engine.dispose()


def test_una_conferma_senza_modifiche_non_rende_superato_il_previsionale():
    """La tab Rettifiche risalva i fogli interi anche quando l'utente conferma e basta:
    il `FinancialYear` cambia data (metadati di validazione), SP e CE no."""
    engine, sessions = memory_sessions()
    try:
        with sessions() as db:
            company_id, fy_id = seed_base_year(db, user_id=USER)
            sc = _scenario(db, company_id)
            assert _save(db, company_id, sc.id)["forecast_generated"] is True

            _rettifica(db, company_id, fy_id)  # nessun importo cambia

            out = _analysis(db, company_id, sc.id)
            assert out["forecast_stale"] is False, out["forecast_stale_reasons"]
    finally:
        engine.dispose()


def test_ipotesi_e_rettifiche_insieme_dichiarano_due_motivi():
    engine, sessions = memory_sessions()
    try:
        with sessions() as db:
            company_id, fy_id = seed_base_year(db, user_id=USER)
            sc = _scenario(db, company_id)
            assert _save(db, company_id, sc.id)["forecast_generated"] is True
            _rettifica(db, company_id, fy_id, sposta=50.0)
            assert _save(db, company_id, sc.id, auto_generate=False)["forecast_generated"] is False

            out = _analysis(db, company_id, sc.id)
            assert out["forecast_stale_reasons"] == ["ipotesi", "rettifiche"]
    finally:
        engine.dispose()


def test_rettifica_di_un_altro_anno_non_conta():
    """Solo i bilanci che il motore legge: un anno che lo scenario non usa non lo tocca."""
    engine, sessions = memory_sessions()
    try:
        with sessions() as db:
            company_id, _ = seed_base_year(db, user_id=USER)
            altro = models.FinancialYear(company_id=company_id, year=2024, period_months=None,
                                         validation_status="verified", forecastable=True)
            db.add(altro)
            db.flush()
            db.add(models.BalanceSheet(financial_year_id=altro.id, sp09_disponibilita_liquide=1000,
                                       sp11_capitale=1000))
            db.add(models.IncomeStatement(financial_year_id=altro.id))
            db.commit()
            sc = _scenario(db, company_id)
            assert _save(db, company_id, sc.id)["forecast_generated"] is True

            _rettifica(db, company_id, altro.id, sposta=10.0)

            assert _analysis(db, company_id, sc.id)["forecast_stale"] is False
    finally:
        engine.dispose()


@pytest.mark.parametrize("quale", ["parziale", "riferimento"])
def test_infrannuale_rettifica_del_parziale_o_del_riferimento(quale):
    engine, sessions = memory_sessions()
    try:
        with sessions() as db:
            company_id, scenario_id = _infrannuale(db)
            assert _save_infra(db, company_id, scenario_id, INFRA_ROW)["forecast_generated"] is True
            assert _analysis(db, company_id, scenario_id)["forecast_stale"] is False

            anno, mesi = (2025, 9) if quale == "parziale" else (2024, None)
            fy = db.query(models.FinancialYear).filter_by(company_id=company_id, year=anno).one()
            _rettifica(db, company_id, fy.id, period_months=mesi, sposta=100.0)

            out = _analysis(db, company_id, scenario_id)
            assert out["forecast_stale"] is True
            assert out["forecast_stale_reasons"] == ["rettifiche"]

            # Il promote rifiuta una proiezione calcolata sul bilancio di prima.
            from backend.app.services import promote_service
            with pytest.raises(ValueError, match="rettifiche del bilancio"):
                promote_service.promote_projection_to_financial_year(db, scenario_id)
    finally:
        engine.dispose()


def test_scenario_senza_azienda_caricata_resta_al_confronto_con_le_ipotesi():
    """Un oggetto senza `company` (i test unitari di `_forecast_staleness`) non rompe nulla."""
    class _S:
        assumptions = []
        forecast_years = []
    f = forecast_freshness(_S())
    assert f.stale is False and f.sources_at is None


def test_infrannuale_a_12_mesi_non_si_dichiara_superato_dal_proprio_promote():
    """Il promote di uno scenario a 12 mesi riscrive proprio l'anno che lo scenario legge:
    quell'anno è il risultato della proiezione, non una rettifica dopo il calcolo."""
    from datetime import datetime, timedelta
    from types import SimpleNamespace as NS

    gen = datetime(2026, 12, 1)
    riga = lambda t: NS(updated_at=t, created_at=t)  # noqa: E731
    promosso = NS(year=2026, period_months=None, parser_version="promoted-projection-v3-verified-copy",
                  balance_sheet=riga(gen + timedelta(minutes=1)), income_statement=riga(gen + timedelta(minutes=1)))
    riferimento = NS(year=2025, period_months=None, parser_version=None,
                     balance_sheet=riga(gen - timedelta(days=1)), income_statement=riga(gen - timedelta(days=1)))
    scenario = NS(scenario_type="infrannuale", period_months=12, base_year=2025,
                  company=NS(financial_years=[promosso, riferimento]),
                  assumptions=[riga(gen - timedelta(minutes=1))], forecast_years=[riga(gen)])
    assert forecast_freshness(scenario).stale is False

    promosso.parser_version = "manual-adjustments-semantic-v2"  # poi qualcuno lo rettifica
    assert forecast_freshness(scenario).motivi == ("rettifiche",)
