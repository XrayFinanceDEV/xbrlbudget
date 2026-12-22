import fitz

from importers.lettore.geometria import parole_pagina, righe_fisiche


def _righe(path):
    with fitz.open(str(path)) as doc:
        return righe_fisiche(parole_pagina(doc[0]), 1)


def test_jitter_di_tre_punti_resta_una_riga(tmp_path):
    p = tmp_path / "a.pdf"
    from tests.lettore.pdf_sintetico import scrivi_pdf
    scrivi_pdf(p, [[(50, 100, "CLIENTI"), (400, 102.8, "1.234,56")]])
    righe = _righe(p)
    assert len(righe) == 1
    assert [w.testo for w in righe[0].parole] == ["CLIENTI", "1.234,56"]


def test_due_righe_a_otto_punti_sono_due(tmp_path):
    from tests.lettore.pdf_sintetico import scrivi_pdf
    p = tmp_path / "a.pdf"
    scrivi_pdf(p, [[(50, 100, "CLIENTI"), (50, 108, "BANCA")]])
    assert len(_righe(p)) == 2


def test_bordo_del_bucket_non_spezza(tmp_path):
    from tests.lettore.pdf_sintetico import scrivi_pdf
    p = tmp_path / "a.pdf"
    scrivi_pdf(p, [[(50, 99.9, "CLIENTI"), (400, 100.4, "1.234,56")]])
    assert len(_righe(p)) == 1


def test_pagina_ruotata_di_90_gradi(tmp_path):
    from tests.lettore.pdf_sintetico import scrivi_pdf
    p = tmp_path / "a.pdf"
    scrivi_pdf(p, [[(400, 100, "1.234,56"), (50, 100, "CLIENTI"), (50, 130, "BANCA")]], rotazione=90)
    righe = _righe(p)
    assert len(righe) == 2
    assert [w.testo for w in righe[0].parole] == ["CLIENTI", "1.234,56"]
    assert righe[0].parole[0].x0 < righe[0].parole[1].x0


def test_timbro_verticale_non_unisce_le_righe(tmp_path):
    # un timbro scritto in verticale sul margine destro ha parole alte quanto tre righe: non le deve unire
    p = tmp_path / "a.pdf"
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    for k, (nome, importo) in enumerate([("CONTO UNO", "10,00"), ("CONTO DUE", "20,00"), ("CONTO TRE", "30,00")]):
        pg.insert_text((50, 700 + 10 * k), nome, fontsize=9)
        pg.insert_text((250, 700 + 10 * k), importo, fontsize=9)
    pg.insert_text((588, 712), "stampato il 01/01/2026", fontsize=9, rotate=90)
    doc.save(str(p))
    righe = _righe(p)
    assert [[w.testo for w in r.parole] for r in righe] == [["CONTO", "UNO", "10,00"], ["CONTO", "DUE", "20,00"],
                                                             ["CONTO", "TRE", "30,00"]]


def test_timbro_verticale_su_pagina_ruotata_resta_fuori(tmp_path):
    # pagina ruotata: il testo orizzontale a schermo resta, quello verticale a schermo no
    from tests.lettore.pdf_sintetico import scrivi_pdf
    p = tmp_path / "a.pdf"
    scrivi_pdf(p, [[(400, 100, "1.234,56"), (50, 100, "CLIENTI"), (50, 130, "BANCA")]], rotazione=90)
    righe = _righe(p)
    assert [w.testo for r in righe for w in r.parole] == ["CLIENTI", "1.234,56", "BANCA"]


# --- Fase 5: scritte a lettere spaziate ---

def test_lettere_spaziate_tornano_parole():
    from importers.lettore.geometria import Parola, _ricompatta_lettere

    def lettere(testo, x, passo=8.6, largo=4.4):
        out = []
        for ch in testo:
            if ch != " ":
                out.append(Parola(x, 100, x + largo, 108, ch))
            x += passo
        return out
    parole = lettere("TOTALE  ATTIVO", 34.2) + [Parola(522, 100, 561, 108, "1.234")]
    assert [p.testo for p in _ricompatta_lettere(parole)] == ["TOTALE", "ATTIVO", "1.234"]


def test_parole_normali_e_due_lettere_restano():
    from importers.lettore.geometria import Parola, _ricompatta_lettere
    parole = [Parola(10, 0, 30, 8, "Fondo"), Parola(34, 0, 38, 8, "A"), Parola(42, 0, 47, 8, "B"),
              Parola(60, 0, 90, 8, "Crediti")]
    assert [p.testo for p in _ricompatta_lettere(parole)] == ["Fondo", "A", "B", "Crediti"]


def test_grassetto_finto_la_parola_ripetuta_conta_una_volta(tmp_path):
    # giro di dicembre 2026: un gestionale stampa il grassetto disegnando ogni parola due volte, spostata di tre
    # decimi di punto. La seconda copia non e' testo: raddoppiava le celle e faceva vedere colonne fantasma.
    from tests.lettore.pdf_sintetico import scrivi_pdf
    p = tmp_path / "grassetto.pdf"
    scrivi_pdf(p, [[(50, 100, "TOTALE"), (50.3, 100.3, "TOTALE"), (400, 100, "9.992,46"), (400.3, 100.3, "9.992,46"),
                    (50, 120, "CASSA"), (400, 120, "10,00"), (430, 120, "10,00")]])
    righe = _righe(p)
    assert [w.testo for w in righe[0].parole] == ["TOTALE", "9.992,46"]
    # due importi uguali in colonne diverse restano due
    assert [w.testo for w in righe[1].parole] == ["CASSA", "10,00", "10,00"]
