"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useApp } from "@/contexts/AppContext";
import { useScenarios, useAnalysis, useInvalidateAnalysis, getPreferredScenario, usePreferredBudgetScenarioId } from "@/hooks/use-queries";
import { patchSpOverrides } from "@/lib/api";
import { formatCurrency, formatPercentage, parseItalianAmount } from "@/lib/formatters";
import { BALANCE_STATEMENT_ROWS } from "@/lib/ivcee-catalog";
import type {
  BudgetScenario,
  ScenarioAnalysis,
  ScenarioAnalysisYearData,
} from "@/types/api";
import {
  LineChart,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Legend,
  ComposedChart,
  Area,
} from "recharts";
import { BarChart3, AlertTriangle, Loader2, Info, Save, RotateCcw } from "lucide-react";
import { cn, getErrorMessage } from "@/lib/utils";
import { forecastPageState, forecastScenariosEmpty } from "@/lib/forecast-page-status";
import { ForecastLoadError } from "@/components/budget/ForecastLoadError";
import { overridesFromPendingEdits, pendingEditsAfterSave, type PendingSpEdits } from "@/lib/forecast-balance-save";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { PageHeader } from "@/components/page-header";
import { ScenarioSelector } from "@/components/scenario-selector";
import { ForecastStaleBanner } from "@/components/budget/ForecastStaleBanner";
import { useRigeneraPrevisionale } from "@/hooks/use-rigenera-previsionale";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { toast } from "sonner";
import {
  ChartContainer,
  ChartTooltip,
  ChartTooltipContent,
  type ChartConfig,
} from "@/components/ui/chart";

// Chart configs
const assetsChartConfig = {
  fixed_assets: { label: "Immobilizzazioni", color: "hsl(var(--chart-3))" },
  current_assets: { label: "Attivo Circolante", color: "hsl(var(--chart-1))" },
  total_assets: { label: "Totale Attivo", color: "hsl(var(--chart-5))" },
} satisfies ChartConfig;

const equityDebtChartConfig = {
  total_equity: { label: "Patrimonio Netto", color: "hsl(var(--chart-2))" },
  total_debt: { label: "Debiti Totali", color: "hsl(var(--chart-5))" },
} satisfies ChartConfig;

const wcChartConfig = {
  working_capital_net: { label: "CCN", color: "hsl(var(--chart-4))" },
} satisfies ChartConfig;

const pfnChartConfig = {
  pfn: { label: "PFN", color: "hsl(var(--chart-1))" },
} satisfies ChartConfig;

// Posizione Finanziaria Netta: debito finanziario − cassa − attività finanziarie.
// Priorità: sub-field banche/obbligazioni (detail); fallback: debito totale
// meno voci non finanziarie conosciute; ultimo: debito totale (abbreviato senza dettaglio).
function computePFN(bs: Record<string, number>): number {
  const v = (k: string) => bs[k] || 0;
  const cash = v("sp09_disponibilita_liquide");
  const financialAssets = v("sp08_attivita_finanziarie");
  const totalDebt = v("sp16_debiti_breve") + v("sp17_debiti_lungo");

  const bankDebt =
    v("sp16a_debiti_banche_breve") + v("sp17a_debiti_banche_lungo") +
    v("sp16c_debiti_obbligazioni_breve") + v("sp17c_debiti_obbligazioni_lungo");
  if (bankDebt > 0) return bankDebt - cash - financialAssets;

  const knownNonBankDebt =
    v("sp16b_debiti_altri_finanz_breve") + v("sp17b_debiti_altri_finanz_lungo") +
    v("sp16d_debiti_fornitori_breve") + v("sp17d_debiti_fornitori_lungo") +
    v("sp16e_debiti_tributari_breve") + v("sp17e_debiti_tributari_lungo") +
    v("sp16f_debiti_previdenza_breve") + v("sp17f_debiti_previdenza_lungo");
  if (knownNonBankDebt > 0) return (totalDebt - knownNonBankDebt) - cash - financialAssets;

  return totalDebt - cash - financialAssets;
}

