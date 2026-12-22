"""La legenda data al modello nomina ogni voce di legge che la tavola traduce.

Contesto (2026-12-22, giro1d): la legenda (`importers/import_snello/legenda.txt`, il prompt) non
elencava CE.B.9.d (trattamento di quiescenza) ne' SPA.C.II.5 (crediti verso imprese sottoposte al
controllo delle controllanti), e nemmeno SPP.D.2 e SPP.D.11-bis, che `tavola.campo_di_legge`
traduce. Il modello non aveva un percorso da scrivere e saltava la riga: nemmeno `non_mappati` la
vedeva, e il divario restava senza nome.

La regola: ogni voce degli artt. 2424-2425 c.c. che la tavola sa tradurre e' nominata dalla
legenda, lei o una voce sopra di lei che la tavola porta allo stesso campo (le lettere di
B.III.1 cadono tutte sulle partecipazioni, e basta nominare SPA.B.III.1).

Run: python -m pytest tests/test_snello_legenda_completa.py -v
"""
import re

from importers.import_snello.percorsi import LEGENDA
from importers.lettore.tavola import campo_di_legge

_LETTERE = ("a", "b", "c", "d", "d-bis")


def _voci_di_legge() -> list[str]:
    """Le voci degli schemi di legge (artt. 2424 e 2425 c.c., dal D.Lgs. 139/2015), nella
    sintassi dei percorsi della legenda."""
    v = ["SPA.A", "SPA.D", "SPP.C", "SPP.E", "CE.20"]
    v += [f"SPA.B.I.{n}" for n in range(1, 8)]
    v += [f"SPA.B.II.{n}" for n in range(1, 6)]
    v += [f"SPA.B.III.{n}.{x}" for n in (1, 2) for x in _LETTERE] + ["SPA.B.III.3", "SPA.B.III.4"]
    v += [f"SPA.C.I.{n}" for n in range(1, 6)]
    v += [f"SPA.C.II.{n}" for n in ("1", "2", "3", "4", "5", "5-bis", "5-ter", "5-quater")]
    v += [f"SPA.C.III.{n}" for n in ("1", "2", "3", "3-bis", "4", "5", "6")]
    v += [f"SPA.C.IV.{n}" for n in range(1, 4)]
    v += [f"SPP.A.{r}" for r in ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")]
    v += [f"SPP.B.{n}" for n in range(1, 5)]
    v += [f"SPP.D.{n}" for n in [str(i) for i in range(1, 15)] + ["11-bis"]]
    v += [f"CE.A.{n}" for n in range(1, 6)]
    v += [f"CE.B.{n}" for n in (6, 7, 8, 11, 12, 13, 14)]
    v += [f"CE.B.9.{x}" for x in "abcde"] + [f"CE.B.10.{x}" for x in "abcd"]
    v += ["CE.C.15", "CE.C.17", "CE.C.17-bis"] + [f"CE.C.16.{x}" for x in "abcd"]
    v += [f"CE.D.{n}.{x}" for n in (18, 19) for x in "abcd"]
    return v


def _nominata(percorso: str) -> bool:
    return re.search(rf"(?<![\w.\-]){re.escape(percorso)}(?![\w.\-])", LEGENDA) is not None


def _nominata_o_coperta(percorso: str) -> bool:
    campo = campo_di_legge(percorso)
    parti = percorso.split(".")
    return any(_nominata(".".join(parti[:k])) and campo_di_legge(".".join(parti[:k])) == campo
               for k in range(len(parti), 1, -1))


def test_ogni_voce_che_la_tavola_traduce_e_nella_legenda():
    mancanti = [p for p in _voci_di_legge() if campo_di_legge(p) is not None and not _nominata_o_coperta(p)]
    assert not mancanti, f"la legenda non nomina {mancanti}: il modello non ha un percorso da scrivere"


def test_le_voci_del_giro_di_dicembre_ci_sono():
    for p in ("CE.B.9.d", "SPA.C.II.5", "SPP.D.2", "SPP.D.11-bis"):
        assert _nominata(p), p


def test_la_legenda_nomina_solo_percorsi_che_la_tavola_traduce():
    nominati = re.findall(r"(?<![\w.\-])((?:SPA|SPP|CE)(?:\.[\w\-]+)+)", LEGENDA)
    ignoti = [p for p in nominati if campo_di_legge(p) is None and p not in ("CE.21",)]
    assert not ignoti, ignoti
