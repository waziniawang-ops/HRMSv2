from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .models import Application, Interview, JobPosting, JobRequisition, Offer

POSTING_ORDER = [
    JobPosting.STATUS_DRAFT, JobPosting.STATUS_POSTED,
    JobPosting.STATUS_SCREENING, JobPosting.STATUS_INTERVIEW,
    JobPosting.STATUS_OFFER_DRAFT, JobPosting.STATUS_OFFER_SUBMITTED,
    JobPosting.STATUS_OFFER_APPROVED, JobPosting.STATUS_OFFER_ACCEPTED,
    JobPosting.STATUS_ONBOARDING_STARTED, JobPosting.STATUS_CLOSED,
]


def advance_posting(application, new_status):
    """Push the parent job posting to a new status if it hasn't passed it already."""
    posting = application.job_posting
    if posting.status not in POSTING_ORDER or new_status not in POSTING_ORDER:
        return
    if POSTING_ORDER.index(new_status) > POSTING_ORDER.index(posting.status):
        posting.status = new_status
        posting.save(update_fields=['status'])


def _to(status):
    return lambda record, user, comment: set_fields(record, status=status)


def _approve_requisition(requisition, user, comment):
    set_fields(requisition, status=JobRequisition.STATUS_APPROVED)
    # AUTO: create a draft job posting so the recruiter only needs to fill details
    position = requisition.position
    JobPosting.objects.create(
        requisition=requisition,
        title=position.title,
        description=(
            f"Position: {position.title}\n"
            f"Department: {getattr(position.org_unit, 'name', '')}\n\n"
            f"Justification: {requisition.justification}\n\n"
            "Please update this description with full job details before publishing."
        ),
        requirements='',
        responsibilities='',
        visibility=JobPosting.VISIBILITY_BOTH,
        status=JobPosting.STATUS_DRAFT,
        closing_date=requisition.target_start_date,
        created_by=user,
    )


def _publish_posting(posting, user, comment):
    set_fields(posting, status=JobPosting.STATUS_POSTED,
               opening_date=posting.opening_date or timezone.localdate())


def _submit_offer(offer, user, comment):
    set_fields(offer, status=Offer.STATUS_SUBMITTED)
    advance_posting(offer.application, JobPosting.STATUS_OFFER_SUBMITTED)


def _approve_offer(offer, user, comment):
    set_fields(offer, status=Offer.STATUS_APPROVED)
    advance_posting(offer.application, JobPosting.STATUS_OFFER_APPROVED)


register(
    'RECRUITMENT_REQUISITION_APPROVAL', JobRequisition,
    open_statuses=(JobRequisition.STATUS_DRAFT, JobRequisition.STATUS_SUBMITTED, JobRequisition.STATUS_REJECTED),
    on_submitted=_to(JobRequisition.STATUS_SUBMITTED),
    on_approved=_approve_requisition,
    on_rejected=_to(JobRequisition.STATUS_REJECTED),
    on_returned=_to(JobRequisition.STATUS_DRAFT),
)
# A rejected posting stays a draft, so it can be corrected and sent again.
register(
    'JOB_POSTING_APPROVAL', JobPosting, open_statuses=(JobPosting.STATUS_DRAFT,),
    on_approved=_publish_posting,
)
register(
    'OFFER_APPROVAL', Offer, open_statuses=(Offer.STATUS_DRAFT, Offer.STATUS_SUBMITTED),
    on_submitted=_submit_offer,
    on_approved=_approve_offer,
    on_rejected=_to(Offer.STATUS_DRAFT),
    on_returned=_to(Offer.STATUS_DRAFT),
)
register('APPLICANT_SHORTLIST_APPROVAL', Application)
register('INTERVIEW_SCHEDULE_APPROVAL', Interview)