// Type for year data from analysis endpoint
type YearData = ScenarioAnalysisYearData;

const SP_EDITABLE_FIELDS = new Set([
  "sp01_crediti_soci", "sp02_immob_immateriali", "sp03_immob_materiali",
  "sp04a_partecipazioni", "sp04b_crediti_immob_breve", "sp04c_crediti_immob_lungo",
  "sp04d_altri_titoli", "sp04e_strumenti_derivati_attivi",
  "sp05a_materie_prime", "sp05b_prodotti_in_corso", "sp05c_lavori_in_corso",
  "sp05d_prodotti_finiti", "sp05e_acconti",
  "sp06a_crediti_clienti_breve", "sp06b_crediti_controllate_breve",
  "sp06c_crediti_collegate_breve", "sp06d_crediti_controllanti_breve",
  "sp06e_crediti_tributari_breve", "sp06f_imposte_anticipate_breve",
  "sp06g_crediti_altri_breve",
  "sp07a_crediti_clienti_lungo", "sp07b_crediti_controllate_lungo",
  "sp07c_crediti_collegate_lungo", "sp07d_crediti_controllanti_lungo",
  "sp07e_crediti_tributari_lungo", "sp07f_imposte_anticipate_lungo",
  "sp07g_crediti_altri_lungo", "sp08_attivita_finanziarie", "sp10_ratei_risconti_attivi",
  "sp11_capitale", "sp12a_riserva_sovrapprezzo", "sp12b_riserve_rivalutazione",
  "sp12c_riserva_legale", "sp12d_riserve_statutarie", "sp12e_altre_riserve",
  "sp12f_riserva_copertura_flussi", "sp12g_utili_perdite_portati",
  "sp12h_riserva_neg_azioni_proprie", "sp14a_fondi_trattamento_quiescenza",
  "sp14b_fondi_imposte", "sp14c_strumenti_derivati_passivi", "sp14d_altri_fondi", "sp15_tfr",
  "sp16a_debiti_banche_breve", "sp16b_debiti_altri_finanz_breve",
  "sp16c_debiti_obbligazioni_breve", "sp16d_debiti_fornitori_breve",
  "sp16e_debiti_tributari_breve", "sp16f_debiti_previdenza_breve",
  "sp16g_altri_debiti_breve", "sp17a_debiti_banche_lungo",
  "sp17b_debiti_altri_finanz_lungo", "sp17c_debiti_obbligazioni_lungo",
  "sp17d_debiti_fornitori_lungo", "sp17e_debiti_tributari_lungo",
  "sp17f_debiti_previdenza_lungo", "sp17g_altri_debiti_lungo",
  "sp18_ratei_risconti_passivi",
]);

