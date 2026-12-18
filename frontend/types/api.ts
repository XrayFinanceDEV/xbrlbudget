// API Response Types

export interface Company {
  id: number;
  name: string;
  tax_id: string | null;
  sector: number;
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScenarioSummary {
  id: number;
  name: string;
  scenario_type: string;
  base_year: number;
  period_months: number | null;
  is_active: number;
  has_forecast: boolean;
  source_scenario_id?: number | null;
  workflow_type?: "infrannuale" | "bilancio" | "startup" | null;
  created_at: string | null;
}

export interface CompanyWithScenarios extends Company {
  scenarios: ScenarioSummary[];
}

export interface FinancialYear {
  id: number;
  company_id: number;
  year: number;
  created_at: string;
  updated_at: string;
}

export interface ExistingBalanceOption {
  id: number;
  year: number;
  period_months: number | null;
}

export interface BalanceSheet {
  id: number;
  financial_year_id: number;
  sp01_crediti_soci: string;
  sp02_immob_immateriali: string;
  sp03_immob_materiali: string;
  sp04_immob_finanziarie: string;

  // Detailed breakdown - Immobilizzazioni finanziarie
  sp04a_partecipazioni: string;
  sp04b_crediti_immob_breve: string;
  sp04c_crediti_immob_lungo: string;
  sp04d_altri_titoli: string;
  sp04e_strumenti_derivati_attivi: string;

  sp05_rimanenze: string;
  sp05a_materie_prime: string;
  sp05b_prodotti_in_corso: string;
  sp05c_lavori_in_corso: string;
  sp05d_prodotti_finiti: string;
  sp05e_acconti: string;
  sp06_crediti_breve: string;
  sp07_crediti_lungo: string;

  // Detailed breakdown - Crediti. sp06e/sp06f non sono crediti commerciali:
  // il motore li porta avanti invece di scalarli coi ricavi via DSO, e il
  // segnaposto «auto:» delle ipotesi li scorpora per dire il vero.
  sp06a_crediti_clienti_breve: string;
  sp06b_crediti_controllate_breve: string;
  sp06c_crediti_collegate_breve: string;
  sp06d_crediti_controllanti_breve: string;
  sp06e_crediti_tributari_breve: string;
  sp06f_imposte_anticipate_breve: string;
  sp06g_crediti_altri_breve: string;
  sp07a_crediti_clienti_lungo: string;
  sp07b_crediti_controllate_lungo: string;
  sp07c_crediti_collegate_lungo: string;
  sp07d_crediti_controllanti_lungo: string;
  sp07e_crediti_tributari_lungo: string;
  sp07f_imposte_anticipate_lungo: string;
  sp07g_crediti_altri_lungo: string;

  sp08_attivita_finanziarie: string;
  sp09_disponibilita_liquide: string;
  sp10_ratei_risconti_attivi: string;
  sp11_capitale: string;
  sp12_riserve: string;

  // Detailed breakdown - Patrimonio Netto (Riserve)
  sp12a_riserva_sovrapprezzo: string;
  sp12b_riserve_rivalutazione: string;
  sp12c_riserva_legale: string;
  sp12d_riserve_statutarie: string;
  sp12e_altre_riserve: string;
  sp12f_riserva_copertura_flussi: string;
  sp12g_utili_perdite_portati: string;
  sp12h_riserva_neg_azioni_proprie: string;

  sp13_utile_perdita: string;
  sp14_fondi_rischi: string;
  sp14a_fondi_trattamento_quiescenza: string;
  sp14b_fondi_imposte: string;
  sp14c_strumenti_derivati_passivi: string;
  sp14d_altri_fondi: string;
  sp15_tfr: string;
  sp16_debiti_breve: string;
  sp17_debiti_lungo: string;

  // Detailed breakdown - Financial debts
  sp16a_debiti_banche_breve: string;
  sp17a_debiti_banche_lungo: string;
  sp16b_debiti_altri_finanz_breve: string;
  sp17b_debiti_altri_finanz_lungo: string;
  sp16c_debiti_obbligazioni_breve: string;
  sp17c_debiti_obbligazioni_lungo: string;

  // Detailed breakdown - Operating debts
  sp16d_debiti_fornitori_breve: string;
  sp17d_debiti_fornitori_lungo: string;
  sp16e_debiti_tributari_breve: string;
  sp17e_debiti_tributari_lungo: string;
  sp16f_debiti_previdenza_breve: string;
  sp17f_debiti_previdenza_lungo: string;
  sp16g_altri_debiti_breve: string;
  sp17g_altri_debiti_lungo: string;

