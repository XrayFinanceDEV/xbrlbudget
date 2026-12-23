"use client";

import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { useRouter } from "next/navigation";
import { useApp } from "@/contexts/AppContext";
import { usePratica } from "@/contexts/PraticaContext";
import { usePrimaryAction } from "@/contexts/PraticaActionContext";
import {
  importXBRL,
  importPDF,
  importOCR,
  getCompany,
  getCompanyYears,
  createBudgetScenario,
  getBudgetScenario,
  getExtraAccountingAlerts,
  putExtraAccountingAlerts,
  bulkUpsertAssumptions,
  getBudgetAssumptions,
  getAliquotaProposta,
  getIntraYearComparison,
  getScenarioAnalysis,
  getCrisiInfrannuale,
} from "@/lib/api";
import { useRettificheYear } from "@/hooks/use-rettifiche-year";
import { badgeScheda, rigaRettifiche } from "@/lib/pratica-rettifiche-stato";
import { blockedStep, senzaPraticaAttiva } from "@/lib/pratica-steps";
import type {
  BudgetScenario,
  CrisiInfrannuale,
  IntraYearComparison,
  IntraYearComparisonItem,
  ScenarioAnalysis,
  RettificaEntry,
  ForecastDiagnostic,
} from "@/types/api";
import { toast } from "sonner";
import {
  Upload,
  ArrowRight,
  BarChart3,
  FileText,
  Loader2,
  Check,
  Trash2,
  TrendingUp,
  TrendingDown,
  RotateCcw,
  AlertTriangle,
  CheckCircle2,
  CircleDashed,
} from "lucide-react";
import { saveNotice } from "@/lib/budget-preview-notice";
import { cn, getErrorMessage } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";
import { rifiutoDaErrore, type RifiutoImport } from "@/lib/import-rifiuto";
import { AnagraficheStep } from "@/components/pratica/AnagraficheStep";
import { RettificheTab } from "@/components/pratica/RettificheTab";
import { ComparisonTable } from "@/components/pratica/ComparisonTable";
import { ProjectionTable } from "@/components/pratica/ProjectionTable";
import { ExtraAccountingAlerts } from "@/components/pratica/ExtraAccountingAlerts";
import { ForecastDiagnostics } from "@/components/pratica/ForecastDiagnostics";
import { IndicatoriTable } from "@/components/pratica/IndicatoriTable";
import { StampaContent } from "@/components/pratica/StampaContent";
import { ImportProgressBar } from "@/components/pratica/ImportProgressBar";
import { ForecastLoadError } from "@/components/budget/ForecastLoadError";
import { ForecastStaleBanner } from "@/components/budget/ForecastStaleBanner";
import { forecastLoadErrorMessage } from "@/lib/forecast-page-status";
import { generaAnnualeAutomatica, praticaIndicatoriStatus } from "@/lib/pratica-indicatori-status";
import {
  praticaRehydrationFailure,
  type PraticaRehydrationFailure,
} from "@/lib/pratica-rehydration";
import { scenarioInfrannualeRiusabile } from "@/lib/pratica-reimport";
import {
  MONTH_LABELS,
  formatEuro,
  formatPct,
} from "@/lib/pratica-format";
import {
  EDITABLE_CE_CODES,
  buildCeOverridePayload,
  VP_CODES,
  EBITDA_COST_CODES,
  ATTIVO_CODES,
  PASSIVO_CODES,
} from "@/lib/pratica-codes";
import { reconcileSubfields } from "@/lib/pratica-reconcile";
import { projectedItemsFromForecast } from "@/lib/pratica-projected-bs";
import { ceDerivatiDaForecast } from "@/lib/pratica-ce-proiettato";
import { spiegazioneRimanenze } from "@/lib/pratica-rimanenze-spiegazione";
import {
  MODI_CIRCOLANTE,
  MODO_CIRCOLANTE_PREDEFINITO,
  etichettaModoCircolante,
  isModoCircolante,
  spiegazioneModoCircolante,
  type ModoCircolante,
} from "@/lib/pratica-circolante";
import {
  buildBalanceItemsWithTotals,
  buildIncomeItemsWithEbitda,
} from "@/lib/pratica-statement-rows";
import { buildConfrontoHighlights } from "@/lib/pratica-highlights";
import {
  createEmptyExtraAlerts,
  canSaveExtraAlerts,
  extraAlertsDirty,
  normalizeExtraAlerts,
  serializeExtraAlerts,
  type ExtraAccountingAlerts as ExtraAccountingAlertsState,
} from "@/lib/pratica-extra-alerts";

