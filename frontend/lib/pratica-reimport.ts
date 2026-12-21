/**
 * Ricaricare il bilancio dentro la stessa pratica.
 *
 * Il backend sostituisce l'anno importato in place (stessa azienda, stesso anno, stesso tipo di
 * periodo), quindi la pratica non ha bisogno di uno scenario infrannuale nuovo: se ne creasse uno a
 * ogni ricarica, l'azienda si riempirebbe di pratiche gemelle «Infrannuale 12M 2025», tutte sullo
 * stesso FinancialYear. Si riusa lo scenario della pratica quando descrive ancora il bilancio appena
 * caricato; con un anno o un periodo diversi la pratica riparte da uno scenario nuovo.
 */
import type { BudgetScenario } from "@/types/api";

export function scenarioInfrannualeRiusabile(
  esistente: Pick<BudgetScenario, "company_id" | "base_year" | "period_months" | "scenario_type"> | null,
  companyId: number,
  fiscalYear: number,
  periodMonths: number,
): boolean {
  if (!esistente) return false;
  return (
    esistente.scenario_type === "infrannuale" &&
    esistente.company_id === companyId &&
    esistente.base_year === fiscalYear - 1 &&
    (esistente.period_months ?? 12) === periodMonths
  );
}
