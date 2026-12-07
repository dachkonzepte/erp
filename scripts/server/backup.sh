#!/bin/bash
# Sicherung von Datenbank und Dateien des ERP.
# Schreibt zuerst in einen Zwischenordner, prüft beide Dateien
# und verschiebt sie erst dann in den Abholordner der NAS.
# Das Datenbankpasswort kommt aus ~/.pgpass.
#
# Seit 1.11.61 im Repo (NAS-Sicherung N-2, Bauplan NAS 4.1): scripts/server/backup.sh, installiert von Hand als /home/tobias/backup.sh -- dort rufen
# der Zeitplan (02:00 UTC, Ausgabe über systemd-cat ins Journal, Kennung erp-sicherung) und update.sh es auf; pruefe_einheiten.py vergleicht beide.
# Inhalt wie die Fassung vom Server, ohne den Teil der Plantafel (NAS-15), dazu der Status: am Ende und bei jedem Abbruch schreibt status_schreiben()
# nach /var/lib/dk-sicherung/sicherung/status.json -- nur Zeiten, Rückgabe und Stempel (V8), atomar; das ERP liest ihn für den Hinweis auf „Start“.
# Seit 1.11.64: die Art der Sicherung. „--zeitplan“ steht nur in der Zeile des Zeitplans (crontab) -- dann „zeitplan“, jeder andere Aufruf (update.sh, von
# Hand) „hand“. Nur eine gelungene Sicherung aus dem Zeitplan kann auf „Start“ „nicht abgeholt“ auslösen (Korrektur zu 1.11.62-2).
# Seit 1.11.76 (N-3b, Bauplan N-3, NAS-6, Antworten des Betriebs vom 04.12.2026): verschlüsselt mit age für die beiden Empfänger aus
# /etc/dk-sicherung/empfaenger.txt (Schlüssel A im Büro, B außer Haus; ihre privaten Schlüssel nie auf dem Server) -- jeder der beiden öffnet jede Datei
# allein. Abgelegt werden nur db_<Stempel>.sql.gz.age, data_<Stempel>.tar.gz.age und env_<Stempel>.age (neu: /home/tobias/erp/.env, darin
# ERP_SECRET_KEY -- ohne ihn wären TOTP-Geheimnisse, SMTP-Passwort und das Geheimnis für Microsoft 365 nach einer Wiederherstellung unlesbar). Klartext nur
# während des Laufs in backups-unfertig (umask 077), am Ende und bei jedem Abbruch gelöscht. Ohne genau zwei gültige, verschiedene Empfänger bricht die
# Sicherung ab, bevor etwas entsteht; nach dem Verschlüsseln trägt jeder Kopf genau zwei Empfänger. .env wird nie gelesen, nur verschlüsselt.
# Seit 1.11.77 (Frage N3b-1, Antwort des Betriebs vom 07.12.2026: Variante 2): age nur als /usr/local/bin/age -- die Fassung 1.4.0 von der Release-Seite,
# deren Prüfsumme update.sh vergleicht (pruefe_einheiten.py, scripts/server/age.sha256); nur Post-Quanten-Empfänger (age1pq1…), jeder Kopf nur mit
# ML-KEM-768 + X25519. Das Paket aus Ubuntu (1.2.1) kennt diese Schlüssel nicht und wird nie gerufen.
# Seit 1.11.80 (N-3c; NAS-4 und NAS-5 „F2 mit Imagesicherung“, Antworten des Betriebs vom 04.12.2026): die Frist der Sicherungen hält dieses Skript -- im
# Ordner bleiben die täglichen Stände 30 Tage und je Monat ein Stand 12 Monate (frist_anwenden(), nach dem Stempel im Namen). Das NAS spiegelt den Ordner
# (Imagesicherung: was hier fehlt, löscht es auch dort) und hält 30 Tage Schnappschüsse -- zusammen höchstens 13 Monate (so in der Datenschutzerklärung).
set -euo pipefail
umask 077
# fester Suchpfad: crontab kennt nur /usr/bin:/bin
export PATH=/usr/local/bin:/usr/bin:/bin

