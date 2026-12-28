"""Works out a payroll run: salary, overtime, contributions, adjustments, payslips.

calculate()        fills the run with lines from the people on its calendar
build_payslips()   adds the lines up into payslips and run totals
"""
import json
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_delete, post_save, pre_save
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.compensation.models import EmployeePackage, SalaryComponent
from apps.core_hr.models import Employee, SystemSetting
from apps.workforce.holidays import local_holidays
from apps.workforce.models import HolidayCalendarEntry, LeaveRequest, OvertimeRequest

from . import brunei
from .models import EmployeePayrollProfile, PayrollAdjustment, PayrollElement, PayrollRun, Payslip, PayslipLine

ZERO = Decimal('0')
CURRENCY = 'BND'
OPEN = (PayrollRun.STATUS_DRAFT, PayrollRun.STATUS_PROCESSING)
WORK_WEEK_KEY = 'PAYROLL_WORK_WEEK'  # Monday first
WORK_WEEK_DEFAULT = [brunei.FULL] * 5 + [brunei.OFF, brunei.REST]
# Allowances the Employment Order leaves out of the "gross rate of pay", so unpaid
# leave doesn't reduce them.
KEPT_ON_UNPAID_LEAVE = (
    SalaryComponent.CATEGORY_HOUSING, SalaryComponent.CATEGORY_TRANSPORT, SalaryComponent.CATEGORY_FOOD)

BASIC, ALLOWANCE = PayrollElement.CATEGORY_BASIC, PayrollElement.CATEGORY_ALLOWANCE
DEDUCTION, EMPLOYER = PayrollElement.CATEGORY_DEDUCTION, PayrollElement.CATEGORY_CONTRIBUTION
STANDARD_ELEMENTS = {
    'OVERTIME': ('Overtime Pay', ALLOWANCE, 50),
    'SPK-EE': ('SPK (Employee)', DEDUCTION, 100),
    'TAP-EE': ('TAP (Employee)', DEDUCTION, 101),
    'SCP-EE': ('SCP (Employee)', DEDUCTION, 102),
    'SPK-ER': ('SPK (Employer)', EMPLOYER, 200),
    'TAP-ER': ('TAP (Employer)', EMPLOYER, 201),
    'SCP-ER': ('SCP (Employer)', EMPLOYER, 202),
}
PENSION_CODES = ('SPK-EE', 'TAP-EE', 'SCP-EE')


def work_week():
    saved = SystemSetting.objects.filter(key=WORK_WEEK_KEY).values_list('value', flat=True).first()
    return json.loads(saved) if saved else list(WORK_WEEK_DEFAULT)


def line_kind(line):
    """'earning', 'deduction' or 'employer' (paid by the company on top of the salary)."""
    category = line.element.category
    if line.is_deduction or category in (DEDUCTION, PayrollElement.CATEGORY_TAX):
        return 'deduction'
    return 'employer' if category == EMPLOYER else 'earning'


def require_open(run):
    if run.status not in OPEN:
        raise ValidationError({'detail': f'This run is {run.status}. Unlock it before changing it.'})


def require_second_person(run, user):
    """Whoever prepared a run can't also approve it, or anything in it."""
    if run.prepared_by.filter(pk=user.pk).exists():
        raise PermissionDenied('You helped prepare this payroll run, so someone else has to approve it.')


def lock_row(run):
    return PayrollRun.objects.select_for_update().get(pk=run.pk)


# ── Elements ─────────────────────────────────────────────────────────────────

class Elements:
    """Finds the payroll element for a line, creating it the first time."""

    def __init__(self):
        self.all = list(PayrollElement.objects.all())

    def _create(self, **values):
        element = PayrollElement.objects.create(is_taxable=False, **values)
        self.all.append(element)
        return element

    def standard(self, code):
        found = next((e for e in self.all if e.code == code), None)
        name, category, order = STANDARD_ELEMENTS[code]
        return found or self._create(code=code, name=name, category=category, display_order=order)

    def for_component(self, component):
        category = BASIC if component.category == SalaryComponent.CATEGORY_BASIC else ALLOWANCE
        usable = [e for e in self.all if e.category == category]
        return (
            next((e for e in usable if e.code == component.code), None)
            or next((e for e in usable if e.name.lower() == component.name.lower()), None)
            or self._create(
                code=component.code if all(e.code != component.code for e in self.all) else f'PAY-{component.code}'[:50],
                name=component.name, category=category, is_pensionable=component.is_pensionable,
                display_order=1 if category == BASIC else 10)
        )


