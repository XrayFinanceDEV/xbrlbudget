"""M2-00B: dossier sources, complete catalogs, exact values and version safety."""
import copy
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.schemas.final_report import FinalReportModel
from app.schemas.final_report_v2 import FinalReportModelV2, StatementPeriod
from app.services.final_report_dossier import CATALOG, DossierSource, extend_dossier
from calculations.report_indicators import indicator_results
from tests.test_final_report_endpoint import client, _url

ROOT = Path(__file__).resolve().parents[1]


def v1_report(name='bilancio', years=None):
    raw = json.loads((ROOT / 'tests/fixtures/final_report' / f'{name}.json').read_text())
    if years:
        raw['practice']['periods']['forecast_years'] = years
        raw['forecast']['years'] = [dict(copy.deepcopy(raw['forecast']['years'][0]), year=y) for y in years]
        for chart in raw['chart_series']:
            chart['categories'] = years
            for metric in chart['series']:
                metric['values'] = [metric['values'][0]] * len(years)
    return FinalReportModel.model_validate(raw, context={'skip_hash_validation': True})


def _synthetic_pareggio_motore(inc: dict) -> dict:
    """Un `engine_meta['pareggio']` sintetico per i fixture di test (lotto 2 fix
    rilievi, A02, 2026-09-26): riproduce la stessa quota fissa 40% di default che
    prima veniva applicata sul lato report (`DEFAULT_FIXED_SHARE`), così i fixture
    esistenti restano numericamente invariati pur passando dal motore invece che da
    una ripartizione delle ipotesi."""
    from types import SimpleNamespace

    from calculations.ce_result import calculate_ce_result
    from calculations.ratios import FinancialRatiosCalculator

    # lotto 2 fix rilievi (2026-09-26): F5 rimuove `BREAK_EVEN_COST_FIELDS` da
    # `final_report_dossier` (la colonna base/storica non usa più `calculate_break_even_analysis`)
    # — questo fixture sintetico resta autonomo, i cinque campi non sono cambiati.
    BREAK_EVEN_COST_FIELDS = ('ce05_materie_prime', 'ce06_servizi', 'ce07_godimento_beni',
                              'ce08_costi_personale', 'ce12_oneri_diversi')
    costs = [inc.get(key, Decimal('0')) for key in BREAK_EVEN_COST_FIELDS]
    revenue = inc.get('ce01_ricavi_vendite', Decimal('0'))
    view = SimpleNamespace(revenue=revenue, ebit=calculate_ce_result(inc).ebit,
                           **{key: cost for key, cost in zip(BREAK_EVEN_COST_FIELDS, costs)})
    analysis = FinancialRatiosCalculator(None, view).calculate_break_even_analysis(fixed_cost_percentage=Decimal('0.40'))
    return {
        'costi_variabili': str(analysis.variable_costs), 'costi_fissi': str(analysis.fixed_costs),
        'costi_fissi_operativi': str(analysis.fixed_costs),
        'margine_contribuzione_pct': str(analysis.contribution_margin_percentage * 100),
        'fatturato_pareggio': str(analysis.break_even_revenue),
        'margine_sicurezza': str(revenue - analysis.break_even_revenue),
        'margine_sicurezza_pct': str(analysis.safety_margin * 100),
    }


def fixture_report(name='bilancio', years=None):
    report = v1_report(name, years)
    from database.models import BalanceSheet, IncomeStatement
    sources = []
    for year in report.forecast.years:
        bs = {c.name: Decimal('0') for c in BalanceSheet.__table__.columns if c.name.startswith('sp')}
        inc = {c.name: Decimal('0') for c in IncomeStatement.__table__.columns if c.name.startswith('ce')}
        # The minimal M1 fixtures use presentation aliases. V2 fixtures declare
        # synthetic accounting zeros explicitly and map their known amounts.
        bs.update({('sp09_disponibilita_liquide' if l.code == 'cash' else l.code): l.value for l in year.balance_sheet})
        inc.update({('ce01_ricavi_vendite' if l.code == 'revenue' else l.code): l.value for l in year.income_statement})
        sources.append(DossierSource(StatementPeriod(id=f'forecast:{year.year}', year=year.year, label=str(year.year), basis='forecast', period_months=12, source='synthetic_fixture'), bs, inc,
            fixed_split=(Decimal('40'), Decimal('40')), pareggio_motore=_synthetic_pareggio_motore(inc)))
    return extend_dossier(report, sources)


@pytest.mark.parametrize('workflow', ['infrannuale', 'bilancio', 'startup'])
@pytest.mark.parametrize('years', [[2027], [2027, 2028, 2029], list(range(2027, 2032))])
def test_shared_v2_workflows_neutral_titles_and_round_trip(workflow, years):
    report = fixture_report(workflow, years)
    title = 'Report Budget 2027' + (f' - {years[-1]}' if len(years) > 1 else '')
    assert report.document.title == title
    assert report.editorial_plan is None and report.editorial_readiness.status == 'pending'
    assert len(report.chart_series) > 6
    encoded = report.model_dump(mode='json')
    assert ('infrannual_closing' in encoded) == (workflow == 'infrannuale')
    assert FinalReportModelV2.model_validate_json(json.dumps(encoded)).model_dump(mode='json') == encoded
    for statement in report.detailed_statements:
        assert [r.id for r in statement.rows] == [r['id'] for r in CATALOG[statement.id]]
    for indicator in CATALOG['practice_indicators']:
        assert 'practice.' + indicator['key'] in {i.id for i in report.indicator_catalog}
    for indicator in CATALOG['analytical_indicators']:
        assert 'analytical.' + indicator['key'] in {i.id for i in report.indicator_catalog}