STAMP=$(date +%Y%m%d-%H%M%S)
BEGINN=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ZIEL=/home/tobias/backups
TMP=/home/tobias/backups-unfertig
STATUS=/var/lib/dk-sicherung/sicherung/status.json
EMPFAENGER=/etc/dk-sicherung/empfaenger.txt
ENV_DATEI=/home/tobias/erp/.env
AGE=/usr/local/bin/age
if [ "${1:-}" = "--zeitplan" ]; then ART=zeitplan; else ART=hand; fi

# Status: letzte Sicherung (Art, Beginn, Ende, Rückgabe, Stempel), die letzte gelungene und die letzte gelungene aus dem Zeitplan -- die beiden aus dem alten
# Status, wenn dieser Lauf sie nicht ersetzt. Ein Fehler hier ändert die Rückgabe der Sicherung nicht -- er steht nur im Journal.
status_schreiben() {
    python3 -I - "$STATUS" "$BEGINN" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" "$STAMP" "$ART" <<'PY'
import json, os, re, sys
pfad, beginn, ende, rc, stempel, art = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5], sys.argv[6]
zeit = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


def lauf(g):
    if isinstance(g, dict) and all(isinstance(g.get(k), str) and zeit.fullmatch(g[k]) for k in ("beginn", "ende")) \
            and isinstance(g.get("stempel"), str) and re.fullmatch(r"[0-9]{8}-[0-9]{6}", g["stempel"]):
        return {"beginn": g["beginn"], "ende": g["ende"], "stempel": g["stempel"]}
    return None


alt = {}
try:
    with open(pfad, encoding="ascii") as f:
        alt = json.load(f)
except (OSError, ValueError):
    pass
if not isinstance(alt, dict):
    alt = {}
gelungen, zeitplan = lauf(alt.get("gelungen")), lauf(alt.get("zeitplan"))
letzte = {"art": art, "beginn": beginn, "ende": ende, "rc": rc, "stempel": stempel}
if rc == 0:
    gelungen = {"beginn": beginn, "ende": ende, "stempel": stempel}
    if art == "zeitplan":
        zeitplan = dict(gelungen)
neu = f"{pfad}.{os.getpid()}.neu"
with open(neu, "w", encoding="ascii", newline="\n") as f:
    f.write(json.dumps({"fassung": 1, "letzte": letzte, "gelungen": gelungen, "zeitplan": zeitplan}, sort_keys=True) + "\n")
    f.flush()
    os.fsync(f.fileno())
os.chmod(neu, 0o644)
os.replace(neu, pfad)
PY
}
# Empfänger: genau zwei verschiedene Zeilen „age1pq1…“ (Post-Quanten, seit 1.11.77; Kommentare mit „#“ und leere Zeilen zählen nicht; kein CR, kein
# Leerzeichen), $AGE ist da, und age verschlüsselt für beide zusammen. Die Form prüft Python auf den rohen Bytes, dieselbe Regel wie
# pruefe_einheiten.py::empfaenger_bereit() (grep behandelt ein CR je nach System anders).
empfaenger_pruefen() {
    if [ ! -f "$EMPFAENGER" ]; then
        echo "FEHLER: Empfänger der Verschlüsselung fehlen ($EMPFAENGER) -- Sicherung $STAMP nicht angelegt" >&2
        return 1
    fi
    if ! python3 -I - "$EMPFAENGER" <<'PY'
import re, sys
with open(sys.argv[1], "rb") as f:
    zeilen = [z for z in f.read().split(b"\n") if z.strip() and not z.startswith(b"#")]
sys.exit(0 if len(zeilen) == 2 and len(set(zeilen)) == 2 and all(re.fullmatch(rb"age1pq1[0-9a-z]+", z) for z in zeilen) else 1)
PY
    then
        echo "FEHLER: $EMPFAENGER braucht genau zwei verschiedene Post-Quanten-Empfänger (age1pq1…) -- Sicherung $STAMP nicht angelegt" >&2
        return 1
    fi
    if [ ! -x "$AGE" ]; then
        echo "FEHLER: $AGE fehlt (age 1.4.0 von der Release-Seite) -- Sicherung $STAMP nicht angelegt" >&2
        return 1
    fi
    if ! printf 'probe' | "$AGE" -R "$EMPFAENGER" > /dev/null; then
        echo "FEHLER: age verschlüsselt nicht für die Empfänger aus $EMPFAENGER -- Sicherung $STAMP nicht angelegt" >&2
        return 1
    fi
}