# ── One employee ─────────────────────────────────────────────────────────────

class Problem(Exception):
    """This person can't be paid until something is put right."""


def _days(start, end):
    return (start + timedelta(days=n) for n in range((end - start).days + 1))


class Month:
    """The run's period, with the figures everyone on it shares."""

    def __init__(self, run):
        self.start, self.end = run.period_start, run.period_end
        self.week = work_week()
        self.days_a_week = sum(brunei.DAY_WEIGHT[d] for d in self.week)
        self.total = self.working_days(self.start, self.end)
        self.components = list(SalaryComponent.objects.all())
        self.elements = Elements()
        self.holidays = set(local_holidays().filter(
            date__range=(self.start, self.end),
        ).exclude(holiday_type=HolidayCalendarEntry.TYPE_RESTRICTED).values_list('date', flat=True))

    def day_type(self, day):
        return self.week[day.weekday()]

    def working_days(self, start, end):
        return sum((brunei.DAY_WEIGHT[self.day_type(d)] for d in _days(start, end)), ZERO)

    def salary(self, package):
        """[(component, monthly amount)] for a package."""
        if package.currency != CURRENCY:
            raise Problem(f'Their salary is in {package.currency}; payroll is in {CURRENCY}.')
        rows = []
        for item in package.components or []:
            component = next((c for c in self.components if (
                str(c.pk) == str(item.get('component_id')) or c.code == item.get('code'))), None)
            if component is None:
                raise Problem(f'Their salary package uses an unknown component: {item.get("component_name") or item.get("code")}.')
            rows.append((component, Decimal(str(item.get('amount') or 0))))
        if not rows:
            raise Problem('Their salary package has no breakdown into basic pay and allowances.')
        return rows


def _basic(rows):
    return sum((amount for c, amount in rows if c.category == SalaryComponent.CATEGORY_BASIC), ZERO)


def _package_on(packages, day):
    """A replaced package's valid_to is the first day of the next one."""
    for package in packages:  # newest first
        replaced = package.status == EmployeePackage.STATUS_SUPERSEDED
        if package.effective_date <= day and not (
            package.valid_to and (package.valid_to <= day if replaced else package.valid_to < day)):
            return package
    return None


def _number(value):
    return f'{Decimal(value).quantize(Decimal("0.01")).normalize():f}'


