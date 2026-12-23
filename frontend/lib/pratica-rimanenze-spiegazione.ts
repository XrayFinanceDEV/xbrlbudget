/**
 * Perché la variazione delle rimanenze della Proiezione vale quel che vale, detto a schermo
 * (SUP-22, #69; decisione del proprietario, 2026-12-18: le due righe restano calcolate dal
 * motore e non modificabili, ma il calcolo si spiega senza bisogno del mouse).
 *
 * Qui non si calcola nessun valore da mostrare in tabella: `ce02` e `ce10` li deduce
 * `IntraYearEngine._variazioni_magazzino` dal movimento del magazzino, e questo modulo rilegge
 * le stesse giacenze (iniziali dal bilancio di riferimento, finali dal `ForecastYear`
 * persistito) per raccontarle. I tre casi della ripartizione seguono le condizioni di quel
 * metodo. Se il racconto non torna col valore del motore lo si dice, non lo si aggiusta.
 *
 * Modulo puro: nessun import da `app/` o `components/`.
 */
import { formatEuro } from "@/lib/pratica-format";
import type { ForecastDiagnostic, IntraYearComparisonItem } from "@/types/api";

export const RIGA_PRODOTTI = "ce02_variazioni_rimanenze";
export const RIGA_MATERIE = "ce10_var_rimanenze_mat_prime";

const CAMPO_MATERIE = "sp05a_materie_prime";
const CAMPI_PRODOTTI = ["sp05b_prodotti_in_corso", "sp05c_lavori_in_corso", "sp05d_prodotti_finiti"];

export interface FonteSpiegazioneRimanenze {
  /** Le voci di SP grezze del Confronto: quelle riconciliate per la tabella inventano sotto-voci. */
  balanceItems: IntraYearComparisonItem[];
  forecastBS?: Record<string, number> | null;
  forecastIncome?: Record<string, number> | null;
  diagnostics?: ForecastDiagnostic[];
  hasReference: boolean;
  referenceYear: number;
  partialYear: number;
}

interface Giacenze { totale: number; materie: number; prodotti: number }

const giacenze = (leggi: (code: string) => number): Giacenze => ({
  totale: leggi("sp05_rimanenze"),
  materie: leggi(CAMPO_MATERIE),
  prodotti: CAMPI_PRODOTTI.reduce((somma, code) => somma + leggi(code), 0),
});
const haDettaglio = (g: Giacenze): boolean => g.materie + g.prodotti > 0;
const conSegno = (value: number): string => `${value > 0 ? "+" : ""}${formatEuro(value)}`;
/** Le giacenze sono salvate al centesimo, il motore deduce la variazione prima di arrotondarle. */
const coincide = (a: number, b: number): boolean => Math.abs(a - b) <= 0.05;
/** Un movimento che a schermo si leggerebbe «0 €» non è un movimento. */
const fermo = (delta: number): boolean => Math.abs(delta) < 0.5;

function effetto(riga: string, delta: number): string {
  if (fermo(delta)) return "Il magazzino non si muove: nessuna variazione.";
  if (riga === RIGA_PRODOTTI) {
    return delta > 0
      ? `Il magazzino cresce di ${formatEuro(delta)}: aumenta il valore della produzione (A.2).`
      : `Il magazzino cala di ${formatEuro(-delta)}: riduce il valore della produzione (A.2), quindi segno meno.`;
  }
  return delta > 0
    ? `Il magazzino cresce di ${formatEuro(delta)}: riduce i costi (B.11), quindi segno meno.`
    : `Il magazzino cala di ${formatEuro(-delta)}: è un costo in più (B.11).`;
}

/** Come nasce la giacenza finale: stimata, oppure tenuta pari a quella del bilancio di verifica. */
function stimaFinale(finale: number, osservata: number, diagnostics: ForecastDiagnostic[]): string {
  const ripiego = diagnostics.find((d) => d.field === "sp05_rimanenze"
    && ["degenerate_turnover_ratio", "turnover_projection_below_observed"].includes(d.code));
  const tenuta = "Le rimanenze finali sono tenute pari a quelle del bilancio di verifica";
  if (ripiego?.code === "degenerate_turnover_ratio") return `${tenuta}: la rotazione del magazzino è troppo lenta per stimarle.`;
  if (ripiego) return `${tenuta}: la stima ne avrebbe cancellata più della metà.`;
  // Le verifiche del motore vivono solo nella risposta del calcolo: dopo un ricaricamento
  // della pagina resta il fatto, che si legge dai numeri.
  if (osservata !== 0 && coincide(finale, osservata)) return `${tenuta}.`;
  return "Le rimanenze finali sono stimate in proporzione al costo delle materie prime.";
}

