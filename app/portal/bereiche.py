"""Die Bereiche des Kundenportals als fertige Texte (seit 1.11.45, Stufe P2e, Teil 3; Bauplan P2, B10; Entwürfe P2, Seiten 1–5).

Die Funktionen der Datenbank liefern Zeilen (app/portal/unterlagen.py, app/portal/schaufenster.py); hier wird daraus, was die Seite zeigt -- jede Zahl und jeder
Text kommt vom Server, die Seite setzt ihn nur als Text (textContent). Nichts hier liest die Datenbank; reine Funktionen, ohne Datenbank testbar.

- Gruppe: „Auftrag <Nummer> · <Betreff>“, darunter die Adresse; ohne Auftrag die Adresse, darunter „ohne bestimmten Auftrag“; ohne beides „Allgemeine
  Unterlagen“ (am Ende) -- dieselbe Regel wie im ERP (app/portal_freigaben.py::gruppe_text(), tests/test_v835 vergleicht beide); unter „Fotos“ heißt diese
  Gruppe seit 1.11.47 „Allgemeine Fotos“.
- Beträge deutsch mit Tausenderpunkt („2.380,00 €“), Daten „20.11.2026“, Stand in Berlin („heute, 14:05 Uhr“ bzw. „26.11.2026, 9:12 Uhr“), älter als eine
  Stunde: alt (Hinweis auf der Seite).
- Zustand einer Rechnung (Entwurf Seite 5): Kennzeichen und Hinweis -- „fällig seit“ statt „fällig am“, wenn überfällig; keine roten Warnfarben. Seit
  1.11.68 (P2g-6) trägt jeder Hinweis, ob er in der Warnfarbe steht: nur „fällig seit …“ (bis dahin alle Hinweise, auch „fällig am“ und „noch offen“).
  Seit 1.11.71 (P2g-N3) ebenso das Kennzeichen „offen“ bzw. „teilweise bezahlt“: in der Signalfarbe nur, wenn „fällig seit …“ darunter steht, sonst
  neutral; der Zähler „N offen“ der Kachel „Rechnungen“ nur, wenn die zuerst fällige Rechnung fällig seit ist (`faellig_seit`).
- Seit 1.11.68 (P2g-4): „Zuletzt: …“ der Übersicht nennt das Datum nur einmal -- steht es schon im Titel („Pläne vom 03.12.2026“), kein „vom …“ dahinter.
- Seit 1.11.99 (Arbeitsliste Nr. 9, Entscheidung des Betriebs vom 11.12.2026): jede Gruppe der Unterlagen und Fotos trägt einen Hinweis (`hinweis`,
  sonst leer) -- an der Gruppe eines heute stornierten Auftrags „Auftrag storniert am TT.MM.JJJJ“ (ohne Historie „Auftrag storniert“,
  storno_hinweis()); die Unterlagen bleiben sichtbar. Die Spalten storniert und storniert_am liefert nur portal_unterlagen(); die Gruppen der
  Rechnungen und Termine bleiben ohne den Schlüssel.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from ..berlin_time import to_berlin

ALLGEMEIN = "Allgemeine Unterlagen"
ALLGEMEIN_FOTOS = "Allgemeine Fotos"  # seit 1.11.47: so heißt die Gruppe ohne Auftrag und Objekt unter „Fotos“
OHNE_AUFTRAG = "ohne bestimmten Auftrag"
WOCHENTAG = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
MONAT = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
MONAT_KURZ = ("Jan.", "Feb.", "März", "Apr.", "Mai", "Juni", "Juli", "Aug.", "Sept.", "Okt.", "Nov.", "Dez.")
STAND_ALT = timedelta(hours=1)

# Art einer Unterlage in Worten (Entwurf Seite 2) -- Rechnungen und Mahnungen stehen unter „Rechnungen“, Fotos unter „Fotos“
ART_TEXT = {"angebot": "Angebot", "auftrag": "Auftragsbestätigung", "vertrag": "Vertrag", "abnahmeprotokoll": "Protokoll", "einsatzbericht": "Einsatzbericht",
            "brief": "Brief", "checkliste": "Protokoll", "dokument": "Dokument"}
NICHT_UNTER_UNTERLAGEN = ("rechnung", "mahnung", "foto")

# Zustand einer Rechnung -> (Kennzeichen, Farbe); Farben ohne Rot (Entwurf Seite 5)
# seit 1.11.71 (P2g-N3): „offen“ und „teilweise bezahlt“ neutral -- in der Signalfarbe (warn) erst ab „fällig seit“ (_zustand())
ZUSTAND = {"offen": ("offen", "neutral"), "teilweise_bezahlt": ("teilweise bezahlt", "neutral"), "bezahlt": ("bezahlt", "ok"), "guthaben": ("Guthaben", "info"),
           "enthalten": ("in Schlussrechnung enthalten", "neutral"), "storniert": ("storniert", "neutral"), "storno": ("Storno", "neutral")}


def geld(betrag) -> str:
    """„2.380,00 €“, negativ „-380,80 €“ -- kaufmännisch auf den Cent."""
    d = Decimal(str(betrag)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    zeichen = "-" if d < 0 else ""
    ganz, cent = f"{abs(d):.2f}".split(".")
    gruppen = []
    while len(ganz) > 3:
        gruppen.insert(0, ganz[-3:])
        ganz = ganz[:-3]
    gruppen.insert(0, ganz)
    return f"{zeichen}{'.'.join(gruppen)},{cent} €"


def datum(tag: date | None) -> str:
    return tag.strftime("%d.%m.%Y") if tag else ""


def stand(am: datetime | None, jetzt: datetime) -> dict:
    """am, jetzt: naive UTC (wie die Datenbank). {"text": „heute, 14:05 Uhr“ | „26.11.2026, 9:12 Uhr“ | None, "alt": älter als eine Stunde oder nie}."""
    if am is None:
        return {"text": None, "alt": True}
    b, h = to_berlin(am), to_berlin(jetzt)
    uhr = f"{b.hour}:{b.minute:02d} Uhr"
    return {"text": f"heute, {uhr}" if b.date() == h.date() else f"{datum(b.date())}, {uhr}", "alt": jetzt - am > STAND_ALT}


def gruppe(auftrag: str | None, betreff: str | None, objekt: str | None, allgemein: str = ALLGEMEIN) -> tuple[str, str]:
    betreff = (betreff or "").strip()
    if auftrag:
        return (f"Auftrag {auftrag} · {betreff}" if betreff else f"Auftrag {auftrag}"), objekt or ""
    if objekt:
        return objekt, OHNE_AUFTRAG
    return allgemein, OHNE_AUFTRAG


def storno_hinweis(auftrag: str | None, storniert: bool | None, am: date | None) -> str:
    """Seit 1.11.99 (Arbeitsliste Nr. 9): der Hinweis an der Gruppe eines heute stornierten Auftrags -- „Auftrag storniert am 03.12.2026“, ohne Tag (vor
    1.9.124 storniert, keine Historie) „Auftrag storniert“; sonst leer. Dieselbe Regel im ERP (app/portal_freigaben.py::storno_hinweis(), tests/test_v835)."""
    if not auftrag or not storniert:
        return ""
    return f"Auftrag storniert am {datum(am)}" if am else "Auftrag storniert"


def mit_datum(titel: str, tag: date | None) -> str:
    """Seit 1.11.68 (P2g-4): „<Titel> vom <Datum>“ -- außer das Datum steht schon im Titel (die Vorschläge des ERP für Dateien, Fotos, Briefe und Berichte
    lauten „… vom 03.12.2026“) oder es gibt keins; bis 1.11.67 stand es dann zweimal da („Pläne vom 03.12.2026 vom 03.12.2026“)."""
    d = datum(tag)
    return titel if not d or d in titel else f"{titel} vom {d}"


def zahl_text(n: int, eins: str, viele: str) -> str:
    return f"{n} {eins if n == 1 else viele}"


def tage(von: date, bis: date, *, kurz: bool = False) -> str:
    """„Mo 7. – Mi 9. Dezember“, „Fr 11. Dezember“, über den Monat „Mo 30. November – Mi 2. Dezember“; kurz mit „Dez.“ (Übersicht)."""
    monat = MONAT_KURZ if kurz else MONAT

    def tag(d: date, mit_monat: bool) -> str:
        return f"{WOCHENTAG[d.weekday()]} {d.day}." + (f" {monat[d.month - 1]}" if mit_monat else "")

    if von == bis:
        return tag(von, True)
    if (von.year, von.month) == (bis.year, bis.month):
        return f"{tag(von, False)} – {tag(bis, True)}"
    return f"{tag(von, True)} – {tag(bis, True)}"


def _gruppen(zeilen: list[dict], schluessel, allgemein: str = ALLGEMEIN, *, mit_hinweis: bool = False) -> list[dict]:
    """Zeilen je Gruppe in der Reihenfolge des ersten Auftretens; die allgemeine Gruppe („Allgemeine Unterlagen“ bzw. „Allgemeine Fotos“) am Ende.
    Seit 1.11.99 mit_hinweis (Unterlagen und Fotos): je Gruppe der Hinweis aus storno_hinweis()."""
    gruppen: dict[tuple, dict] = {}
    for z in zeilen:
        titel, unter = gruppe(z.get("auftrag"), z.get("betreff"), z.get("objekt"), allgemein)
        kopf = {"titel": titel, "unter": unter}
        if mit_hinweis:
            kopf["hinweis"] = storno_hinweis(z.get("auftrag"), z.get("storniert"), z.get("storniert_am"))
        gruppen.setdefault(tuple(kopf.values()), {**kopf, "zeilen": []})["zeilen"].append(schluessel(z))
    return sorted(gruppen.values(), key=lambda g: g["titel"] == allgemein)


# --- Unterlagen und Fotos (portal_unterlagen) ---------------------------------------------------------------------------------------------------------

def unterlagen(zeilen: list[dict]) -> dict:
    """Die Liste (neueste zuerst, wie die Funktion sie liefert) geteilt: Unterlagen (ohne Rechnungen, Mahnungen, Fotos) und Fotos, je in Gruppen."""
    papier = [z for z in zeilen if z["art"] not in NICHT_UNTER_UNTERLAGEN]
    fotos = [z for z in zeilen if z["art"] == "foto"]
    u = _gruppen(papier, lambda z: {"freigabe": z["freigabe"], "titel": z["titel"], "art": z["art"], "art_text": ART_TEXT.get(z["art"], "Dokument"),
                                    "datum": datum(z["datum"])}, mit_hinweis=True)
    for g in u:
        g["zahl_text"] = zahl_text(len(g["zeilen"]), "Unterlage", "Unterlagen")
    f = _gruppen(fotos, lambda z: {"freigabe": z["freigabe"], "titel": z["titel"], "datum": datum(z["datum"]),
                                   "bildtext": " · ".join(t for t in (f"Auftrag {z['auftrag']}" if z.get("auftrag") else "", datum(z["datum"])) if t)},
                 ALLGEMEIN_FOTOS, mit_hinweis=True)
    for g in f:
        g["zahl_text"] = zahl_text(len(g["zeilen"]), "Foto", "Fotos")
    return {"unterlagen": u, "fotos": f}


# --- Rechnungen (portal_rechnungen) ---------------------------------------------------------------------------------------------------------------

def _zustand(z: dict) -> dict:
    """Kennzeichen, Farbe und Hinweis einer Rechnung (Entwurf Seite 5)."""
    if z["zustand"] is None or z["zustand"] not in ZUSTAND:
        return {"kennzeichen": None, "farbe": None, "hinweis": []}
    text, farbe = ZUSTAND[z["zustand"]]
    if z["zustand"] == "guthaben":
        text = f"Guthaben {geld(z['offen'])}"
    elif z["zustand"] == "storno" and z["bezug"]:
        text = f"Storno zu {z['bezug']}"
    hinweis = []
    if z["zustand"] in ("offen", "teilweise_bezahlt"):
        if z["faellig"] and z["ueberfaellig"]:
            farbe = "warn"  # seit 1.11.71 (P2g-N3): wie der Hinweis „fällig seit“
        if z["zustand"] == "teilweise_bezahlt":
            hinweis.append({"text": f"noch offen {geld(z['offen'])}", "warn": False})
        if z["faellig"]:
            # seit 1.11.68 (P2g-6): die Warnfarbe erst ab „fällig seit“
            hinweis.append({"text": f"fällig seit {datum(z['faellig'])}", "warn": True} if z["ueberfaellig"]
                           else {"text": f"fällig am {datum(z['faellig'])}", "warn": False})
    return {"kennzeichen": text, "farbe": farbe, "hinweis": hinweis}


def rechnungen(zeilen: list[dict]) -> dict:
    """Je Auftrag die Rechnungen (neueste zuerst), jede Mahnung unter ihrer Rechnung (sonst als eigene Zeile); dazu offen insgesamt."""
    rech = [z for z in zeilen if z["art"] == "rechnung"]
    mahn = [z for z in zeilen if z["art"] == "mahnung"]
    unter: dict[int, list] = {}
    for m in mahn:
        if m["zu_freigabe"] in {r["freigabe"] for r in rech}:
            unter.setdefault(m["zu_freigabe"], []).append({"freigabe": m["freigabe"], "titel": m["titel"], "datum": datum(m["datum"])})

    def zeile(z: dict) -> dict:
        if z["art"] == "mahnung":
            return {"freigabe": z["freigabe"], "art": "mahnung", "titel": z["titel"], "nummer": z["nummer"] or "", "datum": datum(z["datum"]),
                    "betrag": None, "kennzeichen": None, "farbe": None, "hinweis": [], "mahnungen": []}
        return {"freigabe": z["freigabe"], "art": "rechnung", "titel": z["titel"], "nummer": z["nummer"] or "", "datum": datum(z["datum"]),
                "betrag": geld(z["betrag"]) if z["betrag"] is not None else None, **_zustand(z),
                "mahnungen": sorted(unter.get(z["freigabe"], []), key=lambda m: m["freigabe"])}

    allein = [m for m in mahn if m["zu_freigabe"] not in {r["freigabe"] for r in rech}]
    gruppen = _gruppen(rech + allein, zeile)
    for g in gruppen:
        g["zahl_text"] = zahl_text(sum(1 for z in g["zeilen"] if z["art"] == "rechnung"), "Rechnung", "Rechnungen")
    offen = sum((Decimal(str(z["offen"])) for z in rech if z["zustand"] in ("offen", "teilweise_bezahlt") and z["offen"]), Decimal("0"))
    return {"gruppen": gruppen, "offen": geld(offen) if offen > 0 else None, "alles_bezahlt": bool(rech) and offen <= 0}


# --- Termine (portal_termine) ---------------------------------------------------------------------------------------------------------------------

def termine(zeilen: list[dict], heute: date) -> dict:
    """Je Auftrag die festen Tage: kommende (enden heute oder später, „heute“ gekennzeichnet) und vergangene (die jüngsten zuerst)."""
    kommend = [z for z in zeilen if z["bis"] >= heute]
    vorbei = sorted((z for z in zeilen if z["bis"] < heute), key=lambda z: z["von"], reverse=True)

    def eintrag(z: dict) -> dict:
        n = (z["bis"] - z["von"]).days + 1
        return {"wann": tage(z["von"], z["bis"]), "dauer": zahl_text(n, "Tag", "Tage"), "heute": z["von"] <= heute <= z["bis"]}

    return {"kommend": _gruppen(kommend, eintrag), "vergangen": _gruppen(vorbei, eintrag)}


# --- Übersicht (portal_uebersicht) ----------------------------------------------------------------------------------------------------------------

def uebersicht(z: dict, heute: date | None = None) -> dict:
    """Die vier Kacheln der Startseite (Entwurf Seite 1) aus der einen Zeile. Seit 1.11.46 „fällig seit“, wenn die zuerst fällige überfällig ist (heute in
    Berlin) -- wie auf der Seite „Rechnungen“."""
    einsatz = None
    if z["einsatz_von"]:
        wo = " · ".join(t for t in ((z["einsatz_betreff"] or "").strip(), z["einsatz_objekt"] or "") if t)
        einsatz = {"wann": tage(z["einsatz_von"], z["einsatz_bis"], kurz=True), "wo": wo}
    faellig, seit = None, False
    if z["faellig_nummer"] or z["faellig_titel"]:
        seit = heute is not None and z["faellig_am"] is not None and z["faellig_am"] < heute
        faellig = " ".join(t for t in (z["faellig_titel"], z["faellig_nummer"]) if t) + (
            f", fällig {'seit' if seit else 'am'} {datum(z['faellig_am'])}" if z["faellig_am"] else "")
    return {
        "rechnungen": {"offen": z["offen_anzahl"], "betrag": geld(z["offen_summe"]) if z["offen_anzahl"] else None, "faellig": faellig,
                       "faellig_seit": bool(seit and z["offen_anzahl"] and z["faellig_am"])},  # seit 1.11.71: der Zähler in der Signalfarbe
        "einsatz": einsatz,
        "unterlagen": {"zahl": z["unterlagen"], "zuletzt": mit_datum(z["unterlage_titel"], z["unterlage_datum"]) if z["unterlage_titel"] else None},
        "fotos": {"zahl": z["fotos"], "zuletzt": datum(z["foto_am"]) if z["foto_am"] else None},
    }
