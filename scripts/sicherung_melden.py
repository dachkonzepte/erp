"""Mail an die Admins, wenn an der NAS-Sicherung oder (seit 1.11.85) an den Zertifikaten etwas nicht stimmt (seit 1.11.62, Runde N-2; Bauplan NAS 4.6;
Archive „NAS-Sicherung“ und „Zertifikate“).

Ein Lauf von app/sicherung.py::melden() und app/zertifikate.py::melden(): dieselben Gründe wie die Hinweise auf „Start“, je Grund höchstens eine Mail am
Tag (Schlüssel im Versandprotokoll), an die E-Mail auf der Mitarbeiterkarte jedes aktiven Admin-Kontos; läuft alles, keine Mail. Auf dem Server über den
systemd-Timer scripts/server/erp-sicherung.timer (stündlich zur zehnten Minute); die Einheit lädt vorher .env.

Ohne DATABASE_URL bricht das Skript ab (Rückgabe 2) -- app/database.py fiele sonst still auf eine SQLite-Datei zurück (Vorfall 1 in CLAUDE.md). Rückgabe
0: gelaufen (auch ohne Grund, ohne Adresse oder mit schon gesendeter Mail); 1: eine Mail ist gescheitert (steht im Versandprotokoll). Protokolliert nur
Zähler -- nie Adressen oder Texte.
"""

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logger = logging.getLogger("scripts.sicherung_melden")


def _protokoll(was: str, erg: dict) -> None:
    logger.info("%s geprüft: %s Gründe, %s Mails gesendet, %s heute schon, %s gescheitert%s", was, erg["gruende"], erg["gesendet"], erg["schon"],
                erg["fehler"], " -- keine Adresse eines Admins" if erg["ohne_adresse"] else "")


def main() -> int:
    if not os.environ.get("DATABASE_URL"):
        print("DATABASE_URL fehlt -- .env laden (set -a; source .env; set +a). Nichts gesendet.", file=sys.stderr)
        return 2
    from app import sicherung, zertifikate
    from app.database import SessionLocal
    from app.logging_config import configure_logging

    configure_logging()
    db = SessionLocal()
    try:
        erg = sicherung.melden(db)
        _protokoll("Sicherung", erg)
        erg_z = zertifikate.melden(db)                      # seit 1.11.85
        _protokoll("Zertifikate", erg_z)
    finally:
        db.close()
    return 1 if erg["fehler"] or erg_z["fehler"] else 0


if __name__ == "__main__":
    sys.exit(main())