  sp18_ratei_risconti_passivi: string;
  created_at: string;
  updated_at: string;
  total_assets: number;
  total_equity: number;
  total_liabilities: number;
  fixed_assets: number;
  current_assets: number;
  current_liabilities: number;
  total_debt: number;
  working_capital_net: number;
}

export interface IncomeStatement {
  id: number;
  financial_year_id: number;
  // A) Valore della Produzione
  ce01_ricavi_vendite: string;
  ce02_variazioni_rimanenze: string;
  ce03_lavori_interni: string;
  ce03a_incrementi_immobilizzazioni: string;
  ce04_altri_ricavi: string;
  // B) Costi della Produzione
  ce05_materie_prime: string;
  ce06_servizi: string;
  ce07_godimento_beni: string;
  ce08_costi_personale: string;
  ce08a_tfr_accrual: string;  // TFR accrual detail
  ce08b_salari_stipendi: string;  // Salari e stipendi
  ce08c_oneri_sociali: string;  // Oneri sociali
  ce08d_altri_costi_personale: string;  // Altri costi personale
  ce09_ammortamenti: string;  // Total depreciation
  ce09a_ammort_immateriali: string;  // Intangible depreciation
  ce09b_ammort_materiali: string;  // Tangible depreciation
  ce09c_svalutazioni: string;  // Other fixed asset write-downs (c)
  ce09d_svalutazione_crediti: string;  // Receivables write-downs (d)
  ce10_var_rimanenze_mat_prime: string;
  ce11_accantonamenti: string;
  ce11b_altri_accantonamenti: string;  // Other provisions
  ce12_oneri_diversi: string;
  // C) Proventi e Oneri Finanziari
  ce13_proventi_partecipazioni: string;
  ce14_altri_proventi_finanziari: string;
  ce15_oneri_finanziari: string;
  ce16_utili_perdite_cambi: string;
  // D) Rettifiche Attività Finanziarie
  ce17_rettifiche_attivita_fin: string;
  // E) Proventi e Oneri Straordinari
  ce18_proventi_straordinari: string;
  ce19_oneri_straordinari: string;
  // Imposte
  ce20_imposte: string;
  created_at: string;
  updated_at: string;
  // Computed fields
  production_value: number;
  production_cost: number;
  ebitda: number;
  ebit: number;
  financial_result: number;
  extraordinary_result: number;
  profit_before_tax: number;
  net_profit: number;
  revenue: number;
}

// Calculation Response Types

export interface WorkingCapitalMetrics {
  ccln: number;
  ccn: number;
  ms: number;
  mt: number;
}

export interface LiquidityRatios {
  current_ratio: number;
  quick_ratio: number;
  acid_test: number;
}

export interface SolvencyRatios {
  autonomy_index: number;
  leverage_ratio: number;
  debt_to_equity: number;
  debt_to_production: number;
}

export interface ProfitabilityRatios {
  roe: number;
  roi: number;
  ros: number;
  /** `null` senza debito finanziario (banche, altri finanziatori, obbligazioni): "n.d.", non 0%. */
  rod: number | null;
  ebitda_margin: number;
  ebit_margin: number;
  net_margin: number;
}

export interface ActivityRatios {
  asset_turnover: number;
  /** `null` con consumo di materie prime non positivo (es. nessuna riga distinta, servizi): "n.d.". */
  inventory_turnover_days: number | null;
  /** `null` con crediti commerciali non dettagliati (F1, lotto 2 fix rilievi 2026-09-26): "n.d.". */
  receivables_turnover_days: number | null;
  payables_turnover_days: number;
  working_capital_days: number;
  /** `null` quando `inventory_turnover_days` o `receivables_turnover_days` lo è. */
  cash_conversion_cycle: number | null;
}

export interface CoverageRatios {
  fixed_assets_coverage_with_equity_and_ltdebt: number;
  fixed_assets_coverage_with_equity: number;
  independence_from_third_parties: number;
}

export interface TurnoverRatios {
  inventory_turnover: number;
  receivables_turnover: number;
  payables_turnover: number;
  working_capital_turnover: number;
  total_assets_turnover: number;
}

export interface ExtendedProfitabilityRatios {
  /** `null` se `rod` lo è (nessun debito finanziario). */
  spread: number | null;
  financial_leverage_effect: number;
  ebitda_on_sales: number;
  financial_charges_on_revenue: number;
}

export interface EfficiencyRatios {
  revenue_per_employee_cost: number;
  revenue_per_materials_cost: number;
}

export interface BreakEvenAnalysis {
  fixed_costs: number;
  variable_costs: number;
  contribution_margin: number;
  contribution_margin_percentage: number;
  break_even_revenue: number;
  safety_margin: number;
  operating_leverage: number;
  fixed_cost_multiplier: number;
}

export interface AllRatios {
  working_capital: WorkingCapitalMetrics;
  liquidity: LiquidityRatios;
  solvency: SolvencyRatios;
  profitability: ProfitabilityRatios;
  activity: ActivityRatios;
  coverage: CoverageRatios;
  turnover: TurnoverRatios;
  extended_profitability: ExtendedProfitabilityRatios;
  efficiency: EfficiencyRatios;
  break_even: BreakEvenAnalysis;
}

export interface MultiYearRatios {
  company_id: number;
  scenario_id: number;
  base_year: number;
  years: number[];
  ratios: AllRatios[];
}

export interface SummaryMetrics {
  revenue: number;
  ebitda: number;
  ebit: number;
  net_profit: number;
  total_assets: number;
  total_equity: number;
  total_debt: number;
  working_capital: number;
  current_ratio: number;
  roe: number;
  roi: number;
  debt_to_equity: number;
  ebitda_margin: number;
}

export interface AltmanComponents {
  A: number;
  B: number;
  C: number;
  D: number;
  E: number;
}

export interface AltmanResult {
  z_score: number;
  components: AltmanComponents;
  classification: "safe" | "gray_zone" | "distress";
  interpretation_it: string;
  sector: number;
  model_type: "manufacturing" | "services";
}

export interface IndicatorScore {
  code: string;
  name: string;
  value: number;
  points: number;
  max_points: number;
  percentage: number;
}

export interface FGPMIResult {
  total_score: number;
  max_score: number;
  rating_class: number;
  rating_code: string;
  rating_description: string;
  risk_level: string;
  sector_model: string;
  revenue_bonus: number;
  indicators: Record<string, IndicatorScore>;
}

export interface FinancialAnalysis {
  company_id: number;
  year: number;
  sector: number;
  ratios: AllRatios;
  altman: AltmanResult;
  fgpmi: FGPMIResult;
  summary: SummaryMetrics;
}

// Budget Scenarios

export interface BudgetScenario {
  id: number;
  company_id: number;
  name: string;
  base_year: number;
  scenario_type: "budget" | "infrannuale";
  period_months: number | null;
  source_scenario_id?: number | null;
  workflow_type?: "infrannuale" | "bilancio" | "startup" | null;
  extra_accounting_alerts?: ExtraAccountingAlerts | null;
  extra_accounting_alerts_updated_at?: string | null;
  description: string | null;
  is_active: number;
  created_at: string;
  updated_at: string;
}

export interface ExtraAccountingAlerts {
  retribuzioni: boolean;
  fornitori: boolean;
  banche: boolean;
  inps: boolean;
  inail: boolean;
  riscossione: boolean;
  iva: boolean;
}

export interface ExtraAccountingAlertsResponse {
  alerts: ExtraAccountingAlerts;
  updated_at: string | null;
}

export interface BudgetScenarioCreate {
  company_id: number;
  name: string;
  base_year: number;
  scenario_type?: "budget" | "infrannuale";
  period_months?: number;
  workflow_intent?: "startup";
  reuse_existing?: boolean;
  description?: string;
  is_active?: number;
}

export interface BudgetScenarioUpdate {
  name?: string;
  description?: string;
  is_active?: number;
}

// Intra-Year Comparison Types
export interface IntraYearComparisonItem {
  code: string;
  label: string;
  partial_value: number;
  reference_value: number;
  prior_value: number;
  pct_of_reference: number;
  annualized_value: number;
}

export interface IntraYearComparison {
  partial_year: number;
  reference_year: number;
  prior_year: number | null;
  has_reference: boolean;
  period_months: number;
  income_items: IntraYearComparisonItem[];
  balance_items: IntraYearComparisonItem[];
}

export interface FinancingLoanInput {
  name?: string | null;
  amount: number;
  opening_residual: number;
  duration_years?: number | null;
  repayments?: number[] | null;
  interest_rate: number;
  grace_years: number;
  balloon_pct: number;
}

/** Un altro finanziatore (sp16b/sp17b) scadenziato per anno (spec 2026-09-15 §5.3). */
export interface OtherLenderInput {
  name?: string | null;
  opening_residual: number;
  interest_rate: number;
  /** Capitale rimborsato in ciascun anno di piano, indice 0 = primo anno. */
  repayments: number[];
}

export interface TemporaryDifferenceInput {
  name: string;
  kind: "deductible" | "taxable";
  maturity: "short" | "long";
  opening_amount: number;
  additions: number;
  reversals: number;
  tax_rate?: number | null;
}

export type PregressoKey = "crediti_commerciali" | "crediti_tributari_breve" | "crediti_tributari_lungo" | "debiti_fornitori" | "debiti_tributari" | "debiti_previdenziali" | "altri_debiti";

export interface PregressoPlan {
  opening: number;
  amounts: number[];
  writeoff?: number[] | null;
  /** Crediti commerciali non incassati nel piano (es. infragruppo): spegne le
   *  caselle di scadenziamento e scrive 0 su ogni anno (spec 2026-09-15 §4.5). */
  non_incassato?: boolean | null;
}

export interface PregressoTributari extends PregressoPlan {
  saldo: number;
  rateizzato: number;
  acconto_pct: number;
}

export interface Pregresso {
  crediti_commerciali?: PregressoPlan | null;
  crediti_tributari_breve?: PregressoPlan | null;
  crediti_tributari_lungo?: PregressoPlan | null;
  acconti_tributari_storici?: number;
  debiti_fornitori?: PregressoPlan | null;
  debiti_tributari?: PregressoTributari | null;
  debiti_previdenziali?: PregressoPlan | null;
  altri_debiti?: PregressoPlan | null;
}

export interface PregressoDetail {
  opening: number;
  closed: number;
  writeoff: number;
  residual_short: number;
  residual_long: number;
  generated: number;
  mode: "legacy" | "runoff";
}

export interface ImposteDetail {
  current_tax: number;
  saldo_paid: number;
  acconti_paid: number;
  rate_paid: number;
  generated_debt: number;
  generated_credit: number;
  opening_credit_left: number;
  /** Il credito dell'anno prima compensato per intero quest'anno (dal 2026-09-18). */
  credito_compensato?: number;
  /** I crediti tributari del consuntivo, fuori dal meccanismo e costanti. */
  crediti_tributari_consuntivo?: number;
  /** Acconti inseriti sotto sia l'imposta dell'anno prima sia quella dell'anno (#62 S28); `null` = nessun avviso. */
  avviso_acconti?: { acconti: number; minimo_storico: number; minimo_previsionale: number } | null;
  mode: "saldo_acconto" | "manual";
}

export interface BudgetAssumptions {
  id: number;
  scenario_id: number;
  forecast_year: number;
  revenue_growth_pct: number;
  other_revenue_growth_pct: number;
  variable_materials_growth_pct: number;
  fixed_materials_growth_pct: number;
  variable_services_growth_pct: number;
  fixed_services_growth_pct: number;
  rent_growth_pct: number;
  personnel_growth_pct: number;
  other_costs_growth_pct: number;
  investments: number;
  intangible_investments: number;
  tangible_investments: number;
  asset_disposal_nbv: number | null;
  asset_disposal_proceeds: number | null;
  receivables_short_growth_pct: number;
  receivables_long_growth_pct: number;
  payables_short_growth_pct: number;
  dso_days: number | null;
  dio_days: number | null;
  dio_pf_days: number | null;
  dpo_days: number | null;
  existing_debt_repayment_years: number | null;
  altri_finanz_repayment_years: number | null;
  cash_sweep_enabled: boolean;
  cash_sweep_min_cash: number | null;
  /** Scoperto di c/c concesso: un fabbisogno scoperto diventa `sp16a` generato dal
   *  piano invece di fermare il motore. Spento (default) = comportamento di sempre. */
  overdraft_allowed: boolean;
  /** Tetto dello scoperto; `null` = concesso senza tetto. */
  overdraft_limit: number | null;
  /** Compensa il credito tributario del consuntivo non incassato dal piano con le imposte da versare. */
  compensa_crediti_tributari: boolean;
  tfr_accrual_suspended: boolean;
  previdenza_scales_with_personnel: boolean;
  inflation_pct: number | null;
  fixed_materials_growth_auto: boolean;
  fixed_services_growth_auto: boolean;
  variable_materials_growth_auto?: boolean | null;
  variable_services_growth_auto?: boolean | null;
  bank_lines_amount: number | null;
  bank_lines_rule: "costante" | "ricavi" | null;
  bank_lines_rate: number | null;
  other_lenders: OtherLenderInput[] | null;
  tfr_payments: number;
  interest_rate_receivables: number;
  interest_rate_payables: number;
  tax_rate: number;
  tax_advances_paid: number;
  tax_advances_already_paid?: number;
  working_capital_mode?: string | null;
  tax_temporary_differences: TemporaryDifferenceInput[] | null;
  fixed_materials_percentage: number;
  fixed_services_percentage: number;
  depreciation_rate: number;
  depreciation_rate_intangible: number;
  financing_amount: number;
  financing_duration_years: number;
  financing_interest_rate: number;
  financing_loans: FinancingLoanInput[] | null;
  sp01_growth_pct: number | null;
  sp04_growth_pct: number | null;
  sp06e_growth_pct: number | null;
  sp06f_growth_pct: number | null;
  sp08_growth_pct: number | null;
  sp10_growth_pct: number | null;
  sp14_growth_pct: number | null;
  sp16e_growth_pct: number | null;
  sp16f_growth_pct: number | null;
  sp16g_growth_pct: number | null;
  sp17d_growth_pct: number | null;
  sp17e_growth_pct: number | null;
  sp17f_growth_pct: number | null;
  sp17g_growth_pct: number | null;
  sp18_growth_pct: number | null;
  sp_indexing: Record<string, SpIndexingDriver> | null;
  sp_overrides: Record<string, number> | null;
  ce02_override: number | null;
  ce03_override: number | null;
  ce03a_override: number | null;
  ce10_override: number | null;
  ce11_override: number | null;
  ce13_override: number | null;
  ce14_override: number | null;
  ce15_override: number | null;
  ce16_override: number | null;
  ce17_override: number | null;
  ce18_override: number | null;
  ce19_override: number | null;
  ce01_override: number | null;
  ce04_override: number | null;
  ce05_override: number | null;
  ce06_override: number | null;
  ce07_override: number | null;
  ce08_override: number | null;
  ce08a_override: number | null;
  ce08b_override: number | null;
  ce08c_override: number | null;
  ce08d_override: number | null;
  ce09_override: number | null;
  ce09a_override: number | null;
  ce09b_override: number | null;
  ce09c_override: number | null;
  ce09d_override: number | null;
  ce11b_override: number | null;
  ce12_override: number | null;
  ce17a_override: number | null;
  ce17b_override: number | null;
  ce20_override: number | null;
  pregresso: Pregresso | null;
  created_at: string;
  updated_at: string;
}

export interface BudgetAssumptionsCreate {
  scenario_id: number;
  forecast_year: number;
  revenue_growth_pct?: number;
  other_revenue_growth_pct?: number;
  variable_materials_growth_pct?: number;
  fixed_materials_growth_pct?: number;
  variable_services_growth_pct?: number;
  fixed_services_growth_pct?: number;
  rent_growth_pct?: number;
  personnel_growth_pct?: number;
  other_costs_growth_pct?: number;
  investments?: number;
  intangible_investments?: number;
  tangible_investments?: number;
  asset_disposal_nbv?: number | null;
  asset_disposal_proceeds?: number | null;
  receivables_short_growth_pct?: number;
  receivables_long_growth_pct?: number;
  payables_short_growth_pct?: number;
  dso_days?: number | null;
  dio_days?: number | null;
  dio_pf_days?: number | null;
  dpo_days?: number | null;
  existing_debt_repayment_years?: number | null;
  altri_finanz_repayment_years?: number | null;
  cash_sweep_enabled?: boolean;
  cash_sweep_min_cash?: number | null;
  overdraft_allowed?: boolean;
  overdraft_limit?: number | null;
  compensa_crediti_tributari?: boolean;
  tfr_accrual_suspended?: boolean;
  previdenza_scales_with_personnel?: boolean;
  inflation_pct?: number | null;
  fixed_materials_growth_auto?: boolean;
  fixed_services_growth_auto?: boolean;
  variable_materials_growth_auto?: boolean | null;
  variable_services_growth_auto?: boolean | null;
  bank_lines_amount?: number | null;
  bank_lines_rule?: "costante" | "ricavi" | null;
  bank_lines_rate?: number | null;
  other_lenders?: OtherLenderInput[] | null;
  tfr_payments?: number;
  interest_rate_receivables?: number;
  interest_rate_payables?: number;
  tax_rate?: number;
  tax_advances_paid?: number;
  tax_advances_already_paid?: number;
  tax_temporary_differences?: TemporaryDifferenceInput[] | null;
  fixed_materials_percentage?: number;
  fixed_services_percentage?: number;
  depreciation_rate?: number;
  depreciation_rate_intangible?: number;
  financing_amount?: number;
  financing_duration_years?: number;
  financing_interest_rate?: number;
  financing_loans?: FinancingLoanInput[] | null;
  sp01_growth_pct?: number | null;
  sp04_growth_pct?: number | null;
  sp06e_growth_pct?: number | null;
  sp06f_growth_pct?: number | null;
  sp08_growth_pct?: number | null;
  sp10_growth_pct?: number | null;
  sp14_growth_pct?: number | null;
  sp16e_growth_pct?: number | null;
  sp16f_growth_pct?: number | null;
  sp16g_growth_pct?: number | null;
  sp17d_growth_pct?: number | null;
  sp17e_growth_pct?: number | null;
  sp17f_growth_pct?: number | null;
  sp17g_growth_pct?: number | null;
  sp18_growth_pct?: number | null;
  sp_indexing?: Record<string, SpIndexingDriver> | null;
  sp_overrides?: Record<string, number> | null;
  ce02_override?: number | null;
  ce03_override?: number | null;
  ce03a_override?: number | null;
  ce10_override?: number | null;
  ce11_override?: number | null;
  ce13_override?: number | null;
  ce14_override?: number | null;
  ce15_override?: number | null;
  ce16_override?: number | null;
  ce17_override?: number | null;
  ce18_override?: number | null;
  ce19_override?: number | null;
  ce01_override?: number | null;
  ce04_override?: number | null;
  ce05_override?: number | null;
  ce06_override?: number | null;
  ce07_override?: number | null;
  ce08_override?: number | null;
  ce08a_override?: number | null;
  ce08b_override?: number | null;
  ce08c_override?: number | null;
  ce08d_override?: number | null;
  ce09_override?: number | null;
  ce09a_override?: number | null;
  ce09b_override?: number | null;
  ce09c_override?: number | null;
  ce09d_override?: number | null;
  ce11b_override?: number | null;
  ce12_override?: number | null;
  ce17a_override?: number | null;
  ce17b_override?: number | null;
  ce20_override?: number | null;
  pregresso?: Pregresso | null;
}

export interface ForecastBalanceSheet {
  id: number;
  forecast_year_id: number;
  sp01_crediti_soci: number;
  sp02_immob_immateriali: number;
  sp03_immob_materiali: number;
  sp04_immob_finanziarie: number;