def test_live_api_negotiation_preserves_v1_and_exact_v2_source_values(client):
    from database.models import BudgetScenario, FinancialYear
    url = _url(client, client.ids['scenario'])
    before = client.get(url).json()
    v2 = client.get(url + '?schema_version=2')
    assert v2.status_code == 200, v2.text
    report = FinalReportModelV2.model_validate(v2.json())
    assert report.document.title == 'Report Budget 2027'
    assert report.source_hash != before['source_hash']
    assert client.get(url + '?schema_version=1').json()['model_hash'] == before['model_hash']
    assert client.get(url + '?schema_version=3').status_code == 422
    assert client.get(_url(client, client.ids['foreign']) + '?schema_version=2').status_code == 404
    with client.sessions() as db:
        scenario = db.get(BudgetScenario, client.ids['scenario'])
        scenario_stamp = scenario.updated_at
        historical_stamp = db.query(FinancialYear).filter_by(company_id=client.ids['company']).one().updated_at
    repeat = client.get(url + '?schema_version=2').json()
    assert (repeat['source_hash'], repeat['model_hash']) == (report.source_hash, report.model_hash)
    with client.sessions() as db:
        assert db.get(BudgetScenario, client.ids['scenario']).updated_at == scenario_stamp
        assert db.query(FinancialYear).filter_by(company_id=client.ids['company']).one().updated_at == historical_stamp
    forecast_column = next(i for i, p in enumerate(report.detailed_statements[0].periods) if p.basis == 'forecast')
    revenue = next(r for r in report.detailed_statements[0].rows if r.code == 'ce01_ricavi_vendite')
    assert revenue.values[forecast_column] == Decimal('110')
    ratio = next(i for i in report.indicator_catalog if i.id == 'analytical.profitability.ebitda_margin')
    assert ratio.values[forecast_column] == Decimal('100')  # points, not raw fraction 1
    from app.services.analysis_service import get_complete_analysis
    with client.sessions() as db:
        analysis = get_complete_analysis(db, client.ids['company'], client.ids['scenario'], exact_decimals=True)
    authoritative_cf = next(c for c in analysis['calculations']['cashflow']['years'] if c['year'] == 2027)
    cf_statement = report.detailed_statements[2]
    cf_column = next(i for i, p in enumerate(cf_statement.periods) if p.basis == 'forecast')
    for row in cf_statement.rows:
        if row.kind not in ('section', 'group'):
            expected = authoritative_cf
            for key in row.code.split('.'):
                expected = expected[key]
            assert row.values[cf_column] == expected


def test_null_zero_negative_and_dscr_availability():
    bs = {'sp09_disponibilita_liquide': Decimal('100'), 'sp11_capitale': Decimal('100')}
    inc = {'ce01_ricavi_vendite': Decimal('100'), 'ce05_materie_prime': Decimal('100')}
    values = indicator_results(bs, inc)
    assert values['practice.ebitda_margin'].value == Decimal('0')
    # C01 (lotto 2 fix rilievi, 2026-09-26): senza un rendiconto finanziario per l'anno il DSCR è
    # indefinito per mancanza della quota capitale, non più "zero_denominator" sui soli oneri
    # finanziari nulli — mai il vecchio (EBITDA - imposte) / oneri finanziari.
    assert values['practice.dscr'].value is None
    assert values['practice.dscr'].reason == 'cashflow_unavailable'
    cashflow = {'financing': {'third_party_funds': {'decreases': Decimal('0')}}}
    con_rendiconto = indicator_results(bs, inc, cashflow=cashflow)
    assert con_rendiconto['practice.dscr'].value is None
    assert con_rendiconto['practice.dscr'].reason == 'zero_denominator'
    assert values['practice.pfn'].value == Decimal('-100')
    assert values['practice.pfn_ebitda'].value is None
    # M2-02G fase 2 (pag. 14): EBITDA negativa ⇒ rapporto non significativo,
    # `None` con il suo motivo, mai una «volte» di ripiego.
    negative = indicator_results(bs, {'ce01_ricavi_vendite': Decimal('100'), 'ce05_materie_prime': Decimal('300')})
    assert negative['practice.pfn_ebitda'].value is None
    assert negative['practice.pfn_ebitda'].reason == 'non_positive_denominator'
    bs['sp11_capitale'] = Decimal('-100')
    assert indicator_results(bs, inc)['practice.roe'].reason == 'non_positive_denominator'


def test_missing_model_field_is_preserved_as_unavailable_and_not_a_header():
    report = fixture_report()
    row = next(r for r in report.detailed_statements[0].rows if 'quiescenza' in r.label)
    assert row.kind == 'detail' and not row.applicable
    assert row.values == [None] * len(row.values)
    assert set(row.unavailable_reasons) == {'model_field_unavailable'}


def test_ce_subtotal_uses_canonical_detail_first_netting_and_decimal_precision():
    from app.services.final_report_dossier import build_detailed_statements
    amount = Decimal('9007199254740993.01')
    source = DossierSource(StatementPeriod(id='forecast:2027', year=2027, label='2027', basis='forecast', source='fixture'),
        {}, {'ce01_ricavi_vendite': amount, 'ce17_rettifiche_attivita_fin': Decimal('999'), 'ce17a_rivalutazioni': Decimal('20'), 'ce17b_svalutazioni': Decimal('3')})
    statement = build_detailed_statements([source])[0]
    subtotal = next(r for r in statement.rows if r.code == 'ce17_rettifiche_attivita_fin')
    assert subtotal.values == [Decimal('17')]
    revenue = next(r for r in statement.rows if r.code == 'ce01_ricavi_vendite')
    assert revenue.model_dump(mode='json')['values'] == ['9007199254740993.01']


@pytest.mark.parametrize('mutation, error', [
    (lambda r: r['document'].update(title='Margini in crescita'), 'neutral'),
    (lambda r: r['detailed_statements'][0]['rows'][1].update(parent_id='missing'), 'parent'),
    (lambda r: r['detailed_statements'][0]['rows'][1].update(values=[1.25]), 'exact JSON strings'),
    (lambda r: r['detailed_statements'][0]['rows'][1].update(values=[None] * len(r['document']['budget_years']), unavailable_reasons=[None] * len(r['document']['budget_years'])), 'unavailability'),
    (lambda r: r['editorial_readiness'].update(status='ready'), 'pending'),
    (lambda r: r['chart_series'][-1]['series'][0].update(values=['999'] * len(r['document']['budget_years'])), 'match referenced'),
])
def test_contract_rejects_invalid_dossier_extensions(mutation, error):
    raw = fixture_report().model_dump(mode='json')
    mutation(raw)
    with pytest.raises(ValueError, match=error):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})


def test_editorial_content_does_not_change_economic_hash_but_changes_model_hash():
    report = fixture_report()
    changed = report.model_copy(deep=True)
    changed.editorial_readiness.reasons = ['Preparing layout']
    assert changed.calculate_source_hash() == report.source_hash
    assert changed.calculate_model_hash() != report.model_hash
    changed.indicator_catalog[0].methodology += ' Changed convention.'
    assert changed.calculate_source_hash() != report.source_hash


def test_unallocated_aggregate_details_remain_null_but_reconciled_zero_is_zero():
    from app.services.final_report_dossier import build_detailed_statements
    p = StatementPeriod(id='historical:2026', year=2026, label='2026', basis='historical', source='fixture')
    raw = {'sp05_rimanenze': Decimal('100'), 'sp05a_materie_prime': Decimal('0'), 'sp05d_prodotti_finiti': Decimal('0')}
    statement = build_detailed_statements([DossierSource(p, raw, {})])[1]
    row = next(r for r in statement.rows if r.code == 'sp05a_materie_prime')
    assert row.values == [None] and row.unavailable_reasons == ['detail_not_declared']
    raw['sp05d_prodotti_finiti'] = Decimal('100')
    statement = build_detailed_statements([DossierSource(p, raw, {})])[1]
    row = next(r for r in statement.rows if r.code == 'sp05a_materie_prime')
    assert row.values == [Decimal('0')]