export default function ForecastBalancePage() {
  const { selectedCompanyId } = useApp();
  const { data: scenarios = [], isLoading: scenariosLoading, error: scenariosError, refetch: refetchScenarios } = useScenarios(selectedCompanyId);
  const preferredScenarioId = usePreferredBudgetScenarioId(selectedCompanyId);
  const [selectedScenario, setSelectedScenario] = useState<BudgetScenario | null>(null);
  const [pendingEdits, setPendingEdits] = useState<PendingSpEdits>({});
  const [saving, setSaving] = useState(false);
  const invalidateAnalysis = useInvalidateAnalysis();
  const rigeneraPrevisionale = useRigeneraPrevisionale(selectedCompanyId, selectedScenario?.id);

  // Auto-select preferred scenario when scenarios load. Inside a pratica this
  // pins the page to the pratica's own budget scenario (FINDING 2); an
  // explicit ScenarioSelector pick still wins afterwards since this effect
  // no-ops once selectedScenario is set.
  useEffect(() => {
    if (scenarios.length > 0 && !selectedScenario) {
      setSelectedScenario(getPreferredScenario(scenarios, preferredScenarioId));
    }
    if (!selectedCompanyId) setSelectedScenario(null);
  }, [scenarios, selectedCompanyId, selectedScenario, preferredScenarioId]);

  const { data: analysisData, isLoading: analysisLoading, error: analysisError, refetch: refetchAnalysis } = useAnalysis(
    selectedCompanyId,
    selectedScenario?.id ?? null
  );
  const { status: pageStatus, errorSource } = forecastPageState(
    { loading: scenariosLoading, error: scenariosError },
    { loading: analysisLoading, error: analysisError },
  );
  const loadError = errorSource === "scenarios" ? scenariosError : analysisError;
  const retryLoad = () => (errorSource === "scenarios" ? refetchScenarios() : refetchAnalysis());

  useEffect(() => setPendingEdits({}), [selectedScenario?.id]);

  const handleSaveOverrides = useCallback(async () => {
    if (!selectedCompanyId || !selectedScenario || Object.keys(pendingEdits).length === 0) return;
    setSaving(true);
    try {
      const overrides = overridesFromPendingEdits(pendingEdits);
      await patchSpOverrides(selectedCompanyId, selectedScenario.id, overrides);
      setPendingEdits((prev) => pendingEditsAfterSave(prev, "success"));
      invalidateAnalysis(selectedCompanyId, selectedScenario.id);
      toast.success("Stato patrimoniale aggiornato");
    } catch (error: unknown) {
      toast.error(getErrorMessage(error, "aggiornamento dello stato patrimoniale fallito"));
      // Rilievo 6, giro di correzione 1: un salvataggio che il server ha
      // rifiutato non deve lasciare la cella a mostrare il valore digitato
      // come se fosse stato applicato -- vedi `pendingEditsAfterSave`. La
      // cella torna al valore VERO, quello dell'ultimo previsionale
      // generato con successo. Giro di correzione 2: la rotta ora annulla
      // anche `sp_overrides` sul server se la generazione fallisce
      // (salvataggio e rigenerazione condividono la stessa transazione,
      // `assumptions_service.apply_sp_overrides`) -- questo reset locale
      // resta comunque necessario, `pendingEdits` e' stato del client.
      // Giro di correzione 3: un UNICO `PATCH /sp-override` sostituisce
      // gli N `PUT /assumptions/{year}` in parallelo di prima -- ogni
      // anno del lotto si applica o si annulla insieme agli altri, in
      // una rigenerazione sola (mai piu' rigenerazioni concorrenti sullo
      // stesso scenario, mai un anno validato senza l'altro).
      setPendingEdits((prev) => pendingEditsAfterSave(prev, "error"));
    } finally {
      setSaving(false);
    }
  }, [selectedCompanyId, selectedScenario, pendingEdits, invalidateAnalysis]);

  if (!selectedCompanyId) {
    return (
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <Alert variant="default" className="border-yellow-500/50 text-yellow-700 dark:text-yellow-400 [&>svg]:text-yellow-600">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Attenzione</AlertTitle>
          <AlertDescription>
            Seleziona un&apos;azienda per visualizzare i previsionali
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  if (forecastScenariosEmpty({ loading: scenariosLoading, error: scenariosError }, scenarios.length)) {
    return (
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        <PageHeader
          title="Stato Patrimoniale Previsionale"
          icon={<BarChart3 className="h-6 w-6" />}
        />
        <Alert>
          <Info className="h-4 w-4" />
          <AlertTitle>Nessuno scenario trovato</AlertTitle>
          <AlertDescription>
            Nessuno scenario budget trovato. Vai alla tab &quot;Scenari&quot; per creare uno scenario.
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  const historicalYears = analysisData?.historical_years ?? [];
  const forecastYears = analysisData?.forecast_years ?? [];
  const activeSpOverrides = forecastYears.flatMap((yearData) =>
    Object.keys(yearData.assumptions?.sp_overrides ?? {})
      .map((field) => `${yearData.year}:${field}`)
  );
  const resetSpOverrides = () => {
    setPendingEdits(Object.fromEntries(activeSpOverrides.map((key) => [key, null])));
    toast.info("Ripristino preparato: premi Salva modifiche per applicarlo");
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <PageHeader
        title="Stato Patrimoniale Previsionale"
        icon={<BarChart3 className="h-6 w-6" />}
      />

      {/* Scenario Selector */}
      <Card className="mb-6">
        <CardContent className="pt-6">
          <ScenarioSelector
            scenarios={scenarios}
            selectedScenario={selectedScenario}
            onSelect={setSelectedScenario}
          />
        </CardContent>
      </Card>

      {pageStatus === "errore" && (
        <ForecastLoadError error={loadError} onRetry={retryLoad} className="mb-6" />
      )}

      {pageStatus === "caricamento" && !analysisData && (
        <div className="text-center py-12">
          <Loader2 className="h-12 w-12 animate-spin text-primary mx-auto" />
          <p className="mt-4 text-muted-foreground">Caricamento...</p>
        </div>
      )}

      <ForecastStaleBanner analysis={analysisData} className="mb-6" onRigenera={rigeneraPrevisionale} />

      {analysisData && historicalYears.length > 0 && (
        <>
          {/* Balance Sheet Table */}
          <Card className="mb-6">
            <CardHeader className="flex flex-row items-center justify-between gap-4">
              <div>
                <CardTitle className="text-xl">
                  Stato Patrimoniale: Confronto Storico vs Previsionale
                </CardTitle>
                <p className="mt-1 text-sm text-muted-foreground">
                  Le celle di dettaglio previsionali sono modificabili; i totali e la cassa vengono ricalcolati.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {activeSpOverrides.length > 0 && (
                  <Button variant="outline" onClick={resetSpOverrides} disabled={saving}>
                    <RotateCcw className="mr-2 h-4 w-4" /> Ripristina tutte le forzature
                  </Button>
                )}
                <Button
                  onClick={handleSaveOverrides}
                  disabled={saving || Object.keys(pendingEdits).length === 0}
                >
                  {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Save className="mr-2 h-4 w-4" />}
                  Salva modifiche
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              {/* Balance Check Warning */}
              <BalanceCheckWarning
                historicalYears={historicalYears}
                forecastYears={forecastYears}
              />

              <div className="overflow-x-auto">
                <BalanceSheetTable
                  historicalYears={historicalYears}
                  forecastYears={forecastYears}
                  pendingEdits={pendingEdits}
                  onEdit={(year, field, value) => {
                    setPendingEdits((current) => ({ ...current, [`${year}:${field}`]: value }));
                  }}
                />
              </div>
            </CardContent>
          </Card>

          {/* Charts */}
          {forecastYears.length > 0 && (
            <>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
                {/* Assets Composition Chart */}
                <Card>
                  <CardHeader>
                    <CardTitle>Composizione Attivo</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <ChartContainer config={assetsChartConfig} className="h-[300px] w-full">
                      <ComposedChart data={prepareChartData(historicalYears, forecastYears)}>
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis dataKey="year" />
                        <YAxis />
                        <ChartTooltip
                          content={
                            <ChartTooltipContent
                              formatter={(value: any) => formatCurrency(Number(value))}
                            />
                          }
                        />
                        <Legend />
                        <Area
                          type="monotone"
                          dataKey="fixed_assets"
                          fill="var(--color-fixed_assets)"
                          stroke="var(--color-fixed_assets)"
                          name="Immobilizzazioni"
                        />
                        <Area
                          type="monotone"
                          dataKey="current_assets"
                          fill="var(--color-current_assets)"
                          stroke="var(--color-current_assets)"
                          name="Attivo Circolante"
                        />
                        <Line
                          type="monotone"
                          dataKey="total_assets"
                          stroke="var(--color-total_assets)"
                          strokeWidth={2}
                          name="Totale Attivo"
                        />
                      </ComposedChart>
                    </ChartContainer>
                  </CardContent>
                </Card>

                {/* Equity vs Debt Chart */}
                <Card>
                  <CardHeader>
                    <CardTitle>Patrimonio Netto vs Debiti</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <ChartContainer config={equityDebtChartConfig} className="h-[300px] w-full">
                      <BarChart data={prepareChartData(historicalYears, forecastYears)}>
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis dataKey="year" />
                        <YAxis />
                        <ChartTooltip
                          content={
                            <ChartTooltipContent
                              formatter={(value: any) => formatCurrency(Number(value))}
                            />
                          }
                        />
                        <Legend />
                        <Bar dataKey="total_equity" fill="var(--color-total_equity)" name="Patrimonio Netto" />
                        <Bar dataKey="total_debt" fill="var(--color-total_debt)" name="Debiti Totali" />
                      </BarChart>
                    </ChartContainer>
                  </CardContent>
                </Card>

                {/* Working Capital Chart */}
                <Card>
                  <CardHeader>
                    <CardTitle>Capitale Circolante Netto (CCN)</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <ChartContainer config={wcChartConfig} className="h-[300px] w-full">
                      <LineChart data={prepareChartData(historicalYears, forecastYears)}>
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis dataKey="year" />
                        <YAxis />
                        <ChartTooltip
                          content={
                            <ChartTooltipContent
                              formatter={(value: any) => formatCurrency(Number(value))}
                            />
                          }
                        />
                        <Legend />
                        <Line
                          type="monotone"
                          dataKey="working_capital_net"
                          stroke="var(--color-working_capital_net)"
                          strokeWidth={2}
                          name="CCN"
                        />
                      </LineChart>
                    </ChartContainer>
                  </CardContent>
                </Card>

                {/* PFN (Posizione Finanziaria Netta) Chart */}
                <Card>
                  <CardHeader>
                    <CardTitle>Posizione Finanziaria Netta (PFN)</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <ChartContainer config={pfnChartConfig} className="h-[300px] w-full">
                      <BarChart data={prepareChartData(historicalYears, forecastYears)}>
                        <CartesianGrid strokeDasharray="3 3" />
                        <XAxis dataKey="year" />
                        <YAxis />
                        <ChartTooltip
                          content={
                            <ChartTooltipContent
                              formatter={(value: any) => formatCurrency(Number(value))}
                            />
                          }
                        />
                        <Legend />
                        <Bar dataKey="pfn" fill="var(--color-pfn)" name="PFN" />
                      </BarChart>
                    </ChartContainer>
                  </CardContent>
                </Card>
              </div>

              {/* Key Metrics Summary */}
              <Card>
                <CardHeader>
                  <CardTitle>Riepilogo Indicatori Chiave</CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
                    {forecastYears.map((fy) => {
                      const bs = fy.balance_sheet;
                      if (!bs) return null;

                      const debtToEquity = bs.total_equity !== 0
                        ? bs.total_debt / bs.total_equity
                        : 0;

                      return (
                        <div key={fy.year} className="border border-border rounded-lg p-4">
                          <h4 className="font-semibold text-muted-foreground mb-3 text-center">
                            {fy.year}
                          </h4>
                          <div className="space-y-2 text-sm">
                            <MetricRow
                              label="Totale Attivo"
                              value={formatCurrency(bs.total_assets)}
                            />
                            <MetricRow
                              label="Patrimonio Netto"
                              value={formatCurrency(bs.total_equity)}
                            />
                            <MetricRow
                              label="Debiti Totali"
                              value={formatCurrency(bs.total_debt)}
                            />
                            <MetricRow
                              label="CCN"
                              value={formatCurrency(bs.working_capital_net)}
                            />
                            <MetricRow
                              label="PFN"
                              value={formatCurrency(computePFN(bs))}
                            />
                            <MetricRow
                              label="Debt/Equity"
                              value={debtToEquity.toFixed(2)}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </CardContent>
              </Card>
            </>
          )}
        </>
      )}
    </div>
  );
}

// Balance Check Warning Component
function BalanceCheckWarning({
  historicalYears,
  forecastYears,
}: {
  historicalYears: YearData[];
  forecastYears: YearData[];
}) {
  const TOLERANCE = 1.0;
  const issues: Array<{ year: number; diff: number; type: 'historical' | 'forecast' }> = [];

  historicalYears.forEach((yd) => {
    const bs = yd.balance_sheet;
    if (bs) {
      const diff = Math.abs(bs.total_assets - (bs.total_equity + bs.total_debt + (bs.sp14_fondi_rischi || 0) + (bs.sp15_tfr || 0) + (bs.sp18_ratei_risconti_passivi || 0)));
      if (diff > TOLERANCE) {
        issues.push({ year: yd.year, diff, type: 'historical' });
      }
    }
  });

  forecastYears.forEach((yd) => {
    const bs = yd.balance_sheet;
    if (bs) {
      const diff = Math.abs(bs.total_assets - (bs.total_equity + bs.total_debt + (bs.sp14_fondi_rischi || 0) + (bs.sp15_tfr || 0) + (bs.sp18_ratei_risconti_passivi || 0)));
      if (diff > TOLERANCE) {
        issues.push({ year: yd.year, diff, type: 'forecast' });
      }
    }
  });

  if (issues.length === 0) return null;

  return (
    <Alert variant="default" className="mb-4 border-yellow-500/50 text-yellow-700 dark:text-yellow-400 [&>svg]:text-yellow-600">
      <AlertTriangle className="h-4 w-4" />
      <AlertTitle>Sbilancio Rilevato</AlertTitle>
      <AlertDescription>
        <p className="mb-1">
          Il bilancio non quadra per i seguenti anni (differenza tra Attivo e Passivo):
        </p>
        <ul className="list-disc list-inside space-y-1">
          {issues.map((issue) => (
            <li key={issue.year}>
              <strong>{issue.year}</strong> ({issue.type === 'historical' ? 'Storico' : 'Previsionale'}):
              <span className="font-semibold ml-1">{formatCurrency(issue.diff)}</span>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs">
          Possibili cause: errori di arrotondamento nell&apos;importazione XBRL/CSV, imprecisione nei dati originali.
        </p>
      </AlertDescription>
    </Alert>
  );
}

/**
 * Cella modificabile dello SP Previsionale: a riposo mostra l'importo
 * formattato (`1.247.893`), in modifica accetta la cifra grezza.
 *
 * Prima era un `<input type="number">` permanente, che mostrava `1247893`
 * anche quando non lo stavi scrivendo — un `type="number"` non ammette
 * separatori. È lo stesso modello che il CE Previsionale gemello usa già.
 *
 * Un `pendingValue` a `null` è «rimuovi l'override»: si rende il valore
 * corrente col marcatore di modifica in sospeso, perché quale sarà il valore
 * ricalcolato dal motore lato client non si sa.
 */
function EditableSpCell({
  value,
  pendingValue,
  year,
  field,
  label,
  isOverridden,
  onEdit,
}: {
  value: number;
  pendingValue: number | null | undefined; // undefined = nessuna modifica in sospeso
  year: number;
  field: string;
  label: string;
  isOverridden: boolean;
  onEdit: (year: number, field: string, value: number | null) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [editValue, setEditValue] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const hasPending = pendingValue !== undefined;
  const displayValue = hasPending ? (pendingValue ?? value) : value;

  const startEdit = () => {
    setEditValue(Math.round(displayValue).toString());
    setEditing(true);
  };

  useEffect(() => {
    if (editing && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [editing]);

  const commitEdit = () => {
    setEditing(false);
    const parsed = parseItalianAmount(editValue);
    if (parsed === undefined) return;      // non è un numero: non registrare nulla
    // `null` = campo svuotato → RIMUOVI l'override e torna al valore
    // calcolato. Non è uno zero: `handleSaveOverrides` fa `delete
    // spOverrides[field]` sul null, e `sp_overrides` clampa comunque i
    // negativi a zero ignorando in silenzio le chiavi sconosciute.
    if (parsed === null) {
      onEdit(year, field, null);
      return;
    }
    // Entrare e uscire da una cella senza toccarla non è una modifica: senza
    // questo, un semplice click abiliterebbe «Salva» su un valore identico.
    if (Math.abs(parsed - displayValue) < 1) return;
    onEdit(year, field, Math.round(parsed * 100) / 100);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") commitEdit();
    else if (e.key === "Escape") setEditing(false);
  };

  if (editing) {
    return (
      <Input
        ref={inputRef}
        type="text"
        value={editValue}
        onChange={(event) => setEditValue(event.target.value)}
        onBlur={commitEdit}
        onKeyDown={handleKeyDown}
        className="ml-auto h-8 w-32 text-right"
        aria-label={`${label} ${year}`}
      />
    );
  }

  return (
    <span className="inline-flex items-center justify-end gap-1">
      <button
        type="button"
        onClick={startEdit}
        aria-label={`${label} ${year}`}
        className={cn(
          "cursor-pointer hover:bg-primary/20 rounded px-1 -mx-1 transition-colors",
          hasPending && "bg-yellow-100 dark:bg-yellow-900/30 border-b-2 border-yellow-500",
          !hasPending && isOverridden && "border-b-2 border-primary"
        )}
        title={hasPending
          ? pendingValue === null
            ? "L'override verrà rimosso — clicca \"Salva modifiche\" per ricalcolare"
            : "Modifica in sospeso — clicca \"Salva modifiche\" per applicare"
          : isOverridden
          ? "Valore modificato manualmente"
          : "Clicca per modificare"}
      >
        {formatCurrency(displayValue)}
      </button>
      {pendingValue !== null && (isOverridden || hasPending) && (
        <button
          type="button"
          onClick={() => onEdit(year, field, null)}
          className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          title="Ripristina il valore calcolato dal budget; poi salva le modifiche"
          aria-label={`Ripristina ${label} ${year} al valore calcolato`}
        >
          <RotateCcw className="h-3.5 w-3.5" />
        </button>
      )}
    </span>
  );
}

// Balance Sheet Table Component
function BalanceSheetTable({
  historicalYears,
  forecastYears,
  pendingEdits,
  onEdit,
}: {
  historicalYears: YearData[];
  forecastYears: YearData[];
  pendingEdits: PendingSpEdits;
  onEdit: (year: number, field: string, value: number | null) => void;
}) {
  const getVal = (yearData: YearData, field: string): number => {
    return yearData.balance_sheet[field] || 0;
  };

  const rows = BALANCE_STATEMENT_ROWS.map((row) => ({
    ...row,
    computed: row.computed
      ? (yearData: YearData) => row.computed!(yearData.balance_sheet)
      : undefined,
  }));

  return (
    <table className="min-w-full divide-y divide-border border border-border">
      <thead className="bg-muted">
        <tr>
          <th className="px-4 py-3 text-left text-xs font-bold text-foreground uppercase border-r border-border">
            Descrizione
          </th>
          {historicalYears.map((yd) => (
            <th
              key={yd.year}
              className="px-4 py-3 text-center text-xs font-bold text-foreground uppercase border-r border-border"
            >
              {yd.year}
            </th>
          ))}
          {forecastYears.map((yd) => (
            <th
              key={yd.year}
              className="px-4 py-3 text-center text-xs font-bold text-primary uppercase border-r border-border bg-primary/10"
            >
              {yd.year}
              <div className="text-primary font-normal">(Previsionale)</div>
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="bg-card divide-y divide-border">
        {rows.filter((row) => {
          // Hide detail subfield rows when no historical year has that detail populated.
          // This avoids showing mechanical breakdowns from the forecast engine
          // when the original data (abbreviato) only has aggregate totals.
          if (!row.field || !row.label.startsWith("  ")) return true;
          return historicalYears.some((yd) => Math.abs(getVal(yd, row.field!)) >= 0.5);
        }).map((row, index) => {
          const getValue = (yd: YearData): number | null => {
            if (row.computed) return row.computed(yd);
            if (row.field) return getVal(yd, row.field);
            return null;
          };

          const histValues = historicalYears.map(getValue);
          const fcValues = forecastYears.map(getValue);
          const hasValues = row.field || row.computed;

          const bgClass = row.isTotal
            ? "bg-muted font-bold"
            : row.isSubtotal
            ? "bg-primary/10 font-semibold"
            : "hover:bg-muted/50";

          return (
            <tr key={index} className={bgClass}>
              <td className={cn(
                "px-4 py-2 text-sm border-r border-border",
                row.label.startsWith("  ") ? "pl-12 text-muted-foreground" : row.indent ? "pl-8 text-foreground" : "text-foreground"
              )}>
                {row.label.trimStart()}
              </td>
              {histValues.map((value, i) => (
                <td
                  key={`hist-${i}`}
                  className={cn(
                    "px-4 py-2 text-sm text-right border-r border-border",
                    value !== null && value < 0 ? "text-destructive" : "text-foreground",
                    (row.isTotal || row.isSubtotal) && "font-semibold"
                  )}
                >
                  {value === null ? "" : (row.isTotal && !value ? "" : formatCurrency(value))}
                </td>
              ))}
              {fcValues.map((value, i) => {
                const year = forecastYears[i].year;
                const editKey = row.field ? `${year}:${row.field}` : "";
                const isEditable = Boolean(row.field && SP_EDITABLE_FIELDS.has(row.field));
                return (
                <td
                  key={`forecast-${i}`}
                  className={cn(
                    "px-4 py-2 text-sm text-right border-r border-border",
                    value !== null && value < 0 ? "text-destructive" : "text-foreground",
                    (row.isTotal || row.isSubtotal) && "font-semibold"
                  )}
                >
                  {isEditable ? (
                    <EditableSpCell
                      value={value ?? 0}
                      pendingValue={
                        Object.prototype.hasOwnProperty.call(pendingEdits, editKey)
                          ? pendingEdits[editKey]
                          : undefined
                      }
                      year={year}
                      field={row.field!}
                      label={row.label.trim()}
                      isOverridden={forecastYears[i].assumptions?.sp_overrides?.[row.field!] != null}
                      onEdit={onEdit}
                    />
                  ) : value === null ? "" : (row.isTotal && !value ? "" : formatCurrency(value))}
                </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

// Metric Row Component
function MetricRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between">
      <span className="text-muted-foreground">{label}:</span>
      <span className="font-semibold text-foreground">{value}</span>
    </div>
  );
}

// Helper function to prepare chart data
function prepareChartData(
  historicalYears: YearData[],
  forecastYears: YearData[]
): any[] {
  const allYears = [...historicalYears, ...forecastYears];
  return allYears.map((yd) => ({
    year: yd.year.toString(),
    total_assets: yd.balance_sheet.total_assets || 0,
    total_equity: yd.balance_sheet.total_equity || 0,
    total_debt: yd.balance_sheet.total_debt || 0,
    fixed_assets: yd.balance_sheet.fixed_assets || 0,
    current_assets: yd.balance_sheet.current_assets || 0,
    working_capital_net: yd.balance_sheet.working_capital_net || 0,
    pfn: computePFN(yd.balance_sheet),
  }));
}
