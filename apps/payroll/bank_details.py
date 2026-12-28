"""Changing where a salary is paid takes two people.

Whoever enters new bank details only asks for the change. The employee keeps being
paid to the approved account until someone else approves it.
"""
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.guards import forbid_own_record
from apps.audit.utils import log_action
from apps.notification.services import send_notification

from .models import BankDetailChange, EmployeePayrollProfile

FIELDS = BankDetailChange.FIELDS


def details_of(row):
    return {name: getattr(row, name) for name in FIELDS}


def pending_change(profile):
    # Not .filter(), so that a prefetched list is used.
    return next((c for c in profile.bank_changes.all() if c.status == BankDetailChange.STATUS_PENDING), None)


def request_change(request, profile, values):
    """profile: locked by the caller. values: the bank fields that were sent, if any."""
    wanted = {**details_of(profile), **values}
    waiting = profile.bank_changes.filter(status=BankDetailChange.STATUS_PENDING).first()
    # Forms resend what they loaded; that isn't a change.
    if wanted == details_of(profile) or (waiting and wanted == details_of(waiting)):
        return
    if not wanted['bank_name'] or not wanted['bank_account_number']:
        raise ValidationError({'detail': 'Give both the bank and the account number.'})
    if waiting:
        _close(waiting, BankDetailChange.STATUS_CANCELLED, request.user, 'Replaced by a newer request.')
    change = BankDetailChange.objects.create(profile=profile, requested_by=request.user, **wanted)
    _log(request, 'REQUEST', change, before=details_of(profile))
    _tell_employee(change, 'Your salary bank details may change',
                   f'A change of your salary bank account to {_masked(change)} is waiting for approval.')


def approve(request, change):
    change = _lock(change)
    if change.requested_by_id == request.user.pk:
        raise PermissionDenied('You entered these bank details, so someone else has to approve them.')
    forbid_own_record(request.user, change.profile.employee)
    profile = change.profile
    change.previous = details_of(profile)
    for name in FIELDS:
        setattr(profile, name, getattr(change, name))
    profile.save(update_fields=[*FIELDS, 'updated_at'])
    _close(change, BankDetailChange.STATUS_APPROVED, request.user)
    _log(request, 'APPROVE', change, before=change.previous)
    _tell_requester(change, 'approved')
    _tell_employee(change, 'Your salary bank details have changed',
                   f'Your salary will now be paid to {_masked(change)}.')
    return change


def reject(request, change, comment):
    if not comment:
        raise ValidationError({'comment': ['Give a reason.']})
    change = _lock(change)
    _close(change, BankDetailChange.STATUS_REJECTED, request.user, comment)
    _log(request, 'REJECT', change)
    _tell_requester(change, f'rejected: {comment}')
    return change


def cancel(request, change):
    change = _lock(change)
    if change.requested_by_id != request.user.pk:
        raise PermissionDenied('Only the person who entered these bank details can cancel the request.')
    _close(change, BankDetailChange.STATUS_CANCELLED, request.user)
    _log(request, 'CANCEL', change)
    return change


def _lock(change):
    # The profile first, as an edit does, so that the two can't cross.
    profile = EmployeePayrollProfile.objects.select_for_update().get(pk=change.profile_id)
    change = BankDetailChange.objects.select_for_update().get(pk=change.pk)
    if change.status != BankDetailChange.STATUS_PENDING:
        raise ValidationError({'detail': f'This request is already {change.status.lower()}.'})
    change.profile = profile
    return change


def _close(change, status, user, comment=''):
    change.status, change.decided_by, change.decided_at, change.comment = status, user, timezone.now(), comment
    change.save(update_fields=['status', 'decided_by', 'decided_at', 'comment', 'previous'])


def _log(request, action, change, before=None):
    log_action(request, action, 'BankDetailChange', str(change.pk), module='payroll', before_json=before,
               after_json=details_of(change), extra={'profile': str(change.profile_id), 'comment': change.comment})


def _masked(change):
    number = change.bank_account_number
    return f'{change.bank_name}, account ending {number[-4:]}' if len(number) > 4 else change.bank_name


def _tell(user, change, subject, body):
    if user and user.is_active:
        send_notification(user, 'BANK_DETAIL_CHANGE', {'subject': subject, 'body': body},
                          reference_type='BankDetailChange', reference_id=str(change.pk))


def _tell_employee(change, subject, body):
    """They are the one person sure to know if a change is wrong."""
    _tell(change.profile.employee.person.user, change, subject,
          f"{body} If you didn't ask for this, tell HR straight away.")


def _tell_requester(change, outcome):
    _tell(change.requested_by, change, 'Bank details request',
          f'The new bank details for {change.profile.employee.person.legal_name} were {outcome}')
