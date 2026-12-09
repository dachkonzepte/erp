"""Router: Stand des Betriebs für den Admin (seit 1.11.62, NAS-Sicherung N-2) -- die Warnungen der Sicherung für den Hinweis auf „Start“.

Nur der Admin (Bauplan NAS 4.5). Die Gründe kommen fertig vom Server (app/sicherung.py), die Seite setzt sie nur über textContent ein. Seit 1.11.81 (N-3c,
NAS-7) dazu der Hinweis „Meldungen des NAS ansehen“ (app/nas_meldungen.py) -- in derselben Antwort, „Erledigt“ antwortet mit dem neuen Stand. Seit 1.11.85
die Warnungen zu den Zertifikaten (app/zertifikate.py) -- eigener Hinweis „Zertifikate“, eigene Antwort.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AppUser
from ..permissions import ROLE_ADMIN, require_min_role
from .. import nas_meldungen, zertifikate
from ..schemas import NasMeldungenErledigtIn, SicherungOut, ZertifikateOut
from ..sicherung import gruende_mit_mail

router = APIRouter()
_admin_dep = Depends(require_min_role(ROLE_ADMIN))


@router.get("/api/betrieb/sicherung", response_model=SicherungOut)
def get_sicherung(db: Session = Depends(get_db, scope="function"), _admin: AppUser = _admin_dep):
    """Ob die Überwachung eingerichtet ist und was an der Sicherung nicht stimmt -- je Grund Art und fester Text; seit 1.11.81 dazu der Hinweis
    „Meldungen des NAS ansehen“ (Woche und Text, sonst leer)."""
    return _stand(db)


def _stand(db: Session) -> dict:
    eingerichtet, liste = gruende_mit_mail(db)
    return {"eingerichtet": eingerichtet, "gruende": [{"art": g.art, "text": g.text} for g in liste], **nas_meldungen.stand(db)}


@router.post("/api/betrieb/nas-meldungen/erledigt", response_model=SicherungOut)
def post_nas_meldungen_erledigt(eingabe: NasMeldungenErledigtIn, db: Session = Depends(get_db, scope="function"), _admin: AppUser = _admin_dep):
    """Seit 1.11.81 (NAS-7): „Erledigt“ für die Woche, die der Hinweis zeigte -- einmal für alle Admins; eine andere als die laufende 409 (die Seite war
    von letzter Woche), schon erledigt nichts. Antwort: der neue Stand."""
    try:
        nas_meldungen.erledigen(db, eingabe.woche, user_id=_admin.id, user_name=_admin.display_name)
    except (nas_meldungen.WocheVorbei, nas_meldungen.NichtEingerichtet) as e:
        raise HTTPException(status_code=409, detail=str(e))
    return _stand(db)


@router.get("/api/betrieb/zertifikate", response_model=ZertifikateOut)
def get_zertifikate(db: Session = Depends(get_db, scope="function"), _admin: AppUser = _admin_dep):
    """Seit 1.11.85: ob die Prüfung der Zertifikate eingerichtet ist und was nicht stimmt -- je Grund Art und fester Text."""
    eingerichtet, liste = zertifikate.gruende_mit_mail(db)
    return {"eingerichtet": eingerichtet, "gruende": [{"art": g.art, "text": g.text} for g in liste]}
