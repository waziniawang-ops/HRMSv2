from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import EmployeePackage


def _approve_package(package, user, comment):
    EmployeePackage.objects.filter(
        employee=package.employee, status=EmployeePackage.STATUS_ACTIVE,
    ).update(status=EmployeePackage.STATUS_SUPERSEDED, valid_to=package.effective_date)
    set_fields(package, status=EmployeePackage.STATUS_ACTIVE, approved_by=user, approved_at=timezone.now())


# A rejected package stays a draft, so it can be corrected and sent again.
register(
    'COMPENSATION_PACKAGE_APPROVAL', EmployeePackage, subject='employee',
    open_statuses=(EmployeePackage.STATUS_DRAFT,), on_approved=_approve_package,
)
