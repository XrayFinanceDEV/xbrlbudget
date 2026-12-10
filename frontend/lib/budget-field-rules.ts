// Per-field validation rules for the budget assumptions form. One entry per
// scalar field written by ESSENTIAL_ROWS / ADVANCED_GROUPS in
// components/budget/assumption-rows.ts, so kind/min/max/step/nullable exist
// exactly once and both the form rows and the wizard steps read from here.
//
// Quella frase e' una GARANZIA DI TIPO, non piu' solo un commento: `FieldName`
// e' l'insieme delle chiavi scritte qui sotto, e `rule()` in assumption-rows.ts
// accetta soltanto quelle. Prima, `rule(["campo_inventato"])` faceva lo spread
// di `undefined` e produceva una riga senza `kind` e senza `min/max/step` —
// un campo battuto a mano restava senza validazione e ne' `tsc` ne' la suite se
// ne accorgevano. Chi ha in mano una stringa qualunque usa `fieldRule()`.
export interface FieldRule {
  kind: "pct" | "eur" | "years" | "days" | "bool";
  min?: number;
  max?: number;
  step?: string;
  nullable?: boolean;
}

const pct = (over: Partial<FieldRule> = {}): FieldRule =>
  ({ kind: "pct", step: "0.1", min: -100, max: 100, ...over });

// Una crescita non ha massimo (decisione del proprietario, 2026-12-10, segnalazioni SUP-13 e SUP-17):
// una plusvalenza o un ricavo nuovo possono piu' che raddoppiare una voce, e il motore applica la
// percentuale cosi' com'e' (il backend non ha mai avuto un tetto). Resta il pavimento a -100%: sotto,
// la voce diventerebbe negativa. Le percentuali che sono quote o aliquote (quota fissa, tassi,
// ammortamento, imposte, inflazione) tengono il proprio intervallo.
const growth = (over: Partial<FieldRule> = {}): FieldRule =>
  ({ kind: "pct", step: "0.1", min: -100, ...over });

const eur = (over: Partial<FieldRule> = {}): FieldRule =>
  ({ kind: "eur", min: 0, step: "1000", ...over });

const years = (over: Partial<FieldRule> = {}): FieldRule =>
  ({ kind: "years", nullable: true, min: 0, max: 30, ...over });

// Nessun massimo (decisione del proprietario, 2026-10-09): un magazzino o un incasso oltre l'anno
// e' un dato, e il motore applica i giorni scritti cosi' come sono. La soglia dei 365 giorni vale
// solo per i giorni che il motore DEDUCE dall'anno base (`MAX_DERIVED_TURNOVER_DAYS`).
const days = (over: Partial<FieldRule> = {}): FieldRule =>
  ({ kind: "days", nullable: true, min: 0, ...over });

const bool: FieldRule = { kind: "bool" };

