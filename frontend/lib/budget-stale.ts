/**
 * Il previsionale a schermo e' piu' vecchio delle ipotesi salvate, o dei bilanci
 * rettificati da cui parte (#67)?
 *
 * `PUT /scenarios/{id}/assumptions` risponde **200 con `success: true`** anche
 * quando la generazione viene respinta (CLAUDE.md › «Invarianti e trappole ›
 * Previsionale»): le ipotesi restano salvate, il `ForecastYear` no, e le viste
 * che leggono `/analysis` continuano a mostrare i numeri della generazione
 * PRECEDENTE senza un segnale. Lo stesso vale, per costruzione, quando si
 * salva con `auto_generate=false`.
 *
 * La decisione sta qui, in un modulo puro con la sua suite in
 * `environment: node`, e il componente rende soltanto: `jsdom` non e'
 * installato, e un banner che decide dentro il JSX non sarebbe provabile.
 *
 * Il verdetto lo produce il backend confrontando due `updated_at`; qui lo si
 * ricalcola dagli stessi due timestamp invece di leggere `forecast_stale`
 * perche' la vista deve reggere anche una risposta che quei campi non li
 * porta: un backend che tace non deve poter dichiarare «stantio», ne'
 * costringere la vista a fidarsi di una bandiera che non puo' verificare.
 */
import type { ScenarioAnalysis } from "@/types/api";

export interface ForecastStaleFacts {
  /** `assumptions_updated_at` di `/analysis`, ISO. */
  assumptionsUpdatedAt: string | null | undefined;
  /** `forecast_updated_at` di `/analysis`, ISO. */
  forecastUpdatedAt: string | null | undefined;
  /** `sources_updated_at` di `/analysis`, ISO: ultima modifica di SP o CE dei bilanci
   *  da cui parte il previsionale (#67). Assente su un backend piu' vecchio. */
  sourcesUpdatedAt?: string | null | undefined;
  /** Quanti anni di previsionale la vista sta per rendere. */
  forecastYearsCount: number;
}

/** Perche' il previsionale e' superato: ipotesi salvate dopo la generazione, oppure
 *  una rettifica dei bilanci di partenza dopo la generazione (#67). */
export type ForecastStaleReason = "ipotesi" | "rettifiche";

/** ISO → millisecondi, oppure `null` se non c'e' un istante da leggere.
 *
 *  Il ramo `NaN` e' una normalizzazione, non una decisione: un confronto con
 *  `NaN` e' gia' `false` in ogni verso, quindi toglierlo non cambia il
 *  verdetto e nessun test puo' ucciderlo (verificato per mutazione). Resta
 *  perche' fa passare dal solo guardiano esplicito — `=== null` — anche il
 *  caso illeggibile, invece di appoggiarsi alla semantica di `NaN`. */
function instante(iso: string | null | undefined): number | null {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
}

/**
 * `true` solo su una contraddizione misurata: ci sono anni di previsionale,
 * entrambi i timestamp sono leggibili, e le ipotesi sono **piu' recenti**.
 *
 * Le due astensioni sono deliberate:
 *
 * - **Nessun anno di previsionale ⇒ `false`**: non c'e' niente di stantio da
 *   mostrare, la vista e' vuota e il vuoto si vede da solo.
 * - **Un timestamp mancante o illeggibile ⇒ `false`**: un verdetto negativo
 *   vuole una contraddizione, non un controllo assente.
 *
 * Il confronto e' **stretto**: la parita' e' «allineato». I due timestamp
 * nascono da `datetime.utcnow()` e la generazione scrive dopo le ipotesi,
 * quindi un pareggio e' un caso di misura, non di disallineamento.
 *
 * Si confrontano gli **istanti**, mai le stringhe: il server omette la
 * frazione quando i microsecondi sono zero, e con il suffisso `Z` l'ordine
 * lessicografico di `"…00Z"` e `"…00.500000Z"` e' l'inverso di quello degli
 * istanti (`'Z'` > `'.'`).
 *
 * La risoluzione qui e' il **millisecondo**, non il microsecondo del server:
 * `Date` non rappresenta i microsecondi, e `….100001Z` si legge come
 * `….100000Z` (misurato). Il troncamento puo' solo trasformare uno stantio in
 * un pareggio — un avviso mancato, mai un avviso falso — e nel caso reale il
 * previsionale a schermo viene da una richiesta precedente al salvataggio.
 */