/**
 * Le frasi da mostrare sotto le due righe dedotte, per codice. Sempre presenti: anche «non
 * ancora calcolata» e «manca l'anno prima» sono spiegazioni.
 */
export function spiegazioneRimanenze(fonte: FonteSpiegazioneRimanenze): Record<string, string[]> {
  const uguali = (frasi: string[]) => ({ [RIGA_PRODOTTI]: frasi, [RIGA_MATERIE]: frasi });
  if (!fonte.hasReference) {
    return uguali(["Senza un bilancio dell'anno precedente mancano le rimanenze iniziali: la variazione del periodo è riportata a 12 mesi."]);
  }
  const { forecastBS, forecastIncome } = fonte;
  if (!forecastBS || !forecastIncome || forecastBS.sp05_rimanenze === undefined) {
    return uguali(["Valore provvisorio: la variazione del periodo riportata a 12 mesi. Col calcolo della proiezione viene dal movimento del magazzino."]);
  }

  const voce = new Map(fonte.balanceItems.map((item) => [item.code, item] as const));
  const iniziali = giacenze((code) => voce.get(code)?.reference_value ?? 0);
  const finali = giacenze((code) => forecastBS[code] ?? 0);
  const osservata = voce.get("sp05_rimanenze")?.partial_value ?? 0;
  const inizio = `al 31/12/${fonte.referenceYear}`;
  const fine = `al 31/12/${fonte.partialYear}`;
  const totale = finali.totale - iniziali.totale;
  const inTutto = `Rimanenze in tutto: ${formatEuro(iniziali.totale)} ${inizio}, ${formatEuro(finali.totale)} previste ${fine} (${conSegno(totale)}).`;
  const stima = stimaFinale(finali.totale, osservata, fonte.diagnostics ?? []);
  const perche = "Non è la variazione del periodo riportata a 12 mesi: per questo è diversa dal Confronto.";

  const spiega = (riga: string): string[] => {
    const materie = riga === RIGA_MATERIE;
    const nome = materie ? "Materie prime, sussidiarie e di consumo" : "Prodotti, merci, semilavorati e lavori in corso";
    const di = (g: Giacenze) => (materie ? g.materie : g.prodotti);
    let movimento: string;
    let delta: number;
    if (coincide(totale, 0)) {
      movimento = inTutto;
      delta = 0;
    } else if (haDettaglio(iniziali) && haDettaglio(finali)) {
      delta = di(finali) - di(iniziali);
      movimento = `${nome}: ${formatEuro(di(iniziali))} ${inizio}, ${formatEuro(di(finali))} previste ${fine}.`;
    } else if (haDettaglio(finali)) {
      const quota = di(finali) / (finali.materie + finali.prodotti);
      delta = totale * quota;
      movimento = `${inTutto} Il bilancio ${inizio} non distingue materie e prodotti: a questa riga va il ${Math.round(quota * 100)}%, come nel bilancio di verifica.`;
    } else {
      delta = totale / 2;
      movimento = `${inTutto} Nessuno dei due bilanci distingue materie e prodotti: la variazione è divisa a metà. Per una ripartizione letta dal bilancio, compila le sotto-voci delle rimanenze in Rettifiche.`;
    }
    // una riga ferma vale zero, non «-0 €»
    const atteso = fermo(delta) ? 0 : (materie ? -delta : delta);
    const mostrato = forecastIncome[riga];
    if (typeof mostrato === "number" && !coincide(mostrato, materie ? -delta : delta)) {
      return [movimento, stima, `Dal magazzino risulterebbe ${formatEuro(atteso)}: il valore in tabella è stato fissato a mano, oppure i bilanci sono cambiati dopo il calcolo.`];
    }
    return [`${movimento} ${effetto(riga, delta)}`, `${stima} ${perche}`];
  };
  return { [RIGA_PRODOTTI]: spiega(RIGA_PRODOTTI), [RIGA_MATERIE]: spiega(RIGA_MATERIE) };
}