@pytest.mark.parametrize('snapshot_available', [True, False])
def test_intra_api_has_distinct_observed_adjusted_and_closing_bases(client, snapshot_available):
    from database.models import (BalanceSheet, BudgetScenario, FinancialYear, ForecastBalanceSheet, ForecastIncomeStatement, ForecastYear, IncomeStatement)
    with client.sessions() as db:
        budget = db.get(BudgetScenario, client.ids['scenario'])
        source = BudgetScenario(company_id=budget.company_id, name='9M', base_year=2025, period_months=9, scenario_type='infrannuale', workflow_type='infrannuale')
        closing = ForecastYear(year=2026)
        closing.balance_sheet = ForecastBalanceSheet(sp09_disponibilita_liquide=Decimal('130'))
        closing.income_statement = ForecastIncomeStatement(ce01_ricavi_vendite=Decimal('125'))
        source.forecast_years = [closing]
        db.add(source); db.flush()
        partial = FinancialYear(company_id=budget.company_id, year=2026, period_months=9,
            original_bs_snapshot=json.dumps({'sp09_disponibilita_liquide': '80'}) if snapshot_available else None,
            original_is_snapshot=json.dumps({'ce01_ricavi_vendite': '80'}) if snapshot_available else None,
            rettifiche_log=json.dumps([{'id': 'r1', 'edited_field': 'ce01_ricavi_vendite', 'edit_delta': '10', 'counterpart_field': 'sp09_disponibilita_liquide', 'counterpart_delta': '10', 'created_at': '2026-09-30T10:00:00'}]))
        partial.balance_sheet = BalanceSheet(sp09_disponibilita_liquide=Decimal('90'))
        partial.income_statement = IncomeStatement(ce01_ricavi_vendite=Decimal('90'))
        budget.workflow_type, budget.source_scenario_id = 'infrannuale', source.id
        db.add(partial); db.commit()
    response = client.get(_url(client, client.ids['scenario']) + '?schema_version=2')
    assert response.status_code == 200, response.text
    report = FinalReportModelV2.model_validate(response.json())
    statement = report.detailed_statements[0]
    columns = {p.basis: i for i, p in enumerate(statement.periods)}
    assert set(columns) >= {'observed', 'adjusted', 'closing', 'forecast'}
    revenue = next(r for r in statement.rows if r.code == 'ce01_ricavi_vendite')
    assert revenue.values[columns['observed']] == (Decimal('80') if snapshot_available else None)
    assert revenue.values[columns['adjusted']] == Decimal('90')
    assert revenue.values[columns['closing']] == Decimal('125')
    assert statement.periods[columns['observed']].period_months == 9
    analytical = next(i for i in report.indicator_catalog if i.id == 'analytical.profitability.roi')
    assert analytical.values[columns['closing']] is None  # Old promoted-record metrics are not this source closing.
    # Pag. 18, terzo controllo: dichiarato non verificabile, non omesso e non «passato».
    control = [d for d in report.diagnostics if d.code == 'closing_progressive_check_unverifiable']
    assert len(control) == 1 and control[0].severity == 'info' and 'non \u00e8 verificabile' in control[0].message


def test_v2_requires_auth_and_company_ownership(client, monkeypatch):
    from app.core.config import settings
    from database.models import Company
    url = _url(client, client.ids['scenario']) + '?schema_version=2'
    monkeypatch.setattr(settings, 'DEV_USER_ID', None)
    assert client.get(url).status_code == 401
    monkeypatch.setattr(settings, 'DEV_USER_ID', 'final-report-user')
    with client.sessions() as db:
        db.get(Company, client.ids['company']).user_id = 'other-user'
        db.commit()
    assert client.get(url).status_code == 404


def test_v2_does_not_invent_budget_years_for_an_undeclared_plan(client):
    from database.models import BudgetScenario
    with client.sessions() as db:
        scenario = db.get(BudgetScenario, client.ids['scenario'])
        scenario.forecast_years.clear()
        scenario.assumptions.clear()
        db.commit()
    url = _url(client, client.ids['scenario'])
    assert client.get(url).status_code == 200  # Existing v1 blocked-report behavior.
    response = client.get(url + '?schema_version=2')
    assert response.status_code == 409
    assert 'Orizzonte budget' in response.json()['detail']


def test_wire_decimal_lists_never_emit_exponents():
    from app.schemas.final_report import ChartMetric
    metric = ChartMetric(key='zero', label='Zero', values=[Decimal('0E+2'), Decimal('1E+5')])
    assert metric.model_dump(mode='json')['values'] == ['0', '100000']


def test_catalog_has_economic_parents_for_totals_and_preserves_occurrences():
    ce = {r['code']: r for r in CATALOG['income_statement']}
    sp = {r['code']: r for r in CATALOG['balance_sheet']}
    cf = {r['code']: r for r in CATALOG['cashflow']}
    assert ce['ce09_ammortamenti']['parent_id'] == ce['10_ammortamenti_e_svalutazioni']['id']
    assert ce['net_profit']['parent_id'] is None
    assert ce['profit_before_tax']['parent_id'] is None
    assert sp['total_assets']['parent_id'] == sp['attivo']['id']
    difference = next(r for r in CATALOG['balance_sheet'] if r['difference'])
    assert difference['parent_id'] is None
    assert cf['cash_reconciliation.total_cashflow']['parent_id'] is None


def planned_report():
    from app.schemas.final_report_v2 import EditorialPlan
    report = fixture_report()
    plan = EditorialPlan.model_validate(dict(layout_version='test-1', font_version='font-1', asset_version='asset-1',
        source_hash=report.source_hash, plan_hash='0' * 64, pages=[dict(id='cover', section_id='cover', content_ids=['document'],
            note_id='cover-note', note_slot=dict(width_pt='400', height_pt='60', font_size_pt='9', max_lines=4))]), context={'skip_hash_validation': True})
    plan.plan_hash = plan.calculate_plan_hash()
    raw = report.model_dump(mode='json')
    raw['editorial_plan'] = plan.model_dump(mode='json')
    raw['editorial_notes'] = [dict(id='cover-note', content_ids=['document'], text='Nota neutrale sul perimetro del piano.', provenance='automatic',
        updated_at=raw['generated_at'], source_hash=report.source_hash, plan_hash=plan.plan_hash, revision=0, freshness='fresh')]
    raw['editorial_readiness'] = dict(status='ready', reasons=[])
    validated = FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})
    raw['model_hash'] = validated.calculate_model_hash()
    return FinalReportModelV2.model_validate(raw)


