"""What an approval does to the record it is about.

Each app registers its workflows in its `approvals.py`, and WorkflowEngine applies
them. The result is therefore the same whether someone decides on the record's own
screen or on the Workflow page.
"""
from dataclasses import dataclass
from typing import Any, Callable, Optional

from django.db.models import Q
from rest_framework.exceptions import ValidationError

Handler = Callable[[Any, Any, str], None]  # (record, acting user, comment)


@dataclass(frozen=True)
class Outcome:
    model: Any
    # Statuses in which the record may be submitted or decided; None = any.
    open_statuses: Optional[tuple] = None
    # Field holding the Employee the record is about. They can't approve it, and
    # its MANAGER step belongs to their line manager.
    subject: str = ''
    on_submitted: Optional[Handler] = None
    on_approved: Optional[Handler] = None
    on_rejected: Optional[Handler] = None
    on_returned: Optional[Handler] = None
    # record → [(label, text)]: what the approver needs to see. Shown only to whoever may
    # decide the current step, so it may hold private figures.
    details: Optional[Callable[[Any], list]] = None

    def check_open(self, record):
        if self.open_statuses is not None and record.status not in self.open_statuses:
            raise ValidationError({'detail': f'This record is already {record.status}.'})

    def subject_of(self, record):
        return getattr(record, self.subject, None) if self.subject and record else None


REGISTRY: dict[str, Outcome] = {}


def register(workflow_code, model, **options):
    REGISTRY[workflow_code] = Outcome(model, **options)


def set_fields(record, **values):
    for name, value in values.items():
        setattr(record, name, value)
    names = list(values)
    if any(f.name == 'updated_at' for f in record._meta.fields):
        names.append('updated_at')
    record.save(update_fields=names)


def outcome_for(wf_request):
    return REGISTRY.get(wf_request.workflow_rule.workflow_code)


def load_record(wf_request, lock=False):
    outcome = outcome_for(wf_request)
    if not outcome:
        return None
    rows = outcome.model.objects.all()
    if lock:
        rows = rows.select_for_update()
    return rows.filter(pk=wf_request.object_id).first()


def line_manager_user(employee):
    """The active login of this employee's manager, or None."""
    manager = getattr(employee, 'manager', None)
    user = manager.person.user if manager and manager.person_id else None
    return user if user and user.is_active else None


def manager_step_q(user):
    """Requests whose MANAGER step is this user's: their direct reports' ones and,
    if they hold the role, those about nobody with a manager who can sign in."""
    mine, others = Q(pk__in=[]), Q(pk__in=[])
    for code, outcome in REGISTRY.items():
        if not outcome.subject:
            continue
        path = f'{outcome.subject}__manager__person__user'
        rows = outcome.model.objects.order_by()
        about = Q(workflow_rule__workflow_code=code)
        mine |= about & Q(object_id__in=rows.filter(**{path: user}).values('pk'))
        others |= about & Q(object_id__in=rows.filter(**{f'{path}__is_active': True}).values('pk'))
    allowed = mine | ~others if user.has_role('MANAGER') else mine
    return Q(steps__approver_role='MANAGER') & allowed
