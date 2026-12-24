// @vitest-environment node
import { describe, it, expect } from "vitest";
import { RIGA_MATERIE, RIGA_PRODOTTI, spiegazioneRimanenze, type FonteSpiegazioneRimanenze } from "@/lib/pratica-rimanenze-spiegazione";
import { DERIVED_CE_CODES } from "@/lib/pratica-codes";
import type { IntraYearComparisonItem } from "@/types/api";

// Importi inventati. `formatEuro` separa il simbolo con uno spazio unificatore.
const piatto = (frasi: string[]) => frasi.join(" ").replace(/\u00a0/g, " ");
const voce = (code: string, reference_value: number, partial_value = 0): IntraYearComparisonItem =>
  ({ code, label: code, reference_value, partial_value, prior_value: 0, pct_of_reference: 0, annualized_value: 0 });

const conDettaglio: FonteSpiegazioneRimanenze = {
  balanceItems: [
    voce("sp05_rimanenze", 100_000, 110_000),
    voce("sp05a_materie_prime", 60_000, 66_000),
    voce("sp05d_prodotti_finiti", 40_000, 44_000),
  ],
  forecastBS: { sp05_rimanenze: 120_000, sp05a_materie_prime: 72_000, sp05d_prodotti_finiti: 48_000 },
  forecastIncome: { [RIGA_PRODOTTI]: 8_000, [RIGA_MATERIE]: -12_000 },
  hasReference: true,
  referenceYear: 2025,
  partialYear: 2026,
};

