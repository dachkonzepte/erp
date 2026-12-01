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
set -euo pipefail
umask 077

STAMP=$(date +%Y%m%d-%H%M%S)
BEGINN=$(date -u +%Y-%m-%dT%H:%M:%SZ)
ZIEL=/home/tobias/backups
TMP=/home/tobias/backups-unfertig
STATUS=/var/lib/dk-sicherung/sicherung/status.json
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
trap 'echo "FEHLER: Sicherung $STAMP in Zeile $LINENO abgebrochen" >&2' ERR
trap 'rc=$?; trap - ERR; status_schreiben "$rc" || echo "WARNUNG: Status der Sicherung $STAMP nicht geschrieben" >&2; exit "$rc"' EXIT

mkdir -p "$ZIEL" "$TMP"
find "$TMP" -type f -mmin +120 -delete

# 1. Datenbank sichern und auf Vollständigkeit prüfen
pg_dump -w -h localhost -U erp dachkonzepte > "$TMP/db_$STAMP.sql"
if ! tail -n 20 "$TMP/db_$STAMP.sql" | grep "PostgreSQL database dump complete" > /dev/null; then
    echo "FEHLER: Datenbankauszug $STAMP unvollständig" >&2
    exit 1
fi

# 2. Dateien sichern und Archiv prüfen.
#    tar meldet Code 1, wenn sich eine Datei beim Lesen ändert
#    (etwa das Outlook-Protokoll). Das Archiv ist dann trotzdem gültig.
tar czf "$TMP/data_$STAMP.tar.gz" -C /home/tobias erp-data || [ $? -eq 1 ]
gzip -t "$TMP/data_$STAMP.tar.gz"

# 3. Lesezugriff für die NAS setzen, erst dann in den Abholordner
chmod 640 "$TMP/db_$STAMP.sql" "$TMP/data_$STAMP.tar.gz"
setfacl -m u:nasbackup:r "$TMP/db_$STAMP.sql" "$TMP/data_$STAMP.tar.gz"
mv "$TMP/db_$STAMP.sql" "$TMP/data_$STAMP.tar.gz" "$ZIEL/"

# 4. Sicherungen älter als 14 Tage entfernen
find "$ZIEL" -type f -mtime +14 -delete

echo "Backup fertig: $STAMP"
