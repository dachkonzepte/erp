"""Router: Stand des Betriebs für den Admin (seit 1.11.62, NAS-Sicherung N-2) -- die Warnungen der Sicherung für den Hinweis auf „Start“.

Nur der Admin (Bauplan NAS 4.5). Die Gründe kommen fertig vom Server (app/sicherung.py), die Seite setzt sie nur über textContent ein.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AppUser
from ..permissions import ROLE_ADMIN, require_min_role
from ..schemas import SicherungOut
from ..sicherung import gruende_mit_mail

router = APIRouter()
_admin_dep = Depends(require_min_role(ROLE_ADMIN))


@router.get("/api/betrieb/sicherung", response_model=SicherungOut)
def get_sicherung(db: Session = Depends(get_db, scope="function"), _admin: AppUser = _admin_dep):
    """Ob die Überwachung eingerichtet ist und was an der Sicherung nicht stimmt -- je Grund Art und fester Text."""
    eingerichtet, liste = gruende_mit_mail(db)
    return {"eingerichtet": eingerichtet, "gruende": [{"art": g.art, "text": g.text} for g in liste]}