  // Detailed breakdown - Immobilizzazioni finanziarie
  sp04a_partecipazioni: number;
  sp04b_crediti_immob_breve: number;
  sp04c_crediti_immob_lungo: number;
  sp04d_altri_titoli: number;
  sp04e_strumenti_derivati_attivi: number;

  sp05_rimanenze: number;
  sp05a_materie_prime: number;
  sp05b_prodotti_in_corso: number;
  sp05c_lavori_in_corso: number;
  sp05d_prodotti_finiti: number;
  sp05e_acconti: number;
  sp06_crediti_breve: number;
  sp07_crediti_lungo: number;
  sp08_attivita_finanziarie: number;
  sp09_disponibilita_liquide: number;
  sp10_ratei_risconti_attivi: number;
  sp11_capitale: number;
  sp12_riserve: number;

  // Detailed breakdown - Patrimonio Netto (Riserve)
  sp12a_riserva_sovrapprezzo: number;
  sp12b_riserve_rivalutazione: number;
  sp12c_riserva_legale: number;
  sp12d_riserve_statutarie: number;
  sp12e_altre_riserve: number;
  sp12f_riserva_copertura_flussi: number;
  sp12g_utili_perdite_portati: number;
  sp12h_riserva_neg_azioni_proprie: number;

  sp13_utile_perdita: number;
  sp14_fondi_rischi: number;
  sp14a_fondi_trattamento_quiescenza: number;
  sp14b_fondi_imposte: number;
  sp14c_strumenti_derivati_passivi: number;
  sp14d_altri_fondi: number;
  sp15_tfr: number;
  sp16_debiti_breve: number;
  sp17_debiti_lungo: number;