# Nach dem Verschlüsseln: jede Datei beginnt mit dem Kopf von age und nennt genau zwei Empfänger, beide ML-KEM-768 + X25519 (seit 1.11.77).
kopf_pruefen() {
    python3 -I - "$@" <<'PY'
import sys
for pfad in sys.argv[1:]:
    with open(pfad, "rb") as f:
        zeilen = f.read(65536).split(b"\n")
    typen, ende = [], False
    for z in zeilen[1:]:
        if z.startswith(b"--- "):
            ende = True
            break
        if z.startswith(b"-> "):
            typen.append(z.split(b" ")[1])
    if zeilen[0] != b"age-encryption.org/v1" or not ende or typen != [b"mlkem768x25519", b"mlkem768x25519"]:
        sys.stderr.buffer.write(f"FEHLER: {pfad} ist nicht für genau zwei Post-Quanten-Empfänger verschlüsselt\n".encode("utf-8"))
        sys.exit(1)
PY
}

# Frist (seit 1.11.80): nur nach einer gelungenen Sicherung, als letzter Schritt. Gerechnet nach dem Stempel im Namen (UTC wie STAMP), nicht nach der Zeit
# der Datei -- eine Sicherung ist db_<Stempel>.sql.gz.age, data_<Stempel>.tar.gz.age und env_<Stempel>.age. Eine bleibt, solange ihr Tag weniger als
# 30 Tage vor dem Tag dieses Laufs liegt (heute und die 29 Tage davor), oder als Monatsstand, solange ihr Monat weniger als 12 Monate vor dem Monat dieses
# Laufs liegt. Monatsstand = die älteste vollständige Sicherung des Monats (alle drei Dateien; eine unvollständige ist nie Monatsstand). Alles andere im
# Ordner -- die Sicherungen im Klartext von vor 1.11.76, fremde Namen, Unterordner -- wie bis 1.11.79 nach 14 Tagen (Zeit der Datei, wie find -mtime +14).
# Links folgt sie nicht und löscht sie nicht (wie find -type f). Gelöscht wird nur, wenn die Sicherung dieses Laufs vollständig im Ordner liegt; sonst
# Abbruch ohne zu löschen. Schreibt nichts auf stdout (dort steht nur „Backup fertig“).
frist_anwenden() {
    python3 -I - "$ZIEL" "$STAMP" <<'PY'
import os, re, sys, time
from datetime import datetime

ziel, stempel = sys.argv[1], sys.argv[2]
TAGE, MONATE, SONST_TAGE = 30, 12, 14
ENDUNG = {"db": ".sql.gz.age", "data": ".tar.gz.age", "env": ".age"}
NAME = re.compile(r"(db|data|env)_([0-9]{8}-[0-9]{6})(\.sql\.gz\.age|\.tar\.gz\.age|\.age)")


def tag_aus(st):
    try:
        return datetime.strptime(st, "%Y%m%d-%H%M%S").date()
    except ValueError:
        return None


def abbruch(text):
    sys.stderr.buffer.write(f"FEHLER: {text}\n".encode("utf-8"))
    sys.exit(1)


heute = tag_aus(stempel)
if heute is None:
    abbruch(f"Stempel {stempel} ist kein Datum -- Frist nicht angewandt, nichts gelöscht")
staende, sonst = {}, []
for eintrag in os.scandir(ziel):
    if eintrag.is_symlink():
        continue
    if eintrag.is_dir():
        for oben, _ordner, dateien in os.walk(eintrag.path):
            sonst.extend(os.path.join(oben, d) for d in dateien if not os.path.islink(os.path.join(oben, d)))
        continue
    if not eintrag.is_file():
        continue
    m = NAME.fullmatch(eintrag.name)
    if m and ENDUNG[m.group(1)] == m.group(3) and tag_aus(m.group(2)) is not None:
        staende.setdefault(m.group(2), {})[m.group(1)] = eintrag.path
    else:
        sonst.append(eintrag.path)
if len(staende.get(stempel, {})) != 3:
    abbruch(f"Sicherung {stempel} liegt nicht vollständig in {ziel} -- Frist nicht angewandt, nichts gelöscht")

monatsstand = {}
for st in sorted(s for s, teile in staende.items() if len(teile) == 3):
    monatsstand.setdefault(st[:6], st)
for st, teile in sorted(staende.items()):
    tag = tag_aus(st)
    alter = (heute - tag).days
    monate = (heute.year * 12 + heute.month) - (tag.year * 12 + tag.month)
    if alter < TAGE or (monatsstand.get(st[:6]) == st and monate < MONATE):
        continue
    for pfad in teile.values():
        os.remove(pfad)
jetzt = time.time()
for pfad in sonst:
    try:
        if (jetzt - os.lstat(pfad).st_mtime) // 86400 > SONST_TAGE:
            os.remove(pfad)
    except FileNotFoundError:
        pass
PY
}

