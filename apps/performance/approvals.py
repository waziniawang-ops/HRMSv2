from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import FinalOutcome, GoalPlan, PerformanceCycle, ReviewForm


def _approve_plan(plan, user, comment):
    set_fields(plan, status=GoalPlan.STATUS_HR_APPROVED, approved_by=user, approved_at=timezone.now())


def _back_to_draft(plan, user, comment):
    set_fields(plan, status=GoalPlan.STATUS_DRAFT)


register('PERFORMANCE_CYCLE_APPROVAL', PerformanceCycle)
register(
    'GOAL_PLAN_APPROVAL', GoalPlan, subject='employee',
    open_statuses=(GoalPlan.STATUS_DRAFT, GoalPlan.STATUS_SUBMITTED, GoalPlan.STATUS_MANAGER_APPROVED),
    on_submitted=lambda plan, user, comment: set_fields(plan, status=GoalPlan.STATUS_SUBMITTED),
    on_approved=_approve_plan, on_rejected=_back_to_draft, on_returned=_back_to_draft,
)
register('PERFORMANCE_REVIEW_APPROVAL', ReviewForm, subject='employee')
register(
    'PERFORMANCE_OUTCOME_APPROVAL', FinalOutcome, subject='employee',
    on_approved=lambda outcome, user, comment: set_fields(outcome, approved_by=user),
)
