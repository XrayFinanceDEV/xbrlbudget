"use client";

/**
 * L'avviso che i numeri del previsionale a schermo sono di una generazione
 * PRECEDENTE a cio' che dovrebbero riflettere: le ipotesi salvate, oppure una
 * rettifica dei bilanci da cui il previsionale parte (#67).
 *
 * Le ipotesi: `PUT /scenarios/{id}/assumptions` risponde 200 anche a una
 * generazione respinta (CLAUDE.md › «Invarianti e trappole › Previsionale»),
 * le ipotesi restano salvate e il previsionale no. Le rettifiche: il salvataggio
 * riscrive SP e CE dell'anno base (o del parziale e del riferimento
 * dell'infrannuale) senza toccare lo scenario.
 *
 * Solo avviso, mai rigenerazione automatica (decisione del proprietario,
 * 2026-12-18): il bottone rigenera su richiesta, ed e' offerto solo quando il
 * motivo e' una rettifica — con ipotesi respinte rigenerare darebbe lo stesso
 * errore, e la via d'uscita resta tornare alle ipotesi.
 *
 * Qui non si decide nulla: il verdetto sta in `lib/budget-stale.ts`, che ha la
 * sua suite in `environment: node` (jsdom non e' installato). Questo
 * componente rende soltanto.
 */
import { useState } from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { forecastStaleReasonsFromAnalysis, testoAvvisoStale } from "@/lib/budget-stale";
import { cn, getErrorMessage } from "@/lib/utils";
import type { ScenarioAnalysis } from "@/types/api";

export function ForecastStaleBanner({
  analysis,
  className,
  onRigenera,
  etichettaRigenera = "Rigenera il previsionale",
}: {
  analysis: ScenarioAnalysis | null | undefined;
  className?: string;
  /** Rigenera con le ipotesi gia' salvate. Senza, il bottone non compare. */
  onRigenera?: () => Promise<unknown>;
  etichettaRigenera?: string;
}) {
  const [inCorso, setInCorso] = useState(false);
  const motivi = forecastStaleReasonsFromAnalysis(analysis);
  if (motivi.length === 0) return null;
  const testo = testoAvvisoStale(motivi);
  const offriRigenera = onRigenera !== undefined && !motivi.includes("ipotesi");

  const rigenera = async () => {
    if (!onRigenera) return;
    setInCorso(true);
    try {
      await onRigenera();
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, "Rigenerazione non riuscita"));
    } finally {
      setInCorso(false);
    }
  };

  return (
    <Alert
      className={cn(
        "border-amber-500/50 bg-amber-50 text-amber-900 [&>svg]:text-amber-600",
        "dark:border-amber-500 dark:bg-amber-950/40 dark:text-amber-100 dark:[&>svg]:text-amber-400",
        className,
      )}
    >
      <AlertTriangle className="h-4 w-4" />
      <AlertTitle>{testo.titolo}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>{testo.corpo}</p>
        {offriRigenera ? (
          <Button type="button" size="sm" variant="outline" onClick={rigenera} disabled={inCorso}>
            {inCorso ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <RefreshCw className="mr-2 h-4 w-4" />}
            {inCorso ? "Rigenerazione in corso…" : etichettaRigenera}
          </Button>
        ) : null}
      </AlertDescription>
    </Alert>
  );
}
