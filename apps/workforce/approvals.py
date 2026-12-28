from django.utils import timezone

from apps.workflow.outcomes import register, set_fields

from .balances import check_request
from .models import LeaveRequest, LeaveType, OvertimeRequest, Transfer


def _leave_decision(status):
    def apply(leave, user, comment):
        set_fields(leave, status=status, reviewed_by=user, reviewed_at=timezone.now(), review_notes=comment)
    return apply


def _submit_leave(leave, user, comment):
    check_request(leave)
    set_fields(leave, status=LeaveRequest.STATUS_PENDING)


def _approve_overtime(overtime, user, comment):
    set_fields(overtime, status=OvertimeRequest.STATUS_APPROVED, approved_by=user,
               approved_at=timezone.now(), hours_approved=overtime.hours_requested)


def _approve_transfer(transfer, user, comment):
    set_fields(transfer, status=Transfer.STATUS_APPROVED, approved_by=user, approved_at=timezone.now())


register('LEAVE_TYPE_APPROVAL', LeaveType)
register(
    'LEAVE_REQUEST_APPROVAL', LeaveRequest, subject='employee',
    open_statuses=(LeaveRequest.STATUS_DRAFT, LeaveRequest.STATUS_PENDING),
    on_submitted=_submit_leave,
    on_approved=_leave_decision(LeaveRequest.STATUS_APPROVED),
    on_rejected=_leave_decision(LeaveRequest.STATUS_REJECTED),
)
register(
    'OVERTIME_APPROVAL', OvertimeRequest, subject='employee', open_statuses=(OvertimeRequest.STATUS_PENDING,),
    on_approved=_approve_overtime,
    on_rejected=lambda overtime, user, comment: set_fields(overtime, status=OvertimeRequest.STATUS_REJECTED),
)
register(
    'TRANSFER_APPROVAL', Transfer, subject='employee', open_statuses=(Transfer.STATUS_PENDING,),
    on_approved=_approve_transfer,
    on_rejected=lambda transfer, user, comment: set_fields(transfer, status=Transfer.STATUS_REJECTED),
)