def test_editorial_text_changes_model_hash_without_invalidating_its_plan():
    report = planned_report()
    changed = report.model_copy(deep=True)
    changed.editorial_notes[0].text = 'Nuova nota manuale sul medesimo perimetro.'
    changed.editorial_notes[0].provenance = 'user'
    assert changed.calculate_source_hash() == report.source_hash
    assert changed.editorial_plan.calculate_plan_hash() == report.editorial_plan.plan_hash
    assert changed.calculate_model_hash() != report.model_hash


@pytest.mark.parametrize('mutation, error', [
    (lambda r: r['editorial_notes'].clear(), 'fresh note'),
    (lambda r: r['editorial_notes'][0].update(content_ids=['wrong-section']), 'planned page contents'),
    (lambda r: r['editorial_notes'][0].update(freshness='stale'), 'fresh note'),
    (lambda r: r['editorial_plan'].update(source_hash='1' * 64), 'current report sources'),
])
def test_editorial_finalization_contract_rejects_missing_or_misassociated_notes(mutation, error):
    raw = planned_report().model_dump(mode='json')
    mutation(raw)
    with pytest.raises(ValueError, match=error):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})


def test_layout_change_requires_a_new_plan_hash():
    from app.schemas.final_report_v2 import EditorialPlan
    plan = planned_report().editorial_plan.model_dump(mode='json')
    plan['font_version'] = 'different-font'
    with pytest.raises(ValueError, match='plan_hash'):
        EditorialPlan.model_validate(plan)


# --- M2-02C: composizioni e pareggio come dati canonici ---------------------

def write_v2_fixtures():
    """Rigenera le fixture v2 condivise: stesso percorso di `fixture_report`.

    Le fixture non si scrivono a mano: `PYTHONPATH=backend:. python
    tests/test_final_report_v2.py` le riscrive dai file v1 con l'assemblatore
    corrente, percé il JSON condiviso con il validatore TS resta un dump del
    modello, non un documento redatto a mano.
    """
    for name in ('bilancio', 'infrannuale', 'startup'):
        payload = fixture_report(name).model_dump(mode='json')
        path = ROOT / 'tests/fixtures/final_report/v2' / f'{name}.json'
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def group(report, identifier):
    return next(g for g in report.structure_series if g.id == identifier)


def test_structure_series_have_the_canonical_groups_and_ordered_series():
    from app.schemas.final_report_v2 import STRUCTURE_GROUP_SERIES
    report = fixture_report('infrannuale')
    assert [g.id for g in report.structure_series] == list(STRUCTURE_GROUP_SERIES)
    periods = [p.id for p in report.detailed_statements[0].periods]
    for group_ in report.structure_series:
        assert [p.id for p in group_.periods] == periods
        assert tuple(s.id for s in group_.series) == STRUCTURE_GROUP_SERIES[group_.id]
        for series in group_.series:
            assert len(series.values) == len(series.unavailable_reasons) == len(periods)
            assert all((v is None) == (r is not None) for v, r in zip(series.values, series.unavailable_reasons))


def test_composition_values_tie_to_the_statement_and_shares_declare_their_denominator():
    report = fixture_report('infrannuale')
    uses = group(report, 'composition_uses')
    balance = report.detailed_statements[1]
    cash_row = next(r for r in balance.rows if r.id == 'balance_sheet:sp09_disponibilita_liquide')
    totals = next(r for r in balance.rows if r.id == 'balance_sheet:total_assets')
    cash = next(s for s in uses.series if s.id == 'cash')
    assert cash.values == cash_row.values
    assert sum(s.values[0] for s in uses.series if s.unit == 'eur') == totals.values[0]
    shares = {s.id: s for s in uses.series if s.unit == 'percent'}
    for identifier, series in shares.items():
        amount = next(s for s in uses.series if s.id == identifier.removesuffix('_share'))
        for value, share, total in zip(amount.values, series.values, totals.values):
            if share is None:
                assert total <= 0
            else:
                assert share == value / total * Decimal('100')


def test_composition_sources_methodology_describes_the_unconditional_pfn_convention():
    """Minore (revisione finale lotto 2, 2026-09-26): la metodologia della «Composizione delle
    fonti» descriveva ancora la vecchia convenzione della PFN («banche e obbligazioni se
    positive, altrimenti debito meno i dettagli non bancari noti, altrimenti il debito totale»),
    superata da C03/C04 — `financial_debt_total` è ormai una somma incondizionata di banche,
    altri finanziatori e obbligazioni, sempre."""
    report = fixture_report('bilancio')
    sources = group(report, 'composition_sources')
    assert 'se positive' not in sources.methodology, sources.methodology
    assert 'altri finanziatori' in sources.methodology, sources.methodology


