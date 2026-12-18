"""
Promote Service — copies an infrannuale projection (ForecastYear)
into a proper FinancialYear so it can serve as base year for budget scenarios.
"""
import json
from decimal import Decimal
from sqlalchemy.orm import Session

from database.models import (
    BudgetScenario, ForecastYear,
    FinancialYear, BalanceSheet, IncomeStatement,
    ForecastBalanceSheet, ForecastIncomeStatement,
)
from app.services.forecast_freshness import forecast_freshness


def promote_projection_to_financial_year(db: Session, scenario_id: int) -> dict:
    """
    Copy the single ForecastYear of an infrannuale scenario into a new
    FinancialYear(period_months=None) record.

    Returns dict with {success, financial_year_id, year, company_id, message}.
    Raises ValueError on validation errors.
    """
    # 1. Validate scenario
    scenario = db.query(BudgetScenario).filter(
        BudgetScenario.id == scenario_id
    ).first()
    if not scenario:
        raise ValueError(f"Scenario {scenario_id} non trovato")

    if scenario.scenario_type != "infrannuale":
        raise ValueError("Solo gli scenari infrannuali si possono promuovere")

    # A full-year (12M) scenario can still use the legacy copy path, but it
    # must never become a lineage source for a later budget.
    period_months = getattr(scenario, "period_months", None)
    is_lineage_source = period_months is not None and 1 <= period_months <= 11

    # 2. Find the ForecastYear
    forecast_year = db.query(ForecastYear).filter(
        ForecastYear.scenario_id == scenario_id
    ).first()
    if not forecast_year:
        raise ValueError("Nessuna proiezione trovata: genera prima la proiezione")
    if not forecast_year.balance_sheet or not forecast_year.income_statement:
        raise ValueError("La proiezione è incompleta (manca lo SP o il CE)")

    freschezza = forecast_freshness(scenario)
    if freschezza.stale:
        # #67: anche una rettifica del parziale o del riferimento dopo il calcolo.
        cause = []
        if "ipotesi" in freschezza.motivi:
            cause.append(f"ipotesi aggiornate il {freschezza.assumptions_at}")
        if "rettifiche" in freschezza.motivi:
            cause.append(f"rettifiche del bilancio salvate il {freschezza.sources_at}")
        raise ValueError(
            "La proiezione non è aggiornata: "
            f"{', '.join(cause)}, proiezione generata il "
            f"{freschezza.forecast_at}. Torna alla tab Proiezione e usa «Calcola "
            "Proiezione SP» prima di proseguire al Budget."
        )

    target_year = forecast_year.year
    company_id = scenario.company_id

    # 2b. Full semantic gate: an arithmetic balance is insufficient when CE/SP or
    # aggregate/detail identities conflict.  Promotion makes the projection a new
    # accounting source, so it must satisfy the same validator as an import.
    from importers.iv_cee_hierarchy import check_quadratura
    bs_values = _statement_values(forecast_year.balance_sheet, "sp")
    ce_values = _statement_values(forecast_year.income_statement, "ce")
    validation = check_quadratura(bs_values, ce_values)
    if not validation.semantic_valid:
        raise ValueError(
            "La proiezione non quadra o non è semanticamente valida: "
            + "; ".join(validation.warnings)
        )

    # 3. Replace existing full-year FinancialYear if present (re-promote)
    existing = db.query(FinancialYear).filter(
        FinancialYear.company_id == company_id,
        FinancialYear.year == target_year,
        (FinancialYear.period_months == None) | (FinancialYear.period_months == 12),
    ).first()
    if existing:
        # A replacement changes the accounting source used by every active
        # budget for this company/year.  Retain only budgets tied to the exact
        # new lineage (or to the ordinary full-year lineage for a 12M source).
        expected_workflow_type = "infrannuale" if is_lineage_source else "bilancio"
        expected_source_scenario_id = scenario.id if is_lineage_source else None
        active_budgets = db.query(BudgetScenario).filter(
            BudgetScenario.company_id == company_id,
            BudgetScenario.base_year == target_year,
            BudgetScenario.scenario_type != "infrannuale",
            BudgetScenario.is_active == 1,
        ).all()
        for budget in active_budgets:
            if not (
                budget.workflow_type == expected_workflow_type
                and budget.source_scenario_id == expected_source_scenario_id
            ):
                budget.is_active = 0

    if existing:
        db.delete(existing)  # cascade removes BS + IS
        db.flush()

    # 4. Create new FinancialYear (full-year)
    new_fy = FinancialYear(
        company_id=company_id,
        year=target_year,
        period_months=None,
        validation_status="verified",
        validation_report=json.dumps({
            "source": "promoted_projection",
            "quadra": validation.quadra,
            "semantic_valid": validation.semantic_valid,
            "totale_attivo": str(validation.totale_attivo),
            "totale_passivo": str(validation.totale_passivo),
            "utile_ce": str(validation.utile_ce),
            "sp13": str(validation.sp13),
            "warnings": validation.warnings,
        }, ensure_ascii=False),
        parser_version="promoted-projection-v3-verified-copy",
        forecastable=True,
        promoted_from_scenario_id=scenario.id if is_lineage_source else None,
        workflow_origin="promoted_projection" if is_lineage_source else None,
    )
    db.add(new_fy)
    db.flush()  # get new_fy.id

    # 5. Copy balance sheet columns
    new_bs = _copy_columns(
        forecast_year.balance_sheet,
        ForecastBalanceSheet, BalanceSheet,
        id_field="financial_year_id", id_value=new_fy.id,
    )
    db.add(new_bs)

    # 6. Copy income statement columns
    new_is = _copy_columns(
        forecast_year.income_statement,
        ForecastIncomeStatement, IncomeStatement,
        id_field="financial_year_id", id_value=new_fy.id,
    )
    db.add(new_is)

    # 7. Flush and re-read before commit.  Promotion is an accounting copy, not a
    # best-effort mapping: every common statement field must be identical and the
    # target must independently pass the semantic validator.  Any failure rolls
    # back the replacement as one transaction (including restoration of a prior
    # full-year record deleted above).
    db.flush()
    db.refresh(new_bs)
    db.refresh(new_is)
    bs_verification = _verify_copy(
        forecast_year.balance_sheet, new_bs,
        ForecastBalanceSheet, BalanceSheet,
    )
    is_verification = _verify_copy(
        forecast_year.income_statement, new_is,
        ForecastIncomeStatement, IncomeStatement,
    )
    mismatches = bs_verification["mismatches"] + is_verification["mismatches"]
    if mismatches:
        db.rollback()
        raise ValueError(
            "Promozione annullata: la verifica campo per campo non è riuscita per "
            + ", ".join(mismatches[:10])
        )

    target_validation = check_quadratura(
        _statement_values(new_bs, "sp"), _statement_values(new_is, "ce")
    )
    if not target_validation.semantic_valid:
        db.rollback()
        raise ValueError(
            "Promozione annullata: la copia non supera la validazione semantica: "
            + "; ".join(target_validation.warnings)
        )

    db.commit()

    return {
        "success": True,
        "financial_year_id": new_fy.id,
        "year": target_year,
        "company_id": company_id,
        "message": f"Proiezione {target_year} promossa a esercizio annuale",
        "verification": {
            "exact_match": True,
            "balance_sheet_fields": bs_verification["checked_fields"],
            "income_statement_fields": is_verification["checked_fields"],
            "semantic_valid": target_validation.semantic_valid,
        },
    }


