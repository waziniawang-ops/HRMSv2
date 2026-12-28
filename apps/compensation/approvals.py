from decimal import Decimal

from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import EmployeePackage


def _approve_package(package, user, comment):
    EmployeePackage.objects.filter(
        employee=package.employee, status=EmployeePackage.STATUS_ACTIVE,
    ).update(status=EmployeePackage.STATUS_SUPERSEDED, valid_to=package.effective_date)
    set_fields(package, status=EmployeePackage.STATUS_ACTIVE, approved_by=user, approved_at=timezone.now())


def _money(package):
    return f'{package.currency} {package.total_ctc:,.2f}'


def _package_details(package):
    current = EmployeePackage.objects.filter(
        employee=package.employee_id, status=EmployeePackage.STATUS_ACTIVE,
    ).exclude(pk=package.pk).order_by('-effective_date').first()
    return [
        ('New monthly total', _money(package)),
        *((c.get('component_name') or c.get('code'), f"{Decimal(str(c.get('amount') or 0)):,.2f}")
          for c in package.components or []),
        ('Current monthly total', _money(current) if current else 'None'),
        ('Starts', f'{package.effective_date:%d %b %Y}'),
    ]


# A rejected package stays a draft, so it can be corrected and sent again.
register(
    'COMPENSATION_PACKAGE_APPROVAL', EmployeePackage, subject='employee',
    open_statuses=(EmployeePackage.STATUS_DRAFT,), on_approved=_approve_package,
    details=_package_details,
)