def test_break_even_uses_the_engine_declared_figures_on_plan_years():
    """A02 (lotto 2 fix rilievi, 2026-09-26): un anno di piano non ricalcola più
    fissi/variabili con la quota delle ipotesi (60/40 di default); riporta
    integralmente `engine_meta['pareggio']` del motore.

    lotto 2 fix rilievi (2026-09-26): F5, la colonna base/storica applica ora la STESSA regola
    del motore (`punto_di_pareggio`), non più `calculate_break_even_analysis` — qui senza
    `fixed_split` (nessuna ipotesi di piano passata a questa `DossierSource`), quindi il 60/40 di
    default si applica SOLO a ce05/ce06 (non più all'intero totale dei cinque campi): fissi =
    ce05_fisso(400) + ce06_fisso(200) + ce07(100) + ce08(200) + ce12(200) = 1100, variabili =
    ce05_variabile(600) + ce06_variabile(300) = 900."""
    from database.models import BalanceSheet, IncomeStatement
    from app.schemas.final_report_v2 import StatementPeriod
    bs = {column.name: Decimal('0') for column in BalanceSheet.__table__.columns if column.name.startswith('sp')}
    bs.update({'sp02_immob_immateriali': Decimal('2000'), 'sp09_disponibilita_liquide': Decimal('2000'), 'sp11_capitale': Decimal('4000')})
    inc = {column.name: Decimal('0') for column in IncomeStatement.__table__.columns if column.name.startswith('ce')}
    inc.update({'ce01_ricavi_vendite': Decimal('4000'), 'ce05_materie_prime': Decimal('1000'), 'ce06_servizi': Decimal('500'),
                'ce07_godimento_beni': Decimal('100'), 'ce08_costi_personale': Decimal('200'), 'ce12_oneri_diversi': Decimal('200')})
    # Gli stessi numeri della vecchia ripartizione 60/30 manuale, ora dichiarati
    # dal motore invece che ricalcolati dal report: fissi operativi 950, variabili
    # 1050, MdC 4000 − 1050 = 2950, pareggio 1288,14, sicurezza 67,80%.
    pareggio_motore = {
        'costi_variabili': '1050.00', 'costi_fissi': '950.00', 'costi_fissi_operativi': '950.00',
        'margine_contribuzione_pct': '73.75', 'fatturato_pareggio': '1288.14',
        'margine_sicurezza': '2711.86', 'margine_sicurezza_pct': '67.80',
    }
    report = extend_dossier(v1_report('bilancio', [2027]), [
        DossierSource(StatementPeriod(id='historical:2026', year=2026, label='2026', basis='historical', period_months=12, source='manual-check-base'),
                      bs, inc),
        DossierSource(StatementPeriod(id='forecast:2027', year=2027, label='2027', basis='forecast', period_months=12, source='manual-check'),
                      bs, inc, fixed_split=(Decimal('60'), Decimal('30')), pareggio_motore=pareggio_motore),
    ])
    series = {s.id: (s.values[0], s.values[1]) for s in group(report, 'break_even').series}
    # Colonna base/storica: F5, stessa regola del motore (`punto_di_pareggio`) col 60/40 di
    # default applicato solo a ce05/ce06 — mai più `calculate_break_even_analysis`, che spalmava
    # la stessa quota anche su ce07/ce08/ce12 (che il motore tratta come interamente fissi).
    assert series['fixed_costs'][0] == Decimal('1100.00')
    assert series['variable_costs'][0] == Decimal('900.00')
    assert series['contribution_margin'][0] == Decimal('3100.00')
    assert series['break_even_revenue'][0] == Decimal('1419.35')
    assert series['safety_margin_pct'][0] == Decimal('64.52')
    # Anno di piano: i valori del motore, mai la ripartizione 60/30 delle ipotesi
    # (che qui è deliberatamente diversa, per dimostrare che non viene più letta).
    assert series['fixed_costs'][1] == Decimal('950.00')
    assert series['variable_costs'][1] == Decimal('1050.00')
    assert series['contribution_margin'][1] == Decimal('2950.00')
    assert series['break_even_revenue'][1] == Decimal('1288.14')
    assert series['safety_margin_pct'][1] == Decimal('67.80')
    assert all((v is None) == (r is not None) for s in group(report, 'break_even').series for v, r in zip(s.values, s.unavailable_reasons))


def test_forecast_year_without_engine_meta_declares_break_even_as_null_not_zero():
    """A02 (lotto 2 fix rilievi, 2026-09-26): senza `pareggio_motore` (nessun
    `engine_meta['pareggio']` persistito) un anno di piano è `None` con
    `engine_meta_missing`, mai la vecchia `assumptions_missing` della quota 60/40."""
    report = extend_dossier(v1_report(), [DossierSource(
        StatementPeriod(id='forecast:2027', year=2027, label='2027', basis='forecast', period_months=12, source='no-assumptions'),
        {'sp09_disponibilita_liquide': Decimal('10')}, {'ce01_ricavi_vendite': Decimal('100')})])
    for series in group(report, 'break_even').series:
        assert series.values == [None]
        assert series.unavailable_reasons == ['engine_meta_missing']


def test_pareggio_motore_from_distinguishes_missing_engine_meta_from_missing_pareggio_key():
    """Minore (revisione finale lotto 2, 2026-09-26): un `engine_meta` presente ma senza la
    chiave `pareggio` (motore più vecchio del blocco pareggio) non è la stessa cosa di un anno
    senza `engine_meta` affatto — la prima ragione a valle dev'essere `pareggio_non_definito`
    (il motore che ha girato per quell'anno non ha mai calcolato la scomposizione), non
    `engine_meta_missing` (nessun motore ha mai girato)."""
    from app.services.final_report_dossier import pareggio_motore_from

    assert pareggio_motore_from(None) is None
    assert pareggio_motore_from({'engine_version': '1', 'erogazioni': '0.00'}) == {}
    pareggio = {'costi_variabili': '100.00', 'costi_fissi_operativi': '50.00'}
    assert pareggio_motore_from({'engine_version': '2', 'pareggio': pareggio, 'erogazioni': '0.00'}) == pareggio


def test_forecast_year_with_engine_meta_but_no_pareggio_key_declares_pareggio_non_definito():
    """Stesso minore, end-to-end: un `ForecastYear.engine_meta` presente ma senza `pareggio`
    (motore più vecchio) dichiara `pareggio_non_definito`, non `engine_meta_missing` — il report
    distingue «il motore non l'ha calcolato» da «nessun motore ha mai girato per quest'anno»."""
    report = extend_dossier(v1_report(), [DossierSource(
        StatementPeriod(id='forecast:2027', year=2027, label='2027', basis='forecast', period_months=12, source='old-engine'),
        {'sp09_disponibilita_liquide': Decimal('10')}, {'ce01_ricavi_vendite': Decimal('100')},
        pareggio_motore={})])
    for series in group(report, 'break_even').series:
        assert series.values == [None]
        assert series.unavailable_reasons == ['pareggio_non_definito']