def _forecast_bs_imbalance(fbs) -> Decimal:
    """|attivo − passivo| of a ForecastBalanceSheet, from the shared IV-CEE
    aggregate field lists (consistent with check_quadratura). None fields = 0."""
    from importers.iv_cee_hierarchy import _ATTIVO_FIELDS, _PASSIVO_FIELDS
    att = sum((Decimal(str(getattr(fbs, f, None) or 0)) for f in _ATTIVO_FIELDS), Decimal("0"))
    pas = sum((Decimal(str(getattr(fbs, f, None) or 0)) for f in _PASSIVO_FIELDS), Decimal("0"))
    return abs(att - pas)


def _statement_values(statement, prefix: str):
    """Lossless numeric projection snapshot for the shared validator."""
    return {
        column.name: Decimal(str(getattr(statement, column.name, None) or 0))
        for column in statement.__table__.columns
        if column.name.startswith(prefix)
    }


def _copy_columns(source, source_model, target_model, *, id_field: str, id_value: int):
    """
    Copy all shared Numeric columns from source ORM object to a new target ORM instance.
    Uses column intersection so missing columns (e.g. ce09d only in IS) default to 0.
    """
    source_cols = {c.name for c in source_model.__table__.columns}
    target_cols = {c.name for c in target_model.__table__.columns}
    shared = source_cols & target_cols

    # Exclude metadata / pk / fk columns
    skip = {"id", "created_at", "updated_at", "financial_year_id", "forecast_year_id"}
    kwargs = {id_field: id_value}

    for col_name in shared - skip:
        value = getattr(source, col_name, None)
        if value is not None:
            kwargs[col_name] = value

    return target_model(**kwargs)


def _verify_copy(source, target, source_model, target_model):
    """Compare every common accounting column after the target has been flushed."""
    source_cols = {column.name for column in source_model.__table__.columns}
    target_cols = {column.name for column in target_model.__table__.columns}
    skip = {"id", "created_at", "updated_at", "financial_year_id", "forecast_year_id"}
    fields = sorted((source_cols & target_cols) - skip)
    mismatches = []
    for field in fields:
        source_value = Decimal(str(getattr(source, field, None) or 0))
        target_value = Decimal(str(getattr(target, field, None) or 0))
        if source_value != target_value:
            mismatches.append(f"{field} ({source_value} != {target_value})")
    return {"checked_fields": len(fields), "mismatches": mismatches}