  // Detailed breakdown - Financial debts
  sp16a_debiti_banche_breve: number;
  sp17a_debiti_banche_lungo: number;
  sp16b_debiti_altri_finanz_breve: number;
  sp17b_debiti_altri_finanz_lungo: number;
  sp16c_debiti_obbligazioni_breve: number;
  sp17c_debiti_obbligazioni_lungo: number;

  // Detailed breakdown - Operating debts
  sp16d_debiti_fornitori_breve: number;
  sp17d_debiti_fornitori_lungo: number;
  sp16e_debiti_tributari_breve: number;
  sp17e_debiti_tributari_lungo: number;
  sp16f_debiti_previdenza_breve: number;
  sp17f_debiti_previdenza_lungo: number;
  sp16g_altri_debiti_breve: number;
  sp17g_altri_debiti_lungo: number;

  sp18_ratei_risconti_passivi: number;
  created_at: string;
  updated_at: string;
  total_assets: number;
  total_equity: number;
  total_liabilities: number;
  fixed_assets: number;
  current_assets: number;
  current_liabilities: number;
  total_debt: number;
  working_capital_net: number;
}

export interface ForecastIncomeStatement {
  id: number;
  forecast_year_id: number;
  ce01_ricavi_vendite: number;
  ce02_variazioni_rimanenze: number;
  ce03_lavori_interni: number;
  ce04_altri_ricavi: number;
  ce05_materie_prime: number;
  ce06_servizi: number;
  ce07_godimento_beni: number;
  ce08_costi_personale: number;
  ce08a_tfr_accrual: number;
  ce08b_salari_stipendi: number;
  ce08c_oneri_sociali: number;
  ce08d_altri_costi_personale: number;
  ce09_ammortamenti: number;
  ce09a_ammort_immateriali: number;
  ce09b_ammort_materiali: number;
  ce09c_svalutazioni: number;
  ce09d_svalutazione_crediti: number;
  ce10_var_rimanenze_mat_prime: number;
  ce11_accantonamenti: number;
  ce11b_altri_accantonamenti: number;
  ce12_oneri_diversi: number;
  ce13_proventi_partecipazioni: number;
  ce14_altri_proventi_finanziari: number;
  ce15_oneri_finanziari: number;
  ce16_utili_perdite_cambi: number;
  ce17_rettifiche_attivita_fin: number;
  ce18_proventi_straordinari: number;
  ce19_oneri_straordinari: number;
  ce20_imposte: number;
  created_at: string;
  updated_at: string;
  production_value: number;
  production_cost: number;
  ebitda: number;
  ebit: number;
  financial_result: number;
  extraordinary_result: number;
  profit_before_tax: number;
  net_profit: number;
  revenue: number;
}

export interface ForecastDiagnostic {
  code: string;
  severity: "warning" | "error" | string;
  message: string;
  amount?: string | number;
  field?: string;
  [key: string]: unknown;
}

export interface ForecastGenerationResult {
  scenario_id: number;
  scenario_name: string;
  base_year: number;
  forecast_years: number[];
  summary: Record<string, {
    total_assets: number;
    total_equity: number;
    total_debt: number;
    working_capital_net: number;
    revenue: number;
    ebitda: number;
    ebit: number;
    net_profit: number;
  }>;
  diagnostics: ForecastDiagnostic[];
  generated_at: string;
}

export interface BulkAssumptionsResult {
  success: boolean;
  scenario_id: number;
  assumptions_saved: number;
  forecast_generated: boolean;
  forecast_years: number[];
  diagnostics: ForecastDiagnostic[];
  message: string;
}

// Cash Flow Statement

export interface CashFlowComponents {
  net_profit: number;
  depreciation: number;
  delta_receivables: number;
  delta_inventory: number;
  delta_payables: number;
  operating_cf: number;
  capex: number;
  investing_cf: number;
  delta_debt: number;
  delta_equity: number;
  financing_cf: number;
  total_cf: number;
  actual_cash_change: number;
  cash_beginning: number;
  cash_ending: number;
}

export interface CashFlowRatios {
  ocf_margin: number;
  free_cash_flow: number;
  cash_conversion: number;
  capex_to_operating_cf: number;
}

export interface CashFlowResult {
  year: number;
  components: CashFlowComponents;
  ratios: CashFlowRatios;
}

// ===== Detailed Cash Flow (Italian GAAP - Indirect Method) =====

export interface OperatingActivitiesStart {
  net_profit: number;
  income_taxes: number;
  interest_expense_income: number;
  dividends: number;
  capital_gains_losses: number;
  profit_before_adjustments: number;
}

export interface NonCashAdjustments {
  provisions: number;
  depreciation_amortization: number;
  write_downs: number;
  total: number;
}

export interface WorkingCapitalChanges {
  delta_inventory: number;
  delta_receivables: number;
  delta_payables: number;
  /** Debiti tributari al netto dei crediti tributari (entro e oltre), dal 2026-09-18
   *  fuori da crediti e debiti. Il rendiconto si calcola al volo: c'e' sempre. */
  delta_tax: number;
  delta_accruals_deferrals_active: number;
  delta_accruals_deferrals_passive: number;
  other_wc_changes: number;
  total: number;
}

export interface CashAdjustments {
  interest_paid_received: number;
  taxes_paid: number;
  dividends_received: number;
  use_of_provisions: number;
  other_cash_changes: number;
  total: number;
}

export interface OperatingActivities {
  start: OperatingActivitiesStart;
  non_cash_adjustments: NonCashAdjustments;
  cashflow_before_wc: number;
  working_capital_changes: WorkingCapitalChanges;
  cashflow_after_wc: number;
  cash_adjustments: CashAdjustments;
  total_operating_cashflow: number;
}

export interface AssetInvestments {
  investments: number;
  disinvestments: number;
  net: number;
}

export interface InvestingActivities {
  tangible_assets: AssetInvestments;
  intangible_assets: AssetInvestments;
  financial_assets: AssetInvestments;
  total_investing_cashflow: number;
}

export interface FinancingSource {
  increases: number;
  decreases: number;
  net: number;
}

export interface FinancingActivities {
  third_party_funds: FinancingSource;
  own_funds: FinancingSource;
  total_financing_cashflow: number;
}

export interface CashReconciliation {
  total_cashflow: number;
  cash_beginning: number;
  cash_ending: number;
  difference: number;
  verification_ok: boolean;
  third_party_funds_gap: number;
}

export interface DetailedCashFlowStatement {
  year: number;
  operating_activities: OperatingActivities;
  investing_activities: InvestingActivities;
  financing_activities: FinancingActivities;
  cash_reconciliation: CashReconciliation;
}

export interface MultiYearDetailedCashFlow {
  company_id: number;
  scenario_id: number | null;
  base_year: number;
  cashflows: DetailedCashFlowStatement[];
}

// ===== EM-Score =====

export interface EMScoreResult {
  rating: string;
  z_score_used: number;
  description: string;
}

// ===== Adjustable Financial Year (Rettifiche) =====

export interface RettificaEntry {
  id: string;
  /** "confirm" = marker del gate Rettifiche, non una rettifica dell'utente. */
  entry_type?: string | null;
  edited_field: string;
  edited_label: string;
  edit_delta: number;
  counterpart_field: string;
  counterpart_label: string;
  counterpart_delta: number;
  explanation?: string | null;
  created_at: string;
}

export interface AdjustableFinancialYear {
  financial_year_id: number;
  year: number;
  period_months: number | null;
  balance_sheet: Record<string, number>;
  income_statement: Record<string, number>;
  original_balance_sheet: Record<string, number> | null;
  original_income_statement: Record<string, number> | null;
  rettifiche_log: RettificaEntry[];
  validation_status: string;
  validation_report: Record<string, unknown> | null;
  forecastable: boolean;
}

// ===== Scenario Analysis (comprehensive single-call response) =====

export interface ScenarioAnalysisYearData {
  year: number;
  type: "historical" | "forecast";
  balance_sheet: Record<string, number>;
  income_statement: Record<string, number>;
  assumptions?: BudgetAssumptions | null;
}

export interface ScenarioAnalysisYearCalculations {
  altman: AltmanResult;
  fgpmi: FGPMIResult;
  em_score?: EMScoreResult;
  ratios: AllRatios;
}

export interface ScenarioAnalysisCashflowYear {
  year: number;
  base_year: number;
  operating: OperatingActivities;
  investing: InvestingActivities;
  financing: FinancingActivities;
  cash_reconciliation: CashReconciliation;
}

export interface ScenarioAnalysis {
  scenario: {
    id: number;
    name: string;
    base_year: number;
    projection_years: number;
    is_active: boolean;
    company: {
      id: number;
      name: string;
      tax_id: string;
      sector: number;
    };
  };
  historical_years: ScenarioAnalysisYearData[];
  forecast_years: ScenarioAnalysisYearData[];
  calculations: {
    by_year: Record<string, ScenarioAnalysisYearCalculations>;
    cashflow: {
      years: ScenarioAnalysisCashflowYear[];
    };
  };
  /** Il previsionale persistito e' piu' vecchio delle ipotesi salvate: i numeri
   *  qui sopra sono quelli di una generazione precedente (il bulk delle ipotesi
   *  risponde 200 anche a una generazione respinta). Il backend lo dichiara
   *  sempre, anche a `false`; opzionale qui perche' una risposta piu' vecchia
   *  puo' non portarlo — e l'assenza vale «allineato». */
  forecast_stale?: boolean;
  /** Ultima scrittura delle ipotesi dello scenario, ISO in UTC con suffisso `Z`. */
  assumptions_updated_at?: string | null;
  /** Ultima generazione del previsionale, ISO in UTC con suffisso `Z`. */
  forecast_updated_at?: string | null;
  /** Perche' `forecast_stale` e' vero (#67): ipotesi salvate dopo la generazione, o una
   *  rettifica di SP/CE dei bilanci di partenza dopo la generazione. */
  forecast_stale_reasons?: Array<"ipotesi" | "rettifiche">;
  /** Ultima modifica di SP o CE dei bilanci da cui parte il previsionale, ISO UTC `Z`. */
  sources_updated_at?: string | null;
}

// ===== Forecast Preview (anteprima motore, task 3) =====

/** I tre driver di volume a cui una voce minore dello SP puo' essere agganciata
 *  (Task 15). Il motore applica `stock dell'anno base × fattore del driver`. */
export type SpIndexingDriver = "ricavi" | "acquisti" | "personale";

/** Che cosa il motore ha davvero indicizzato in un anno, voce per voce. */
export interface IndicizzazioneVoce {
  driver: SpIndexingDriver;
  fattore: number;
  /** L'importo che il motore ha DAVVERO scritto sulla voce. Non e' ridondante
   *  con `fattore`: `sp04` sottrae le svalutazioni cumulate e `sp14` con
   *  differenze temporanee somma la quota del deferred. */
  valore: number;
  /** La `sp*_growth_pct` della stessa voce esiste ma non e' stata applicata:
   *  vince il driver. */
  percentuale_ignorata: boolean;
}

/** Una chiave che NON ha avuto effetto, col perche'. Dichiarata sempre, anche a
 *  lista vuota: a valle una chiave assente vale zero. */
export interface IndicizzazioneIgnorata {
  voce: string;
  driver: string;
  motivo: string;
}

/** Un inesigibile chiesto dal piano dei crediti e NON scaricato, col perche':
 *  `reason` e' il nome dell'override che ha vinto (`ce09d_override` o
 *  `ce09_override`), `requested` l'importo chiesto. */
export interface PregressoWriteoffIgnored {
  saldo: PregressoKey;
  field: string;
  requested: number;
  reason: string;
}

/** Il pregresso bancario SENZA alcun piano (ne' contratto col residuo iniziale
 *  ne' `existing_debt_repayment_years`), quanto lo sweep ne ha rimborsato
 *  nell'anno (`rimborso_sweep`, zero senza sweep o senza eccesso di cassa). */
export interface DebitoBancarioSenzaPiano {
  apertura: number;
  rimborso_sweep: number;
  breve: number;
  lungo: number;
}

/** Il pregresso bancario con `existing_debt_repayment_years`: lo sweep non lo
 *  tocca mai, `rimborso` e' quanto il calendario del piano rimborsa nell'anno. */
export interface DebitoBancarioPianoAnni {
  apertura: number;
  rimborso: number;
  breve: number;
  lungo: number;
}

export interface PareggioDetail {
  costi_variabili: number | null; costi_fissi: number | null; costi_fissi_operativi: number | null;
  margine_contribuzione_pct: number | null; fatturato_pareggio: number | null;
  margine_sicurezza: number | null; margine_sicurezza_pct: number | null;
}
export interface TfrDetail { apertura: number; accantonamento: number; liquidazioni: number; chiusura: number; sospeso: boolean }
export interface AltriFinanziatoriContratto {
  indice: number; nome: string; residuo_iniziale: number; rimborso: number; interessi: number; residuo: number; breve: number; lungo: number;
}
export interface AltriFinanziatoriDetail {
  apertura: number; rimborso: number; interessi: number; breve: number; lungo: number;
  mode: "contratti" | "anni" | "legacy"; contratti: AltriFinanziatoriContratto[];
}
export interface DebitoBancarioFidi { apertura: number; variazione_ricavi: number; rimborso_sweep: number; residuo: number; regola: "costante" | "ricavi"; tiraggio?: number; affidamento?: number; oltre_affidamento?: number }

/** Una riga per contratto (misti gia' divisi in pregresso/nuovo, anche non
 *  ancora erogati), nell'ordine di `financing_amount` e poi della griglia. */
export interface DebitoBancarioContratto {
  indice: number;
  anno: number;
  tasso: number;
  erogato: number;
  residuo_iniziale: number;
  rimborso: number;
  interessi: number;
  breve: number;
  lungo: number;
  /** Il nome del contratto, quando presente (`_contratti_dell_anno`). */
  nome?: string | null;
}

/** Il debito bancario per componenti, riconciliato con cio' che `sp16a`/`sp17a`
 *  persistono DAVVERO dopo lo sweep e dopo gli `sp_overrides`
 *  (`forecast_engine.py`, `_dichiara_debito_bancario`). Al piu' uno fra
 *  `pregresso_senza_piano` e `pregresso_piano_anni` e' valorizzato; entrambi
 *  sono `null` quando il pregresso e' descritto solo da contratti col residuo
 *  iniziale. Invariante: somma dei `breve` di ogni componente piu'
 *  `scoperto_residuo` = `sp16a`; somma dei `lungo` = `sp17a`, al centesimo. */
export interface DebitoBancarioAnno {
  pregresso_senza_piano: DebitoBancarioSenzaPiano | null;
  pregresso_piano_anni: DebitoBancarioPianoAnni | null;
  contratti: DebitoBancarioContratto[];
  /** Fidi e anticipi su fatture, separati dai mutui (spec 2026-09-15 §5.2):
   *  `null` quando il regime non e' attivo (`bank_lines_amount` non impostato). */
  fidi: DebitoBancarioFidi | null;
}

export interface ForecastYearDetails {
  /** Avvisi del motore (canale unico), sempre presente, anche vuoto. */
  avvisi?: string[];
  ce05_fixed: number | null; ce05_variable: number | null;
  ce06_fixed: number | null; ce06_variable: number | null;
  dso_applied: number; dio_applied: number; dpo_applied: number;
  /** Giorni applicati al gruppo 2 (prodotti finiti e merci, sui ricavi). */
  dio_pf_applied?: number;
  /** Rimanenze per gruppo (#62 S04): apertura, chiusura, giorni e se il giorno e' degenere. */
  rimanenze?: Record<"materie_semilavorati" | "prodotti_finiti" | "lavori_in_corso", {
    apertura: number; chiusura: number; giorni: number; base_giorni: number | null;
    degenere: boolean; override: boolean; contropartita: string;
  }>;
  /** Giorni inseriti che spostano il magazzino oltre soglia: sempre presente, anche vuoto. */
  avviso_rimanenze?: {
    gruppo: "materie_semilavorati" | "prodotti_finiti";
    apertura: number; chiusura: number; variazione: number; giorni: number;
  }[];
  /** I giorni medi DEDOTTI caduti nella guardia (`'dso' | 'dio' | 'dpo'`):
   *  il motore ha riportato il saldo dell'anno base invece di scalarlo.
   *  Sempre presente, vuoto quando non scatta nulla. */
  degenerate_turnover_ratio: ('dso' | 'dio' | 'dpo')[];
  pregresso: Record<PregressoKey, PregressoDetail>;
  imposte: ImposteDetail;
  pregresso_ignored: PregressoKey[];
  indicizzazione: Record<string, IndicizzazioneVoce>;
  indicizzazione_ignorata: IndicizzazioneIgnorata[];
  /** Le svalutazioni (`ce09c`) rilevate dall'anno base a questo anno compreso:
   *  cio' che il conto economico ha gia' tolto a `sp04` e che non rientra. */
  svalutazioni_cumulate: number;
  /** Dove il residuo di arrotondamento e' stato posato, e quanto. Vuoto quando
   *  non c'era nulla da posare: un centesimo che si sposta senza che nessuno lo
   *  dica e' il modo in cui la stessa trappola e' rimasta invisibile sei volte. */
  residuo_quadratura: { campo: string; importo: number }[];
  /** L'inesigibile scadenziato che un override di CE ha impedito di
   *  rilevare, e che quindi NON e' stato scaricato dai crediti: il credito
   *  e' rimasto a bilancio. Il motore la dichiara sempre, anche vuota
   *  (`forecast_engine.py`, `details['pregresso_writeoff_ignored']`), su
   *  OGNI anno che produce (`compute_forecast` la scrive prima di ogni
   *  `results.append`, e non c'e' un `return` prima): il tipo la promette
   *  obbligatoria per lo stesso motivo. */
  pregresso_writeoff_ignored: PregressoWriteoffIgnored[];
  /** Di quanto il piano riduce la cassa nell'anno (apertura - chiusura, zero se
   *  cresce). Dichiarata anche quando la cassa resta positiva: e' l'avviso che
   *  arriva PRIMA dello scoperto. Facoltative per la stessa ragione di
   *  `pregresso_writeoff_ignored`: il tipo promette meno dell'API, mai di piu'. */
  cassa_assorbita?: number;
  /** Lo scoperto di c/c nato nell'anno (`sp16a` generato dal piano). */
  scoperto_generato?: number;
  /** Lo scoperto in essere a fine anno, distinto dal debito bancario pregresso. */
  scoperto_residuo?: number;
  /** Gli oneri dello scoperto, maturati sul saldo di APERTURA (in `ce15`). */
  oneri_scoperto?: number;
  /** Il fabbisogno di picco del PIANO, uguale su ogni anno, e l'anno in cui cade
   *  (`null` senza scoperto). */
  fabbisogno_picco?: number;
  fabbisogno_picco_anno?: number | null;
  /** Di quanto la cassa chiude sotto `cash_sweep_min_cash` in un anno con
   *  scoperto: lo scoperto si rimborsa per primo anche sotto il minimo, per
   *  decisione del proprietario, e lo si dichiara. Zero senza sweep o senza scoperto. */
  cassa_sotto_minimo?: number;
  /** Il debito bancario per componenti (`forecast_engine.py`,
   *  `details['debito_bancario']`, lotto 3A task 2 — sostituisce
   *  `prestiti_nuovi_quota_breve`, che sparisce): il motore lo scrive su OGNI
   *  anno, anche vuoto, perche' a valle una chiave assente vale zero. */
  debito_bancario: DebitoBancarioAnno;
  /** I conflitti fra un aggregato di CE forzato e la somma dei suoi dettagli,
   *  dove ha vinto l'aggregato (`forecast_engine.py`,
   *  `details['override_conflicts']`): lista sempre presente su ogni anno di uno
   *  scenario budget, vuota quando nessun override crea conflitto. */
  override_conflicts: { aggregate: string; declared: number; details_sum: number }[];
  /** Il pareggio sul MOL, dichiarato dal motore (spec 2026-09-15 §4.3): tutto `null`
   *  quando la parte fissa/variabile non e' definita (override di ce05/ce06). */
  pareggio: PareggioDetail;
  tfr: TfrDetail;
  altri_finanziatori: AltriFinanziatoriDetail;
  oneri_fidi?: number;
  regime_debito_bancario?: "esplicito" | "contratti" | "anni" | "legacy";
  /** L'avviso dei fidi e degli anticipi nel regime esplicito (spec 2026-09-15 §5.2-bis):
   *  il piano ha tirato oltre l'affidamento di partenza (`bank_lines_amount`). Il motore lo
   *  dichiara in italiano, gia' pronto per lo schermo; `null`/assente quando non scatta o
   *  fuori dal regime esplicito. */
  avviso_fidi?: string | null;
  /** Altri debiti oltre 12 mesi scesi fra l'anno prima della base e la base, senza piano `altri_debiti`
   *  (#62 S18). `null` quando non scatta o l'anno prima non c'e': solo un avviso, i numeri non si muovono. */
  avviso_altri_debiti_breve?: {
    oltre_prima: number; oltre_base: number; entro_base: number; anno_prima: number;
  } | null;
}

export interface ForecastPreviewYear {
  year: number;
  income_statement: Record<string, number>;
  balance_sheet: Record<string, number>;
  details: ForecastYearDetails;
}

export interface ForecastPreviewError { year: number | null; message: string }

export interface ForecastPreviewResponse {
  scenario_id: number; base_year: number;
  forecast_years: ForecastPreviewYear[];
  error: ForecastPreviewError | null;
}

// ===== Indicatori della crisi d'impresa (GET .../infrannuale/crisi) =====

export type LivelloRatingCrisi = "verde" | "giallo" | "arancio" | "rosso";

export interface RatingCrisi {
  codice: string;
  etichetta: string;
  livello: LivelloRatingCrisi;
  oltre: number;
  segnali: number;
}

export interface DefinizioneIndicatoreCrisi {
  chiave: string;
  etichetta: string;
  formato: "euro" | "pct" | "ratio";
  /** false per `of_revenue`: resa in tabella, fuori dal punteggio di crisi. */
  nel_punteggio: boolean;
}

export interface ColonnaCrisi {
  chiave: "storico" | "infrannuale" | "proiezione";
  anno: number;
  period_months: number;
  /** L'`IndicatorSet` completo, grezzi `_` compresi (li leggono i grafici). */
  indicatori: Record<string, number>;
  punteggi: Record<string, number>;
  /** Con i segnali extracontabili salvati. */
  rating: RatingCrisi;
  /** Indice = numero di segnali attivi (0..7): lo schermo sceglie con il
   *  conteggio che ha in pagina, anche prima di salvarlo. */
  rating_per_segnali: RatingCrisi[];
}

export interface CrisiInfrannuale {
  reference_year: number;
  partial_year: number;
  period_months: number;
  segnali_attivi: number;
  definizioni: DefinizioneIndicatoreCrisi[];
  storico: ColonnaCrisi;
  infrannuale: ColonnaCrisi;
  /** null su un periodo di 12 mesi o senza proiezione generata. */
  proiezione: ColonnaCrisi | null;
}
