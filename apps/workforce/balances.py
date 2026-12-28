"""Leave balances.

A balance's used and pending days are always worked out from the leave requests
themselves, whichever screen changed them, so the two can't drift apart. Leave counts
towards the year it starts in.
"""
from collections import Counter, defaultdict
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.db.models.signals import post_delete, post_init, post_save
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError

from apps.core_hr.models import Employee

from .models import LeaveBalance, LeavePolicy, LeaveRequest, LeaveType

ZERO = Decimal('0')
APPROVED, PENDING = LeaveRequest.STATUS_APPROVED, LeaveRequest.STATUS_PENDING
LEFT_COMPANY = ('TERMINATED', 'RESIGNED', 'RETIRED')


# ── What someone is entitled to ──────────────────────────────────────────────

def _service_months(employee, on):
    start = employee.hire_date
    return (on.year - start.year) * 12 + on.month - start.month - (on.day < start.day)


def _pick_policy(employee, policies, on):
    """(the policy that applies to this employee or None, whether any is about them)

    The most specific matching policy wins, then the one needing the longest service.
    """
    gender = (employee.person.gender or '').upper()[:1]
    months = _service_months(employee, on)
    about = [
        p for p in policies
        if p.grade_id in (None, employee.grade_id) and p.employment_type in ('', employee.employment_type)
    ]
    matching = [
        p for p in about
        if (not p.gender or p.gender[:1] == gender) and p.min_service_months <= months
    ]
    best = max(matching, default=None, key=lambda p: (
        bool(p.grade_id) + bool(p.employment_type) + bool(p.gender), p.min_service_months))
    return best, bool(about)


def _active_policies():
    policies = defaultdict(list)
    for policy in LeavePolicy.objects.filter(is_active=True):
        policies[policy.leave_type_id].append(policy)
    return policies


def people_per_policy():
    """{policy id: how many current staff it applies to today}"""
    today = timezone.localdate()
    counts = Counter()
    staff = list(Employee.objects.exclude(employment_status__in=LEFT_COMPANY).select_related('person'))
    for policies in _active_policies().values():
        for employee in staff:
            best, _ = _pick_policy(employee, policies, today)
            if best:
                counts[best.pk] += 1
    return counts


def entitlement(employee, leave_type, policies, on):
    """(days a year, most days that carry over) for this employee.

    Someone a policy leaves out by gender or length of service gets nothing; if no
    policy is about them at all, the leave type's own figures apply.
    """
    best, about = _pick_policy(employee, policies, on)
    type_carry = leave_type.max_carry_days if leave_type.carry_forward else ZERO
    if best:
        return best.days_entitled, best.max_carry_forward or type_carry
    if about:
        return ZERO, ZERO
    return leave_type.days_per_year, type_carry


def open_balances(year, employees, add_carried=False):
    """Creates the missing balances for a year and returns (created, updated).

    Days carry over only once the previous year has ended, because until then more of
    them may be taken. `add_carried` also adds them to balances opened before then, where
    none are entered. Entitlements that already exist are never touched, zeros included.
    """
    today = timezone.localdate()
    on = max(today, today.replace(year=year, month=1, day=1))
    policies = _active_policies()
    # A type with no yearly days and no policy has no limit, so there is nothing to track.
    types = [t for t in LeaveType.objects.filter(is_active=True) if t.days_per_year > 0 or policies[t.pk]]
    employees = list(employees)
    rows = LeaveBalance.objects.filter(employee__in=employees, leave_type__in=types)
    existing = {(b.employee_id, b.leave_type_id): b for b in rows.filter(year=year)}
    previous = {(b.employee_id, b.leave_type_id): b for b in rows.filter(year=year - 1)} if year <= today.year else {}
    taken = _taken(LeaveRequest.objects.filter(
        employee__in=employees, leave_type__in=types, start_date__year=year))

    new, changed = [], []
    for employee in employees:
        for leave_type in types:
            key = (employee.pk, leave_type.pk)
            days, carry_cap = entitlement(employee, leave_type, policies[leave_type.pk], on)
            before = previous.get(key)
            carried = max(ZERO, min(carry_cap, before.available_days)) if before else ZERO
            balance = existing.get(key)
            if balance is None:
                used, pending = taken[key]
                new.append(LeaveBalance(
                    employee=employee, leave_type=leave_type, year=year, entitled_days=days,
                    carried_forward=carried, used_days=used, pending_days=pending))
            elif add_carried and carried and not balance.carried_forward:
                balance.carried_forward = carried
                changed.append(balance)
    # Two people may open the same balance at once; the first one wins.
    LeaveBalance.objects.bulk_create(new, ignore_conflicts=True)
    LeaveBalance.objects.bulk_update(changed, ['carried_forward'])
    return len(new), len(changed)