export default function InfraannualePage() {
  const router = useRouter();
  const { companies, refreshCompanies, setSelectedCompanyId } = useApp();

  // Wizard state
  const { pratica, praticaLoaded, setAnalysisStep, updatePratica } = usePratica();
  const activeTab = pratica?.analysisStep ?? "anagrafiche";
  const setActiveTab = setAnalysisStep;

  // Step 1: Import
  const [importType, setImportType] = useState<"pdf" | "xbrl">("pdf");
  const [file, setFile] = useState<File | null>(null);
  // Bumped only when we programmatically clear a file input (reset / new import), to
  // force the uncontrolled <input type="file"> to remount and drop its displayed name.
  // It must NOT depend on whether a file is selected: keying on file-presence remounted
  // the input on the FIRST pick (clearing the shown name), which looked like the upload
  // failed and only "worked" on the second attempt.
  const [fileResetKey, setFileResetKey] = useState(0);
  // L'ultimo import PDF rifiutato: motivo e che cosa caricare, a schermo finche' l'utente non cambia file o riprova.
  const [rifiuto, setRifiuto] = useState<RifiutoImport | null>(null);
  const [fiscalYear, setFiscalYear] = useState(new Date().getFullYear());
  const [periodMonths, setPeriodMonths] = useState(9);
  const [importing, setImporting] = useState(false);
  const [activeImportMethod, setActiveImportMethod] = useState<
    "pdf" | "pdf_ocr" | "xbrl" | null
  >(null);
  const [importResult, setImportResult] = useState<{
    companyId: number;
    companyName: string;
    ocrEngine?: string;
    ocrVersion?: string | null;
    extractionMethod?: string;
    detailLevel?: string;
    sourceDetailFields?: number;
  } | null>(null);
  const [missingRefYear, setMissingRefYear] = useState<number | null>(null);

  // Second import (historical year when infra-year PDF has only 1 column)
  const [refFile, setRefFile] = useState<File | null>(null);
  const [importingRef, setImportingRef] = useState(false);
  // Solo il caricamento del PDF storico, non il «prosegui senza»: la barra
  // di avanzamento misura un import, non la creazione dello scenario.
  const [uploadingRefPdf, setUploadingRefPdf] = useState(false);

  // Step 1b: Rettifiche (Adjustments) — one hook per FinancialYear.
  // A rettifica on EITHER year invalidates everything computed from it: the
  // comparison, the projection and the analysis. Nothing is recomputed silently
  // — the user goes back through Confronto → Proiezione. The warning fires only
  // when a projection already exists, so a first pass isn't nagged. The test
  // reads a ref, not the closure, so projectedBS stays out of the deps: listing
  // it would re-create this callback on every projection change and re-run the
  // hooks' useCallbacks.
  const invalidateDownstream = useCallback(() => {
    const hadProjection = projectedBSRef.current !== null;
    setComparison(null);
    setProjectedBS(null);
    setAnalysis(null);
    setProjectionDiagnostics([]);
    if (hadProjection) {
      toast.warning("Bilancio modificato — ricalcola la proiezione");
    }
  }, []);
  const verifica = useRettificheYear(
    importResult?.companyId ?? null,
    fiscalYear,
    periodMonths < 12 ? periodMonths : undefined,
    invalidateDownstream,
  );
  const storico = useRettificheYear(
    importResult?.companyId ?? null,
    fiscalYear - 1,
    undefined,               // full 12-month year
    invalidateDownstream,
  );

  // Read-only "Storico" column inside the Bilancio di verifica tab. Derived from
  // the storico hook so a correction on one tab moves the column on the other
  // with no refetch. Bilancio abbreviato imports populate only aggregates, so
  // reconcileSubfields plugs the gap into the "altri" sub-fields — otherwise the
  // column shows a total with every detail row empty.
  const referenceYearData = useMemo(() => {
    if (!storico.data) return null;
    const merged: Record<string, number> = {
      ...storico.data.balance_sheet,
      ...storico.data.income_statement,
    };
    reconcileSubfields(merged);
    return merged;
  }, [storico.data]);

  // Gate: entrambe le schede (storico se esiste, verifica sempre) devono
  // essere confermate prima di sbloccare gli step successivi.
  const allRettificheConfirmed = verifica.confirmed && (!storico.exists || storico.confirmed);

  // Il context è una cache; la verità è il log letto dal server. Riallinea lo
  // stepper quando i dati arrivano (mount, refresh di pagina, cambio anno).
  //
  // GUARDIA — non rimuovere: gli hook `useRettificheYear` caricano SOLO sulla
  // tab Rettifiche (vedi l'effetto poco sotto), quindi su un mount qualunque
  // (es. rientro su /pratica dallo stepper dopo essere stati su /budget)
  // `verifica`/`storico` sono ancora a `data: null, confirmed: false` mentre
  // il context ha già un `rettificheConfirmed` valido da localStorage. Senza
  // questa guardia l'effetto scriveva incondizionatamente `false` a ogni
  // mount, cancellando una conferma legittima — e da quando `blockedStep()`
  // legge la stessa cache per il render gate, questo trasformava il gate in
  // un falso blocco su Confronto/Proiezione/Indicatori/Stampa per un utente
  // che AVEVA confermato. "Risolto" = i dati sono arrivati (`data !== null`)
  // oppure il server ha risposto 404 (`!exists`, storico può non esistere).
  // Non scrivere PRIMA che l'anno sia risolto; scrivere SEMPRE una volta
  // risolto (anche `false`, es. dopo "Ripristina originale" che azzera
  // `confirmed` su un anno già caricato).
  const verificaResolved = verifica.data !== null || !verifica.exists;
  const storicoResolved = storico.data !== null || !storico.exists;
  useEffect(() => {
    if (!verificaResolved || !storicoResolved) return;
    updatePratica({
      rettificheConfirmed: {
        verifica: verifica.confirmed,
        storico: storico.exists ? storico.confirmed : true,
      },
    });
    // updatePratica è stabile; dipendere dall'oggetto verifica/storico
    // rifarebbe scattare l'effetto a ogni render (vedi CLAUDE.md, Rettifiche).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [verifica.confirmed, storico.confirmed, storico.exists, verificaResolved, storicoResolved]);

  // Unica porta verso il Confronto: sia il banner "Conferma e prosegui" sia il
  // bottone del dialogo Riepilogo (onNext dell'istanza "verifica") passano di
  // qui, altrimenti si può arrivare al Confronto senza aver mai confermato le
  // rettifiche. save()/confirm() ora risalgono l'esito: su errore (rete, 500)
  // non avanziamo e non scriviamo un context che dichiara confermato un
  // marker mai persistito.
  const handleConfirmRettifiche = useCallback(async () => {
    const okVerifica = await verifica.confirm();
    if (!okVerifica) {
      // confirm() resolves false without a toast of its own (data not yet
      // loaded, or the save it wraps failed and already toasted a generic
      // message) — this is the headline control, it must never fail quietly.
      toast.error(
        "Impossibile confermare le rettifiche del bilancio di verifica. Riprova.",
      );
      return;
    }
    if (storico.exists) {
      const okStorico = await storico.confirm();
      if (!okStorico) {
        // Worst case: verifica is already confirmed and persisted server-side
        // but storico is not — tell the user plainly so they don't assume
        // nothing happened and silently proceed on a half-confirmed pratica.
        toast.error(
          "Bilancio di verifica confermato, ma le rettifiche dello storico non sono state salvate. Riprova a confermare lo storico prima di proseguire.",
        );
        return;
      }
    }
    updatePratica({ rettificheConfirmed: { verifica: true, storico: true } });
    setActiveTab("comparison");
    // verifica/storico sono oggetti nuovi a ogni render: dipendere dai singoli
    // membri usati tiene l'handler stabile senza doverlo ricreare a ogni giro.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [verifica.confirm, storico.confirm, storico.exists, updatePratica, setActiveTab]);

  // Riga di stato e badge delle tab: la decisione sta nel modulo puro
  // `lib/pratica-rettifiche-stato.ts`, con la sua suite. Chiavare il ramo di
  // ripiego sul CONTEGGIO delle schede (com'era) lasciava scoperto il caso in
  // cui manca il solo bilancio di verifica: il conteggio vale 1, il ramo non
  // scattava, e la riga diceva «Restano 0 schede da confermare» sotto un
  // pulsante spento. Vedi #42.
  const statoVerifica = {
    resolved: verifica.resolved,
    exists: verifica.exists,
    confirmed: verifica.confirmed,
  };
  const statoStorico = {
    resolved: storico.resolved,
    exists: storico.exists,
    confirmed: storico.confirmed,
  };
  const rigaStato = rigaRettifiche(statoVerifica, statoStorico, allRettificheConfirmed);

  // Le condizioni sono copiate INVARIATE dal bottone che questo sostituisce
  // (era app/pratica/page.tsx:4155-4167).
  const rettificheDisabled =
    verifica.saving ||
    storico.saving ||
    verifica.loading ||
    storico.loading ||
    !verifica.exists ||
    allRettificheConfirmed;

  // La registrazione unica `primary` (comprese le tab Confronto e Proiezione,
  // Task 5) vive più sotto, dopo `saveProjection12M` — da cui il case
  // "comparison" dipende — perché uno useMemo eseguito qui sopra non potrebbe
  // ancora chiudere su un `const` dichiarato più avanti nel componente
  // (temporal dead zone). Vedi la registrazione subito prima del `return`.

  // Rettifiche sub-tab (storico vs bilancio di verifica). Default to storico;
  // fall back to verifica when there is no historical year to correct.
  const [subTab, setSubTab] = useState<"storico" | "verifica">("storico");
  useEffect(() => {
    if (!storico.exists) setSubTab("verifica");
  }, [storico.exists]);

  // Step 2: Comparison
  const [scenario, setScenario] = useState<BudgetScenario | null>(null);
  const [comparison, setComparison] = useState<IntraYearComparison | null>(null);
  const [loadingComparison, setLoadingComparison] = useState(false);

  // Le voci di CE con la riga sintetica `_ebitda`: l'EBITDA non e' una voce di
  // bilancio, e la costruiscono sia le due tabelle di confronto sia le card in
  // evidenza. Una volta sola, qui, invece di tre volte a ogni render.
  const incomeItemsWithEbitda = useMemo(
    () =>
      comparison
        ? buildIncomeItemsWithEbitda(comparison.income_items, comparison.period_months)
        : [],
    [comparison],
  );

  // Step 3: Projection overrides
  const [overrides, setOverrides] = useState<Record<string, string>>({});
  const [projectedBS, setProjectedBS] = useState<IntraYearComparisonItem[] | null>(null);
  const [calculatingBS, setCalculatingBS] = useState(false);
  // L'ultima modalita' di circolante scelta, così il pulsante della barra in fondo
  // («Calcola e vai agli Indicatori») non torna in silenzio allo storico dopo che
  // l'utente ha chiesto il circolante infrannuale.
  const [modoCircolante, setModoCircolante] = useState<ModoCircolante>(MODO_CIRCOLANTE_PREDEFINITO);
  // Imposte dell'anno (#63 R09): «Acconti dell'anno» (vuoto = 100% dell'imposta dell'anno di riferimento) e
  // «Acconti già versati nell'anno», compresi nei crediti tributari del periodo. Stato locale come
  // `modoCircolante`: il motore li legge dalle ipotesi che `calculateProjectedBS` salva.
  const [accontiAnno, setAccontiAnno] = useState("");
  const [accontiGiaVersati, setAccontiGiaVersati] = useState("");
  // Idratazione dalle ipotesi salvate dello scenario infrannuale: senza, dopo un ricaricamento il primo
  // «Calcola» rimanderebbe vuoto/0 e cancellerebbe in silenzio un valore salvato. Una volta per scenario,
  // dipende dai soli scalari (mai dall'oggetto `scenario`).
  const scenarioIdIdratato = scenario?.id;
  const companyIdIdratato = importResult?.companyId;
  useEffect(() => {
    if (!scenarioIdIdratato || !companyIdIdratato) return;
    let annullato = false;
    getBudgetAssumptions(companyIdIdratato, scenarioIdIdratato)
      .then((righe) => {
        const riga = righe?.[0];
        if (annullato || !riga) return;
        const acconti = Number(riga.tax_advances_paid ?? 0);
        const versati = Number(riga.tax_advances_already_paid ?? 0);
        setAccontiAnno(acconti > 0 ? String(acconti) : "");
        setAccontiGiaVersati(versati > 0 ? String(versati) : "");
        const modo = riga.working_capital_mode;
        if (modo && isModoCircolante(modo)) setModoCircolante(modo);
      })
      .catch(() => { /* nessuna ipotesi leggibile: restano i valori di partenza */ });
    return () => { annullato = true; };
  }, [scenarioIdIdratato, companyIdIdratato]);
  const projectedBSRef = useRef<IntraYearComparisonItem[] | null>(null);
  useEffect(() => {
    projectedBSRef.current = projectedBS;
  }, [projectedBS]);

  // Step 4: Results
  const [analysis, setAnalysis] = useState<ScenarioAnalysis | null>(null);
  const [analysisError, setAnalysisError] = useState<unknown>(null);
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);
  // 12 mesi: il motivo per cui il motore non ha generato l'anno (null = nessun rifiuto),
  // e lo scenario per cui la generazione automatica e' gia' stata tentata.
  const [rifiutoAnnuale, setRifiutoAnnuale] = useState<string | null>(null);
  const annualeTentatoPer = useRef<number | null>(null);
  const [projectionDiagnostics, setProjectionDiagnostics] = useState<ForecastDiagnostic[]>([]);
  // L'importo del fabbisogno scoperto, se il motore l'ha dichiarato: e' esattamente
  // la differenza che la tabella dello SP proiettato mostra in fondo.
  const fabbisognoScoperto = (() => {
    const d = projectionDiagnostics.find((x) => x.code === "unfunded_financing_requirement");
    const importo = d?.amount === undefined || d?.amount === null ? NaN : Number(d.amount);
    return Number.isFinite(importo) ? importo : null;
  })();
  const [extraAlerts, setExtraAlerts] = useState<ExtraAccountingAlertsState>(
    createEmptyExtraAlerts,
  );
  const [loadedExtraAlerts, setLoadedExtraAlerts] = useState<ExtraAccountingAlertsState>(
    createEmptyExtraAlerts,
  );
  const [savingExtraAlerts, setSavingExtraAlerts] = useState(false);
  const [loadingExtraAlerts, setLoadingExtraAlerts] = useState(false);
  const [extraAlertsError, setExtraAlertsError] = useState<string | null>(null);
  const [extraAlertsLoadedFor, setExtraAlertsLoadedFor] = useState<string | null>(null);
  const extraAlertsRequest = useRef(0);
  const extraAlertsEditVersion = useRef(0);
  const extraAlertsScenarioKey =
    importResult?.companyId && scenario?.scenario_type === "infrannuale"
      ? `${importResult.companyId}:${scenario.id}`
      : null;

  // Indicatori della crisi d'impresa: li calcola il server, e la tab
  // Indicatori e la Stampa li leggono da qui. Si rileggono ogni volta che la
  // pagina ricarica il confronto o l'analisi (una rettifica, una proiezione
  // rigenerata): `comparison` e `analysis` sono stato di pagina, cambiano
  // identita' solo quando vengono riscritti, non a ogni render.
  const [crisi, setCrisi] = useState<CrisiInfrannuale | null>(null);
  const [crisiError, setCrisiError] = useState<unknown>(null);
  const crisiRequest = useRef(0);
  const crisiCompanyId = importResult?.companyId ?? null;
  const crisiScenarioId = scenario?.scenario_type === "infrannuale" ? scenario.id : null;
  useEffect(() => {
    const requestId = ++crisiRequest.current;
    if (!crisiCompanyId || !crisiScenarioId || !comparison || !analysis) {
      setCrisi(null);
      setCrisiError(null);
      return;
    }
    setCrisiError(null);
    getCrisiInfrannuale(crisiCompanyId, crisiScenarioId)
      .then((data) => {
        if (requestId === crisiRequest.current) setCrisi(data);
      })
      .catch((error: unknown) => {
        if (requestId !== crisiRequest.current) return;
        setCrisi(null);
        setCrisiError(error);
      });
  }, [crisiCompanyId, crisiScenarioId, comparison, analysis]);
  const [ratingVisible, setRatingVisible] = useState(false);
  const [showNoAlertsConfirm, setShowNoAlertsConfirm] = useState(false);

  // Refresh companies list on mount and when page regains focus
  useEffect(() => {
    refreshCompanies();

    const handleFocus = () => refreshCompanies();
    window.addEventListener("focus", handleFocus);
    return () => window.removeEventListener("focus", handleFocus);
  }, [refreshCompanies]);

  // Riidratazione dopo refresh (F5). Il progresso del wizard vive in useState
  // locali (importResult, scenario, fiscalYear, periodMonths, …) che NON
  // sopravvivono a un refresh, mentre il context (persistito in localStorage)
  // sì. Senza questo effetto, dopo F5 lo stepper mostra uno step avanzato
  // (es. "comparison") ma loadComparison/loadAnalysis restano fermi al loro
  // guard `!importResult || !scenario` — pagina bianca, nessun errore.
  //
  // Riidratazione fedele: recupera scenario + azienda dal server e ripopola i
  // 4 stati locali; gli effetti già esistenti (auto-load Rettifiche, auto-load
  // Confronto, auto-load Analisi) fanno il resto da soli quando vedono
  // importResult/scenario valorizzati. Se il context non ha abbastanza dati
  // (companyId/infrannualeScenarioId mancanti) o il server risponde 404,
  // fallback onesto: si torna allo step Import. Un errore transitorio conserva
  // invece lo step e offre Riprova — mai una pagina bianca.
  //
  // Guardia con useRef (non solo scalari in dep-array): l'effetto deve
  // tentare la riidratazione ESATTAMENTE una volta, altrimenti un secondo
  // tentativo potrebbe partire mentre il primo è ancora in corso (dipende da
  // pratica?.analysisStep, che può cambiare per altri motivi nel frattempo).
  const rehydrationAttempted = useRef(false);
  const rehydrationCompanyId = pratica?.companyId;
  const rehydrationScenarioId = pratica?.infrannualeScenarioId;
  const rehydrationFiscalYear = pratica?.fiscalYear;
  const rehydrationPeriodMonths = pratica?.periodMonths;
  const [rehydrationFailure, setRehydrationFailure] = useState<{
    kind: PraticaRehydrationFailure;
    error: unknown;
  } | null>(null);

  const rehydratePratica = useCallback(async () => {
    if (rehydrationCompanyId == null || rehydrationScenarioId == null) {
      setRehydrationFailure({ kind: "not_found", error: null });
      setActiveTab("import");
      return;
    }

    const companyId = rehydrationCompanyId;
    const infrannualeScenarioId = rehydrationScenarioId;
    try {
      const [company, scenarioData] = await Promise.all([
        getCompany(companyId),
        getBudgetScenario(companyId, infrannualeScenarioId),
      ]);
      setScenario(scenarioData);
      setImportResult({ companyId, companyName: company.name });
      setFiscalYear(rehydrationFiscalYear ?? scenarioData.base_year + 1);
      setPeriodMonths(rehydrationPeriodMonths ?? scenarioData.period_months ?? 12);
      setRehydrationFailure(null);
    } catch (error) {
      const kind = praticaRehydrationFailure(error);
      setRehydrationFailure({ kind, error });
      // Solo un 404 prova che lo stato server non esiste piu'. Un 500 o un
      // errore di rete non deve mai riscrivere analysisStep in localStorage.
      if (kind === "not_found") setActiveTab("import");
    }
  }, [
    rehydrationCompanyId,
    rehydrationScenarioId,
    rehydrationFiscalYear,
    rehydrationPeriodMonths,
    setActiveTab,
  ]);

  useEffect(() => {
    if (rehydrationAttempted.current) return;
    if (!pratica) return; // context non ancora letto da localStorage
    if (pratica.workflow !== "bilancio") return;
    if (importResult) return; // stato locale già presente, nessun refresh da recuperare

    const pastImport = pratica.analysisStep !== "anagrafiche" && pratica.analysisStep !== "import";
    if (!pastImport) return;

    if (pratica.companyId == null || pratica.infrannualeScenarioId == null) {
      rehydrationAttempted.current = true;
      void rehydratePratica();
      return;
    }

    rehydrationAttempted.current = true;
    void rehydratePratica();
    // Deliberatamente sugli scalari, non sull'oggetto pratica: l'effetto deve
    // tentare la riidratazione una volta sola (vedi rehydrationAttempted),
    // dipendere dall'oggetto lo rifarebbe scattare a ogni updatePratica
    // successivo (es. il salvataggio del rettificheConfirmed poco sopra).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    pratica?.workflow,
    pratica?.companyId,
    pratica?.infrannualeScenarioId,
    pratica?.analysisStep,
    pratica?.fiscalYear,
    pratica?.periodMonths,
    importResult,
    rehydratePratica,
  ]);

  // Helper: create scenario and advance to comparison step
  const createScenarioAndAdvance = async (
    companyId: number,
    companyName: string,
    ocrMetadata?: {
      ocrEngine?: string;
      ocrVersion?: string | null;
      extractionMethod?: string;
      detailLevel?: string;
      sourceDetailFields?: number;
    }
  ) => {
    const refYear = fiscalYear - 1;
    // Ricarica nella stessa pratica: il backend ha sostituito l'anno in place, quindi lo scenario
    // della pratica descrive ancora questo bilancio se anno e periodo non sono cambiati. Crearne
    // uno a ogni ricarica riempiva l'azienda di pratiche gemelle sullo stesso FinancialYear.
    const precedenteId = pratica?.infrannualeScenarioId ?? null;
    let precedente: BudgetScenario | null = null;
    if (precedenteId != null) {
      try {
        precedente = await getBudgetScenario(companyId, precedenteId);
      } catch {
        precedente = null; // non c'e' piu' (o non si legge): se ne crea uno nuovo
      }
    }
    const riusato = scenarioInfrannualeRiusabile(precedente, companyId, fiscalYear, periodMonths);
    const scenarioData =
      riusato && precedente
        ? precedente
        : await createBudgetScenario(companyId, {
            company_id: companyId,
            name: `Infrannuale ${periodMonths}M ${fiscalYear}`,
            base_year: refYear,
            scenario_type: "infrannuale",
            period_months: periodMonths,
          });
    setScenario(scenarioData);
    setImportResult((previous) => ({
      companyId,
      companyName,
      ocrEngine: ocrMetadata?.ocrEngine ?? previous?.ocrEngine,
      ocrVersion: ocrMetadata?.ocrVersion ?? previous?.ocrVersion,
      extractionMethod: ocrMetadata?.extractionMethod ?? previous?.extractionMethod,
      detailLevel: ocrMetadata?.detailLevel ?? previous?.detailLevel,
      sourceDetailFields: ocrMetadata?.sourceDetailFields ?? previous?.sourceDetailFields,
    }));
    // Senza questo lo stepper non sblocca mai Confronto/Proiezione: i suoi gate
    // leggono infrannualeScenarioId dal context, non dallo state locale del
    // wizard. periodMonths va scritto per intero (anche 12) — pratica-steps.ts
    // usa il valore letterale per nascondere lo step Proiezione sul bilancio
    // annuale; normalizzarlo a undefined (come fa l'hook rettifiche) rompe quel confronto.
    // L'anno appena importato non ha rettifiche confermate: lo stepper non deve sbloccare il
    // Confronto sulla conferma del bilancio sostituito (l'effetto sulle schede lo riallinea poi
    // dal server). Un budget nato da un altro anno o periodo non e' piu' di questa pratica.
    updatePratica({
      companyId,
      fiscalYear,
      periodMonths,
      infrannualeScenarioId: scenarioData.id,
      rettificheConfirmed: { verifica: false, storico: false },
      ...(precedenteId != null && !riusato ? { budgetScenarioId: null } : {}),
    });
    toast.success(
      riusato ? `Bilancio ricaricato: ${companyName}` : `Importazione completata: ${companyName}`,
    );
    setActiveTab("rettifiche");
  };

  // STEP 1: Import Handler (infra-year PDF/XBRL)
  const handleImport = async (
    requestedMethod: "pdf" | "pdf_ocr" | "xbrl" = importType
  ) => {
    if (!file) {
      toast.error("Seleziona un file da importare");
      return;
    }

    const targetCompanyId = pratica?.companyId;
    if (targetCompanyId == null) {
      toast.error("Completa prima l'anagrafica dell'azienda");
      return;
    }

    setImporting(true);
    setActiveImportMethod(requestedMethod);
    setRifiuto(null);
    // Clear stale rettifiche state from any previous import
    verifica.clear();
    storico.clear();
    setSubTab("storico");
    try {
      let companyId: number;
      let companyName: string;
      let ocrMetadata:
        | {
            ocrEngine?: string;
            ocrVersion?: string | null;
            extractionMethod?: string;
            detailLevel?: string;
            sourceDetailFields?: number;
          }
        | undefined;

      if (requestedMethod === "pdf" || requestedMethod === "pdf_ocr") {
        const importFn = requestedMethod === "pdf_ocr" ? importOCR : importPDF;
        const result = await importFn(
          file,
          fiscalYear,
          undefined,
          targetCompanyId,
          false,
          undefined,
          periodMonths
        );
        companyId = result.company_id;
        companyName = result.company_name;
        if (requestedMethod === "pdf_ocr") {
          ocrMetadata = {
            ocrEngine: result.ocr_engine,
            ocrVersion: result.ocr_version,
            extractionMethod: result.extraction_method,
            detailLevel: result.detail_level,
            sourceDetailFields: result.source_detail_fields,
          };
        }
      } else {
        const result = await importXBRL(
          file,
          targetCompanyId,
          false,
          undefined,
          periodMonths
        );
        companyId = result.company_id;
        companyName = result.company_name;
      }

      await refreshCompanies();
      setSelectedCompanyId(companyId);
      setMissingRefYear(null);

      // Check if reference year exists (may have been imported from dual-column PDF)
      const years = await getCompanyYears(companyId);
      const refYear = fiscalYear - 1;
      if (!years.includes(refYear)) {
        setImportResult({ companyId, companyName, ...ocrMetadata });
        setMissingRefYear(refYear);
        toast.warning(
          `Dati ${fiscalYear} importati. Serve il bilancio storico ${refYear} per procedere.`
        );
        return;
      }

      await createScenarioAndAdvance(companyId, companyName, ocrMetadata);
    } catch (error: unknown) {
      const status = (error as { response?: { status?: number } })?.response?.status;
      let fallback: string;
      if (status === 503) {
        fallback = "Il servizio OCR non è disponibile. Riprova più tardi o usa l'import PDF standard.";
      } else if (status === 504) {
        fallback = "L'OCR ha impiegato troppo tempo. Riprova con un documento più breve.";
      } else if (status === 400 || status === 422) {
        fallback = "Dati non validi. Verificare il file e l'anno fiscale.";
      } else {
        fallback = "Errore durante l'importazione";
      }
      const rifiutato = rifiutoDaErrore(error);
      if (rifiutato) {
        setRifiuto(rifiutato);
        toast.error("Il file non è stato importato: il motivo è indicato sotto.");
      } else {
        toast.error(getErrorMessage(error, fallback));
      }
    } finally {
      setImporting(false);
      setActiveImportMethod(null);
    }
  };

  // STEP 1b: Import reference year (historical full-year balance sheet)
  const handleImportRefYear = async () => {
    if (!refFile || !importResult || !missingRefYear) return;

    setImportingRef(true);
    setUploadingRefPdf(true);
    try {
      await importPDF(
        refFile,
        missingRefYear,
        undefined,                  // no company name (existing company)
        importResult.companyId,     // attach to same company
        false,                      // don't create company
        undefined,                  // sector already set
        undefined                   // no period_months = full 12-month year
      );
      setUploadingRefPdf(false);

      // Verify it worked
      const years = await getCompanyYears(importResult.companyId);
      if (!years.includes(missingRefYear)) {
        toast.error(`Importazione riuscita ma anno ${missingRefYear} non trovato`);
        return;
      }

      setMissingRefYear(null);
      await createScenarioAndAdvance(importResult.companyId, importResult.companyName);
    } catch (error: unknown) {
      const rifiutato = rifiutoDaErrore(error);
      toast.error(getErrorMessage(error, "Errore nell'importazione del bilancio storico"),
        rifiutato?.avvisoOcr ? { description: rifiutato.avvisoOcr } : undefined);
    } finally {
      setImportingRef(false);
      setUploadingRefPdf(false);
    }
  };

  // STEP 1c: Proceed WITHOUT the reference year (pure-annualization mode).
  // The engine falls back to annualizing the partial year (value * 12 / months)
  // when the prior-year balance sheet is unavailable.
  const handleSkipRefYear = async () => {
    if (!importResult) return;
    setImportingRef(true);
    try {
      setMissingRefYear(null);
      await createScenarioAndAdvance(importResult.companyId, importResult.companyName);
    } catch (error: unknown) {
      const msg = error instanceof Error ? error.message : "Errore nella creazione dello scenario";
      toast.error(msg);
    } finally {
      setImportingRef(false);
    }
  };

  // STEP 2: Load Comparison
  const loadComparison = useCallback(async () => {
    if (!importResult || !scenario) return;

    setLoadingComparison(true);
    try {
      const data = await getIntraYearComparison(importResult.companyId, scenario.id);
      setComparison(data);

      // Try to restore saved projections from existing forecast data
      let restored = false;
      try {
        const existingAnalysis = await getScenarioAnalysis(importResult.companyId, scenario.id);
        const forecastIS = existingAnalysis.forecast_years?.[0]?.income_statement;
        const forecastBS = existingAnalysis.forecast_years?.[0]?.balance_sheet;
        if (forecastIS && Object.keys(forecastIS).length > 0) {
          // Restore CE overrides from saved forecast income statement
          const saved: Record<string, string> = {};
          for (const code of EDITABLE_CE_CODES) {
            if (code in forecastIS) {
              saved[code] = Math.round(forecastIS[code]).toString();
            }
          }
          if (Object.keys(saved).length > 0) {
            setOverrides(saved);
            restored = true;
          }

          // Restore BS projection from saved forecast balance sheet
          const projItems = projectedItemsFromForecast(data.balance_items, forecastBS);
          if (projItems) setProjectedBS(buildBalanceItemsWithTotals(projItems));

          setAnalysis(existingAnalysis);
        }
      } catch {
        // No existing forecast — that's fine, use defaults
      }

      if (!restored) {
        // Pre-populate overrides with annualized values (fresh scenario)
        const defaults: Record<string, string> = {};
        for (const item of data.income_items) {
          if (EDITABLE_CE_CODES.includes(item.code)) {
            defaults[item.code] = Math.round(item.annualized_value).toString();
          }
        }
        setOverrides(defaults);
      }
    } catch (error: unknown) {
      const msg = error instanceof Error ? error.message : "Errore nel caricamento confronto";
      toast.error(msg);
    } finally {
      setLoadingComparison(false);
    }
  }, [importResult, scenario]);

  useEffect(() => {
    if (activeTab !== "rettifiche" || !importResult) return;
    if (!verifica.data) verifica.load();
    if (!storico.data && storico.exists) storico.load();
  }, [activeTab, importResult, verifica.data, verifica.load, storico.data, storico.exists, storico.load]);

  // Toast once per failed load attempt (tracked by fiscal year), not every
  // time the user returns to the Rettifiche step for the same missing year.
  const missingYearToastRef = useRef<number | null>(null);
  useEffect(() => {
    if (activeTab !== "rettifiche") return;
    if (!verifica.exists) {
      if (missingYearToastRef.current !== fiscalYear) {
        missingYearToastRef.current = fiscalYear;
        toast.error(
          `Dati per l'anno ${fiscalYear} non trovati. Verificare l'anno fiscale inserito.`
        );
      }
    } else {
      missingYearToastRef.current = null;
    }
  }, [activeTab, verifica.exists, fiscalYear]);

  useEffect(() => {
    // Confronto, Proiezione, Indicatori e Stampa leggono tutti `comparison` —
    // non solo la tab "comparison" stessa. Senza coprire anche le altre tre,
    // un mount (o una riidratazione dopo F5) che atterra direttamente su
    // "projection"/"results"/"stampa" non lo carica mai: quelle tab
    // aspettano per sempre un dato che nessun effect va a prendere.
    const needsComparison =
      activeTab === "comparison" ||
      activeTab === "projection" ||
      activeTab === "results" ||
      activeTab === "stampa";
    if (needsComparison && !comparison && scenario) {
      loadComparison();
    }
  }, [activeTab, comparison, scenario, loadComparison]);

  // STEP 3: Generate Projection

  // Salva le ipotesi, fa girare il motore e rende CIO' CHE IL MOTORE HA
  // PRODOTTO. Nessuna proiezione si calcola qui: rotazioni, quote residue,
  // imposte e plug di cassa vivono solo in `calculations/intra_year_engine.py`.
  // `modoCircolante` sceglie da dove vengono i giorni di crediti, fornitori e
  // rimanenze: 'storico' dall'anno intero precedente (assestato), 'infrannuale'
  // da quelli osservati nel periodo. Sono due pulsanti, non un'opzione nascosta:
  // la differenza vale centinaia di migliaia di euro di cassa proiettata.
  // Importo scritto a mano -> numero >= 0 (formato italiano 10.000,50 o 10000.5); vuoto o non numerico = 0.
  const importoNonNegativo = (testo: string): number => {
    const t = testo.trim();
    const n = parseFloat(t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t);
    return Number.isFinite(n) && n > 0 ? n : 0;
  };

  const calculateProjectedBS = async (modoCircolante: ModoCircolante = MODO_CIRCOLANTE_PREDEFINITO) => {
    if (!comparison || !importResult || !scenario) return;

    // Lo SP proiettato NON si calcola qui: lo produce `IntraYearEngine` e lo si
    // rilegge dal forecast salvato, appena sotto. La tabella si svuota intanto,
    // perche' i numeri di prima non valgono piu' e inventarne altri e' il
    // difetto che questa funzione aveva (#22, #39, #40, #41).
    setProjectedBS(null);
    setProjectionDiagnostics([]);
    setCalculatingBS(true);

    // Save assumptions to backend and generate forecast
    try {
      const refItems = comparison.income_items.reduce(
        (acc, item) => ({ ...acc, [item.code]: item.reference_value }),
        {} as Record<string, number>
      );
      const calcGrowth = (code: string): number => {
        const overrideVal = parseFloat(overrides[code] || "0");
        const refV = refItems[code] || 0;
        if (refV === 0) return 0;
        return ((overrideVal / refV) - 1) * 100;
      };

      // L'aliquota del consuntivo di riferimento, non il 27,9 fisso: e' la
      // proposta del commercialista (2026-09-18), stessa regola del budget.
      const aliquota = (await getAliquotaProposta(importResult.companyId, fiscalYear - 1)).aliquota;
      const result = await bulkUpsertAssumptions(importResult.companyId, scenario.id, {
        assumptions: [{
          forecast_year: fiscalYear,
          revenue_growth_pct: calcGrowth("ce01_ricavi_vendite"),
          other_revenue_growth_pct: calcGrowth("ce04_altri_ricavi"),
          variable_materials_growth_pct: calcGrowth("ce05_materie_prime"),
          fixed_materials_growth_pct: calcGrowth("ce05_materie_prime"),
          variable_services_growth_pct: calcGrowth("ce06_servizi"),
          fixed_services_growth_pct: calcGrowth("ce06_servizi"),
          rent_growth_pct: calcGrowth("ce07_godimento_beni"),
          personnel_growth_pct: calcGrowth("ce08_costi_personale"),
          other_costs_growth_pct: calcGrowth("ce12_oneri_diversi"),
          ...buildCeOverridePayload(overrides),
          working_capital_mode: modoCircolante,
          tax_advances_paid: importoNonNegativo(accontiAnno),
          tax_advances_already_paid: importoNonNegativo(accontiGiaVersati),
          tax_rate: aliquota,
          fixed_materials_percentage: 40,
          fixed_services_percentage: 40,
          depreciation_rate: 20,
          depreciation_rate_intangible: 20,
          investments: 0,
          receivables_short_growth_pct: 0,
          receivables_long_growth_pct: 0,
          payables_short_growth_pct: 0,
          interest_rate_receivables: 0,
          interest_rate_payables: 0,
          financing_amount: 0,
          financing_duration_years: 0,
          financing_interest_rate: 0,
        }],
        auto_generate: true,
      });
      setProjectionDiagnostics(result.diagnostics ?? []);
      // The backend returns success:true even when generation fails
      // (assumptions_service.py:210-217) — check the explicit flag, otherwise
      // the Indicatori tab silently renders an empty "Proiezione" column after
      // a success toast, with the real reason only in the response message.
      if (result?.forecast_generated === false) {
        setAnalysis(null);
        // `saveNotice` (giro di correzione 2, rilievo 6): stesso prefisso
        // fisso del backend tradotto in italiano, non un secondo testo
        // scritto a mano che potrebbe divergere da quello del wizard.
        toast.warning(
          result?.message ? saveNotice(result.message) : "Ipotesi salvate, ma la proiezione non è stata generata"
        );
        return;
      }
      // Si rilegge cio' che il motore ha prodotto: e' la stessa fonte che le tab
      // Indicatori e Stampa rendono, quindi le tre viste non possono piu'
      // mostrare tre bilanci diversi.
      const data = await getScenarioAnalysis(importResult.companyId, scenario.id);
      setAnalysis(data);
      const projItems = projectedItemsFromForecast(
        comparison.balance_items,
        data.forecast_years?.[0]?.balance_sheet,
      );
      setProjectedBS(projItems ? buildBalanceItemsWithTotals(projItems) : null);
      toast.success("Proiezione calcolata e salvata");
    } catch (error: unknown) {
      const msg = error instanceof Error ? error.message : "Errore nel salvataggio proiezione";
      toast.error(msg);
    } finally {
      setCalculatingBS(false);
    }
  };

  // Auto-save projection with 0% growth for 12M infrannuale (no annualization needed)
  const saveProjection12M = async () => {
    if (!comparison || !importResult || !scenario) return;
    setRifiutoAnnuale(null);

    // Pre-fill overrides from comparison partial values (= full year when 12M)
    const defaults: Record<string, string> = {};
    for (const item of comparison.income_items) {
      if (EDITABLE_CE_CODES.includes(item.code)) {
        defaults[item.code] = Math.round(item.partial_value).toString();
      }
    }
    setOverrides(defaults);
    const effectiveOverrides = Object.keys(overrides).length > 0 ? overrides : defaults;

    // Su 12 mesi il parziale E' l'anno intero, ma la proiezione resta quella
    // che il motore persiste: la si rilegge dopo il salvataggio, come sopra.
    setProjectedBS(null);
    setProjectionDiagnostics([]);
    setCalculatingBS(true);

    // Calculate growth rates from imported 12M values vs reference year
    try {
      const refItems = comparison.income_items.reduce(
        (acc, item) => ({ ...acc, [item.code]: item.reference_value }),
        {} as Record<string, number>
      );
      const calcGrowth = (code: string): number => {
        const importedVal = comparison.income_items.find(i => i.code === code)?.partial_value ?? 0;
        const refV = refItems[code] || 0;
        if (refV === 0) return 0;
        return ((importedVal / refV) - 1) * 100;
      };

      // L'aliquota del consuntivo di riferimento, non il 27,9 fisso: e' la
      // proposta del commercialista (2026-09-18), stessa regola del budget.
      const aliquota = (await getAliquotaProposta(importResult.companyId, fiscalYear - 1)).aliquota;
      const result = await bulkUpsertAssumptions(importResult.companyId, scenario.id, {
        assumptions: [{
          forecast_year: fiscalYear,
          revenue_growth_pct: calcGrowth("ce01_ricavi_vendite"),
          other_revenue_growth_pct: calcGrowth("ce04_altri_ricavi"),
          variable_materials_growth_pct: calcGrowth("ce05_materie_prime"),
          fixed_materials_growth_pct: calcGrowth("ce05_materie_prime"),
          variable_services_growth_pct: calcGrowth("ce06_servizi"),
          fixed_services_growth_pct: calcGrowth("ce06_servizi"),
          rent_growth_pct: calcGrowth("ce07_godimento_beni"),
          personnel_growth_pct: calcGrowth("ce08_costi_personale"),
          other_costs_growth_pct: calcGrowth("ce12_oneri_diversi"),
          ...buildCeOverridePayload(effectiveOverrides),
          sp_overrides: Object.fromEntries(
            comparison.balance_items
              .filter((item) => item.code.startsWith("sp"))
              .map((item) => [item.code, item.partial_value])
          ),
          tax_rate: aliquota,
          fixed_materials_percentage: 40,
          fixed_services_percentage: 40,
          depreciation_rate: 20,
          depreciation_rate_intangible: 20,
          investments: 0,
          receivables_short_growth_pct: 0,
          receivables_long_growth_pct: 0,
          payables_short_growth_pct: 0,
          interest_rate_receivables: 0,
          interest_rate_payables: 0,
          financing_amount: 0,
          financing_duration_years: 0,
          financing_interest_rate: 0,
        }],
        auto_generate: true,
      });
      setProjectionDiagnostics(result.diagnostics ?? []);
      // Same silent-failure guard as calculateProjectedBS above.
      if (result?.forecast_generated === false) {
        setAnalysis(null);
        // `saveNotice` (giro di correzione 2, rilievo 6): stesso prefisso
        // fisso del backend tradotto in italiano, non un secondo testo
        // scritto a mano che potrebbe divergere da quello del wizard.
        const motivo = result?.message ? saveNotice(result.message) : "Ipotesi salvate, ma la proiezione non è stata generata";
        setRifiutoAnnuale(motivo);
        toast.warning(motivo);
        return;
      }
      const data = await getScenarioAnalysis(importResult.companyId, scenario.id);
      setAnalysis(data);
      const projItems = projectedItemsFromForecast(
        comparison.balance_items,
        data.forecast_years?.[0]?.balance_sheet,
      );
      setProjectedBS(projItems ? buildBalanceItemsWithTotals(projItems) : null);
    } catch (error: unknown) {
      const msg = error instanceof Error ? error.message : "Errore nel salvataggio proiezione";
      setRifiutoAnnuale(msg);
      toast.error(msg);
    } finally {
      setCalculatingBS(false);
    }
  };

  // STEP 4: Load Analysis
  const loadAnalysis = useCallback(async () => {
    if (!importResult || !scenario) return;

    setLoadingAnalysis(true);
    setAnalysisError(null);
    try {
      const data = await getScenarioAnalysis(importResult.companyId, scenario.id);
      setAnalysis(data);
    } catch (error: unknown) {
      setAnalysisError(error);
      toast.error(forecastLoadErrorMessage(error));
    } finally {
      setLoadingAnalysis(false);
    }
  }, [importResult, scenario]);

  useEffect(() => {
    if ((activeTab === "results" || activeTab === "stampa") && !analysis && scenario) {
      loadAnalysis();
    }
  }, [activeTab, analysis, scenario, loadAnalysis]);

  // 12 mesi: gli Indicatori leggono l'anno che il motore persiste, e senza questo lo
  // generava solo «Vai agli Indicatori» del Confronto. Aperta dallo stepper, la tab lo
  // genera da sola, una volta per scenario (lib/pratica-indicatori-status.ts).
  useEffect(() => {
    const status = praticaIndicatoriStatus({
      loading: loadingAnalysis, error: analysisError, analysis, comparison,
    });
    if (activeTab === "results" && scenario && generaAnnualeAutomatica({
      periodMonths,
      status,
      scenarioId: scenario.id,
      tentatoPer: annualeTentatoPer.current,
      inCorso: calculatingBS,
      datiPronti: comparison !== null && analysis !== null,
    })) {
      annualeTentatoPer.current = scenario.id;
      void saveProjection12M();
    }
    // saveProjection12M non e' memoizzata: il ref sullo scenario impedisce che l'effetto,
    // che riscrive `analysis`, riparta da se'.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, periodMonths, scenario?.id, loadingAnalysis, analysisError, analysis, comparison, calculatingBS]);

  // A load generation is shared by automatic loads and explicit retries. It
  // prevents a stale scenario response from becoming saveable, while the edit
  // version prevents a pre-edit response from replacing newer checkbox input.
  const loadExtraAlerts = useCallback((clearForScenario = false) => {
    const requestId = ++extraAlertsRequest.current;
    const companyId = importResult?.companyId;
    if (!companyId || !scenario || scenario.scenario_type !== "infrannuale") {
      const empty = createEmptyExtraAlerts();
      setExtraAlerts(empty);
      setLoadedExtraAlerts(empty);
      setExtraAlertsLoadedFor(null);
      setExtraAlertsError(null);
      setSavingExtraAlerts(false);
      setLoadingExtraAlerts(false);
      return;
    }

    const editVersion = extraAlertsEditVersion.current;
    if (clearForScenario) {
      // Clear the previous scenario immediately: it must never be displayed
      // or become a save payload while this scenario's GET is still in flight.
      const empty = createEmptyExtraAlerts();
      setExtraAlerts(empty);
      setLoadedExtraAlerts(empty);
      setSavingExtraAlerts(false);
    }
    setExtraAlertsLoadedFor(null);
    setLoadingExtraAlerts(true);
    setExtraAlertsError(null);
    void getExtraAccountingAlerts(companyId, scenario.id)
      .then((response) => {
        if (extraAlertsRequest.current !== requestId) return;
        const normalized = normalizeExtraAlerts(response.alerts);
        setLoadedExtraAlerts(normalized);
        setExtraAlertsLoadedFor(extraAlertsScenarioKey);
        // A user may toggle a checkbox while this GET is outstanding. The
        // response is still the authoritative loaded snapshot, but it must
        // not replace their newer local edit.
        if (extraAlertsEditVersion.current === editVersion) {
          setExtraAlerts(normalized);
        }
      })
      .catch((error: unknown) => {
        if (extraAlertsRequest.current !== requestId) return;
        setExtraAlertsError(getErrorMessage(error));
      })
      .finally(() => {
        if (extraAlertsRequest.current === requestId) setLoadingExtraAlerts(false);
      });
  }, [extraAlertsScenarioKey, importResult?.companyId, scenario]);

  useEffect(() => {
    loadExtraAlerts(true);
  }, [loadExtraAlerts]);

  const extraAlertsDirtyState = extraAlertsDirty(extraAlerts, loadedExtraAlerts);
  const extraAlertsLoaded = extraAlertsScenarioKey !== null && extraAlertsLoadedFor === extraAlertsScenarioKey;
  const extraAlertsSaveEnabled = canSaveExtraAlerts({
    dirty: extraAlertsDirtyState,
    loaded: extraAlertsLoaded,
    loading: loadingExtraAlerts,
    saving: savingExtraAlerts,
  });
  const saveExtraAlerts = useCallback(async () => {
    const companyId = importResult?.companyId;
    if (
      !companyId || !scenario || scenario.scenario_type !== "infrannuale" ||
      !extraAlertsLoaded || loadingExtraAlerts || savingExtraAlerts
    ) return;

    const requestId = extraAlertsRequest.current;
    const editVersion = extraAlertsEditVersion.current;
    setSavingExtraAlerts(true);
    setExtraAlertsError(null);
    try {
      const response = await putExtraAccountingAlerts(
        companyId,
        scenario.id,
        serializeExtraAlerts(extraAlerts),
      );
      if (extraAlertsRequest.current !== requestId) return;
      const normalized = normalizeExtraAlerts(response.alerts);
      setLoadedExtraAlerts(normalized);
      // PUT can finish after a new toggle; retain that local value and leave
      // it dirty against the just-saved server snapshot for a subsequent save.
      if (extraAlertsEditVersion.current === editVersion) {
        setExtraAlerts(normalized);
      }
      toast.success("Segnali extracontabili salvati");
    } catch (error: unknown) {
      if (extraAlertsRequest.current !== requestId) return;
      const message = getErrorMessage(error);
      setExtraAlertsError(message);
      toast.error(`Salvataggio segnali non riuscito: ${message}`);
    } finally {
      if (extraAlertsRequest.current === requestId) setSavingExtraAlerts(false);
    }
  }, [
    extraAlerts,
    extraAlertsLoaded,
    importResult?.companyId,
    loadingExtraAlerts,
    savingExtraAlerts,
    scenario,
  ]);

  const goFromComparison = useCallback(async () => {
    if (periodMonths === 12) {
      await saveProjection12M();
      setActiveTab("results");
    } else {
      setActiveTab("projection");
    }
  }, [periodMonths, saveProjection12M, setActiveTab]);

  // Unica registrazione per tutte le tab: `null` lascia il fallback di
  // navigazione alla barra (Import, Indicatori) o l'azione al componente
  // figlio (Stampa → StampaContent).
  const primary = useMemo<{
    label: string | null;
    onClick: () => void | Promise<void>;
    disabled: boolean;
    reason: string | null;
  }>(() => {
    switch (activeTab) {
      case "rettifiche":
        // Già confermate: l'azione diventa navigazione, altrimenti il primario
        // resterebbe disabilitato per sempre (vedi la nota in fondo al passo).
        if (allRettificheConfirmed) {
          return {
            label: "Vai al Confronto",
            onClick: () => setActiveTab("comparison"),
            disabled: false,
            reason: null,
          };
        }
        return {
          label: "Conferma e vai al Confronto",
          onClick: handleConfirmRettifiche,
          disabled: rettificheDisabled,
          reason: !verifica.exists
            ? "Bilancio di verifica non caricato"
            : verifica.saving || storico.saving
            ? "Salvataggio in corso"
            : verifica.loading || storico.loading
            ? "Caricamento in corso"
            : null,
        };
      case "comparison":
        return {
          label: periodMonths === 12 ? "Vai agli Indicatori" : "Vai alla Proiezione",
          onClick: goFromComparison,
          disabled: !comparison,
          reason: !comparison ? "Confronto non ancora caricato" : null,
        };
      case "projection":
        // Un solo primario che calcola E avanza: se la proiezione non è
        // ancora stata calcolata la calcola, poi passa agli Indicatori. Il
        // bottone secondario "Calcola Proiezione SP" nell'header della card
        // resta per il ricalcolo manuale dopo una modifica agli override.
        return {
          label: "Calcola e vai agli Indicatori",
          onClick: async () => {
            if (!projectedBS) await calculateProjectedBS(modoCircolante);
            setActiveTab("results");
          },
          disabled: !comparison,
          reason: !comparison ? "Confronto non ancora caricato" : null,
        };
      case "results":
        // A 12 mesi non esiste uno step Proiezione (vedi buildPraticaSteps):
        // lì projectedBS non è un prerequisito per passare alla Stampa.
        return {
          label: "Vai alla Stampa",
          onClick: () => setActiveTab("stampa"),
          disabled: !projectedBS && periodMonths !== 12,
          reason: !projectedBS && periodMonths !== 12 ? "Proiezione non calcolata" : null,
        };
      default:
        return { label: null, onClick: () => {}, disabled: false, reason: null };
    }
  }, [
    activeTab,
    setActiveTab,
    handleConfirmRettifiche,
    rettificheDisabled,
    allRettificheConfirmed,
    verifica.exists,
    verifica.saving,
    verifica.loading,
    storico.saving,
    storico.loading,
    periodMonths,
    comparison,
    projectedBS,
    goFromComparison,
    calculateProjectedBS,
    modoCircolante,
  ]);

  // Difesa in profondità: i rami `activeTab === …` qui sotto non consultano i
  // gate del percorso. Vedi blockedStep() in lib/pratica-steps.ts per cosa
  // questo controllo copre e cosa deliberatamente non copre.
  const blocked = useMemo(() => blockedStep(pratica, activeTab), [pratica, activeTab]);

  usePrimaryAction(primary);

  // Nessuna pratica attiva: qui non c'è nulla da fare, e finora non lo diceva
  // nessuno. Il percorso rendeva comunque il primo step — la card «Anagrafica
  // azienda» con tre campi vuoti — ma il bottone che la conclude vive in
  // `usePraticaPrimaryAction`, che fuori da una pratica non ne propone alcuno:
  // si compilava un form non inviabile, con l'unica via d'uscita nella barra di
  // navigazione in alto (#32). Si rimanda alla home, che è il posto in cui una
  // pratica si sceglie o si crea.
  //
  // Dopo ogni hook, mai prima: un ritorno anticipato più in alto salterebbe gli
  // hook sottostanti e cambierebbe il loro ordine fra un render e l'altro.
  if (senzaPraticaAttiva(pratica, praticaLoaded)) {
    return (
      <div className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-16">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <AlertTriangle className="h-5 w-5" /> Nessuna pratica attiva
            </CardTitle>
            <CardDescription>
              Il percorso lavora sempre dentro una pratica. Torna alla home e
              scegline una da riprendere, oppure aprine una nuova su un&apos;azienda.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={() => router.push("/")}>
              Vai alle aziende <ArrowRight className="h-4 w-4 ml-2" />
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  return (
    <>
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">

        {rehydrationFailure?.kind === "not_found" && (
          <Alert variant="destructive" className="mb-6">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Pratica da riaprire</AlertTitle>
            <AlertDescription>
              Il progresso di questa pratica non è stato ritrovato dopo l&apos;aggiornamento
              della pagina. Riparti dall&apos;importazione oppure riapri la pratica dalla
              home.
            </AlertDescription>
          </Alert>
        )}

        {rehydrationFailure?.kind === "transient" && (
          <ForecastLoadError
            error={rehydrationFailure.error}
            onRetry={() => void rehydratePratica()}
            className="mb-6"
          />
        )}

        {blocked && (
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <AlertTriangle className="h-5 w-5" /> Passaggio non ancora raggiungibile
              </CardTitle>
              <CardDescription>
                {blocked.reason ?? "Completa prima i passaggi precedenti."}
              </CardDescription>
            </CardHeader>
            {blocked.back && (
              <CardContent>
                <Button
                  onClick={() => {
                    if (blocked.back) setActiveTab(blocked.back.id);
                  }}
                >
                  Torna a {blocked.back.label}
                </Button>
              </CardContent>
            )}
          </Card>
        )}

        {!blocked && (<>

        {/* STEP 0: ANAGRAFICHE */}
        {activeTab === "anagrafiche" && (
          <AnagraficheStep
            onReady={(companyId) => {
              updatePratica({ companyId });
              setActiveTab("import");
            }}
          />
        )}

        {/* STEP 1: IMPORT */}
        {activeTab === "import" && <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Importa Bilancio Infrannuale</CardTitle>
              <CardDescription>
                Carica il bilancio parziale (es. situazione al 30/09/2025)
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-6">
              {/* Import Type */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <Label>Tipo di file</Label>
                  <Select
                    value={importType}
                    onValueChange={(v) => setImportType(v as "pdf" | "xbrl")}
                  >
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="pdf">PDF</SelectItem>
                      <SelectItem value="xbrl">XBRL</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div>
                  <Label>File</Label>
                  <Input
                    key={`main-file-${fileResetKey}`}
                    type="file"
                    accept={importType === "xbrl" ? ".xbrl,.XBRL,.xml,.XML" : ".pdf,.PDF"}
                    onChange={(e) => {
                      setFile(e.target.files?.[0] || null);
                      setRifiuto(null);
                    }}
                  />
                </div>
              </div>

              {/* Period */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <Label>Anno fiscale</Label>
                  <Input
                    type="number"
                    value={fiscalYear}
                    onChange={(e) => setFiscalYear(parseInt(e.target.value) || 2025)}
                    min={2000}
                    max={2100}
                  />
                </div>
                <div>
                  <Label>Periodo (mesi coperti)</Label>
                  <Select
                    value={periodMonths.toString()}
                    onValueChange={(v) => setPeriodMonths(parseInt(v))}
                  >
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {Object.entries(MONTH_LABELS).map(([value, label]) => (
                        <SelectItem key={value} value={value}>
                          {label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="rounded-lg border bg-muted/30 px-4 py-3">
                <p className="text-sm text-muted-foreground">Azienda della pratica</p>
                <p className="font-medium">
                  {companies.find((company) => company.id === pratica?.companyId)?.name ??
                    (pratica?.companyId != null ? `Azienda #${pratica.companyId}` : "Completa prima l'anagrafica")}
                </p>
              </div>

              {importResult && missingRefYear ? (
                <div className="space-y-4">
                  <div className="p-4 rounded-lg bg-green-50 dark:bg-green-950/20 border border-green-200 dark:border-green-800">
                    <div className="flex items-center gap-2">
                      <Check className="h-5 w-5 text-green-600 dark:text-green-400" />
                      <p className="font-medium text-green-800 dark:text-green-300">
                        Dati infrannuali {fiscalYear} importati per {importResult.companyName}
                      </p>
                    </div>
                    {importResult.ocrEngine && (
                      <p className="mt-2 text-sm text-green-700 dark:text-green-400">
                        OCR {importResult.ocrEngine}
                        {importResult.ocrVersion ? ` ${importResult.ocrVersion}` : ""}
                        {importResult.extractionMethod ? ` · ${importResult.extractionMethod}` : ""}
                        {importResult.detailLevel ? ` · dettaglio ${importResult.detailLevel}` : ""}
                        {typeof importResult.sourceDetailFields === "number"
                          ? ` (${importResult.sourceDetailFields} campi dalla fonte)`
                          : ""}
                      </p>
                    )}
                  </div>
                  <div className="p-4 rounded-lg bg-yellow-50 dark:bg-yellow-950/20 border border-yellow-200 dark:border-yellow-800">
                    <div className="flex items-center gap-2">
                      <Upload className="h-5 w-5 text-yellow-600 dark:text-yellow-400" />
                      <p className="font-medium text-yellow-800 dark:text-yellow-300">
                        Serve il bilancio storico {missingRefYear}
                      </p>
                    </div>
                    <p className="text-sm text-yellow-700 dark:text-yellow-400 mt-2">
                      Il PDF infrannuale non conteneva i dati dell&apos;anno precedente.
                      Carica il bilancio completo {missingRefYear} per un confronto storico
                      completo, oppure prosegui senza: la proiezione verrà calcolata per
                      pura annualizzazione del periodo (valore × 12 / mesi).
                    </p>
                    <div className="flex items-center gap-3 mt-4">
                      <Input
                        key={`ref-file-${fileResetKey}`}
                        type="file"
                        accept=".pdf"
                        className="flex-1"
                        onChange={(e) => setRefFile(e.target.files?.[0] || null)}
                      />
                      <Button
                        onClick={handleImportRefYear}
                        disabled={importingRef || !refFile}
                      >
                        {importingRef ? (
                          <>
                            <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                            Importazione...
                          </>
                        ) : (
                          <>
                            <Upload className="h-4 w-4 mr-2" />
                            Importa {missingRefYear}
                          </>
                        )}
                      </Button>
                    </div>
                    {uploadingRefPdf && (
                      <div className="mt-3">
                        <ImportProgressBar />
                      </div>
                    )}
                    <div className="mt-3">
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-yellow-800 dark:text-yellow-300"
                        onClick={handleSkipRefYear}
                        disabled={importingRef}
                      >
                        <ArrowRight className="h-4 w-4 mr-2" />
                        Prosegui senza l&apos;anno precedente (solo annualizzazione)
                      </Button>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                {/*
                  Il caricamento resta SEMPRE disponibile: riaprendo una pratica la
                  riidratazione ripristina `importResult`, e finché il banner verde era
                  un ramo alternativo al pulsante non c'era modo di ricaricare il bilancio.
                  Il banner compare solo quando il riquadro «Bilancio già importato» non
                  dice già la stessa cosa.
                */}
                {importResult && scenario && !(pratica?.fiscalYear != null && pratica.infrannualeScenarioId != null) && (
                  <div className="p-4 rounded-lg bg-green-50 dark:bg-green-950/20 border border-green-200 dark:border-green-800">
                    <div className="flex items-center gap-2">
                      <Check className="h-5 w-5 text-green-600 dark:text-green-400" />
                      <p className="font-medium text-green-800 dark:text-green-300">
                        Importazione completata: {importResult.companyName}
                      </p>
                    </div>
                    {importResult.ocrEngine && (
                      <p className="mt-2 text-sm text-green-700 dark:text-green-400">
                        OCR {importResult.ocrEngine}
                        {importResult.ocrVersion ? ` ${importResult.ocrVersion}` : ""}
                        {importResult.extractionMethod ? ` · ${importResult.extractionMethod}` : ""}
                        {importResult.detailLevel ? ` · dettaglio ${importResult.detailLevel}` : ""}
                        {typeof importResult.sourceDetailFields === "number"
                          ? ` (${importResult.sourceDetailFields} campi dalla fonte)`
                          : ""}
                      </p>
                    )}
                  </div>
                )}
                {pratica?.fiscalYear != null && pratica.infrannualeScenarioId != null && !importing && (
                  <Alert>
                    <RotateCcw className="h-4 w-4" />
                    <AlertTitle>
                      Bilancio già importato: {pratica.fiscalYear}
                      {pratica.periodMonths != null && pratica.periodMonths < 12
                        ? `, ${pratica.periodMonths} mesi`
                        : ""}
                    </AlertTitle>
                    <AlertDescription className="space-y-1">
                      <p>
                        Caricando un altro file lo sostituisci in questa pratica: le rettifiche fatte
                        su quell&apos;anno si perdono e vanno riconfermate.
                      </p>
                      <p>
                        L&apos;anno precedente letto dalla seconda colonna sostituisce quello già
                        salvato se la nuova lettura quadra, oppure se quello di prima non quadrava e
                        non aveva rettifiche; altrimenti resta quello di prima.
                      </p>
                    </AlertDescription>
                  </Alert>
                )}
                {rifiuto && !importing && (
                  <Alert variant="destructive">
                    <AlertTriangle className="h-4 w-4" />
                    <AlertTitle>Il file non è stato importato</AlertTitle>
                    <AlertDescription className="space-y-2">
                      <p>{rifiuto.motivo}</p>
                      {rifiuto.suggerimento && (
                        <p>
                          <span className="font-medium">Che cosa caricare: </span>
                          {rifiuto.suggerimento}
                        </p>
                      )}
                      {rifiuto.avvisoOcr && <p>{rifiuto.avvisoOcr}</p>}
                    </AlertDescription>
                  </Alert>
                )}
                {activeImportMethod === "pdf" && <ImportProgressBar />}
                <div className="flex flex-wrap justify-end gap-3">
                  {importType === "pdf" ? (
                    /* Il pulsante ImportOCR (MinerU) non si rende: l'endpoint
                       /import/pdf-ocr non e' pronto e MinerU non e' distribuito sul
                       VPS (profilo compose, mai in produzione). Il percorso resta
                       vivo lato client - importOCR e handleImport("pdf_ocr") non
                       sono stati rimossi - cosi' riesporlo e' rimettere il pulsante,
                       non riscrivere il ramo. */
                    <Button
                      onClick={() => handleImport("pdf")}
                      disabled={importing || !file}
                    >
                      {activeImportMethod === "pdf" ? (
                        <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                      ) : (
                        <Upload className="h-4 w-4 mr-2" />
                      )}
                      {activeImportMethod === "pdf"
                        ? "Importazione..."
                        : pratica?.infrannualeScenarioId != null
                          ? "Ricarica e Continua"
                          : "Importa e Continua"}
                    </Button>
                  ) : (
                    <Button
                      onClick={() => handleImport("xbrl")}
                      disabled={importing || !file}
                    >
                      {activeImportMethod === "xbrl" ? (
                        <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                      ) : (
                        <Upload className="h-4 w-4 mr-2" />
                      )}
                      {activeImportMethod === "xbrl"
                        ? "Importazione XBRL..."
                        : pratica?.infrannualeScenarioId != null
                          ? "Ricarica XBRL e Continua"
                          : "Importa XBRL e Continua"}
                    </Button>
                  )}
                </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>}

        {/* STEP 1b: RETTIFICHE */}
        {activeTab === "rettifiche" && <>
        {/*
          Le due schede sono due lavori DISTINTI e servono ENTRAMBE per
          proseguire (`rettificheOk` e' un AND sui due campi): chi ne conferma
          una sola resta bloccato senza vedere perche'. La riga sta SOPRA le
          tab di proposito — il motivo del blocco dev'essere leggibile senza
          arrivare in fondo alla pagina.
        */}
        <div
          className={cn(
            "rounded-lg border p-3 text-sm",
            allRettificheConfirmed
              ? "border-green-500/40 bg-green-50 text-green-800 dark:bg-green-950/20 dark:text-green-300"
              : "border-yellow-500/40 bg-yellow-50 text-yellow-800 dark:bg-yellow-950/20 dark:text-yellow-300",
          )}
        >
          {rigaStato.kind === "confermate" ? (
            <span className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              {rigaStato.schedeEsistenti === 1
                ? "Scheda confermata."
                : "Tutte le schede sono confermate."}
            </span>
          ) : rigaStato.kind === "nessuna-scheda" ? (
            // Nessuna scheda caricata: il percorso è bloccato, ma non da una
            // conferma mancante. Un «restano 0 schede da confermare» qui
            // sarebbe un conteggio giusto sotto una spiegazione falsa.
            <span className="flex items-center gap-2">
              <CircleDashed className="h-4 w-4 shrink-0" />
              Nessun bilancio da rettificare: controlla anno fiscale e mesi coperti
              nella scheda Importazione.
            </span>
          ) : rigaStato.kind === "verifica-mancante" ? (
            // Lo storico c'è (magari già confermato) ma il bilancio di verifica
            // no: il percorso è bloccato da una scheda che manca, non da una
            // conferma. Nominare la scheda è l'unico modo di far capire che si
            // sistema nell'Importazione, non qui.
            <span className="flex items-center gap-2">
              <CircleDashed className="h-4 w-4 shrink-0" />
              Bilancio di verifica {periodMonths < 12 ? `${periodMonths}M ` : ""}
              {fiscalYear} non trovato: controlla anno fiscale e mesi coperti nella
              scheda Importazione.
            </span>
          ) : (
            <span className="flex items-center gap-2">
              <CircleDashed className="h-4 w-4 shrink-0" />
              {rigaStato.daConfermare === 1
                ? "Resta 1 scheda da confermare"
                : `Restano ${rigaStato.daConfermare} schede da confermare`}
              {/* «entrambe» solo quando le schede sono davvero due: un import
                  senza anno di raffronto ne ha una sola. */}
              {rigaStato.schedeEsistenti === 2
                ? ": servono entrambe per proseguire."
                : " per proseguire."}
            </span>
          )}
        </div>

        {/* La ricarica sta nella scheda Import; da qui ci si arriva senza cercarla nello stepper. */}
        <div className="flex justify-end">
          <Button variant="outline" size="sm" onClick={() => setActiveTab("import")}>
            <Upload className="h-4 w-4 mr-2" />
            Ricarica il bilancio
          </Button>
        </div>

        <Tabs value={subTab} onValueChange={(v) => setSubTab(v as "storico" | "verifica")} className="space-y-4">
          <TabsList>
            {/*
              Lo stato viene dagli stessi `verifica.confirmed`/`storico.confirmed`
              che alimentano `rettificheDaConfermare` e l'effetto che scrive
              `pratica.rettificheConfirmed`: un indicatore calcolato per conto
              proprio direbbe il falso sull'import senza anno di raffronto,
              dove `rettificheConfirmed.storico` vale `true` benche' la scheda
              non esista. Qui la scheda inesistente e' disabilitata e non
              mostra alcuno stato — non e' «da confermare», non c'e'.
            */}
            <TabsTrigger value="storico" disabled={!storico.exists} className="gap-2">
              {storico.exists &&
                (storico.confirmed ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-green-600 dark:text-green-400" />
                ) : (
                  <CircleDashed className="h-3.5 w-3.5 text-yellow-600 dark:text-yellow-400" />
                ))}
              Rettifiche Storico {fiscalYear - 1}
              {storico.exists && (
                <span className="text-xs font-normal text-muted-foreground">
                  {storico.confirmed ? "confermata" : "da confermare"}
                </span>
              )}
            </TabsTrigger>
            {/*
              Il badge passa da `badgeScheda`, che tace finché il server non ha
              risposto e su una scheda che risponde 404: `exists` parte da
              `true` e il reset di identità lo rialza, quindi da solo diceva
              «da confermare» su un lavoro che non si può fare. Vedi #43.
            */}
            <TabsTrigger value="verifica" className="gap-2">
              {badgeScheda(statoVerifica) === "confermata" ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-green-600 dark:text-green-400" />
              ) : badgeScheda(statoVerifica) === "da confermare" ? (
                <CircleDashed className="h-3.5 w-3.5 text-yellow-600 dark:text-yellow-400" />
              ) : null}
              Rettifiche Bil. di verifica {periodMonths < 12 ? `${periodMonths}M ` : ""}{fiscalYear}
              {badgeScheda(statoVerifica) && (
                <span className="text-xs font-normal text-muted-foreground">
                  {badgeScheda(statoVerifica)}
                </span>
              )}
            </TabsTrigger>
          </TabsList>

          <TabsContent value="storico">
            {storico.exists ? (
              <RettificheTab
                adjustableData={storico.data}
                referenceYearData={null}
                referenceYear={fiscalYear - 2}
                periodMonths={12}
                fiscalYear={fiscalYear - 1}
                corrections={storico.corrections}
                setCorrections={storico.setCorrections}
                loading={storico.loading}
                saving={storico.saving}
                adjustmentsApplied={storico.applied}
                onSave={storico.save}
                onReset={storico.reset}
                onNext={() => setSubTab("verifica")}
              />
            ) : (
              <Card>
                <CardContent className="py-12 text-center text-muted-foreground">
                  Nessun bilancio storico caricato per il {fiscalYear - 1}. La proiezione
                  gira in annualizzazione pura sui dati del periodo.
                </CardContent>
              </Card>
            )}
          </TabsContent>

          <TabsContent value="verifica">
            {verifica.exists ? (
              <RettificheTab
                adjustableData={verifica.data}
                referenceYearData={referenceYearData}
                referenceYear={fiscalYear - 1}
                periodMonths={periodMonths}
                fiscalYear={fiscalYear}
                corrections={verifica.corrections}
                setCorrections={verifica.setCorrections}
                loading={verifica.loading}
                saving={verifica.saving}
                adjustmentsApplied={verifica.applied}
                onSave={verifica.save}
                onReset={verifica.reset}
                onNext={handleConfirmRettifiche}
              />
            ) : (
              <Card>
                <CardContent className="py-12 text-center text-muted-foreground">
                  Dati per il bilancio di verifica {periodMonths < 12 ? `${periodMonths}M ` : ""}
                  {fiscalYear} non trovati. Verificare l&apos;anno fiscale e il periodo (mesi
                  coperti) inseriti nella scheda Importazione.
                </CardContent>
              </Card>
            )}
          </TabsContent>
        </Tabs>

        <div className="mt-6 rounded-lg border border-border bg-card p-4">
          <p className="text-sm text-muted-foreground">
            {allRettificheConfirmed
              ? "Rettifiche confermate. Puoi proseguire con il confronto."
              : "Conferma le rettifiche per sbloccare gli step successivi. Se il bilancio non quadra puoi confermare lo stesso: l'avviso resta."}
          </p>
        </div>
        </>}

        {/* STEP 2: COMPARISON */}
        {activeTab === "comparison" && <div className="space-y-6">
          {loadingComparison ? (
            <Card>
              <CardContent className="py-12 text-center">
                <Loader2 className="h-8 w-8 mx-auto animate-spin text-muted-foreground" />
                <p className="mt-2 text-muted-foreground">Caricamento confronto...</p>
              </CardContent>
            </Card>
          ) : comparison ? (
            <>
              {!comparison.has_reference && (
                <div className="p-4 rounded-lg bg-blue-50 dark:bg-blue-950/20 border border-blue-200 dark:border-blue-800">
                  <p className="text-sm text-blue-800 dark:text-blue-300">
                    <strong>Modalità annualizzazione pura:</strong> nessun bilancio
                    storico {comparison.reference_year} disponibile. La proiezione 12 mesi
                    è ottenuta annualizzando il periodo (valore × 12 / {comparison.period_months})
                    e le colonne di confronto con l&apos;anno precedente non sono disponibili.
                  </p>
                </div>
              )}
              {/*
                Otto card su due righe da quattro, e TRE termini di paragone
                diversi — per questo la regola sta in `lib/pratica-highlights.ts`
                con la sua suite, e non qui dentro:

                  ricavi ed EBITDA (flusso)  → la frazione d'anno trascorsa
                  i tre costi      (flusso)  → il ritmo dei RICAVI
                  i tre rapporti             → lo stesso rapporto sullo storico

                Un margine non matura pro-quota, e mostrarlo al 75% dopo nove
                mesi direbbe il falso. E un costo giudicato sul calendario
                sbaglia in due modi opposti: verde mentre corre su un'azienda
                che cresce, verde mentre tutto crolla se si inverte il segno.
              */}
              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                {buildConfrontoHighlights(comparison, incomeItemsWithEbitda).map((h) =>
                  h.kind === "flusso" ? (
                    <Card key={h.code}>
                      <CardContent className="pt-4">
                        <p className="text-xs text-muted-foreground truncate">{h.label}</p>
                        <p className="text-lg font-bold">{formatEuro(h.value)}</p>
                        {h.better !== null ? (
                          <div className="mt-1">
                            <div className="flex items-center gap-1">
                              {/*
                                La freccia segue il VALORE (sopra o sotto il
                                proprio termine di paragone), il colore segue il
                                GIUDIZIO. Su un costo che cresce meno dei ricavi
                                la freccia è giù ed è VERDE: legarli fra loro
                                rimetterebbe il verde sul costo che corre.
                              */}
                              {h.pctOfReference > h.benchmarkPct ? (
                                <TrendingUp
                                  className={`h-3 w-3 ${
                                    h.better
                                      ? "text-green-600 dark:text-green-400"
                                      : "text-red-600 dark:text-red-400"
                                  }`}
                                />
                              ) : (
                                <TrendingDown
                                  className={`h-3 w-3 ${
                                    h.better
                                      ? "text-green-600 dark:text-green-400"
                                      : "text-red-600 dark:text-red-400"
                                  }`}
                                />
                              )}
                              <span
                                className={`text-xs ${
                                  h.better
                                    ? "text-green-600 dark:text-green-400"
                                    : "text-red-600 dark:text-red-400"
                                }`}
                              >
                                {formatPct(h.pctOfReference)} vs storico
                              </span>
                            </div>
                            {/*
                              Contro CHE COSA è il verdetto, scritto: senza,
                              una card di costo verde al 30% accanto a una card
                              di ricavo rossa al 70% sembra un errore.
                            */}
                            <p className="text-[11px] text-muted-foreground truncate">
                              {h.benchmarkLabel === "ricavi"
                                ? `ricavi ${formatPct(h.benchmarkPct)}`
                                : `atteso ${formatPct(h.benchmarkPct)}`}
                            </p>
                          </div>
                        ) : (
                          <p className="text-xs text-muted-foreground mt-1">
                            annualizzato: {formatEuro(h.annualized)}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  ) : (
                    <Card key={h.key}>
                      <CardContent className="pt-4">
                        <p className="text-xs text-muted-foreground truncate">{h.label}</p>
                        <p className="text-lg font-bold">
                          {h.value === null ? "n.d." : formatPct(h.value)}
                        </p>
                        {h.improved !== null && h.deltaPp !== null ? (
                          <div className="flex items-center gap-1 mt-1">
                            {/*
                              La freccia segue il VALORE, il colore segue il
                              GIUDIZIO: sui costi un'incidenza che scende e' una
                              freccia giu' verde. Legarli fra loro renderebbe
                              verde un costo che cresce.
                            */}
                            {h.deltaPp > 0 ? (
                              <TrendingUp
                                className={`h-3 w-3 ${
                                  h.improved
                                    ? "text-green-600 dark:text-green-400"
                                    : "text-red-600 dark:text-red-400"
                                }`}
                              />
                            ) : (
                              <TrendingDown
                                className={`h-3 w-3 ${
                                  h.improved
                                    ? "text-green-600 dark:text-green-400"
                                    : "text-red-600 dark:text-red-400"
                                }`}
                              />
                            )}
                            <span
                              className={`text-xs ${
                                h.improved
                                  ? "text-green-600 dark:text-green-400"
                                  : "text-red-600 dark:text-red-400"
                              }`}
                            >
                              {h.deltaPp > 0 ? "+" : ""}
                              {h.deltaPp.toFixed(1)} p.p. vs storico
                            </span>
                          </div>
                        ) : (
                          <p className="text-xs text-muted-foreground mt-1">
                            {/*
                              Tre casi distinti, e nessuno dei tre è una
                              tendenza: rapporto invariato (scarto esattamente
                              nullo), nessun anno di riferimento, denominatore
                              a zero. Il primo si dice, non si tace.
                            */}
                            {h.deltaPp === 0
                              ? "invariato vs storico"
                              : h.reference === null
                                ? "nessun anno di riferimento"
                                : "rapporto non calcolabile"}
                          </p>
                        )}
                      </CardContent>
                    </Card>
                  ),
                )}
              </div>

              {/* P&L Comparison Table */}
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">
                    {comparison.has_reference
                      ? `Conto Economico - Confronto ${comparison.period_months}M ${comparison.partial_year} vs 12M ${comparison.reference_year}`
                      : `Conto Economico - ${comparison.period_months}M ${comparison.partial_year} → annualizzato 12M`}
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <ComparisonTable
                    items={incomeItemsWithEbitda}
                    periodMonths={comparison.period_months}
                    referenceYear={comparison.reference_year}
                    partialYear={comparison.partial_year}
                    priorYear={comparison.prior_year}
                    showAnnualized={periodMonths !== 12}
                    showRevenuePct
                  />
                </CardContent>
              </Card>

              {/* BS Comparison Table */}
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">
                    Stato Patrimoniale - Confronto
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <ComparisonTable
                    items={buildBalanceItemsWithTotals(comparison.balance_items)}
                    periodMonths={comparison.period_months}
                    referenceYear={comparison.reference_year}
                    partialYear={comparison.partial_year}
                    priorYear={comparison.prior_year}
                    showAnnualized={false}
                  />
                </CardContent>
              </Card>
            </>
          ) : null}
        </div>}

        {/* STEP 3: PROJECTION */}
        {activeTab === "projection" && <div className="space-y-6">
          {loadingComparison ? (
          <Card>
            <CardContent className="py-12 text-center">
              <Loader2 className="h-8 w-8 mx-auto animate-spin text-muted-foreground" />
              <p className="mt-2 text-muted-foreground">Caricamento confronto...</p>
            </CardContent>
          </Card>
          ) : comparison ? (
          <>
          {/* P&L Projection */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">
                Conto Economico - Proiezione {fiscalYear}
              </CardTitle>
              <CardDescription>
                I valori Proiezione sono modificabili. Pre-compilati con
                annualizzazione ({periodMonths}M → 12M).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <ProjectionTable
                items={incomeItemsWithEbitda}
                periodMonths={comparison.period_months}
                referenceYear={comparison.reference_year}
                partialYear={comparison.partial_year}
                showRevenuePct
                overrides={overrides}
                derivati={ceDerivatiDaForecast(
                  analysis?.forecast_years?.[0]?.income_statement as Record<string, number> | undefined,
                )}
                spiegazioni={spiegazioneRimanenze({
                  balanceItems: comparison.balance_items,
                  forecastBS: analysis?.forecast_years?.[0]?.balance_sheet as Record<string, number> | undefined,
                  forecastIncome: analysis?.forecast_years?.[0]?.income_statement as Record<string, number> | undefined,
                  diagnostics: projectionDiagnostics,
                  hasReference: comparison.has_reference,
                  referenceYear: comparison.reference_year,
                  partialYear: comparison.partial_year,
                })}
                onOverrideChange={(code, value) => {
                  setOverrides((prev) => ({ ...prev, [code]: value }));
                  setProjectedBS(null); // Recalculate needed
                  setProjectionDiagnostics([]);
                }}
              />
            </CardContent>
          </Card>

          {/* BS Projection */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
              <div>
                <CardTitle className="text-base">
                  Stato Patrimoniale - Proiezione {fiscalYear}
                </CardTitle>
                <CardDescription>
                  {spiegazioneModoCircolante(modoCircolante)} Liquidità come differenza.
                </CardDescription>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  value={modoCircolante}
                  onValueChange={(v) => { if (isModoCircolante(v)) setModoCircolante(v); }}
                  disabled={calculatingBS}
                >
                  <SelectTrigger className="h-9 w-[220px] text-sm">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {MODI_CIRCOLANTE.map((modo) => (
                      <SelectItem key={modo} value={modo}>
                        {etichettaModoCircolante(modo)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Button
                  variant="default"
                  size="sm"
                  onClick={() => calculateProjectedBS(modoCircolante)}
                  disabled={calculatingBS}
                >
                  {calculatingBS ? (
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  ) : (
                    <BarChart3 className="h-4 w-4 mr-2" />
                  )}
                  {calculatingBS ? "Calcolo in corso…" : "Calcola Proiezione SP"}
                </Button>
              </div>
            </CardHeader>
            <CardContent>
              <div className="mb-4 grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label htmlFor="acconti-anno">Acconti dell&apos;anno €</Label>
                  <Input
                    id="acconti-anno"
                    inputMode="decimal"
                    placeholder="100% dell'imposta dell'anno di riferimento"
                    value={accontiAnno}
                    onChange={(e) => setAccontiAnno(e.target.value)}
                    disabled={calculatingBS}
                  />
                </div>
                <div className="space-y-1">
                  <Label htmlFor="acconti-gia-versati">Acconti già versati nell&apos;anno €</Label>
                  <Input
                    id="acconti-gia-versati"
                    inputMode="decimal"
                    placeholder="0"
                    value={accontiGiaVersati}
                    onChange={(e) => setAccontiGiaVersati(e.target.value)}
                    disabled={calculatingBS}
                  />
                  <p className="text-xs text-muted-foreground">
                    Acconti d&apos;imposta dell&apos;anno già pagati nel periodo, compresi nei crediti tributari:
                    riducono gli acconti ancora da versare.
                  </p>
                </div>
              </div>
              {calculatingBS ? (
                <div className="py-12 text-center text-muted-foreground flex items-center justify-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Il motore sta calcolando la proiezione…
                </div>
              ) : (
              <ComparisonTable
                items={projectedBS ?? buildBalanceItemsWithTotals(
                  comparison.balance_items.map((i) => ({ ...i, annualized_value: NaN }))
                )}
                periodMonths={comparison.period_months}
                referenceYear={comparison.reference_year}
                partialYear={comparison.partial_year}
                priorYear={comparison.prior_year}
                showAnnualized
              />
              )}
              {/* La riga «DIFFERENZA» non e' un errore di calcolo: la cassa non puo'
                  andare sotto zero, quindi il motore ferma il plug a zero e lascia il
                  buco in vista invece di tapparlo con debito che nessuno ha deciso.
                  Senza questa spiegazione la tabella sembra rotta. */}
              {fabbisognoScoperto !== null && (
                <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/20">
                  <span className="font-medium">
                    La differenza fra attivo e passivo è il fabbisogno finanziario non coperto:{" "}
                    {formatEuro(fabbisognoScoperto)}.
                  </span>{" "}
                  Il piano, così com&apos;è, richiede questa finanza nel periodo residuo: la cassa
                  non può andare sotto zero e il motore non crea debito da solo. Puoi
                  ricalcolare con il circolante storico, correggere i dati nelle Rettifiche,
                  oppure prendere atto che serve credito per quell&apos;importo.
                </div>
              )}
            </CardContent>
          </Card>
          </>
          ) : (
          <Card>
            <CardContent className="py-12 text-center">
              <p className="text-muted-foreground">
                Completa prima il Confronto nel passaggio 2.
              </p>
            </CardContent>
          </Card>
          )}
        </div>}

        {/* STEP 4: INDICATORI */}
        {activeTab === "results" && <div className="space-y-6">
          {/* #67: la proiezione salvata e' piu' vecchia delle rettifiche (o delle ipotesi). */}
          <ForecastStaleBanner
            analysis={analysis}
            onRigenera={async () => setActiveTab("projection")}
            etichettaRigenera="Vai alla Proiezione e ricalcola"
          />
          {(() => {
            const indicatoriStatus = praticaIndicatoriStatus({
              loading: loadingAnalysis,
              error: analysisError,
              analysis,
              comparison,
            });

            if (indicatoriStatus === "caricamento") {
              return (
                <Card>
                  <CardContent className="py-12 text-center">
                    <Loader2 className="h-8 w-8 mx-auto animate-spin text-muted-foreground" />
                    <p className="mt-2 text-muted-foreground">Caricamento indicatori...</p>
                  </CardContent>
                </Card>
              );
            }

            if (indicatoriStatus === "errore") {
              return <ForecastLoadError error={analysisError} onRetry={loadAnalysis} />;
            }

            if (indicatoriStatus === "non_generato" && periodMonths === 12) {
              // Sui 12 mesi non c'e' un passaggio 3 da fare a mano: l'anno si genera da
              // solo; se il motore lo rifiuta se ne dice il motivo.
              return (
                <Card>
                  <CardContent className="py-12 text-center space-y-3">
                    {rifiutoAnnuale && !calculatingBS ? (
                      <>
                        <p className="text-muted-foreground">
                          Gli indicatori dell&apos;anno non sono stati calcolati: {rifiutoAnnuale}
                        </p>
                        <Button
                          variant="outline"
                          onClick={() => {
                            if (scenario) annualeTentatoPer.current = scenario.id;
                            void saveProjection12M();
                          }}
                        >
                          Riprova
                        </Button>
                      </>
                    ) : (
                      <>
                        <Loader2 className="h-8 w-8 mx-auto animate-spin text-muted-foreground" />
                        <p className="text-muted-foreground">Calcolo degli indicatori dell&apos;anno...</p>
                      </>
                    )}
                  </CardContent>
                </Card>
              );
            }

            if (indicatoriStatus === "non_generato") {
              return (
                <Card>
                  <CardContent className="py-12 text-center">
                    <p className="text-muted-foreground">
                      Genera prima la proiezione nel passaggio 3.
                    </p>
                  </CardContent>
                </Card>
              );
            }

            return (
              <>
                <ExtraAccountingAlerts
                  alerts={extraAlerts}
                  onChange={(alerts) => {
                    extraAlertsEditVersion.current += 1;
                    setExtraAlerts(alerts);
                    setRatingVisible(false);
                  }}
                  dirty={extraAlertsDirtyState}
                  loaded={extraAlertsLoaded}
                  loading={loadingExtraAlerts}
                  saving={savingExtraAlerts}
                  error={extraAlertsError}
                  saveEnabled={extraAlertsSaveEnabled}
                  onSave={() => void saveExtraAlerts()}
                  onRetry={() => loadExtraAlerts()}
                />

                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Indicatori Finanziari</CardTitle>
                    <CardDescription>
                      {periodMonths === 12
                        ? `Confronto: storico ${comparison!.reference_year}, infrannuale 12M ${comparison!.partial_year}`
                        : `Confronto: storico ${comparison!.reference_year}, infrannuale ${comparison!.period_months}M ${comparison!.partial_year} (annualizzato), proiezione 12M ${comparison!.partial_year}`}
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    <IndicatoriTable
                      crisi={crisi}
                      crisiError={crisiError}
                      extraAlerts={extraAlerts}
                      showRating={ratingVisible}
                      hideProiezione={periodMonths === 12}
                    />
                  </CardContent>
                </Card>

                {!ratingVisible && (
                  <div className="flex justify-center">
                    <AlertDialog open={showNoAlertsConfirm} onOpenChange={setShowNoAlertsConfirm}>
                      <AlertDialogTrigger asChild>
                        <Button onClick={() => {
                          const hasAlerts = Object.values(extraAlerts).some(Boolean);
                          if (hasAlerts) {
                            setRatingVisible(true);
                          } else {
                            setShowNoAlertsConfirm(true);
                          }
                        }}>
                          <BarChart3 className="h-4 w-4 mr-2" />
                          Calcola Rating
                        </Button>
                      </AlertDialogTrigger>
                      <AlertDialogContent>
                        <AlertDialogHeader>
                          <AlertDialogTitle>Segnali Extracontabili</AlertDialogTitle>
                          <AlertDialogDescription>
                            Conferma che non ci sono segnali extra contabili della crisi
                          </AlertDialogDescription>
                        </AlertDialogHeader>
                        <AlertDialogFooter>
                          <AlertDialogCancel>Annulla</AlertDialogCancel>
                          <AlertDialogAction onClick={() => { setShowNoAlertsConfirm(false); setRatingVisible(true); }}>
                            Conferma
                          </AlertDialogAction>
                        </AlertDialogFooter>
                      </AlertDialogContent>
                    </AlertDialog>
                  </div>
                )}
              </>
            );
          })()}
        </div>}

        {/* STEP 5: STAMPA */}
        {activeTab === "stampa" && <div className="space-y-6">
          {/* #67: la proiezione salvata e' piu' vecchia delle rettifiche (o delle ipotesi). */}
          <ForecastStaleBanner
            analysis={analysis}
            onRigenera={async () => setActiveTab("projection")}
            etichettaRigenera="Vai alla Proiezione e ricalcola"
          />
          {loadingAnalysis ? (
            <Card>
              <CardContent className="py-12 text-center">
                <Loader2 className="h-8 w-8 mx-auto animate-spin text-muted-foreground" />
                <p className="mt-2 text-muted-foreground">Caricamento dati...</p>
              </CardContent>
            </Card>
          ) : analysis && comparison && (projectedBS || periodMonths === 12) ? (
            <StampaContent
              comparison={comparison}
              overrides={overrides}
              projectedBS={projectedBS ?? buildBalanceItemsWithTotals(
                comparison.balance_items.map((i) => ({ ...i, annualized_value: i.partial_value }))
              )}
              forecastIs={analysis.forecast_years?.[0]?.income_statement || {}}
              crisi={crisi}
              crisiError={crisiError}
              extraAlerts={extraAlerts}
              companyName={importResult?.companyName || ""}
              fiscalYear={fiscalYear}
              periodMonths={periodMonths}
              companyId={importResult?.companyId}
              scenarioId={scenario?.id}
              onBeforePromote={periodMonths === 12 ? saveProjection12M : undefined}
            />
          ) : (
            <Card>
              <CardContent className="py-12 text-center">
                <p className="text-muted-foreground">
                  Completa prima i passaggi precedenti.
                </p>
              </CardContent>
            </Card>
          )}
        </div>}

        {/* Le verifiche sulla proiezione stanno IN FONDO, sotto i numeri a cui
            si riferiscono: in testa allontanavano il contenuto della scheda a
            ogni proiezione con una diagnostica. Sono richiamabili dopo essere
            state chiuse, e la chiusura non sopravvive a una nuova proiezione.
            Sulla Stampa no: quella scheda e' il report che va al cliente, e le
            verifiche sono appunti di lavoro per chi la proiezione la costruisce
            (decisione del proprietario, 2026-09-16). */}
        {(activeTab === "projection" || activeTab === "results") && (
          <div className="mt-6">
            <ForecastDiagnostics diagnostics={projectionDiagnostics} />
          </div>
        )}


        </>)}

      </div>
    </>
  );
}
