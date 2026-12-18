"use client";

import { useCallback } from "react";
import { toast } from "sonner";

import { useInvalidateAnalysis } from "@/hooks/use-queries";
import { generateForecast } from "@/lib/api";

/**
 * Rigenera il previsionale budget con le ipotesi gia' salvate (`POST /generate`, senza
 * azzerare gli override) e rilegge le viste. Serve all'avviso «bilancio rettificato
 * dopo il calcolo» (#67): la generazione resta su richiesta, mai automatica.
 *
 * `POST /generate` risponde 4xx/5xx a una generazione respinta (a differenza del bulk):
 * l'errore risale a chi chiama, che lo mostra.
 */
export function useRigeneraPrevisionale(companyId: number | null | undefined, scenarioId: number | null | undefined) {
  const invalidateAnalysis = useInvalidateAnalysis();
  return useCallback(async () => {
    if (!companyId || !scenarioId) return;
    await generateForecast(companyId, scenarioId);
    invalidateAnalysis(companyId, scenarioId);
    toast.success("Previsionale rigenerato con le rettifiche del bilancio");
  }, [companyId, scenarioId, invalidateAnalysis]);
}
