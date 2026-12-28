from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import BenefitEnrollment


def _approve(enrollment, user, comment):
    set_fields(enrollment, status=BenefitEnrollment.STATUS_ACTIVE, approved_by=user, approved_at=timezone.now())


def _reject(enrollment, user, comment):
    # Enrolments start out active, so a refused one has to be stopped.
    if enrollment.approved_by_id is None:
        set_fields(enrollment, status=BenefitEnrollment.STATUS_SUSPENDED)


register(
    'BENEFIT_ENROLLMENT_APPROVAL', BenefitEnrollment, subject='employee',
    open_statuses=(BenefitEnrollment.STATUS_ACTIVE, BenefitEnrollment.STATUS_SUSPENDED),
    on_approved=_approve, on_rejected=_reject,
)