def employee_lines(month, profile, packages, leave, overtime, manual, warn):
    """[(element, amount, note)] for one person. `manual` holds their hand-entered lines,
    which take the place of the calculated line for the same element."""
    employee = profile.employee
    if not profile.pension_scheme:
        raise Problem('Choose their pension scheme on their payroll profile.')
    first, last = max(month.start, employee.hire_date), min(month.end, employee.termination_date or month.end)

    # Working days under each package, in case pay changed or they joined or left mid-month.
    days, uncovered = defaultdict(lambda: ZERO), ZERO
    for day in _days(first, last):
        weight = brunei.DAY_WEIGHT[month.day_type(day)]
        package = _package_on(packages, day)
        if package:
            days[package] += weight
        else:
            uncovered += weight
    if not days:
        raise Problem('They have no approved salary package for this period.')
    if uncovered:
        raise Problem(f'They have no approved salary package for {_number(uncovered)} of their working days in this period.')

    unpaid = defaultdict(lambda: ZERO)
    for request in leave:
        start, end = max(request.start_date, first), min(request.end_date, last)
        if start > end:
            continue
        inside, whole = month.working_days(start, end), month.working_days(request.start_date, request.end_date)
        if not whole:
            continue
        # Never more than the working days it covers, even if weekends were counted in it.
        unpaid[_package_on(packages, start) or next(iter(days))] += min(inside, request.days_requested * inside / whole)

    totals, notes = defaultdict(lambda: ZERO), {}
    for package, worked in days.items():
        away = min(unpaid[package], worked)
        for component, monthly in month.salary(package):
            paid = worked if component.category in KEPT_ON_UNPAID_LEAVE else worked - away
            element = month.elements.for_component(component)
            totals[element] += monthly * paid / month.total
            if paid != month.total:
                part = f'{_number(monthly)} × {_number(paid)} of {_number(month.total)} days'
                notes[element] = f'{notes[element]}; {part}' if element in notes else part

    hours = defaultdict(lambda: ZERO)
    for request in overtime:
        hours[request.date] += request.hours_approved if request.hours_approved is not None else request.hours_requested
    extra = ZERO
    for day, worked in hours.items():
        package = _package_on(packages, day)
        if package is None or not first <= day <= last:
            warn(f'overtime on {day:%d %b} is outside their employment or salary dates and was left out.')
            continue
        extra += brunei.overtime_pay(
            _basic(month.salary(package)), worked, month.day_type(day), day in month.holidays, month.days_a_week)
    if extra:
        element = month.elements.standard('OVERTIME')
        totals[element], notes[element] = extra, f'{_number(sum(hours.values()))} hours'

    by_hand = {line.element_id for line in manual}
    lines = [(e, brunei.cents(amount), notes.get(e, '')) for e, amount in totals.items() if e.pk not in by_hand]

    # Contributions are on basic pay. Someone with no basic pay contributes on the pay
    # marked as pensionable, such as commission.
    earned = [(e, amount) for e, amount, _ in lines] + [
        (line.element, line.amount) for line in manual if line_kind(line) == 'earning']
    wages = sum((a for e, a in earned if e.category == BASIC), ZERO) or sum(
        (a for e, a in earned if e.is_pensionable), ZERO)
    born = employee.person.date_of_birth
    age = brunei.age_on(born, month.start) if born else None
    if profile.pension_scheme != 'NONE':
        if age is None:
            warn('no date of birth, so they are taken to be under 60 for contributions.')
        elif age >= brunei.CONTRIBUTION_END_AGE:
            warn('60 or over, so no contributions were taken.')
        elif profile.pension_scheme == 'TAP_ONLY' and age < 50:
            warn('"TAP only" is for people aged 50 to 59. Check their pension scheme.')
        if age is None or age < brunei.CONTRIBUTION_END_AGE:
            for code, amount in brunei.contributions(profile.pension_scheme, wages).items():
                element = month.elements.standard(code)
                if element.pk not in by_hand:
                    lines.append((element, amount, f'On {_number(wages)}'))
    for line in manual:
        if line.element in totals or line.element.code in STANDARD_ELEMENTS:
            warn(f'{line.element.name} was entered by hand and kept.')
    return lines


# ── The run ──────────────────────────────────────────────────────────────────

def _check_period(run):
    if run.calendar.pay_group != 'MONTHLY':
        raise ValidationError({'detail': 'Only monthly calendars can be calculated: salary packages are monthly.'})
    if not 28 <= (run.period_end - run.period_start).days + 1 <= 31:
        raise ValidationError({'detail': 'The period must be one month long.'})
    if run.period_start < brunei.RATES_START:
        raise ValidationError({'detail': 'SPK rates start from July 2023. Enter earlier runs by hand.'})
    other = PayrollRun.objects.filter(
        calendar=run.calendar, period_start__lte=run.period_end, period_end__gte=run.period_start,
    ).exclude(pk=run.pk).first()
    if other:
        raise ValidationError({'detail': (
            f'Another run on this calendar covers {other.period_start:%d %b %Y} to {other.period_end:%d %b %Y}, '
            'so people would be paid twice.')})


