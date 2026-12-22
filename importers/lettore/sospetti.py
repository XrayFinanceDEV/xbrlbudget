"""I conti finiti nel patrimonio netto o fra i fondi per rischi che il loro nome smentisce.

Il cancello d'adozione guarda le somme: un fondo ammortamento scritto in un modo che le regole non riconoscono
(«F,DO IMPIANTI») e letto come riserva lascia attivo, passivo e risultato identici ai totali stampati, e il bilancio
usciva «verificato» con il patrimonio netto gonfiato del fondo (PDF 06965915 del collaudo di dicembre 2026, trovato
solo confrontando due giri). Qui non si sposta nulla: si nominano i conti, e il bilancio e' da rivedere.

Due prove, tutte e due contraddizioni fra il nome stampato e la voce assegnata:
- il nome (o il mastro che contiene il conto) si dichiara un fondo ammortamento o svalutazione, comunque scritto;
- il nome non dice nulla del patrimonio netto e ripete quello di un'immobilizzazione dell'attivo il cui importo lo
  contiene: e' il fondo di quel cespite.
Un conto senza una prova non si nomina: «non lo so» non e' un sospetto."""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from typing import Iterable, NamedTuple


class Conto(NamedTuple):
    id: str
    nome: str
    mastri: tuple[str, ...]
    campo: str           # codice breve su cui e' finito («sp12e», «sp14d», «sp03b»)
    importo: Decimal


# «FONDO», «FONDI», «F.DO», «F/DO», «F,DO», «F..DO», «FDO», «F. DO»: la testa di un fondo, comunque separata
_TESTA = r"\bF(?:OND[OI]|\W{0,3}D\W{0,2}[OI])\b"
_AMMORTAMENTO = r"\bAMM(?:\b|\.|TO|TI|OR)|\bSVAL"
_FONDO_RETTIFICATIVO = re.compile(rf"{_TESTA}.*(?:{_AMMORTAMENTO})|^\W*F\W{{1,3}}AMM", re.S)
_SOLO_TESTA = re.compile(_TESTA)
_PAROLE_DEL_NETTO = re.compile(
    r"CAPITAL|RISERV|\bRIS\b|\bUTIL|PERDIT|RISULTAT|VERSAMENT|\bVERS\b|\bSOC[IO]|PATRIMONI|\bNETTO\b|RIVALUT|SOVRAPPR"
    r"|AVANZ|DISAVANZ|ECCEDENZ|CONFERIMENT|PRELEV|TITOLARE|ARROTOND|DOTAZIONE|A NUOVO|AZIONI|QUOTE|COPERTURA|\bCONSORTIL"
    r"|CONTRIBUT|CONDON|CONGUAGLIO|AMMINISTRAZIONE STRAORD")
_PAROLE_COMUNI = {"FONDO", "FONDI", "AMMORTAMENTO", "ALTRI", "ALTRE", "ALTRO", "BENI", "TERZI", "DIVERSI", "DIVERSE", "SPESE",
                  "COSTI", "VARIE", "VARI", "IMMOBILIZZAZIONI", "MATERIALI", "IMMATERIALI", "FINANZIARIE", "VERSO", "CONTO"}
_IMMOBILIZZAZIONI = ("sp02", "sp03", "sp04")


def _maiuscolo(testo: str) -> str:
    t = unicodedata.normalize("NFKD", testo or "")
    return "".join(c for c in t if not unicodedata.combining(c)).upper()


def _parole(testo: str) -> set[str]:
    return {w for w in re.findall(r"[A-Z]{4,}", _maiuscolo(testo)) if w not in _PAROLE_COMUNI}


def conti_sospetti(conti: Iterable[Conto]) -> list[dict]:
    conti = [c for c in conti if c.importo]
    cespiti = [c for c in conti if c.campo[:4] in _IMMOBILIZZAZIONI and c.importo > 0]
    out = []
    for c in conti:
        netto = c.campo[:4] in ("sp11", "sp12")
        if not netto and c.campo[:4] != "sp14":
            continue
        nome, mastri = _maiuscolo(c.nome), _maiuscolo(" ".join(c.mastri[-2:]))
        motivo = None
        if _FONDO_RETTIFICATIVO.search(nome) or (netto and _FONDO_RETTIFICATIVO.search(mastri)):
            if not re.search(r"CREDIT|RISERV", nome):
                motivo = "il nome dice un fondo ammortamento o svalutazione"
        elif netto and not _PAROLE_DEL_NETTO.search(nome):
            testa = bool(_SOLO_TESTA.search(nome))
            mie = _parole(c.nome)
            gemello = next((k for k in cespiti if mie and k.importo >= abs(c.importo) and mie & _parole(k.nome)
                            and (testa or mie <= _parole(k.nome))), None)
            if gemello is not None:
                motivo = f"ha il nome di un'immobilizzazione dell'attivo («{gemello.nome.strip()}»)"
        if motivo:
            out.append({"id": c.id, "conto": c.nome.strip(), "campo": c.campo, "importo": str(c.importo), "motivo": motivo})
    return out
