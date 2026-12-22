"""Subtotali col codice ad asterischi e conti d'ordine: due regole comuni a ogni lettore di elenchi di conti.

Decisioni del proprietario 2026-12-22:
- n. 5: un subtotale stampato dal gestionale col codice ad asterischi («20/05/**», «10/**/**», «50/10/***») chiude i
  conti stampati accanto a lui. Quando i suoi conti sommano al suo importo il totale stampato lo riconosce gia' (e'
  un totale, mai una foglia); quando non sommano (conti provvisori o note che il documento non stampa) si ignora e
  restano i conti: mai una foglia accanto ai suoi conti, che conterebbe la stessa massa due volte.
- n. 6: i conti d'ordine (garanzie, impegni, beni di terzi) non sono partita doppia e non si importano mai, anche
  quando il titolo «CONTI D'ORDINE» e' spezzato fra le due meta' di un prospetto a sezioni contrapposte.

Nessuna parentela dal prefisso: un subtotale si riconosce dalla sua forma (un segmento fatto solo di asterischi) e
da cio' che e' stampato accanto a lui, mai dal confronto del suo codice con quello dei conti.
"""
from __future__ import annotations

import re
import unicodedata

_SEPARATORI = re.compile(r"[/.\-]")


def livello(codice: str | None) -> int:
    """Quanti segmenti del codice sono fatti solo di asterischi: «10/05/**» 1, «10/**/**» 2; 0 per un conto
    («10/05/005») o per una riga senza codice. Conta solo l'ultimo gettone (il numero di pagina davanti, «1 10/05/**»,
    non e' codice); un gettone con lettere non e' un codice. Il codice del subtotale porta il conto a cui appartiene:
    almeno un segmento di cifre. Gli asterischi da soli («***», «* 315001», «********») sono il marcatore di totale o
    di riga di certi gestionali, non un codice: livello 0."""
    if not codice or not codice.split():
        return 0
    segmenti = _SEPARATORI.split(codice.split()[-1])
    if len(segmenti) < 2 or not all(s and (s.isdigit() or set(s) == {"*"}) for s in segmenti) \
            or not any(s.isdigit() for s in segmenti):
        return 0
    return sum(1 for s in segmenti if set(s) == {"*"})


def subtotali_accanto_ai_conti(codici: list[str | None]) -> set[int]:
    """Gli indici, in una sequenza di righe di un lato nell'ordine di stampa (``None`` o "" per una riga senza
    codice, che non conta), dei subtotali che chiudono le righe stampate sopra di loro: la riga con codice subito
    sopra e' un conto o un subtotale di livello piu' basso (questi gestionali stampano i conti, poi il loro
    subtotale, poi quello del livello sopra). Un subtotale che segue un subtotale di livello pari o piu' alto non ha
    conti stampati sopra: e' il mastro di un partitario stampato a parte («30/00/*** DEBITI V/FORNITORI» dopo
    «28/**/***»), il solo portatore della sua massa, e resta. Il conto subito sotto non conta: e' del gruppo dopo."""
    con_codice = [(i, livello(c)) for i, c in enumerate(codici) if c and c.strip()]
    return {i for k, (i, liv) in enumerate(con_codice) if liv and k > 0 and con_codice[k - 1][1] < liv}


_CODICE_IN_TESTA = re.compile(r"^(?:\d{1,3}\s+)?([\d*]+(?:[/.\-][\d*]+)+)(?=\s|$)")


def codice_in_testa(testo: str) -> str:
    """Il codice di conto stampato in testa a una riga di testo («1 20/05/** DEPOSITI» -> «20/05/**», «80.01.07
    Fideiussioni» -> «80.01.07»), "" se non c'e'. Solo codici con un separatore: un numero isolato in testa e' spesso
    il numero d'ordine di una voce, e gli asterischi da soli un marcatore."""
    m = _CODICE_IN_TESTA.match(testo.strip())
    return m.group(1) if m else ""


def _norm(testo: str) -> str:
    t = unicodedata.normalize("NFKD", testo.lower())
    return re.sub(r"[^a-z]+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip()


_ORDINE = re.compile(r"^(?:totale )?conti d ?ordine\b")


def titolo_conti_d_ordine(testo: str) -> bool:
    """Il titolo della sezione dei conti d'ordine («CONTI D'ORDINE», «Conti d'ordine»)."""
    return bool(_ORDINE.match(_norm(testo)))


def titolo_spezzato(sinistra: str, destra: str) -> bool:
    """Il titolo spezzato fra le due meta' di un prospetto a sezioni contrapposte: «CONTI» a sinistra, «D'ORDINE»
    a destra."""
    return _norm(sinistra) == "conti" and _norm(destra) in ("d ordine", "dordine")
