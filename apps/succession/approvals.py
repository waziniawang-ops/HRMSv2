from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import SuccessionPlan, TalentPool, TalentProfile

register(
    'SUCCESSION_PLAN_APPROVAL', SuccessionPlan,
    open_statuses=(SuccessionPlan.STATUS_DRAFT, SuccessionPlan.STATUS_ACTIVE, SuccessionPlan.STATUS_UNDER_REVIEW),
    on_approved=lambda plan, user, comment: set_fields(
        plan, status=SuccessionPlan.STATUS_APPROVED, approved_by=user, approved_at=timezone.now()),
)
register('TALENT_POOL_NOMINATION', TalentPool)
register('TALENT_PROFILE_REVIEW', TalentProfile, subject='employee')
