from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import Course, SkillGap, TrainingRequest


def _training_decision(status):
    def apply(training, user, comment):
        set_fields(training, status=status, reviewed_by=user, reviewed_at=timezone.now(), review_notes=comment)
    return apply


register(
    'COURSE_PUBLICATION_APPROVAL', Course, open_statuses=(Course.STATUS_DRAFT,),
    on_approved=lambda course, user, comment: set_fields(
        course, status=Course.STATUS_PUBLISHED, approved_by=user),
)
register(
    'TRAINING_ASSIGNMENT_APPROVAL', TrainingRequest, subject='employee',
    open_statuses=(TrainingRequest.STATUS_PENDING,),
    on_approved=_training_decision(TrainingRequest.STATUS_APPROVED),
    on_rejected=_training_decision(TrainingRequest.STATUS_REJECTED),
)
register('SKILL_GAP_PLAN_APPROVAL', SkillGap, subject='employee')