def test_break_even_fixed_costs_tolerance_scales_with_a_thin_margin():
    """Fix round 2 (lotto 2 fix rilievi, 2026-09-26): la lega su `fixed_costs`
    introdotta nel giro 1 (`break_even_revenue × contribution_margin / ricavi ==
    fixed_costs`) a tolleranza fissa di un centesimo rialzava su un'uscita
    GENUINA del motore quando il margine è sottile — bep, margine e fissi sono
    arrotondati al centesimo ciascuno per conto proprio, e l'errore si propaga
    amplificato di bep/ricavi (grande proprio quando il margine è sottile).
    Tolleranza proporzionale: `0,01 × (1 + (bep + margine) / ricavi)`.

    Stessi ordini di grandezza usati dal controllore per misurare l'errore
    peggiore: ricavi 4.109.510,00, margine 1% e 10%, fissi ≈ 1.000.000. Un solo
    centesimo di scarto sul margine — che la formula amplifica di bep/ricavi,
    ≈2,53× al 10% e ≈24,34× all'1% — supera già la vecchia tolleranza fissa
    (0,024 e 0,243 > 0,01) mentre resta sotto quella nuova (0,035 e 0,253): la
    riga (a) verifica che un report così costruito non rialzi. La riga (b)
    manomette `fixed_costs` di 1.000 (un tampering vero, non un arrotondamento)
    e verifica che rialzi comunque, alla stessa identità."""
    from database.models import BalanceSheet, IncomeStatement
    revenue = Decimal('4109510.00')

    def _thin_margin_source(pid, year, margin, bep, fixed):
        bs = {'sp09_disponibilita_liquide': Decimal('10')}
        inc = {'ce01_ricavi_vendite': revenue}
        pareggio_motore = {
            'costi_variabili': str(revenue - margin), 'costi_fissi_operativi': str(fixed),
            'fatturato_pareggio': str(bep), 'margine_sicurezza_pct': str(Decimal('100') - bep / revenue * Decimal('100')),
        }
        return DossierSource(StatementPeriod(id=pid, year=year, label=pid, basis='forecast', period_months=12,
                                             source='thin-margin-fixture'), bs, inc, pareggio_motore=pareggio_motore)

    # (a) genuina: accettata, pur superando la vecchia tolleranza fissa.
    sources = [
        _thin_margin_source('forecast:2027', 2027, Decimal('410951.01'), Decimal('10000000.00'), Decimal('1000000.00')),  # margine 10%
        _thin_margin_source('forecast:2028', 2028, Decimal('41095.11'), Decimal('100000000.00'), Decimal('1000000.00')),  # margine 1%
    ]
    report = extend_dossier(v1_report('bilancio', [2027, 2028]), sources)
    fixed_series = next(s for s in group(report, 'break_even').series if s.id == 'fixed_costs')
    assert fixed_series.values == [Decimal('1000000.00'), Decimal('1000000.00')]
    assert fixed_series.unavailable_reasons == [None, None]

    # (b) manomessa: +1.000 su `fixed_costs` rialza comunque, sulla stessa identità.
    raw = report.model_dump(mode='json')
    for index in (0, 1):
        tampered = copy.deepcopy(raw)
        cell = _series(tampered, 'break_even', 'fixed_costs')
        cell['values'][index] = str(Decimal(cell['values'][index]) + Decimal('1000.00'))
        with pytest.raises(ValueError, match="break-even fixed costs must reconcile with the engine's own identity"):
            FinalReportModelV2.model_validate(tampered, context={'skip_hash_validation': True})


def test_break_even_split_tolerates_the_rounding_of_the_statement_rows():
    """SUP-26 (2026-12-17): il motore calcola il pareggio di un anno di piano sui valori a
    precisione piena e arrotonda fissi e variabili al centesimo solo alla fine, mentre le righe
    del conto economico sono salvate già arrotondate una per una. In produzione la somma delle
    righe superava fissi + variabili di 0,02 e il dossier rispondeva 500. Qui ogni riga perde
    quasi mezzo centesimo nello stesso verso: il report va costruito senza errori, mentre una
    manomissione vera (+1,00 sui fissi) rialza ancora."""
    from database.models import BalanceSheet, IncomeStatement
    from calculations.projection_common import punto_di_pareggio

    piena = {  # valori a precisione piena, come li vede il motore
        'ce01_ricavi_vendite': Decimal('1264870.984'), 'ce02_variazioni_rimanenze': Decimal('14094.276'),
        'ce03_lavori_interni': Decimal('0.006'), 'ce03a_incrementi_immobilizzazioni': Decimal('0.006'),
        'ce04_altri_ricavi': Decimal('105171.026'), 'ce05_materie_prime': Decimal('976608.374'),
        'ce06_servizi': Decimal('145871.154'), 'ce07_godimento_beni': Decimal('58813.284'),
        'ce08_costi_personale': Decimal('145091.814'), 'ce10_var_rimanenze_mat_prime': Decimal('-13828.336'),
        'ce11_accantonamenti': Decimal('0.004'), 'ce11b_altri_accantonamenti': Decimal('0.004'),
        'ce12_oneri_diversi': Decimal('8332.114'),
    }
    q2 = lambda v: v.quantize(Decimal('0.01'))
    ce05 = piena['ce05_materie_prime'] + piena['ce10_var_rimanenze_mat_prime']
    ce06 = piena['ce06_servizi']
    esito = punto_di_pareggio(
        ce01=piena['ce01_ricavi_vendite'], ce02=piena['ce02_variazioni_rimanenze'], ce03=piena['ce03_lavori_interni'],
        ce03a=piena['ce03a_incrementi_immobilizzazioni'], ce04=piena['ce04_altri_ricavi'],
        ce05_fixed=ce05 * Decimal('0.1'), ce05_variable=ce05 * Decimal('0.9'),
        ce06_fixed=ce06 * Decimal('0.5'), ce06_variable=ce06 * Decimal('0.5'),
        ce07=piena['ce07_godimento_beni'], ce08=piena['ce08_costi_personale'], ce10=Decimal('0'),
        ce11=piena['ce11_accantonamenti'], ce11b=piena['ce11b_altri_accantonamenti'], ce12=piena['ce12_oneri_diversi'])
    pareggio_motore = {k: (None if v is None else str(q2(v))) for k, v in esito.items()}

    inc = {c.name: Decimal('0') for c in IncomeStatement.__table__.columns if c.name.startswith('ce')}
    inc.update({k: q2(v) for k, v in piena.items()})
    bs = {c.name: Decimal('0') for c in BalanceSheet.__table__.columns if c.name.startswith('sp')}
    righe = (sum(inc[k] for k in ('ce05_materie_prime', 'ce06_servizi', 'ce07_godimento_beni', 'ce08_costi_personale',
                                  'ce12_oneri_diversi', 'ce10_var_rimanenze_mat_prime', 'ce11_accantonamenti',
                                  'ce11b_altri_accantonamenti'))
             - sum(inc[k] for k in ('ce04_altri_ricavi', 'ce02_variazioni_rimanenze', 'ce03_lavori_interni',
                                    'ce03a_incrementi_immobilizzazioni')))
    scarto = Decimal(pareggio_motore['costi_fissi_operativi']) + Decimal(pareggio_motore['costi_variabili']) - righe
    assert Decimal('0.01') < abs(scarto) <= Decimal('0.07'), scarto  # oltre il vecchio centesimo fisso

    def build(pareggio):
        source = DossierSource(StatementPeriod(id='forecast:2027', year=2027, label='2027', basis='forecast',
                                               period_months=12, source='rounding-fixture'), bs, inc, pareggio_motore=pareggio)
        return extend_dossier(v1_report('bilancio', [2027]), [source])

    report = build(pareggio_motore)
    fixed_series = next(s for s in group(report, 'break_even').series if s.id == 'fixed_costs')
    assert fixed_series.values == [Decimal(pareggio_motore['costi_fissi_operativi'])]

    # Fissi del motore spostati in modo che fissi + variabili si scostino dalle righe di
    # 0,99 (accettato) o 1,01 (rifiutato); ricavi di pareggio ricalcolati sugli stessi fissi,
    # così scatta solo questo controllo.
    ricavi = inc['ce01_ricavi_vendite']
    margine = ricavi - Decimal(pareggio_motore['costi_variabili'])
    for delta, accettato in ((Decimal('0.99'), True), (Decimal('1.01'), False)):
        spostato = dict(pareggio_motore)
        fissi = Decimal(pareggio_motore['costi_fissi_operativi']) + delta - scarto
        spostato['costi_fissi_operativi'] = str(fissi)
        spostato['fatturato_pareggio'] = str((fissi * ricavi / margine).quantize(Decimal('0.01')))
        if accettato:
            build(spostato)
        else:
            with pytest.raises(ValueError, match="break-even costs must split the operating costs"):
                build(spostato)


