"""1.11.99 (Arbeitsliste Nr. 12, Entscheidung 11.12.2026): der Stundenzettel der Monteurin (app/field_timesheet_pdf.py) druckt unter
„Personalnummer“ die Personalnummer für DATEV aus den Lohnstammdaten -- ohne sie keine Zeile. Bis 1.11.98 stand dort die Mitarbeiternummer
des ERP (Employee.employee_number). Die Nummern hier sind erfunden (Kreis 0019x)."""

import pypdfium2 as pdfium

from app.field_timesheet_pdf import build_field_timesheet_pdf, personalnummer_im_kopf
from app.models import Employee, EmployeePayrollSettings


def _text(pdf: bytes) -> str:
    doc = pdfium.PdfDocument(pdf)
    try:
        return "\n".join(doc[i].get_textpage().get_text_bounded() for i in range(len(doc)))
    finally:
        doc.close()


def _person(db, nummer_erp: str, nummer_datev: str | None):
    emp = Employee(employee_number=nummer_erp, first_name="Rita", last_name="Rapport", employee_group="gewerblich",
                   hourly_wage="20", weekly_hours="40", active=True)
    db.add(emp); db.flush()
    if nummer_datev is not None:
        db.add(EmployeePayrollSettings(employee_id=emp.id, datev_personnel_number=nummer_datev, payroll_export_enabled=True))
    db.commit()
    return emp


def test_druckt_die_datev_personalnummer(db_session):
    emp = _person(db_session, "M-884", "00191")
    text = _text(build_field_timesheet_pdf(db_session, emp.id, 2026, 11))
    assert "Personalnummer" in text
    assert "00191" in text
    assert "M-884" not in text


def test_ohne_lohnstammdaten_keine_zeile(db_session):
    emp = _person(db_session, "M-885", None)
    text = _text(build_field_timesheet_pdf(db_session, emp.id, 2026, 11))
    assert "Personalnummer" not in text
    assert "M-885" not in text
    # nur gelesen: keine Zeile der Lohnstammdaten angelegt (Regel 23)
    assert db_session.query(EmployeePayrollSettings).filter_by(employee_id=emp.id).count() == 0


def test_leere_personalnummer_keine_zeile(db_session):
    emp = _person(db_session, "M-886", "  ")
    assert personalnummer_im_kopf(db_session, emp.id) is None
    text = _text(build_field_timesheet_pdf(db_session, emp.id, 2026, 11))
    assert "Personalnummer" not in text


def test_kopf_nennt_die_nummer_ohne_leerzeichen(db_session):
    emp = _person(db_session, "M-887", " 00192 ")
    assert personalnummer_im_kopf(db_session, emp.id) == "00192"
