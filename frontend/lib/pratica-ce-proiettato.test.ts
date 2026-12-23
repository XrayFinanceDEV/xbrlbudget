// @vitest-environment node
import { describe, it, expect } from "vitest";
import { ceDerivatiDaForecast, rigaProiettataVisibile, valoreCeProiettato } from "@/lib/pratica-ce-proiettato";
import { DERIVED_CE_CODES, EDITABLE_CE_CODES } from "@/lib/pratica-codes";

const annualizzato = (code: string) => (code === "ce10_var_rimanenze_mat_prime" ? -2864 : 1000);

describe("le variazioni di magazzino non sono più modificabili", () => {
  it("non stanno fra le righe che il client manda come override", () => {
    for (const code of DERIVED_CE_CODES) {
      expect(EDITABLE_CE_CODES).not.toContain(code);
    }
    expect(DERIVED_CE_CODES).toEqual(["ce02_variazioni_rimanenze", "ce10_var_rimanenze_mat_prime"]);
  });
});

describe("valoreCeProiettato", () => {
  it("su una riga modificabile vale quel che ha scritto l'utente", () => {
    const v = valoreCeProiettato("ce01_ricavi_vendite", {
      overrides: { ce01_ricavi_vendite: "4109510" },
      annualizzato,
    });
    expect(v).toBe(4109510);
  });

  it("su una riga dedotta vale il numero del motore, non l'annualizzazione", () => {
    const v = valoreCeProiettato("ce10_var_rimanenze_mat_prime", {
      overrides: { ce10_var_rimanenze_mat_prime: "-2864" },
      derivati: { ce10_var_rimanenze_mat_prime: -31000 },
      annualizzato,
    });
    // L'override residuo di uno scenario vecchio non deve più vincere.
    expect(v).toBe(-31000);
  });

  it("prima del primo salvataggio ricade sull'annualizzazione", () => {
    expect(
      valoreCeProiettato("ce10_var_rimanenze_mat_prime", { overrides: {}, derivati: null, annualizzato }),
    ).toBe(-2864);
  });

  it("una riga assente dal previsionale non vale zero: vale l'annualizzazione", () => {
    expect(
      valoreCeProiettato("ce02_variazioni_rimanenze", {
        overrides: {},
        derivati: { ce10_var_rimanenze_mat_prime: -31000 },
        annualizzato,
      }),
    ).toBe(1000);
  });
});

describe("ceDerivatiDaForecast", () => {
  it("legge solo le righe dedotte dal previsionale persistito", () => {
    expect(
      ceDerivatiDaForecast({
        ce01_ricavi_vendite: 4109510,
        ce02_variazioni_rimanenze: -1000,
        ce10_var_rimanenze_mat_prime: -31000,
      }),
    ).toEqual({ ce02_variazioni_rimanenze: -1000, ce10_var_rimanenze_mat_prime: -31000 });
  });

  it("senza previsionale non inventa zeri", () => {
    expect(ceDerivatiDaForecast(null)).toBeNull();
    expect(ceDerivatiDaForecast(undefined)).toBeNull();
    expect(ceDerivatiDaForecast({ ce01_ricavi_vendite: 100 })).toBeNull();
  });
});

describe("rigaProiettataVisibile", () => {
  const riga = (code: string, reference_value = 0, partial_value = 0) => ({ code, reference_value, partial_value, prior_value: 0 });

  it("una variazione di magazzino nata nella sola proiezione si mostra", () => {
    // SUP-22 (#69): il totale la comprendeva e la riga era nascosta
    const item = riga("ce02_variazioni_rimanenze");
    const valore = valoreCeProiettato(item.code, { overrides: {}, derivati: { ce02_variazioni_rimanenze: 4800 }, annualizzato: () => 0 });
    expect(rigaProiettataVisibile(item, valore)).toBe(true);
  });

  it("una riga a zero ovunque, o non ancora calcolata, resta nascosta", () => {
    expect(rigaProiettataVisibile(riga("ce02_variazioni_rimanenze"), 0)).toBe(false);
    expect(rigaProiettataVisibile(riga("ce02_variazioni_rimanenze"), Number.NaN)).toBe(false);
  });

  it("una riga con un valore storico o di periodo si mostra anche se la proiezione è zero", () => {
    expect(rigaProiettataVisibile(riga("ce07_godimento_beni", 10, 0), 0)).toBe(true);
    expect(rigaProiettataVisibile(riga("ce07_godimento_beni", 0, 10), 0)).toBe(true);
  });
});
