"""Single source of truth for persisted forecast freshness."""
from dataclasses import dataclass
from datetime import timezone


@dataclass(frozen=True)
class Freshness:
    """Il previsionale persistito riflette ancora ciò da cui è stato calcolato?

    Due termini di paragone, ognuno con la propria data:
    - le ipotesi salvate (`BudgetAssumptions`);
    - i bilanci da cui il motore parte (#67): l'anno base di un budget, il parziale e
      l'anno di riferimento di un infrannuale. Una rettifica li riscrive dopo il calcolo.

    `motivi` elenca i termini più recenti della generazione (`"ipotesi"`, `"rettifiche"`):
    vuoto = allineato o «non lo so».
    """

    assumptions_at: str | None
    sources_at: str | None
    forecast_at: str | None
    motivi: tuple[str, ...]

    @property
    def stale(self) -> bool:
        return bool(self.motivi)


def _iso_utc(stamp):
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    return stamp.isoformat() + "Z"


def _latest(stamps):
    stamps = [stamp for stamp in stamps if stamp is not None]
    return max(stamps) if stamps else None


def _row_stamp(row):
    return None if row is None else (row.updated_at or row.created_at)


def _is_full(fy) -> bool:
    return fy.period_months in (None, 12)


def source_years(scenario) -> list:
    """I `FinancialYear` che il motore di questo scenario legge, scelti come li sceglie lui.

    Budget: l'anno base, annuale se c'è (`get_fy_prefer_full`). Infrannuale: il parziale
    esatto dell'anno dopo la base (`get_fy_partial`, o l'annuale per uno scenario a 12 mesi)
    e l'anno di riferimento annuale (`get_fy_full`). Si leggono dalla relazione già caricata:
    nessuna query, così la funzione resta usabile su un oggetto qualunque.
    """
    company = getattr(scenario, "company", None)
    years = list(getattr(company, "financial_years", None) or [])
    base = getattr(scenario, "base_year", None)
    if base is None or not years:
        return []
    full = {fy.year: fy for fy in years if _is_full(fy)}
    if getattr(scenario, "scenario_type", None) == "infrannuale":
        months = getattr(scenario, "period_months", None)
        if months == 12:
            partial = full.get(base + 1)
            # Uno scenario a 12 mesi promuove la proiezione SULLO STESSO anno che legge: l'anno
            # promosso è il suo risultato, non un dato di partenza modificato dopo il calcolo.
            # Una rettifica successiva cambia `parser_version`, e allora conta di nuovo.
            if partial is not None and str(getattr(partial, "parser_version", "") or "").startswith("promoted-projection"):
                partial = None
        else:
            partial = next((fy for fy in years if fy.year == base + 1 and fy.period_months == months), None)
        return [fy for fy in (partial, full.get(base)) if fy is not None]
    fy = full.get(base) or next((fy for fy in years if fy.year == base), None)
    return [fy] if fy is not None else []


def forecast_freshness(scenario) -> Freshness:
    """Confronta l'ultima generazione con le ipotesi e con i bilanci di partenza.

    Missing assumptions, sources or forecast years mean "unknown", not stale. Database
    timestamps are UTC-naive by construction; API strings make UTC explicit.

    Dei bilanci conta la data di SP e CE, non quella del `FinancialYear`: il salvataggio
    delle rettifiche riscrive sempre i metadati (`validation_report`, `parser_version`),
    mentre una riga di SP o CE cambia data solo se cambia un importo (SQLAlchemy non
    manda l'UPDATE di un valore uguale). Così una conferma senza modifiche non rende
    superata la proiezione, e un ripristino che cambia i numeri sì.
    """
    assumptions_at = _latest(_row_stamp(row) for row in getattr(scenario, "assumptions", None) or [])
    forecast_at = _latest(_row_stamp(row) for row in getattr(scenario, "forecast_years", None) or [])
    sources_at = _latest(
        _row_stamp(statement)
        for fy in source_years(scenario)
        for statement in (fy.balance_sheet, fy.income_statement)
    )
    motivi = []
    if forecast_at is not None:
        if assumptions_at is not None and assumptions_at > forecast_at:
            motivi.append("ipotesi")
        if sources_at is not None and sources_at > forecast_at:
            motivi.append("rettifiche")
    return Freshness(_iso_utc(assumptions_at), _iso_utc(sources_at), _iso_utc(forecast_at), tuple(motivi))


def forecast_staleness(scenario) -> tuple[str | None, str | None, bool]:
    """Return assumption timestamp, forecast timestamp and stale verdict.

    Forma storica a tre valori, per chi non ha bisogno del motivo: il verdetto
    comprende anche i bilanci rettificati dopo la generazione (#67).
    """
    f = forecast_freshness(scenario)
    return f.assumptions_at, f.forecast_at, f.stale