trap 'echo "FEHLER: Sicherung $STAMP in Zeile $LINENO abgebrochen" >&2' ERR
# am Ende und bei jedem Abbruch: was dieser Lauf in backups-unfertig liegen ließ (Klartext wie Verschlüsseltes) sofort weg, dann der Status
trap 'rc=$?; trap - ERR; rm -f -- "$TMP"/*_"$STAMP".* || true; status_schreiben "$rc" || echo "WARNUNG: Status der Sicherung $STAMP nicht geschrieben" >&2; exit "$rc"' EXIT

# 0. Empfänger und .env prüfen -- vor allem anderen: ohne sie entsteht nichts
empfaenger_pruefen
if [ ! -r "$ENV_DATEI" ]; then
    echo "FEHLER: $ENV_DATEI fehlt oder ist nicht lesbar -- Sicherung $STAMP nicht angelegt" >&2
    exit 1
fi

mkdir -p "$ZIEL" "$TMP"
find "$TMP" -type f -mmin +120 -delete

# 1. Datenbank sichern, auf Vollständigkeit prüfen, komprimieren (gzip ersetzt den Klartext)
pg_dump -w -h localhost -U erp dachkonzepte > "$TMP/db_$STAMP.sql"
if ! tail -n 20 "$TMP/db_$STAMP.sql" | grep "PostgreSQL database dump complete" > /dev/null; then
    echo "FEHLER: Datenbankauszug $STAMP unvollständig" >&2
    exit 1
fi
gzip -n "$TMP/db_$STAMP.sql"
gzip -t "$TMP/db_$STAMP.sql.gz"

# 2. Dateien sichern und Archiv prüfen.
#    tar meldet Code 1, wenn sich eine Datei beim Lesen ändert
#    (etwa das Outlook-Protokoll). Das Archiv ist dann trotzdem gültig.
tar czf "$TMP/data_$STAMP.tar.gz" -C /home/tobias erp-data || [ $? -eq 1 ]
gzip -t "$TMP/data_$STAMP.tar.gz"

# 3. Verschlüsseln für beide Empfänger, den Klartext gleich danach löschen; dazu .env (nur verschlüsselt), dann die Köpfe prüfen
for datei in "db_$STAMP.sql.gz" "data_$STAMP.tar.gz"; do
    "$AGE" -R "$EMPFAENGER" -o "$TMP/$datei.age" "$TMP/$datei"
    rm -f -- "$TMP/$datei"
done
"$AGE" -R "$EMPFAENGER" -o "$TMP/env_$STAMP.age" "$ENV_DATEI"
kopf_pruefen "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age"

# 4. Lesezugriff für die NAS setzen, erst dann in den Abholordner
chmod 640 "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age"
setfacl -m u:nasbackup:r "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age"
mv "$TMP/db_$STAMP.sql.gz.age" "$TMP/data_$STAMP.tar.gz.age" "$TMP/env_$STAMP.age" "$ZIEL/"

# 5. Frist (seit 1.11.80): 30 tägliche Stände, je Monat ein Stand 12 Monate; anderes nach 14 Tagen (bis 1.11.79: alles nach 14 Tagen, find -mtime +14)
frist_anwenden

echo "Backup fertig: $STAMP"
