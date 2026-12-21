"""PUT /adjustments conserva la provenienza dell'import in validation_report.

La prima rettifica salvata (anche una semplice conferma) riscriveva validation_report da capo e
portava avanti solo cinque chiavi: `import_snello` spariva, e con lui il controllo delle rimanenze
contro il totale stampato (SUP-18, #68). Dopo la conferma non si sapeva piu' come l'anno era stato
letto.

Run: python -m pytest tests/test_rettifiche_conservano_provenienza.py -v
"""
import json
from decimal import Decimal as D

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api.v1 import financial_years
from backend.app.schemas.adjustments import AdjustmentsUpdate
from database.db import Base
from database.models import BalanceSheet, Company, FinancialYear, IncomeStatement

UTENTE = "provenienza-import"

PROVENIENZA = {
    "import_snello": {"esito": "squadrato", "fonte": "qwen",
                      "diag": {"rimanenze_stampate": {"corrente": {"stato": "coerente"}}}},
    "lettore": {"adottato": False},
    "ivcee_provider": "gx10",
    "dettagli_provider": "gx10",
}


@pytest.fixture
def anno():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    azienda = Company(name="PROVA PROVENIENZA", tax_id="PROVENIENZA01", sector=1, user_id=UTENTE)
    db.add(azienda); db.flush()
    fy = FinancialYear(company_id=azienda.id, year=2025, validation_status="review_required",
                       validation_report=json.dumps({"warnings": ["vecchio avviso"], **PROVENIENZA}))
    db.add(fy); db.flush()
    db.add(BalanceSheet(financial_year_id=fy.id, sp09_disponibilita_liquide=D("1000"),
                        sp11_capitale=D("1000")))
    db.add(IncomeStatement(financial_year_id=fy.id))
    db.commit()
    return db, azienda.id, fy


def _conferma(db, company_id):
    financial_years.save_adjustments(
        company_id, 2025,
        AdjustmentsUpdate(balance_sheet={}, income_statement={}, rettifiche_log=[]),
        period_months=None, user_id=UTENTE, db=db,
    )


def test_una_conferma_non_cancella_la_provenienza_dell_import(anno):
    db, company_id, fy = anno
    _conferma(db, company_id)
    db.refresh(fy)
    report = json.loads(fy.validation_report)
    for chiave, valore in PROVENIENZA.items():
        assert report[chiave] == valore


def test_la_provenienza_resta_anche_dopo_due_salvataggi(anno):
    db, company_id, fy = anno
    _conferma(db, company_id)
    _conferma(db, company_id)
    db.refresh(fy)
    report = json.loads(fy.validation_report)
    assert report["import_snello"]["diag"]["rimanenze_stampate"]["corrente"]["stato"] == "coerente"


def test_gli_avvisi_si_ricalcolano_non_si_ereditano(anno):
    # La provenienza si conserva, gli avvisi no: descrivono i valori di adesso.
    db, company_id, fy = anno
    _conferma(db, company_id)
    db.refresh(fy)
    assert "vecchio avviso" not in json.loads(fy.validation_report)["warnings"]