@pytest.mark.parametrize('locate, error', [
    (lambda raw: _swap(raw, 'composition_uses', 'cash'), 'must match the statement rows'),
    # lotto 2 fix rilievi (2026-09-26), fix round 1: su un anno di piano `fixed_costs`
    # viene da `engine_meta['pareggio']` del motore (costi_fissi_operativi,
    # riconciliato sul MOL), non più da una ripartizione dei cinque costi operativi
    # canonici.
    # F5 (decisione del proprietario, 2026-09-26): la lega "must split the operating
    # costs" torna a valere anche sugli anni di piano (e su ogni colonna), perché ora
    # confronta `fixed + variable` con la somma CORRETTA delle rettifiche (ce02/03/03a/
    # 04/10/11/11b incluse), che vale per costruzione qualunque sia la quota fisso/
    # variabile: su questa manomissione (solo `fixed_costs` alterato) è lei a scattare
    # per prima, prima che il ciclo arrivi alla lega sull'identità di pareggio del
    # motore (`bep × MdC / ricavi == costi_fissi`) — la seconda resta comunque attiva e
    # coperta dal caso "manomessa" di `test_break_even_fixed_costs_tolerance_scales_
    # with_a_thin_margin` qui sotto, dove il totale dei cinque costi non basta a
    # isolarla (`fixed_split` non è nella fixture sintetica lì usata).
    # SUP-26 (2026-12-17): la lega tollera 1 € di arrotondamenti, quindi la manomissione
    # sposta i fissi di 1.000 € invece di riscriverli a 1 (sul fixture sintetico era < 1 €).
    (lambda raw: _shift(raw, 'break_even', 'fixed_costs', Decimal('1000')), "break-even costs must split the operating costs"),
    (lambda raw: _bump(raw, 'break_even', 'contribution_margin'), 'contribution margin must equal revenue minus variable costs'),
    (lambda raw: _bump(raw, 'cost_incidence', 'services'), 'must match indicator'),
    (lambda raw: _reorder_periods(raw, 'composition_sources'), 'canonical statement periods'),
])
def test_contract_rejects_a_series_whose_periods_were_swapped(locate, error):
    raw = fixture_report('infrannuale').model_dump(mode='json')
    assert raw['detailed_statements'][1]['rows'] and len(set(next(
        r['values'] for r in raw['detailed_statements'][1]['rows']
        if r['id'] == 'balance_sheet:sp09_disponibilita_liquide'))) > 1, 'fixture must distinguish its periods'
    locate(raw)
    with pytest.raises(ValueError, match=error):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})


def _series(raw, group_id, series_id):
    return next(s for g in raw['structure_series'] if g['id'] == group_id for s in g['series'] if s['id'] == series_id)


def _swap(raw, group_id, series_id):
    series = _series(raw, group_id, series_id)
    series['values'][0], series['values'][1] = series['values'][1], series['values'][0]
    series['unavailable_reasons'][0], series['unavailable_reasons'][1] = series['unavailable_reasons'][1], series['unavailable_reasons'][0]


def _bump(raw, group_id, series_id):
    _series(raw, group_id, series_id)['values'][0] = '1'


def _shift(raw, group_id, series_id, delta):
    cell = _series(raw, group_id, series_id)
    cell['values'][0] = str(Decimal(cell['values'][0]) + delta)


def _reorder_periods(raw, group_id):
    group_ = next(g for g in raw['structure_series'] if g['id'] == group_id)
    group_['periods'].reverse()


def test_v2_dump_round_trips_the_structure_series():
    for workflow in ('bilancio', 'infrannuale', 'startup'):
        encoded = fixture_report(workflow).model_dump(mode='json')
        assert FinalReportModelV2.model_validate_json(json.dumps(encoded)).model_dump(mode='json') == encoded


# --- M2-02G fase 2, traccia B: le serie delle pagine executive ---------------------

EXECUTIVE_WINDOW_CHARTS = ('practice_margins_full', 'practice_liquidity_ratios',
                           'practice_pfn_ebitda_trend', 'practice_safety_margin_trend')


def _window_source(pid, year, basis, revenue):
    from database.models import BalanceSheet, IncomeStatement
    bs = {c.name: Decimal('0') for c in BalanceSheet.__table__.columns if c.name.startswith('sp')}
    inc = {c.name: Decimal('0') for c in IncomeStatement.__table__.columns if c.name.startswith('ce')}
    bs.update({'sp02_immob_immateriali': Decimal('80'), 'sp05_rimanenze': Decimal('20'),
               'sp06_crediti_breve': revenue, 'sp09_disponibilita_liquide': Decimal('10'),
               'sp11_capitale': revenue, 'sp16_debiti_breve': Decimal('100'),
               # F1 (lotto 2 fix rilievi, 2026-09-26): il debito a breve va dettagliato come
               # banche, altrimenti sp16a/b/c tutte a zero con sp16 positivo dichiara la PFN
               # indefinita (`financial_debt_detail_unavailable`) — questa fixture vuole un
               # PFN vero su ogni periodo, per testare la meccanica del grafico, non la nuova
               # diagnostica.
               'sp16a_debiti_banche_breve': Decimal('100')})
    # Costi non proporzionali ai ricavi: i margini cambiano fra periodo,
    # quindi uno scambio di colonne nei test di mutazione è davvero rilevabile.
    inc.update({'ce01_ricavi_vendite': revenue, 'ce05_materie_prime': revenue * Decimal('0.6') + (year - 2024)})
    return DossierSource(StatementPeriod(id=pid, year=year, label=pid, basis=basis, period_months=12,
                                         source='window-fixture'), bs, inc,
                         fixed_split=(Decimal('40'), Decimal('40')), pareggio_motore=_synthetic_pareggio_motore(inc))


def window_report():
    """v1 `infrannuale` + una chiusura 2026 accanto al piano 2027-2029."""
    report = v1_report('infrannuale')
    sources = [_window_source('closing:2026', 2026, 'closing', Decimal('250'))]
    sources += [_window_source(f'forecast:{year}', year, 'forecast', Decimal('300') + i * Decimal('50'))
                for i, year in enumerate(report.practice.periods.forecast_years)]
    return extend_dossier(report, sources)


