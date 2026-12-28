from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core_hr.models import Employee
from apps.workflow.outcomes import register, set_fields

from .models import EmployeePackage


def _approve_package(package, user, comment):
    """Fits the package into the employee's pay by its start date: it takes over from the one
    before it, and gives way to any later one that is already approved."""
    start = package.effective_date
    Employee.objects.select_for_update().get(pk=package.employee_id)   # one approval at a time
    others = EmployeePackage.objects.filter(employee=package.employee_id).exclude(pk=package.pk)
    for old in others.approved().filter(effective_date__lte=start):
        end = _end(old)
        if end is None and old.status == EmployeePackage.STATUS_SUPERSEDED:
            continue   # an old record without an end date; the one after it already takes over
        set_fields(old, status=EmployeePackage.STATUS_SUPERSEDED, valid_to=min(end or start, start))
    following = others.starting_after(start).first()
    values = {}
    if following:
        values = {'status': EmployeePackage.STATUS_SUPERSEDED,
                  'valid_to': min(_end(package) or following.effective_date, following.effective_date)}
    set_fields(package, **{'status': EmployeePackage.STATUS_ACTIVE, **values},
               approved_by=user, approved_at=timezone.now())


def _end(package):
    """The first day it no longer applies, or None."""
    if package.valid_to is None or package.status == EmployeePackage.STATUS_SUPERSEDED:
        return package.valid_to
    return package.valid_to + timedelta(days=1)


def _money(package):
    return f'{package.currency} {package.total_ctc:,.2f}'


def _package_details(package):
    others = EmployeePackage.objects.filter(employee=package.employee_id).exclude(pk=package.pk)
    today = timezone.localdate()
    current = others.in_effect(today).first()
    planned = others.starting_after(today)
    return [
        ('New monthly total', _money(package)),
        *((c.get('component_name') or c.get('code'), f"{Decimal(str(c.get('amount') or 0)):,.2f}")
          for c in package.components or []),
        ('Current monthly total', _money(current) if current else 'None'),
        ('Starts', f'{package.effective_date:%d %b %Y}'),
        *((f'Already approved from {p.effective_date:%d %b %Y}', _money(p)) for p in planned),
    ]


# A rejected package stays a draft, so it can be corrected and sent again.
register(
    'COMPENSATION_PACKAGE_APPROVAL', EmployeePackage, subject='employee',
    open_statuses=(EmployeePackage.STATUS_DRAFT,), on_approved=_approve_package,
    details=_package_details,
)
