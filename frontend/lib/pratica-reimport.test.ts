import { describe, expect, it } from "vitest";

import { scenarioInfrannualeRiusabile } from "./pratica-reimport";

const scenario = {
  company_id: 7,
  base_year: 2024,
  period_months: 12,
  scenario_type: "infrannuale" as const,
};

describe("scenarioInfrannualeRiusabile", () => {
  it("stesso anno e stesso periodo: la ricarica riusa lo scenario della pratica", () => {
    expect(scenarioInfrannualeRiusabile(scenario, 7, 2025, 12)).toBe(true);
  });

  it("period_months nullo vale anno intero", () => {
    expect(scenarioInfrannualeRiusabile({ ...scenario, period_months: null }, 7, 2025, 12)).toBe(true);
  });

  it("un anno diverso vuole uno scenario nuovo", () => {
    expect(scenarioInfrannualeRiusabile(scenario, 7, 2026, 12)).toBe(false);
  });

  it("un periodo diverso vuole uno scenario nuovo", () => {
    expect(scenarioInfrannualeRiusabile(scenario, 7, 2025, 9)).toBe(false);
  });

  it("mai lo scenario di un'altra azienda, ne' uno budget", () => {
    expect(scenarioInfrannualeRiusabile(scenario, 8, 2025, 12)).toBe(false);
    expect(scenarioInfrannualeRiusabile({ ...scenario, scenario_type: "budget" }, 7, 2025, 12)).toBe(false);
  });

  it("nessuno scenario: se ne crea uno", () => {
    expect(scenarioInfrannualeRiusabile(null, 7, 2025, 12)).toBe(false);
  });
});