const RULES = {
  // Scenario
  // L'inflazione attesa del passo 1: precompila la parte fissa, non e' una
  // crescita di ricavi. NON nullable (giro di correzione 1): un
  // `inflation_pct` nullo sul primo anno e' la FIRMA di uno scenario salvato
  // prima del lotto (`isScenarioPrecedente`, budget-migrazione.ts) — svuotare
  // la casella lo farebbe scambiare per precedente al primo
  // salvataggio/riapertura, e `migraScenario` sovrascriverebbe in silenzio
  // `bank_lines_amount` e altri campi già scritti dall'utente. La casella
  // vuota torna a `INFLAZIONE_PREDEFINITA` in `withInflazione`
  // (lib/budget-inflazione.ts), non a `null`.
  inflation_pct: pct({ min: -50, max: 100 }),

  // Ricavi e costi
  revenue_growth_pct: growth(),
  other_revenue_growth_pct: growth(),
  variable_materials_growth_pct: growth(),
  fixed_materials_growth_pct: growth(),
  variable_services_growth_pct: growth(),
  fixed_services_growth_pct: growth(),
  fixed_materials_percentage: pct({ min: 0, max: 100, step: "1" }),
  fixed_services_percentage: pct({ min: 0, max: 100, step: "1" }),
  // La casella azzurra del passo 3: `true` = segue l'inflazione del passo 1,
  // `false` = il valore accanto e' scritto dall'utente.
  fixed_materials_growth_auto: bool,
  fixed_services_growth_auto: bool,
  variable_materials_growth_auto: bool,
  variable_services_growth_auto: bool,
  personnel_growth_pct: growth(),
  rent_growth_pct: growth(),
  other_costs_growth_pct: growth(),

  // Capitale circolante
  dso_days: days(),
  dio_days: days(),
  dio_pf_days: days(),
  dpo_days: days(),
  receivables_long_growth_pct: growth(),

  // Stato patrimoniale — voci minori (crescita, vuoto = costante)
  sp01_growth_pct: growth({ nullable: true }),
  sp04_growth_pct: growth({ nullable: true }),
  sp06e_growth_pct: growth({ nullable: true }),
  sp06f_growth_pct: growth({ nullable: true }),
  sp08_growth_pct: growth({ nullable: true }),
  sp10_growth_pct: growth({ nullable: true }),
  sp14_growth_pct: growth({ nullable: true }),
  sp16e_growth_pct: growth({ nullable: true }),
  sp16f_growth_pct: growth({ nullable: true }),
  sp16g_growth_pct: growth({ nullable: true }),
  sp17d_growth_pct: growth({ nullable: true }),
  sp17e_growth_pct: growth({ nullable: true }),
  sp17f_growth_pct: growth({ nullable: true }),
  sp17g_growth_pct: growth({ nullable: true }),
  sp18_growth_pct: growth({ nullable: true }),

  // Patrimoniale pregresso / piano: debiti, finanziamenti, investimenti
  existing_debt_repayment_years: years(),
  altri_finanz_repayment_years: years(),
  financing_amount: eur(),
  financing_duration_years: years(),
  financing_interest_rate: pct({ min: 0, max: 30 }),
  tangible_investments: eur(),
  intangible_investments: eur(),
  depreciation_rate: pct({ min: 0, max: 100, step: "1" }),
  depreciation_rate_intangible: pct({ min: 0, max: 100, step: "1" }),
  asset_disposal_nbv: eur({ nullable: true }),
  asset_disposal_proceeds: eur({ nullable: true }),
  cash_sweep_enabled: bool,
  cash_sweep_min_cash: eur({ nullable: true }),
  overdraft_allowed: bool,
  compensa_crediti_tributari: bool,
  // Vuoto = concesso senza tetto: e' la modalita' di misura del fabbisogno.
  overdraft_limit: eur({ nullable: true }),
  tfr_accrual_suspended: bool,
  previdenza_scales_with_personnel: bool,
  // Fidi e anticipi su fatture (passo «Patrimoniale pregresso»): l'importo
  // vuoto = regime di prima, nessuna divisione dichiarata.
  bank_lines_amount: eur({ nullable: true }),
  bank_lines_rate: pct({ min: 0, max: 30, nullable: true }),
  // Liquidazioni TFR dell'anno (passo «Patrimoniale piano»).
  tfr_payments: eur(),

  // Imposte
  tax_rate: pct({ min: 0, max: 100 }),
  tax_advances_paid: eur(),
} satisfies Record<string, FieldRule>;

/** I soli nomi di campo che hanno una regola. Una riga del form non puo'
 *  nominarne altri: e' un errore di `tsc`, non un difetto silenzioso. */
export type FieldName = keyof typeof RULES;

export const FIELD_RULES: Record<FieldName, FieldRule> = RULES;

/** La regola di un campo di cui si ha solo la stringa (una riga costruita a
 *  runtime, un `field` che arriva da un componente): `undefined` se non c'e'. */
export function fieldRule(field: string): FieldRule | undefined {
  return (RULES as Record<string, FieldRule | undefined>)[field];
}

/** La frase da mostrare mentre si scrive un valore che `parseFieldValue` taglierebbe al minimo o
 *  al massimo del campo; `null` quando il valore passa com'e' (o non e' ancora un numero). Prima il
 *  taglio era silenzioso: si scriveva 150, si usciva dalla casella e si leggeva 100 (SUP-13, SUP-17). */
export function clampNote(field: string, raw: string): string | null {
  const rule = fieldRule(field);
  if (!rule) return null;
  const n = parseFloat(raw.trim().replace(",", "."));
  if (Number.isNaN(n)) return null;
  const unit = rule.kind === "pct" ? "%" : "";
  const fmt = (v: number) => `${String(v).replace(".", ",")}${unit}`;
  if (rule.max !== undefined && n > rule.max) return `Massimo ${fmt(rule.max)}: verrà salvato ${fmt(rule.max)}`;
  if (rule.min !== undefined && n < rule.min) return `Minimo ${fmt(rule.min)}: verrà salvato ${fmt(rule.min)}`;
  return null;
}

/** "" -> null se il campo e' nullable, altrimenti 0; virgola accettata; clamp min/max. */
export function parseFieldValue(field: string, raw: string): number | null {
  const rule = fieldRule(field) ?? { kind: "pct" };
  const t = raw.trim();
  if (t === "") return rule.nullable ? null : 0;
  const n = parseFloat(t.replace(",", "."));
  if (Number.isNaN(n)) return rule.nullable ? null : 0;
  const lo = rule.min ?? -Infinity, hi = rule.max ?? Infinity;
  return Math.min(hi, Math.max(lo, n));
}