describe("spiegazioneRimanenze", () => {
  it("copre esattamente le righe che il motore deduce", () => {
    expect(Object.keys(spiegazioneRimanenze(conDettaglio)).sort()).toEqual([...DERIVED_CE_CODES].sort());
  });

  it("dice rimanenze iniziali, finali e segno, per prodotti e per materie", () => {
    const s = spiegazioneRimanenze(conDettaglio);
    const prodotti = piatto(s[RIGA_PRODOTTI]);
    expect(prodotti).toContain("40.000 € al 31/12/2025, 48.000 € previste al 31/12/2026");
    expect(prodotti).toContain("cresce di 8000 €: aumenta il valore della produzione (A.2)");
    const materie = piatto(s[RIGA_MATERIE]);
    expect(materie).toContain("60.000 € al 31/12/2025, 72.000 € previste al 31/12/2026");
    expect(materie).toContain("cresce di 12.000 €: riduce i costi (B.11), quindi segno meno");
    for (const testo of [prodotti, materie]) {
      expect(testo).toContain("stimate in proporzione al costo delle materie prime");
      expect(testo).toContain("diversa dal Confronto");
    }
  });

  it("un magazzino che cala ha il segno opposto sulle due righe", () => {
    const s = spiegazioneRimanenze({
      ...conDettaglio,
      forecastBS: { sp05_rimanenze: 80_000, sp05a_materie_prime: 48_000, sp05d_prodotti_finiti: 32_000 },
      forecastIncome: { [RIGA_PRODOTTI]: -8_000, [RIGA_MATERIE]: 12_000 },
    });
    expect(piatto(s[RIGA_PRODOTTI])).toContain("riduce il valore della produzione (A.2), quindi segno meno");
    expect(piatto(s[RIGA_MATERIE])).toContain("cala di 12.000 €: è un costo in più (B.11)");
  });

  it("senza dettaglio nell'anno prima dichiara la quota presa dal bilancio di verifica", () => {
    const s = spiegazioneRimanenze({ ...conDettaglio, balanceItems: [voce("sp05_rimanenze", 100_000, 110_000)] });
    expect(piatto(s[RIGA_MATERIE])).toContain("100.000 € al 31/12/2025, 120.000 € previste al 31/12/2026 (+20.000 €)");
    expect(piatto(s[RIGA_MATERIE])).toContain("va il 60%");
    expect(piatto(s[RIGA_PRODOTTI])).toContain("va il 40%");
  });

  it("senza dettaglio da nessuna parte dice che la variazione è divisa a metà", () => {
    const s = spiegazioneRimanenze({
      ...conDettaglio,
      balanceItems: [voce("sp05_rimanenze", 100_000, 110_000)],
      forecastBS: { sp05_rimanenze: 120_000 },
      forecastIncome: { [RIGA_PRODOTTI]: 10_000, [RIGA_MATERIE]: -10_000 },
    });
    expect(piatto(s[RIGA_PRODOTTI])).toContain("divisa a metà");
    expect(piatto(s[RIGA_PRODOTTI])).toContain("in Rettifiche");
  });

  it("dichiara quando la giacenza finale è quella osservata, col motivo se il motore lo ha dato", () => {
    const fermo = {
      ...conDettaglio,
      forecastBS: { sp05_rimanenze: 110_000, sp05a_materie_prime: 66_000, sp05d_prodotti_finiti: 44_000 },
      forecastIncome: { [RIGA_PRODOTTI]: 4_000, [RIGA_MATERIE]: -6_000 },
    };
    expect(piatto(spiegazioneRimanenze(fermo)[RIGA_MATERIE])).toContain("tenute pari a quelle del bilancio di verifica.");
    const con = (code: string, field = "sp05_rimanenze") =>
      piatto(spiegazioneRimanenze({ ...fermo, diagnostics: [{ code, field, severity: "warning", message: "" }] })[RIGA_MATERIE]);
    expect(con("degenerate_turnover_ratio")).toContain("troppo lenta per stimarle");
    expect(con("turnover_projection_below_observed")).toContain("più della metà");
    // La stessa verifica su un'altra voce non parla del magazzino.
    expect(con("degenerate_turnover_ratio", "sp06_crediti_breve")).toContain("bilancio di verifica.");
  });

  it("non racconta un conto che non torna: valore forzato o bilanci cambiati", () => {
    const testo = piatto(spiegazioneRimanenze({
      ...conDettaglio, forecastIncome: { [RIGA_PRODOTTI]: 8_000, [RIGA_MATERIE]: 5_000 },
    })[RIGA_MATERIE]);
    expect(testo).toContain("Dal magazzino risulterebbe -12.000 €");
    expect(testo).not.toContain("quindi segno meno");
  });

  it("prima del calcolo e senza anno precedente lo dice, invece di tacere", () => {
    expect(piatto(spiegazioneRimanenze({ ...conDettaglio, forecastBS: null, forecastIncome: null })[RIGA_PRODOTTI])).toContain("Valore provvisorio");
    expect(piatto(spiegazioneRimanenze({ ...conDettaglio, hasReference: false })[RIGA_PRODOTTI])).toContain("mancano le rimanenze iniziali");
  });

  it("magazzino fermo: nessuna variazione, senza numeri inventati", () => {
    const s = spiegazioneRimanenze({
      ...conDettaglio,
      forecastBS: { sp05_rimanenze: 100_000, sp05a_materie_prime: 60_000, sp05d_prodotti_finiti: 40_000 },
      forecastIncome: { [RIGA_PRODOTTI]: 0, [RIGA_MATERIE]: 0 },
    });
    expect(piatto(s[RIGA_PRODOTTI])).toContain("nessuna variazione");
  });

  it("magazzino fermo e valore forzato: il valore atteso è «0 €», non «-0 €»", () => {
    const testo = piatto(spiegazioneRimanenze({
      ...conDettaglio,
      forecastBS: { sp05_rimanenze: 100_000, sp05a_materie_prime: 60_000, sp05d_prodotti_finiti: 40_000 },
      forecastIncome: { [RIGA_PRODOTTI]: 0, [RIGA_MATERIE]: 5_000 },
    })[RIGA_MATERIE]);
    expect(testo).toContain("risulterebbe 0 €");
  });
});