def _late_items(run, names):
    """Overtime and unpaid leave decided after the last run they belonged to was locked."""
    previous = PayrollRun.objects.filter(
        calendar=run.calendar, period_end__lt=run.period_start, locked_at__isnull=False,
    ).order_by('-period_end').first()
    if not previous:
        return
    period = (previous.period_start, previous.period_end)
    for ot in OvertimeRequest.objects.filter(
        employee__in=names, status='APPROVED', date__range=period, approved_at__gt=previous.locked_at):
        yield f'{names[ot.employee_id]}: overtime on {ot.date:%d %b} was approved after that month was locked. Add an adjustment.'
    for leave in LeaveRequest.objects.filter(
        employee__in=names, status='APPROVED', leave_type__is_paid=False,
        start_date__range=period, reviewed_at__gt=previous.locked_at):
        yield (f'{names[leave.employee_id]}: unpaid leave from {leave.start_date:%d %b} was approved after that '
               'month was locked. Add an adjustment.')


@transaction.atomic
def calculate(run):
    run = lock_row(run)
    require_open(run)
    _check_period(run)
    month = Month(run)
    if not month.total:
        raise ValidationError({'detail': 'The work week in Settings has no working days.'})

    in_period = Q(employee__hire_date__lte=run.period_end) & (
        Q(employee__termination_date__isnull=True) | Q(employee__termination_date__gte=run.period_start))
    profiles = list(EmployeePayrollProfile.objects.filter(in_period, calendar=run.calendar, is_active=True)
                    .select_related('employee__person'))
    ids = [p.employee_id for p in profiles]

    def grouped(rows):
        groups = defaultdict(list)
        for row in rows:
            groups[row.employee_id].append(row)
        return groups

    packages = grouped(EmployeePackage.objects.filter(
        employee__in=ids, status__in=(EmployeePackage.STATUS_ACTIVE, EmployeePackage.STATUS_SUPERSEDED),
    ).order_by('-effective_date', 'status', '-approved_at'))
    leave = grouped(LeaveRequest.objects.filter(
        employee__in=ids, status='APPROVED', leave_type__is_paid=False,
        start_date__lte=run.period_end, end_date__gte=run.period_start))
    overtime = grouped(OvertimeRequest.objects.filter(
        employee__in=ids, status='APPROVED', date__range=(run.period_start, run.period_end)))
    run.lines.filter(source=PayslipLine.SOURCE_CALCULATED).delete()
    manual = grouped(run.lines.filter(source=PayslipLine.SOURCE_MANUAL).select_related('element'))

    problems, warnings, new = [], [], []
    for profile in profiles:
        employee = profile.employee
        name = f'{employee.person.legal_name} ({employee.employee_number})'
        left = employee.employment_status in ('TERMINATED', 'RESIGNED', 'RETIRED')
        try:
            if left and not employee.termination_date:
                raise Problem('They have left, but their last day is not recorded.')
            for element, amount, note in employee_lines(
                month, profile, packages[employee.pk], leave[employee.pk], overtime[employee.pk],
                manual[employee.pk], lambda text, name=name: warnings.append(f'{name}: {text}'),
            ):
                if amount:
                    new.append(PayslipLine(
                        payroll_run=run, employee=employee, element=element, amount=amount, note=note[:255],
                        is_deduction=element.category == DEDUCTION, source=PayslipLine.SOURCE_CALCULATED))
        except Problem as problem:
            problems.append(f'{name}: {problem}')
    PayslipLine.objects.bulk_create(new)

    for employee in Employee.objects.filter(
        hire_date__lte=run.period_end, payroll_profile__isnull=True,
        employment_status__in=('PROBATION', 'ACTIVE', 'SUSPENDED')).select_related('person'):
        warnings.append(f'{employee.person.legal_name} ({employee.employee_number}): no payroll profile, so not paid.')
    if any(overtime.values()) and not month.holidays:
        warnings.append('No public holidays are recorded for this period, so no overtime was paid at holiday rates.')
    warnings += _late_items(run, {p.employee_id: p.employee.person.legal_name for p in profiles})

    run.status = PayrollRun.STATUS_PROCESSING
    run.calculation_notes = {'problems': problems, 'warnings': warnings, 'stale': False}
    run.save(update_fields=['status', 'calculation_notes', 'updated_at'])
    build_payslips(run)
    return run


def mark_changed(run):
    """Lines or holidays were changed, so the calculated figures may be out of date."""
    if run.calculation_notes:
        run.calculation_notes['stale'] = True
        run.save(update_fields=['calculation_notes', 'updated_at'])


