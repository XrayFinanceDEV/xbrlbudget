"""Le rimanenze contro il «Totale Rimanenze» che il documento stampa (SUP-18, #68).

Sugli schemi di legge il modello nomina la voce di ogni riga. Su un bilancio con il dettaglio dei
conti il «Totale Rimanenze» puo' finire dopo un salto pagina, staccato dalla sua intestazione
«I) Rimanenze», e il modello lo ha nominato C.III (attivita' finanziarie che non costituiscono
immobilizzazioni), scartando le sotto-voci C.I. Il totale dell'attivo circolante non cambia e il
foglio quadra: nessun altro controllo lo vede, e un errore che attraversa un aggregato cambia
magazzino, DIO, quick ratio e PFN.

Qui decide il documento, mai il modello: il totale stampato, le sotto-voci C.I stampate sotto
«I) Rimanenze» e la voce C.III stampata (o la sua assenza). Si riportano in C.I solo importi gia'
letti, e solo quando i numeri stampati lo provano al centesimo della tolleranza: l'eccedenza di
`sp08` sul C.III stampato e' esattamente cio' che manca a `sp05`, e le sotto-voci stampate sommano
al totale. E' un fallback (etichetta massa letta), non un tappo. In ogni altro caso nulla si muove
e il divario si dichiara.
"""
from __future__ import annotations

import re
from decimal import Decimal

_TOTALE = re.compile(r"^\s*totale\s+(?:delle\s+)?rimanenze\b", re.IGNORECASE)
_INTESTAZIONE = re.compile(r"^\s*i\s*[\)\.\-]\s*rimanenze\b", re.IGNORECASE)
_SOTTOVOCE = re.compile(r"^\s*([1-5])\s*\)")
_C3 = re.compile(r"attivit\S*\s+finanziarie\s+che\s+non\s+costituiscono", re.IGNORECASE)
_SOTTOCAMPI = ("sp05a_materie_prime", "sp05b_prodotti_in_corso", "sp05c_lavori_in_corso",
               "sp05d_prodotti_finiti", "sp05e_acconti")
_SP05, _SP08 = "sp05_rimanenze", "sp08_attivita_finanziarie"


def _sp(righe) -> list:
    from importers.standard_ivcee_parser import riga_conto
    return [r for r in righe if getattr(r, "statement", "") in ("bs", "")
            and not riga_conto(r.text, bool(r.amounts))]


def stampate(righe) -> dict | None:
    """Il blocco delle rimanenze come lo stampa il documento, o None se non stampa il totale.

    ``totale``: gli importi della riga «Totale Rimanenze», una colonna per esercizio.
    ``voci``: {indice 1-5: importi} delle sotto-voci C.I stampate fra «I) Rimanenze» e il totale.
    ``c3``: gli importi della voce C.III; ``()`` se il documento non la stampa affatto, ``None``
    se la stampa senza importi (il valore stampato non si conosce: niente da verificare).
    """
    sp = _sp(righe)
    fine = next((i for i, r in enumerate(sp) if _TOTALE.match(r.text) and r.amounts), None)
    if fine is None:
        return None
    inizio = max((i for i in range(fine) if _INTESTAZIONE.match(sp[i].text)), default=None)
    voci: dict[int, tuple] = {}
    if inizio is not None:
        for r in sp[inizio + 1:fine]:
            m = _SOTTOVOCE.match(r.text)
            if m and r.amounts:
                voci[int(m.group(1))] = tuple(r.amounts)
    c3_righe = [r for r in sp if _C3.search(r.text)]
    if not c3_righe:
        c3: tuple | None = ()
    else:
        c3 = next((tuple(r.amounts) for r in c3_righe if r.amounts), None)
    return {"totale": tuple(sp[fine].amounts), "voci": voci, "c3": c3}


def _colonna(importi: tuple, k: int) -> Decimal | None:
    return Decimal(importi[k]) if len(importi) > k else None


def riporta(bs: dict, blocco: dict | None, k: int, tolleranza: Decimal) -> dict:
    """Confronta ``bs`` con la colonna ``k`` del blocco stampato e, se provato, riporta in C.I la
    parte del totale che la lettura ha messo in ``sp08``. Modifica ``bs`` sul posto; restituisce
    la diagnostica, sempre (anche quando non c'e' nulla da dire)."""
    if blocco is None:
        return {"stato": "non_stampato"}
    totale = _colonna(blocco["totale"], k)
    if totale is None:
        return {"stato": "non_stampato"}
    letto = Decimal(bs.get(_SP05) or 0)
    diag = {"totale_stampato": str(totale), "letto": str(letto)}
    if abs(letto - totale) <= tolleranza:
        return {"stato": "coerente", **diag}

    voci = {n: _colonna(v, k) for n, v in blocco["voci"].items()}
    voci_ok = bool(voci) and None not in voci.values() and abs(sum(voci.values()) - totale) <= tolleranza
    c3 = blocco["c3"]
    c3_stampato = None if c3 is None else (_colonna(c3, k) if c3 else Decimal(0))
    sp08 = Decimal(bs.get(_SP08) or 0)
    nuovo = sum(voci.values()) if voci_ok else None
    spostato = None if nuovo is None else nuovo - letto
    if (voci_ok and c3_stampato is not None and spostato > 0
            and abs((sp08 - c3_stampato) - spostato) <= tolleranza):
        cent = Decimal("0.01")
        for campo in _SOTTOCAMPI:
            bs.pop(campo, None)
        for n, v in sorted(voci.items()):
            bs[_SOTTOCAMPI[n - 1]] = v.quantize(cent)
        bs[_SP05] = nuovo.quantize(cent)
        bs[_SP08] = (sp08 - spostato).quantize(cent)
        return {"stato": "riportate_da_sp08", "spostato": str(spostato.quantize(cent)), **diag}
    return {"stato": "incoerente", "sp08": str(sp08), **diag}