def test_executive_window_charts_are_declared_on_the_closing_plus_plan_axis():
    report = window_report()
    statement_periods = {p.id: p.year for p in report.detailed_statements[0].periods}
    for chart in (c for c in report.chart_series if c.id in EXECUTIVE_WINDOW_CHARTS):
        assert chart.period_ids == ['closing:2026'] + [f'forecast:{y}' for y in report.practice.periods.forecast_years]
        assert chart.categories == [statement_periods[pid] for pid in chart.period_ids] == [2026, 2027, 2028, 2029]
        assert all(len(metric.values) == 4 for metric in chart.series)
    indicators = {i.id: i for i in report.indicator_catalog}
    margins = next(c for c in report.chart_series if c.id == 'practice_margins_full')
    assert [m.key for m in margins.series] == ['practice.ebitda_margin', 'practice.ebit_margin']
    by_id = {p.id: v for p, v in zip(indicators['practice.ebit_margin'].periods, indicators['practice.ebit_margin'].values)}
    assert margins.series[1].values == [by_id[pid] for pid in margins.period_ids]
    assert by_id['closing:2026'] is not None  # L'EBIT della chiusura è ricostruibile: il punto esiste.
    safety = next(c for c in report.chart_series if c.id == 'practice_safety_margin_trend')
    cells = {p.id: v for p, v in zip(group(window_report(), 'break_even').periods,
                                     next(s for s in group(window_report(), 'break_even').series if s.id == 'safety_margin_pct').values)}
    assert safety.series[0].values == [cells[pid] for pid in safety.period_ids]
    # Parità valore/motivo: nessun punto inventato dove la fonte tace.
    for chart in (c for c in report.chart_series if c.id in EXECUTIVE_WINDOW_CHARTS):
        for metric in chart.series:
            assert all(v is not None for v in metric.values)


def test_window_chart_without_plan_assumptions_keeps_the_declared_nulls():
    """Un anno di piano senza ipotesi esce `None` anche dalla serie di pag. 17:
    il grafico deve riportare il buco dichiarato, non un valore di ripiego."""
    report = window_report()
    raw = report.model_dump(mode='json')
    for s in raw['structure_series'][3]['series']:
        if s['id'] == 'safety_margin_pct':
            s['values'] = [s['values'][0], None, None, None]
            s['unavailable_reasons'] = [None, 'assumptions_missing', 'assumptions_missing', 'assumptions_missing']
    # Il grafico che mantiene i valori vecchi mentre la cella strutturale
    # dichiara `None` è una contraddizione: va rifiutato.
    with pytest.raises(ValueError, match='match referenced structure series'):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})
    # Con il `None` dichiarato anche nel grafico, la serie passa e resta forata.
    for c in raw['chart_series']:
        if c['id'] == 'practice_safety_margin_trend':
            c['series'][0]['values'] = [c['series'][0]['values'][0], None, None, None]
    validated = FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})
    safety = next(c for c in validated.chart_series if c.id == 'practice_safety_margin_trend')
    assert safety.series[0].values[1:] == [None, None, None]


@pytest.mark.parametrize('mutate, error', [
    (lambda raw: _mutate_window(raw, 'practice_margins_full', 'practice.ebit_margin'), 'match referenced indicators'),
    (lambda raw: _mutate_window(raw, 'practice_liquidity_ratios', 'practice.quick_ratio'), 'match referenced indicators'),
    (lambda raw: _mutate_window(raw, 'practice_pfn_ebitda_trend', 'practice.pfn_ebitda'), 'match referenced indicators'),
])
def test_contract_rejects_a_window_chart_detached_from_its_indicator(mutate, error):
    raw = window_report().model_dump(mode='json')
    mutate(raw)
    with pytest.raises(ValueError, match=error):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})


def _mutate_window(raw, chart_id, ref):
    chart = next(c for c in raw['chart_series'] if c['id'] == chart_id)
    index = [s['key'] for s in chart['series']].index(ref)
    values = chart['series'][index]['values']
    values[0], values[-1] = values[-1], values[0]


def test_contract_rejects_incoherent_window_chart_declarations():
    from app.schemas.final_report_v2 import DossierChartSeries
    base = dict(id='x-window', title='X', unit='percent', categories=[2026, 2027],
                series=[{'key': 'a', 'label': 'A', 'values': ['1', '2']}], methodology='m')
    with pytest.raises(ValueError, match='cannot reference both'):
        DossierChartSeries.model_validate(dict(base, indicator_ids=['practice.ebitda_margin'],
                                               structure_refs=['break_even:safety_margin_pct']))
    with pytest.raises(ValueError, match='must declare their periods'):
        DossierChartSeries.model_validate(dict(base, structure_refs=['break_even:safety_margin_pct']))
    with pytest.raises(ValueError, match='align with metrics'):
        DossierChartSeries.model_validate(dict(base, indicator_ids=['practice.ros', 'practice.roi']))
    raw = window_report().model_dump(mode='json')
    for chart in raw['chart_series']:
        if chart['id'] == 'practice_margins_full':
            chart['period_ids'] = ['closing:2026', 'adjusted:2026']
            chart['categories'] = [2026, 2026]
    with pytest.raises(ValueError, match='must be unique'):
        FinalReportModelV2.model_validate(raw, context={'skip_hash_validation': True})


def test_annual_dossier_window_falls_back_to_the_last_historical_anchor():
    from app.services.final_report_dossier import DossierSource, StatementPeriod, _window_periods
    p = lambda pid, year, basis: StatementPeriod(id=pid, year=year, label=pid, basis=basis, period_months=12, source='x')
    s = lambda pid, year, basis: DossierSource(p(pid, year, basis), None, None)
    periods = [s('historical:2024', 2024, 'historical'), s('historical:2025', 2025, 'historical'),
               s('forecast:2026', 2026, 'forecast'), s('forecast:2027', 2027, 'forecast')]
    assert [x.id for x in _window_periods(periods)] == ['historical:2025', 'forecast:2026', 'forecast:2027']
    closing = periods + [s('closing:2025', 2025, 'closing')]
    assert [x.id for x in _window_periods(closing)][0].startswith('closing:')
    five = [s('historical:2025', 2025, 'historical')] + [s(f'forecast:{y}', y, 'forecast') for y in range(2026, 2031)]
    assert [x.id for x in _window_periods(five)] == [f'forecast:{y}' for y in range(2026, 2031)]


if __name__ == '__main__':
    write_v2_fixtures()
    print('v2 fixtures rewritten from the assembler')