def _holiday_changing(sender, instance, **kwargs):
    # A holiday moved to another month affects the month it left as well.
    instance._old_date = HolidayCalendarEntry.objects.filter(pk=instance.pk).values_list('date', flat=True).first()


def _holiday_changed(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    for day in {getattr(instance, '_old_date', None), instance.date} - {None}:
        for run in PayrollRun.objects.filter(status__in=OPEN, period_start__lte=day, period_end__gte=day):
            mark_changed(run)


def connect():
    pre_save.connect(_holiday_changing, sender=HolidayCalendarEntry)
    post_save.connect(_holiday_changed, sender=HolidayCalendarEntry)
    post_delete.connect(_holiday_changed, sender=HolidayCalendarEntry)


@transaction.atomic
def build_payslips(run):
    """Makes the payslips match the run's lines and approved adjustments."""
    if run.status in OPEN:
        run.lines.filter(source=PayslipLine.SOURCE_ADJUSTMENT).delete()
        PayslipLine.objects.bulk_create([
            PayslipLine(
                payroll_run=run, employee_id=a.employee_id, element=a.element, amount=a.amount, note=a.reason[:255],
                is_deduction=a.element.category in (DEDUCTION, PayrollElement.CATEGORY_TAX),
                source=PayslipLine.SOURCE_ADJUSTMENT)
            for a in run.adjustments.filter(status=PayrollAdjustment.STATUS_APPROVED).select_related('element')])

    people = defaultdict(lambda: defaultdict(lambda: ZERO))
    for line in run.lines.select_related('element'):
        sums, kind = people[line.employee_id], line_kind(line)
        sums[kind] += line.amount
        if kind == 'earning' and line.element.category == BASIC:
            sums['basic'] += line.amount
        if line.element.category == PayrollElement.CATEGORY_TAX:
            sums['tax'] += line.amount
        if line.element.code in PENSION_CODES:
            sums['pension'] += line.amount

    run.payslips.exclude(employee__in=list(people)).delete()
    for employee_id, sums in people.items():
        Payslip.objects.update_or_create(payroll_run=run, employee_id=employee_id, defaults={
            'basic_pay': sums['basic'], 'total_allowances': sums['earning'] - sums['basic'],
            'gross_pay': sums['earning'], 'total_deductions': sums['deduction'],
            'tax_amount': sums['tax'], 'pension_amount': sums['pension'],
            'employer_contributions': sums['employer'], 'net_pay': sums['earning'] - sums['deduction'],
            'payslip_date': run.pay_date or run.period_end, 'generated_at': timezone.now(),
        })
    run.total_gross = sum((s['earning'] for s in people.values()), ZERO)
    run.total_deductions = sum((s['deduction'] for s in people.values()), ZERO)
    run.total_net = run.total_gross - run.total_deductions
    run.employee_count = len(people)
    run.save(update_fields=['total_gross', 'total_deductions', 'total_net', 'employee_count', 'updated_at'])


@transaction.atomic
def lock(run, user):
    run = lock_row(run)
    if run.status not in OPEN:
        raise ValidationError({'detail': 'Only draft or processing runs can be locked.'})
    notes = run.calculation_notes
    if notes.get('problems'):
        raise ValidationError({'detail': f'Not everyone could be calculated (left out: {len(notes["problems"])}). Fix that, or make their payroll profile inactive, then calculate again.'})
    if notes.get('stale'):
        raise ValidationError({'detail': 'Lines or public holidays were changed since the last calculation. Calculate again first.'})
    if run.adjustments.filter(status=PayrollAdjustment.STATUS_PENDING).exists():
        raise ValidationError({'detail': 'Approve or reject the pending adjustments first.'})
    build_payslips(run)
    short = run.payslips.filter(net_pay__lt=0).select_related('employee__person').first()
    if short:
        raise ValidationError({'detail': f'{short.employee.person.legal_name} would be paid less than zero.'})
    run.status, run.locked_at, run.processed_by = PayrollRun.STATUS_LOCKED, timezone.now(), user
    run.save(update_fields=['status', 'locked_at', 'processed_by', 'updated_at'])
    return run
