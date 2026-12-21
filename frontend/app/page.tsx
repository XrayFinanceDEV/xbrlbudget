"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useApp } from "@/contexts/AppContext";
import { usePratica } from "@/contexts/PraticaContext";
import {
  createCompany,
  updateCompany,
  deleteCompany,
  deleteBudgetScenario,
  getCompanyYears,
  getExistingBalances,
  createBudgetScenario,
} from "@/lib/api";
import {
  ingressoNuovaPratica,
  ingressoDaBilancioEsistente,
  ingressoRiprendi,
  rifiutoIngressoStartup,
  type IngressoPratica,
  type WorkflowPratica,
} from "@/lib/pratica-ingresso";
import type { CompanyWithScenarios, ExistingBalanceOption, ScenarioSummary } from "@/types/api";
import { getSectorName } from "@/lib/formatters";
import { getErrorMessage } from "@/lib/utils";
import { toast } from "sonner";
import {
  Building2,
  Plus,
  Pencil,
  Trash2,
  Check,
  X,
  Loader2,
  CalendarRange,
  Rocket,
  ArrowRight,
  RefreshCw,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  MoreHorizontal,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { PageHeader } from "@/components/page-header";

const SECTOR_OPTIONS: Record<number, string> = {
  1: "Industria, Alberghi (Proprietari), Agricoltura, Pesca",
  2: "Commercio",
  3: "Servizi (diversi da Autotrasporti) e Alberghi (Locatari)",
  4: "Autotrasporti",
  5: "Immobiliare",
  6: "Edilizia",
};

/**
 * Le DUE voci del tipo di pratica, in linea.
 *
 * Un solo componente per i due punti in cui una pratica nasce — sotto la riga
 * di un'azienda e subito dopo «Nuova azienda» — perché la regola è una sola: il
 * tipo si chiede sempre DOPO aver chiesto la pratica, mai prima. Erano due card
 * a tutta larghezza, ed erano il terzo modo di iniziare: quello che entrava con
 * `companyId: null`.
 */
function SceltaTipoPratica({
  onScegli,
  onAnnulla,
  attesa = false,
  attesaBilanci = false,
}: {
  onScegli: (workflow: WorkflowPratica) => void;
  onAnnulla?: () => void;
  /** Un controllo è in corso: le voci restano ferme finché non si sa. */
  attesa?: boolean;
  attesaBilanci?: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-dashed border-border py-3">
      <span className="text-sm text-muted-foreground">Che tipo di pratica?</span>
      <Button size="sm" variant="outline" disabled={attesa || attesaBilanci} onClick={() => onScegli("bilancio")}>
        {attesaBilanci ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <CalendarRange className="mr-1 h-4 w-4" />} Da bilancio
      </Button>
      <Button size="sm" variant="outline" disabled={attesa || attesaBilanci} onClick={() => onScegli("startup")}>
        {attesa ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Rocket className="h-4 w-4 mr-1" />} Startup
      </Button>
      {onAnnulla && (
        <Button size="sm" variant="ghost" onClick={onAnnulla}>
          <X className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
}

export default function Home() {
  const router = useRouter();
  // L'elenco aziende arriva SOLO da AppContext: è già protetto dall'attesa
  // dell'autenticazione (`authLoadingRef` in `loadCompanies`) e include gli
  // scenari. Un fetch proprio qui è ciò che produceva la corsa col token
  // dell'iframe — la home partiva senza `Authorization`, l'interceptor
  // chiedeva un token nuovo al parent, e niente rilanciava questo caricamento.
  const {
    companies,
    companiesLoaded,
    companiesError,
    setStartupMode,
    setSelectedCompanyId,
    refreshCompanies,
  } = useApp();
  const { pratica, startPratica, exitPratica } = usePratica();

  // Tendina: una sola azienda aperta per volta.
  const [openCompanyId, setOpenCompanyId] = useState<number | null>(null);
  // Quale «Nuova pratica» sta chiedendo il tipo.
  const [chooserCompanyId, setChooserCompanyId] = useState<number | null>(null);
  const [chooserStage, setChooserStage] = useState<"tipo" | "origine" | "esistente">("tipo");
  const [bilanciEsistenti, setBilanciEsistenti] = useState<ExistingBalanceOption[]>([]);
  const [caricamentoBilanci, setCaricamentoBilanci] = useState(false);
  const [bilancioScelto, setBilancioScelto] = useState<ExistingBalanceOption | null>(null);
  const [nomePratica, setNomePratica] = useState("");
  const [creazioneDaEsistente, setCreazioneDaEsistente] = useState(false);
  const richiestaBilanci = useRef(0);
  // Il controllo degli anni prima di entrare in Startup: tiene ferme le due
  // voci finché non si sa, così un secondo clic non parte in parallelo.
  const [verificaStartup, setVerificaStartup] = useState(false);

  // Create-company form
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newName, setNewName] = useState("");
  const [newTaxId, setNewTaxId] = useState("");
  const [newSector, setNewSector] = useState(1);
  const [saving, setSaving] = useState(false);
  // L'azienda appena creata, in attesa che si scelga il tipo della sua prima
  // pratica: nessuno crea un'azienda per guardarla.
  const [createdCompanyId, setCreatedCompanyId] = useState<number | null>(null);

  // Edit-company form
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [editTaxId, setEditTaxId] = useState("");
  const [editSector, setEditSector] = useState(1);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  // La pratica da eliminare: la riga che l'utente ha scelto, con la sua azienda.
  const [praticaDaEliminare, setPraticaDaEliminare] = useState<{
    companyId: number;
    scenario: ScenarioSummary;
  } | null>(null);

  // Landing on the home page always exits startup mode.
  useEffect(() => {
    setStartupMode(false);
  }, [setStartupMode]);

  // Rinfresca l'elenco ATTERRANDO sulla home.
  //
  // Non è un secondo percorso di caricamento — è lo stesso `loadCompanies` del
  // context, con la sua guardia su `authLoading`: la corsa nasceva da un fetch
  // PROPRIO, non guardato e mai rilanciato all'arrivo del token.
  //
  // Senza questa riga la home mostra dati fermi al primo caricamento della
  // sessione: `loadCompanies` è `useCallback(…, [])` e `authLoading` si
  // stabilizza una volta sola, quindi l'effetto del context scatta UNA volta
  // per sessione. Chi avvia una pratica, la fa creare uno scenario e poi esce
  // dal percorso ritrovava la propria scheda azienda senza «Riprendi» — la
  // pratica appena creata semplicemente non c'era, fino a un ricaricamento a
  // mano. Vale anche per il badge «in corso»/«bozza», che legge `has_forecast`.
  useEffect(() => {
    refreshCompanies();
  }, [refreshCompanies]);

  /**
   * L'unico punto in cui si entra nel percorso.
   *
   * `setSelectedCompanyId` riceve sempre un id vero: non c'è più un ramo che
   * azzera la selezione per difendersi dall'auto-selezione di `AppContext`
   * (`companies[0]` quando non c'è né selezione né pratica attiva). Quella
   * regola resta dov'è, ma qui non ha più nulla da disfare — l'azienda è
   * decisa prima di partire, in tutti e tre gli ingressi.
   */
  const entra = (ingresso: IngressoPratica) => {
    setStartupMode(ingresso.startupMode);
    setSelectedCompanyId(ingresso.pratica.companyId);
    startPratica(ingresso.pratica);
    router.push(ingresso.route);
  };

  const handleCreate = async () => {
    if (!newName.trim()) {
      toast.error("Il nome dell'azienda è obbligatorio");
      return;
    }
    setSaving(true);
    try {
      const company = await createCompany({
        name: newName.trim(),
        tax_id: newTaxId.trim() || undefined,
        sector: newSector,
      });
      setNewName("");
      setNewTaxId("");
      setNewSector(1);
      // Creata: ora si chiede il tipo, con le STESSE due voci della tendina, e
      // si entra. La schermata non torna indietro.
      setCreatedCompanyId(company.id);
      toast.success("Azienda creata con successo");
      await refreshCompanies();
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Errore durante la creazione"));
    } finally {
      setSaving(false);
    }
  };

  const handleStartEdit = (c: CompanyWithScenarios) => {
    setEditingId(c.id);
    setEditName(c.name);
    setEditTaxId(c.tax_id || "");
    setEditSector(c.sector);
  };

  const handleSaveEdit = async () => {
    if (!editingId || !editName.trim()) return;
    setSaving(true);
    try {
      await updateCompany(editingId, {
        name: editName.trim(),
        tax_id: editTaxId.trim() || undefined,
        sector: editSector,
      });
      setEditingId(null);
      toast.success("Azienda aggiornata");
      await refreshCompanies();
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Errore durante l'aggiornamento"));
    } finally {
      setSaving(false);
    }
  };

  /**
   * Elimina UNA pratica, cioè il suo scenario: ipotesi e proiezioni se ne vanno in cascata, i bilanci
   * importati dell'azienda restano (stanno sotto Company, non sotto lo scenario) e servono alle altre
   * pratiche. Se è la pratica aperta, se ne esce: altrimenti il percorso riprenderebbe uno scenario
   * che il server non ha più.
   */
  const handleDeletePratica = async (companyId: number, scenarioId: number) => {
    try {
      await deleteBudgetScenario(companyId, scenarioId);
      if (
        pratica?.companyId === companyId &&
        (pratica.infrannualeScenarioId === scenarioId || pratica.budgetScenarioId === scenarioId)
      ) {
        exitPratica();
      }
      toast.success("Pratica eliminata");
      await refreshCompanies();
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Errore durante l'eliminazione della pratica"));
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteCompany(id);
      setSelectedCompanyId(null);
      toast.success("Azienda eliminata");
      await refreshCompanies();
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Errore durante l'eliminazione"));
    }
  };

  /**
   * Il percorso Startup semina un bilancio di APERTURA sull'anno precedente al
   * piano: su un'azienda che ha già uno storico il wizard non si apre affatto
   * (il cancello di `/budget` chiede zero anni) e la pagina resta muta, con il
   * titolo «Previsionale Startup» e nient'altro. Si rifiuta QUI, prima di
   * navigare, e la scelta del tipo resta aperta: da lì si ripiega su «Da
   * bilancio» senza rifare il giro.
   *
   * Se gli anni non si riescono a leggere non si blocca nulla: un controllo
   * che manca è «non lo so», e «non lo so» non è un verdetto negativo.
   */
  const nuovaPratica = async (companyId: number, workflow: WorkflowPratica) => {
    if (workflow === "startup") {
      setVerificaStartup(true);
      try {
        const motivo = rifiutoIngressoStartup(await getCompanyYears(companyId));
        if (motivo) {
          toast.error(motivo);
          return;
        }
      } catch (err: unknown) {
        console.error("Anni dell'azienda non leggibili, ingresso Startup non bloccato:", err);
      } finally {
        setVerificaStartup(false);
      }
    }
    setChooserCompanyId(null);
    setCreatedCompanyId(null);
    setShowCreateForm(false);
    entra(ingressoNuovaPratica(companyId, workflow));
  };

  const scegliDaBilancio = async (companyId: number) => {
    const richiesta = ++richiestaBilanci.current;
    setCaricamentoBilanci(true);
    try {
      const bilanci = (await getExistingBalances(companyId)).filter(
        (bilancio) => bilancio.period_months == null || bilancio.period_months === 12,
      );
      if (richiesta !== richiestaBilanci.current) return;
      if (bilanci.length === 0) {
        await nuovaPratica(companyId, "bilancio");
        return;
      }
      setBilanciEsistenti(bilanci);
      setChooserStage("origine");
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Impossibile leggere i bilanci esistenti"));
    } finally {
      if (richiesta === richiestaBilanci.current) setCaricamentoBilanci(false);
    }
  };

  const scegliBilancioEsistente = (company: CompanyWithScenarios, bilancio: ExistingBalanceOption) => {
    const count = company.scenarios.filter((s) =>
      s.scenario_type === "budget" && s.base_year === bilancio.year
    ).length;
    setBilancioScelto(bilancio);
    setNomePratica(`Budget ${bilancio.year + 1} · piano ${count + 1}`);
  };

  const creaDaBilancioEsistente = async (companyId: number) => {
    if (!bilancioScelto || !nomePratica.trim() || creazioneDaEsistente) return;
    if (bilancioScelto.period_months != null && bilancioScelto.period_months !== 12) {
      toast.error("Il budget deve partire da un bilancio annuale");
      return;
    }
    setCreazioneDaEsistente(true);
    try {
      const scenario = await createBudgetScenario(companyId, {
        company_id: companyId,
        name: nomePratica.trim(),
        base_year: bilancioScelto.year,
        scenario_type: "budget",
      });
      await refreshCompanies();
      entra(ingressoDaBilancioEsistente(companyId, bilancioScelto, scenario.id));
    } catch (err: unknown) {
      toast.error(getErrorMessage(err, "Impossibile creare la pratica"));
    } finally {
      setCreazioneDaEsistente(false);
    }
  };

  const riprendi = (companyId: number, s: ScenarioSummary) => {
    entra(ingressoRiprendi(companyId, s));
  };

  const daEliminare = companies.find((c) => c.id === deletingId) ?? null;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      <PageHeader
        title="Aziende & Pratiche"
        description="Le tue pratiche, raggruppate per azienda"
        icon={<Building2 className="h-6 w-6" />}
      >
        {/*
          Una sola azione in testata. «Nuova pratica» qui non esiste più: era
          il terzo modo di iniziare, entrava con `companyId: null`, e da lì
          Anagrafiche è un form di sola creazione — è così che nasceva
          l'azienda doppia. Una pratica si chiede solo DENTRO un'azienda.
        */}
        <Button onClick={() => { setShowCreateForm((v) => !v); setCreatedCompanyId(null); }}>
          <Plus className="h-4 w-4 mr-1" /> Nuova azienda
        </Button>
      </PageHeader>

      {/* Create-company form */}
      {showCreateForm && (
        <Card className="mb-6">
          <CardHeader><CardTitle className="text-base">Nuova Azienda</CardTitle></CardHeader>
          <CardContent>
            {createdCompanyId === null ? (
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
                <div className="space-y-1">
                  <Label>Nome *</Label>
                  <Input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="es. ROSSI S.R.L." />
                </div>
                <div className="space-y-1">
                  <Label>Partita IVA</Label>
                  <Input value={newTaxId} onChange={(e) => setNewTaxId(e.target.value)} placeholder="es. 12345678901" />
                </div>
                <div className="space-y-1">
                  <Label>Settore *</Label>
                  <Select value={newSector.toString()} onValueChange={(v) => setNewSector(parseInt(v))}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {Object.entries(SECTOR_OPTIONS).map(([value, label]) => (
                        <SelectItem key={value} value={value}>{value}. {label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="flex gap-2">
                  <Button onClick={handleCreate} disabled={saving}>
                    {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />} Crea
                  </Button>
                  <Button variant="outline" onClick={() => setShowCreateForm(false)}><X className="h-4 w-4" /></Button>
                </div>
              </div>
            ) : (
              // Creata: si entra subito nella sua prima pratica. Il tipo si
              // chiede anche qui, e non si dà per scontato l'import: una
              // startup è per definizione il caso in cui un bilancio storico
              // NON esiste, ed è proprio quando si crea un'azienda nuova.
              <SceltaTipoPratica
                attesa={verificaStartup}
                onScegli={(workflow) => nuovaPratica(createdCompanyId, workflow)}
                onAnnulla={() => { setCreatedCompanyId(null); setShowCreateForm(false); }}
              />
            )}
          </CardContent>
        </Card>
      )}

      {/* Companies + pratiche */}
      {/*
        Errore onesto, ma NON al posto dei dati che ci sono già.
        `companiesError` racconta l'ULTIMO caricamento: un refresh fallito dopo
        una cancellazione (rete instabile) lascia `companies` valido e pieno, e
        sostituirlo con la schermata d'errore farebbe sparire all'utente le
        aziende che possiede. Qui l'errore è una fascia SOPRA l'elenco; prende
        tutta la pagina solo quando non c'è nulla da mostrare.
      */}
      {companiesError && companies.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-yellow-500/40 bg-yellow-50 p-3 text-sm text-yellow-800 dark:bg-yellow-950/20 dark:text-yellow-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span className="flex-1">
            {companiesError} — l&apos;elenco qui sotto potrebbe non essere aggiornato.
          </span>
          <Button variant="outline" size="sm" onClick={() => refreshCompanies()}>
            <RefreshCw className="h-4 w-4 mr-2" />
            Riprova
          </Button>
        </div>
      )}

      {companiesError && companies.length === 0 ? (
        // Nessun dato da salvare: l'errore prende la pagina. «Nessuna azienda
        // presente» resta sotto, per il solo caso vero — caricamento riuscito
        // e zero aziende.
        <div className="py-12 text-center space-y-4">
          <p className="text-muted-foreground">{companiesError}</p>
          <Button variant="outline" onClick={() => refreshCompanies()}>
            <RefreshCw className="h-4 w-4 mr-2" />
            Riprova
          </Button>
        </div>
      ) : !companiesLoaded ? (
        <div className="py-12 text-center text-muted-foreground">
          <Loader2 className="h-8 w-8 animate-spin mx-auto" />
        </div>
      ) : companies.length === 0 ? (
        <div className="py-12 text-center text-muted-foreground">
          Nessuna azienda presente. Crea la prima azienda per iniziare.
        </div>
      ) : (
        <div className="space-y-3">
          {companies.map((company) => {
            const isEditing = editingId === company.id;
            const isOpen = openCompanyId === company.id;
            const pratiche = company.scenarios;
            return (
              <Card key={company.id}>
                <CardHeader className="pb-3">
                  {isEditing ? (
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-3 items-end">
                      <div className="space-y-1">
                        <Label>Nome</Label>
                        <Input value={editName} onChange={(e) => setEditName(e.target.value)} className="h-8" />
                      </div>
                      <div className="space-y-1">
                        <Label>P.IVA</Label>
                        <Input value={editTaxId} onChange={(e) => setEditTaxId(e.target.value)} className="h-8" />
                      </div>
                      <div className="space-y-1">
                        <Label>Settore</Label>
                        <Select value={editSector.toString()} onValueChange={(v) => setEditSector(parseInt(v))}>
                          <SelectTrigger className="h-8"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            {Object.entries(SECTOR_OPTIONS).map(([value, label]) => (
                              <SelectItem key={value} value={value}>{value}. {label}</SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                      </div>
                      <div className="flex gap-1">
                        <Button size="sm" onClick={handleSaveEdit} disabled={saving}>
                          {saving ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setEditingId(null)}><X className="h-3 w-3" /></Button>
                      </div>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between gap-3">
                      {/*
                        La riga INTERA apre e chiude il gruppo: il bersaglio è
                        tutta la riga, non la sola freccia.
                      */}
                      <button
                        type="button"
                        className="flex flex-1 items-center gap-3 text-left"
                        onClick={() => setOpenCompanyId(isOpen ? null : company.id)}
                        aria-expanded={isOpen}
                      >
                        {isOpen
                          ? <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
                          : <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
                        <CardTitle className="flex flex-wrap items-center gap-3 text-base">
                          {company.name}
                          <Badge variant="secondary">{getSectorName(company.sector)}</Badge>
                          {company.tax_id && (
                            <span className="text-xs font-normal text-muted-foreground">
                              P.IVA {company.tax_id}
                            </span>
                          )}
                        </CardTitle>
                        <span className="text-xs text-muted-foreground">
                          {pratiche.length === 0
                            ? "nessuna pratica"
                            : `${pratiche.length} ${pratiche.length === 1 ? "pratica" : "pratiche"}`}
                        </span>
                      </button>
                      {/*
                        Manutenzione, non un modo di iniziare un lavoro: dietro
                        un ⋯ non compete con «Riprendi» e «Nuova pratica».
                        Resta però RAGGIUNGIBILE su ogni azienda, gruppi vuoti
                        compresi — `deleteCompany` è chiamata da questo solo
                        punto in tutta l'app, e con un tetto di 50 aziende
                        un'azienda invisibile e ineliminabile occuperebbe una
                        casella per sempre.
                      */}
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button size="sm" variant="ghost" aria-label={`Azioni su ${company.name}`}>
                            <MoreHorizontal className="h-4 w-4" />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onClick={() => handleStartEdit(company)}>
                            <Pencil className="h-4 w-4 mr-2" /> Rinomina
                          </DropdownMenuItem>
                          <DropdownMenuItem
                            className="text-destructive focus:text-destructive"
                            onClick={() => setDeletingId(company.id)}
                          >
                            <Trash2 className="h-4 w-4 mr-2" /> Elimina
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                  )}
                </CardHeader>

                {isOpen && !isEditing && (
                  <CardContent className="pt-0">
                    {pratiche.map((s) => (
                      <div key={s.id} className="flex flex-wrap items-center gap-3 border-t border-dashed border-border py-2 text-sm">
                        <Badge variant={s.has_forecast ? "default" : "secondary"}>
                          {s.has_forecast ? "in corso" : "bozza"}
                        </Badge>
                        <span className="font-medium">{s.name}</span>
                        <span className="text-xs text-muted-foreground">
                          {s.scenario_type === "infrannuale"
                            ? `Infrannuale ${s.period_months ?? ""}M`
                            : "Budget"} · base {s.base_year}
                        </span>
                        <span className="flex-1" />
                        <Button size="sm" variant="outline" onClick={() => riprendi(company.id, s)}>
                          Riprendi <ArrowRight className="h-4 w-4" />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-muted-foreground hover:text-destructive"
                          aria-label={`Elimina la pratica ${s.name}`}
                          title="Elimina pratica"
                          onClick={() => setPraticaDaEliminare({ companyId: company.id, scenario: s })}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    ))}
                    {chooserCompanyId === company.id ? (
                      chooserStage === "tipo" ? (
                        <SceltaTipoPratica
                          attesa={verificaStartup}
                          attesaBilanci={caricamentoBilanci}
                          onScegli={(workflow) => workflow === "bilancio"
                            ? void scegliDaBilancio(company.id)
                            : void nuovaPratica(company.id, workflow)}
                          onAnnulla={() => { richiestaBilanci.current++; setChooserCompanyId(null); }}
                        />
                      ) : chooserStage === "origine" ? (
                        <div className="flex flex-wrap items-center gap-2 border-t border-dashed border-border py-3">
                          <span className="text-sm text-muted-foreground">Da quale bilancio?</span>
                          <Button size="sm" variant="outline" onClick={() => void nuovaPratica(company.id, "bilancio")}>
                            <Plus className="mr-1 h-4 w-4" /> Nuovo bilancio
                          </Button>
                          <Button size="sm" variant="outline" onClick={() => setChooserStage("esistente")}>
                            <CalendarRange className="mr-1 h-4 w-4" /> Bilancio esistente
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => setChooserStage("tipo")} aria-label="Torna al tipo di pratica">
                            <X className="h-4 w-4" />
                          </Button>
                        </div>
                      ) : (
                        <div className="space-y-3 border-t border-dashed border-border py-3">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-medium">Scegli un bilancio annuale esistente</span>
                            <Button size="sm" variant="ghost" onClick={() => { setBilancioScelto(null); setChooserStage("origine"); }} aria-label="Torna alla scelta del bilancio">
                              <X className="h-4 w-4" />
                            </Button>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {bilanciEsistenti.map((bilancio) => (
                              <Button
                                key={bilancio.id}
                                size="sm"
                                variant={bilancioScelto?.id === bilancio.id ? "default" : "outline"}
                                onClick={() => scegliBilancioEsistente(company, bilancio)}
                              >
                                Bilancio annuale {bilancio.year}
                              </Button>
                            ))}
                          </div>
                          {bilancioScelto && (
                            <div className="flex flex-wrap items-end gap-2">
                              <div className="min-w-64 flex-1 space-y-1">
                                <Label htmlFor={`nome-pratica-${company.id}`}>Nome della nuova pratica</Label>
                                <Input
                                  id={`nome-pratica-${company.id}`}
                                  value={nomePratica}
                                  onChange={(event) => setNomePratica(event.target.value)}
                                  onKeyDown={(event) => {
                                    if (event.key === "Enter") { event.preventDefault(); void creaDaBilancioEsistente(company.id); }
                                  }}
                                  maxLength={255}
                                  disabled={creazioneDaEsistente}
                                />
                              </div>
                              <Button size="sm" onClick={() => void creaDaBilancioEsistente(company.id)} disabled={!nomePratica.trim() || creazioneDaEsistente}>
                                {creazioneDaEsistente ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Plus className="mr-1 h-4 w-4" />}
                                Crea budget
                              </Button>
                            </div>
                          )}
                        </div>
                      )
                    ) : (
                      <div className="border-t border-dashed border-border pt-3">
                        <Button size="sm" variant="outline" onClick={() => {
                          richiestaBilanci.current++;
                          setChooserCompanyId(company.id);
                          setChooserStage("tipo");
                          setBilancioScelto(null);
                        }}>
                          <Plus className="h-4 w-4 mr-1" /> Nuova pratica
                        </Button>
                      </div>
                    )}
                  </CardContent>
                )}
              </Card>
            );
          })}
        </div>
      )}

      {/*
        Un solo dialogo per tutte le righe, guidato da `deletingId`: il menù ⋯
        si chiude quando lo si sceglie, e un AlertDialog annidato dentro un
        DropdownMenuItem sparirebbe con lui prima di comparire.

        Il testo NON si abbrevia: la cancellazione è in cascata
        (`cascade="all, delete-orphan"` su ogni relazione sotto Company), e
        deve nominare per esteso ciò che porta via.
      */}
      <AlertDialog
        open={praticaDaEliminare !== null}
        onOpenChange={(open) => !open && setPraticaDaEliminare(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Elimina pratica</AlertDialogTitle>
            <AlertDialogDescription>
              Eliminare la pratica &quot;{praticaDaEliminare?.scenario.name}&quot; con le sue ipotesi e
              proiezioni? I bilanci importati dell&apos;azienda restano e servono alle altre pratiche.
              Questa azione non può essere annullata.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annulla</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (praticaDaEliminare) {
                  void handleDeletePratica(praticaDaEliminare.companyId, praticaDaEliminare.scenario.id);
                }
                setPraticaDaEliminare(null);
              }}
              className="bg-destructive-fill text-destructive-foreground hover:bg-destructive-fill/90">
              Elimina
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={daEliminare !== null} onOpenChange={(open) => !open && setDeletingId(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Elimina azienda</AlertDialogTitle>
            <AlertDialogDescription>
              Eliminare &quot;{daEliminare?.name}&quot; e tutti i dati associati
              (bilanci, scenari, previsioni)? Questa azione non può essere annullata.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annulla</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => { if (deletingId !== null) handleDelete(deletingId); setDeletingId(null); }}
              className="bg-destructive-fill text-destructive-foreground hover:bg-destructive-fill/90">
              Elimina
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