export function isForecastStale(facts: ForecastStaleFacts): boolean {
  return forecastStaleReasons(facts).length > 0;
}

/**
 * I motivi per cui il previsionale e' superato, nell'ordine «ipotesi», «rettifiche».
 * Stesse regole di `isForecastStale` per ciascun termine di paragone: confronto stretto
 * fra istanti, un timestamp mancante o illeggibile non dichiara nulla.
 */
export function forecastStaleReasons(facts: ForecastStaleFacts): ForecastStaleReason[] {
  if (!(facts.forecastYearsCount > 0)) return [];
  const previsionale = instante(facts.forecastUpdatedAt);
  if (previsionale === null) return [];
  const motivi: ForecastStaleReason[] = [];
  const ipotesi = instante(facts.assumptionsUpdatedAt);
  if (ipotesi !== null && ipotesi > previsionale) motivi.push("ipotesi");
  const fonti = instante(facts.sourcesUpdatedAt);
  if (fonti !== null && fonti > previsionale) motivi.push("rettifiche");
  return motivi;
}

function factsFromAnalysis(analysis: ScenarioAnalysis): ForecastStaleFacts {
  return {
    assumptionsUpdatedAt: analysis.assumptions_updated_at,
    forecastUpdatedAt: analysis.forecast_updated_at,
    sourcesUpdatedAt: analysis.sources_updated_at,
    forecastYearsCount: analysis.forecast_years?.length ?? 0,
  };
}

/** Lo stesso verdetto, letto direttamente dalla risposta di `/analysis`. */
export function forecastStaleFromAnalysis(
  analysis: ScenarioAnalysis | null | undefined,
): boolean {
  if (!analysis) return false;
  return isForecastStale(factsFromAnalysis(analysis));
}

/** I motivi, letti direttamente dalla risposta di `/analysis`. */
export function forecastStaleReasonsFromAnalysis(
  analysis: ScenarioAnalysis | null | undefined,
): ForecastStaleReason[] {
  if (!analysis) return [];
  return forecastStaleReasons(factsFromAnalysis(analysis));
}

/** Titolo e testo dell'avviso, per motivo. Il testo e' qui e non nel componente
 *  perche' il componente non ha una suite (jsdom non e' installato). */
export function testoAvvisoStale(motivi: ForecastStaleReason[]): { titolo: string; corpo: string } {
  const ipotesi = motivi.includes("ipotesi");
  const rettifiche = motivi.includes("rettifiche");
  if (ipotesi && rettifiche) {
    return {
      titolo: "Previsionale non aggiornato",
      corpo:
        "I numeri qui sotto vengono da un calcolo precedente sia alle ipotesi salvate sia alle " +
        "rettifiche del bilancio: l'ultimo salvataggio delle ipotesi non ha prodotto un nuovo " +
        "previsionale. Torna alle ipotesi e rigenera il previsionale.",
    };
  }
  if (rettifiche) {
    return {
      titolo: "Bilancio rettificato dopo il calcolo",
      corpo:
        "Le rettifiche del bilancio sono state salvate dopo l'ultimo calcolo: i numeri qui sotto " +
        "non le comprendono ancora. Rigenera per allinearli.",
    };
  }
  return {
    titolo: "Previsionale non aggiornato",
    corpo:
      "I numeri qui sotto vengono da una generazione precedente alle ipotesi salvate: " +
      "l'ultimo salvataggio non ha prodotto un nuovo previsionale. Per allinearli, torna alle " +
      "ipotesi e rigenera il previsionale.",
  };
}