# ── What they have taken ─────────────────────────────────────────────────────

def _taken(requests):
    """{(employee, leave type): (approved days, pending days)}"""
    totals = defaultdict(lambda: (ZERO, ZERO))
    rows = requests.order_by().values('employee_id', 'leave_type_id').annotate(
        used=Sum('days_requested', filter=Q(status=APPROVED)),
        waiting=Sum('days_requested', filter=Q(status=PENDING)),
    )
    for row in rows:
        totals[row['employee_id'], row['leave_type_id']] = (row['used'] or ZERO, row['waiting'] or ZERO)
    return totals


@transaction.atomic
def recalculate(employee_id, leave_type_id, year):
    """Brings one balance, if there is one, in line with its leave requests."""
    balance = LeaveBalance.objects.select_for_update().filter(
        employee_id=employee_id, leave_type_id=leave_type_id, year=year).first()
    if balance is None:
        return
    used, pending = _taken(LeaveRequest.objects.filter(
        employee_id=employee_id, leave_type_id=leave_type_id, start_date__year=year,
    ))[employee_id, leave_type_id]
    used += balance.opening_used_days
    if (balance.used_days, balance.pending_days) != (used, pending):
        balance.used_days, balance.pending_days = used, pending
        balance.save(update_fields=['used_days', 'pending_days', 'updated_at'])


def _key(leave):
    start = leave.start_date
    return leave.employee_id, leave.leave_type_id, (parse_date(start) if isinstance(start, str) else start).year


def _remember(sender, instance, **kwargs):
    # Reads __dict__ because touching a deferred field here would load it, without end.
    known = instance.__dict__
    complete = all(known.get(name) for name in ('employee_id', 'leave_type_id', 'start_date'))
    instance._balance_key = _key(instance) if complete else None


def _leave_changed(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    now = _key(instance)
    for key in {now, instance._balance_key or now}:
        recalculate(*key)
    instance._balance_key = now


def connect():
    post_init.connect(_remember, sender=LeaveRequest)
    post_save.connect(_leave_changed, sender=LeaveRequest)
    post_delete.connect(_leave_changed, sender=LeaveRequest)


# ── Whether a request fits ───────────────────────────────────────────────────

def _plain(days):
    return f'{days.normalize():f}'


def check_request(leave):
    """Refuses leave that overlaps other leave or exceeds the balance. Call inside a
    transaction: it locks the balance, so two requests can't both take the last day."""
    year = leave.start_date.year
    open_balances(year, [leave.employee])
    balance = LeaveBalance.objects.select_for_update().filter(
        employee_id=leave.employee_id, leave_type_id=leave.leave_type_id, year=year).first()

    others = LeaveRequest.objects.filter(
        employee_id=leave.employee_id, status__in=(APPROVED, PENDING)).exclude(pk=leave.pk)
    overlapping = others.filter(start_date__lte=leave.end_date, end_date__gte=leave.start_date)
    for other in overlapping:
        # Two half days on one date are fine.
        same_day = leave.start_date == leave.end_date == other.start_date == other.end_date
        if not (same_day and leave.days_requested + other.days_requested <= 1):
            raise ValidationError({'detail': (
                f'These dates overlap {other.leave_type.name} from {other.start_date:%d %b %Y} '
                f'to {other.end_date:%d %b %Y} ({other.get_status_display().lower()}).')})

    if balance is None:
        return
    used, pending = _taken(others.filter(
        leave_type_id=leave.leave_type_id, start_date__year=year))[leave.employee_id, leave.leave_type_id]
    left = balance.entitled_days + balance.carried_forward - balance.opening_used_days - used - pending
    if leave.days_requested > left:
        raise ValidationError({'detail': (
            f'Not enough {leave.leave_type.name}: {_plain(max(left, ZERO))} days left for {year}, '
            f'{_plain(leave.days_requested)} requested.')})
