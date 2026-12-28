import datetime
from decimal import Decimal as D

import pytest

from apps.compensation.models import EmployeePackage, SalaryComponent
from apps.payroll import brunei
from apps.payroll.models import (
    EmployeePayrollProfile, PayrollAdjustment, PayrollCalendar, PayrollElement, PayrollRun, Payslip, PayslipLine,
)
from apps.workforce.models import HolidayCalendar, HolidayCalendarEntry, LeaveRequest, LeaveType, OvertimeRequest

V = '/api/v1/payroll/'
RUNS = f'{V}payroll-runs/'


# ── The published rules ──────────────────────────────────────────────────────

@pytest.mark.parametrize('wages,employee,employer', [
    # TAP's own worked examples
    ('400', '34.00', '57.50'), ('1000', '85.00', '105.00'), ('2500', '212.50', '237.50'), ('3000', '255.00', '255.00'),
    # the edges of each salary group
    ('500', '42.50', '57.50'), ('500.01', '42.50', '57.50'), ('547.62', '46.55', '57.50'), ('600', '51.00', '63.00'),
    ('1500', '127.50', '157.50'), ('1500.01', '127.50', '142.50'), ('2800', '238.00', '266.00'),
    ('2800.01', '238.00', '238.00'),
])
def test_spk_rates(wages, employee, employer):
    assert brunei.contributions('SPK', D(wages)) == {'SPK-EE': D(employee), 'SPK-ER': D(employer)}
    split = brunei.contributions('TAP_SCP', D(wages))   # deferred members pay the same totals
    assert split['TAP-EE'] + split['SCP-EE'] == D(employee)
    assert split['TAP-ER'] + split['SCP-ER'] == D(employer)


def test_other_schemes():
    assert brunei.contributions('TAP_SCP', D(1000)) == {
        'TAP-EE': D(50), 'SCP-EE': D(35), 'TAP-ER': D(50), 'SCP-ER': D(55)}
    assert brunei.contributions('TAP_ONLY', D(1000)) == {'TAP-EE': D(50), 'TAP-ER': D(50)}
    assert brunei.contributions('NONE', D(1000)) == {}
    assert brunei.contributions('SPK', D(0)) == {}   # no minimum on a month without pay


@pytest.mark.parametrize('hours,day,holiday,expected', [
    # basic 2288 a month: 12 × 2288 / (52 × 44) = 12.00 an hour, / (52 × 5) = 105.60 a day
    (2, 'FULL', False, '36.00'), (2, 'OFF', False, '36.00'),
    (4, 'REST', False, '105.60'), (5, 'REST', False, '211.20'), (10, 'REST', False, '247.20'),
    (8, 'FULL', True, '105.60'), (9, 'FULL', True, '123.60'), (8, 'REST', True, '211.20'),
])
def test_overtime_follows_the_employment_order(hours, day, holiday, expected):
    assert brunei.cents(brunei.overtime_pay(D(2288), D(hours), day, holiday, D(5))) == D(expected)


# ── A payroll month: June 2026 has 22 working days, Monday to Friday ─────────

pytestmark = pytest.mark.django_db


@pytest.fixture
def calendar(db):
    return PayrollCalendar.objects.create(code='M', name='Monthly')


@pytest.fixture
def run(calendar):
    return PayrollRun.objects.create(calendar=calendar, period_start=datetime.date(2026, 6, 1),
                                     period_end=datetime.date(2026, 6, 30))


@pytest.fixture
def staff(person, calendar):
    maker = person('maker', 'HR_MAKER', employee=False)

    def make(name, basic='2200', housing='300', scheme='SPK', since='2025-01-01', born='1990-05-05', **employee):
        who = person(name)
        who.employee.person.date_of_birth = born
        who.employee.person.save()
        for field, value in employee.items():
            setattr(who.employee, field, value)
        who.employee.save()
        who.employee.refresh_from_db()
        EmployeePayrollProfile.objects.create(employee=who.employee, calendar=calendar, bank_name='B',
                                              bank_account_number='1', pension_scheme=scheme)
        if basic:
            who.package = package(who, basic, housing, since)
        return who

    def package(who, basic, housing, since, **extra):
        return EmployeePackage.objects.create(**{
            'employee': who.employee, 'effective_date': since, 'total_ctc': D(basic) + D(housing),
            'status': 'ACTIVE', 'created_by': maker.user,
            'components': [{'code': 'SC-BASIC', 'amount': basic}, {'code': 'SC-HSNG', 'amount': housing}], **extra})
    make.package = package
    return make


@pytest.fixture
def officer(person):
    return person('officer', 'PAYROLL_OFFICER', employee=False)


@pytest.fixture
def checker(person):
    return person('checker', 'HR_CHECKER', employee=False)


def calculate(who, run):
    done = who.post(f'{RUNS}{run.pk}/calculate/')
    assert done.status_code == 200, done.data
    return done.data


def slip(run, who):
    p = Payslip.objects.get(payroll_run=run, employee=who.employee)
    return tuple(str(x) for x in (
        p.basic_pay, p.total_allowances, p.total_deductions, p.net_pay, p.employer_contributions))


def test_a_full_month(run, staff, officer):
    ali = staff('ali')
    result = calculate(officer, run)
    assert slip(run, ali) == ('2200.00', '300.00', '187.00', '2313.00', '209.00')
    assert result['status'] == 'PROCESSING'
    assert (result['total_gross'], result['total_net'], result['employee_count']) == ('2500.00', '2313.00', 1)
    calculate(officer, run)   # again: nothing doubles
    assert slip(run, ali)[3] == '2313.00'
    assert PayslipLine.objects.count() == 4


def test_unpaid_leave_reduces_basic_but_not_housing(run, staff, officer):
    ali = staff('ali')
    unpaid = LeaveType.objects.create(code='UL', name='Unpaid', is_paid=False)
    paid = LeaveType.objects.create(code='AL', name='Annual')
    make = LeaveRequest.objects.create
    make(employee=ali.employee, leave_type=unpaid, status='APPROVED',
         start_date='2026-06-08', end_date='2026-06-09', days_requested=2)
    # 29 June to 3 July: two of its five days are in June.
    make(employee=ali.employee, leave_type=unpaid, status='APPROVED',
         start_date='2026-06-29', end_date='2026-07-03', days_requested=5)
    make(employee=ali.employee, leave_type=paid, status='APPROVED',
         start_date='2026-06-15', end_date='2026-06-16', days_requested=2)
    make(employee=ali.employee, leave_type=unpaid, status='PENDING',
         start_date='2026-06-17', end_date='2026-06-18', days_requested=2)
    calculate(officer, run)
    assert slip(run, ali)[:3] == ('1800.00', '300.00', '153.00')   # 18 of 22 days; SPK on 1800
    assert PayslipLine.objects.get(element__category='BASIC').note == '2200 × 18 of 22 days'


def test_weekends_inside_unpaid_leave_are_not_deducted(run, staff, officer):
    ali = staff('ali')
    LeaveRequest.objects.create(
        employee=ali.employee, leave_type=LeaveType.objects.create(code='UL', name='U', is_paid=False),
        status='APPROVED', start_date='2026-06-05', end_date='2026-06-08', days_requested=4)
    calculate(officer, run)
    assert slip(run, ali)[0] == '2000.00'


def test_joining_leaving_and_a_pay_rise_mid_month(run, staff, officer):
    joiner = staff('joiner', hire_date='2026-06-16', since='2026-06-16')
    leaver = staff('leaver', employment_status='RESIGNED', termination_date='2026-06-12')
    raised = staff('raised')
    EmployeePackage.objects.filter(pk=raised.package.pk).update(status='SUPERSEDED', valid_to='2026-06-16')
    staff.package(raised, '4400', '300', '2026-06-16')
    staff('gone', employment_status='RESIGNED', termination_date='2026-05-31')
    calculate(officer, run)
    assert slip(run, joiner)[:2] == ('1100.00', '150.00')
    assert slip(run, leaver)[:2] == ('1000.00', '136.36')
    assert slip(run, raised)[:2] == ('3300.00', '300.00')
    assert Payslip.objects.count() == 3


def test_a_rise_approved_for_next_month_waits(run, staff, officer):
    ali = staff('ali')
    EmployeePackage.objects.filter(pk=ali.package.pk).update(status='SUPERSEDED', valid_to='2026-07-01')
    staff.package(ali, '9000', '0', '2026-07-01')
    calculate(officer, run)
    assert slip(run, ali)[0] == '2200.00'


def test_overtime_is_paid_but_not_pensionable(run, staff, officer):
    ali = staff('ali', basic='2288', housing='0')
    holidays = HolidayCalendar.objects.create(name='BN', year=2026, country='Brunei')
    HolidayCalendarEntry.objects.create(calendar=holidays, date='2026-06-17', name='New Year')
    for date, hours, status in (('2026-06-02', 2, 'APPROVED'), ('2026-06-07', 8, 'APPROVED'),
                                ('2026-06-17', 8, 'APPROVED'), ('2026-06-03', 5, 'PENDING')):
        OvertimeRequest.objects.create(employee=ali.employee, date=date, hours_requested=hours, status=status)
    calculate(officer, run)
    # 36.00 weekday + 211.20 Sunday + 105.60 public holiday
    assert slip(run, ali)[:3] == ('2288.00', '352.80', '194.48')


def test_who_contributes(run, staff, officer):
    foreign = staff('foreign', scheme='NONE')
    older = staff('older', born='1966-05-30')
    turning = staff('turning', born='1966-06-20')
    deferred = staff('deferred', scheme='TAP_SCP', born='1973-01-01')
    result = calculate(officer, run)
    assert slip(run, foreign)[2] == slip(run, older)[2] == '0.00'
    assert slip(run, turning)[2] == slip(run, deferred)[2] == '187.00'
    assert set(PayslipLine.objects.filter(employee=deferred.employee, is_deduction=True)
               .values_list('element__code', 'amount')) == {('TAP-EE', D(110)), ('SCP-EE', D(77))}
    assert any('60 or over' in w for w in result['calculation_notes']['warnings'])


def test_people_who_cannot_be_paid_are_named_and_block_locking(run, staff, officer, person):
    staff('noscheme', scheme='')
    staff('nopackage', basic='')
    EmployeePackage.objects.filter(pk=staff('nosplit').package.pk).update(components=[])
    EmployeePackage.objects.filter(pk=staff('ringgit').package.pk).update(currency='MYR')
    person('noprofile')
    notes = calculate(officer, run)['calculation_notes']
    assert sorted(p.split(' ')[0] for p in notes['problems']) == ['nopackage', 'noscheme', 'nosplit', 'ringgit']
    assert any(w.startswith('noprofile') for w in notes['warnings'])
    assert officer.post(f'{RUNS}{run.pk}/lock_run/').status_code == 400
    EmployeePayrollProfile.objects.update(is_active=False)
    calculate(officer, run)
    assert officer.post(f'{RUNS}{run.pk}/lock_run/').status_code == 200


def test_tax_and_adjustments_reach_net_pay(run, staff, officer, checker):
    ali = staff('ali')
    tax = PayrollElement.objects.create(code='TAX', name='Tax', category='TAX')
    bonus = PayrollElement.objects.create(code='BON', name='Bonus', category='ALLOWANCE')
    loan = PayrollElement.objects.create(code='LOAN', name='Loan', category='DEDUCTION')
    PayslipLine.objects.create(payroll_run=run, employee=ali.employee, element=tax, amount=100)
    calculate(officer, run)
    ids = []
    for element, amount in ((bonus, '500'), (loan, '50'), (bonus, '9999')):
        made = officer.post(f'{V}payroll-adjustments/', {
            'payroll_run': str(run.pk), 'employee': str(ali.employee.pk), 'element': str(element.pk),
            'amount': amount, 'reason': 'x'})
        assert made.status_code == 201, made.data
        ids.append(made.data['id'])
    assert officer.post(f'{V}payroll-adjustments/{ids[0]}/approve/').status_code == 403
    for pk in ids[:2]:
        assert checker.post(f'{V}payroll-adjustments/{pk}/approve/').status_code == 200
    assert 'pending' in officer.post(f'{RUNS}{run.pk}/lock_run/').data['detail']
    checker.post(f'{V}payroll-adjustments/{ids[2]}/reject/')
    assert officer.post(f'{RUNS}{run.pk}/lock_run/').status_code == 200
    # 2500 + 500 bonus; 187 SPK (none on the bonus) + 100 tax + 50 loan
    assert slip(run, ali)[1:4] == ('800.00', '337.00', '2663.00')


def test_hand_entered_lines_win_and_contributions_follow_them(run, staff, officer):
    ali = staff('ali')
    calculate(officer, run)
    basic = PayslipLine.objects.get(element__category='BASIC')
    assert officer.patch(f'{V}payslip-lines/{basic.pk}/', {'amount': '1000'}).status_code == 200
    assert 'Calculate again' in officer.post(f'{RUNS}{run.pk}/lock_run/').data['detail']
    calculate(officer, run)
    assert slip(run, ali) == ('1000.00', '300.00', '85.00', '1215.00', '105.00')


def test_the_run_from_start_to_payslip(run, staff, officer, checker):
    ali, bob = staff('ali'), staff('bob')
    calculate(officer, run)
    assert officer.post(f'{RUNS}{run.pk}/lock_run/').status_code == 200
    line = PayslipLine.objects.first()
    assert officer.patch(f'{V}payslip-lines/{line.pk}/', {'amount': '1'}).status_code == 400
    assert officer.post(f'{RUNS}{run.pk}/calculate/').status_code == 400
    assert officer.post(f'{RUNS}{run.pk}/approve/').status_code == 403
    assert officer.post(f'{RUNS}{run.pk}/unlock/').status_code == 200
    calculate(officer, run)
    officer.post(f'{RUNS}{run.pk}/lock_run/')
    assert checker.post(f'{RUNS}{run.pk}/approve/').status_code == 200
    assert officer.post(f'{RUNS}{run.pk}/unlock/').status_code == 400
    mine = ali.get(f'{V}payslips/my_payslips/').data['results']
    assert len(mine) == 1
    lines = ali.get(f"{V}payslips/{mine[0]['id']}/breakdown/").data
    assert [(x['name'], x['amount'], x['kind']) for x in lines] == [
        ('Basic Salary', '2200.00', 'earning'), ('Housing Allowance', '300.00', 'earning'),
        ('SPK (Employee)', '187.00', 'deduction'), ('SPK (Employer)', '209.00', 'employer')]
    assert bob.get(f"{V}payslips/{mine[0]['id']}/breakdown/").status_code == 404
    posted = checker.post(f'{RUNS}{run.pk}/generate_gl_postings/')
    assert posted.data['balanced'] is True, posted.data


def test_overlapping_and_odd_periods_are_refused(run, staff, officer, calendar):
    make = PayrollRun.objects.create
    overlap = make(calendar=calendar, period_start='2026-06-15', period_end='2026-07-14')
    assert 'paid twice' in officer.post(f'{RUNS}{overlap.pk}/calculate/').data['detail']
    week = make(calendar=calendar, period_start='2026-08-01', period_end='2026-08-07')
    assert officer.post(f'{RUNS}{week.pk}/calculate/').status_code == 400
    old = make(calendar=calendar, period_start='2023-06-01', period_end='2023-06-30')
    assert 'July 2023' in officer.post(f'{RUNS}{old.pk}/calculate/').data['detail']


def test_late_overtime_is_pointed_out(run, staff, officer, calendar):
    from django.utils import timezone
    ali = staff('ali')
    PayrollRun.objects.create(calendar=calendar, period_start='2026-05-01', period_end='2026-05-31',
                              status='PAID', locked_at=timezone.now() - datetime.timedelta(days=9))
    OvertimeRequest.objects.create(employee=ali.employee, date='2026-05-20', hours_requested=2,
                                   status='APPROVED', approved_at=timezone.now())
    assert any('20 May' in w for w in calculate(officer, run)['calculation_notes']['warnings'])


def test_work_week_setting(run, staff, officer, person):
    ali, admin = staff('ali', hire_date='2026-06-26', since='2026-06-26'), person('adm', 'SYSTEM_ADMIN')
    week = ['FULL', 'FULL', 'FULL', 'FULL', 'REST', 'HALF', 'FULL']   # Friday rest day, Saturday half day
    assert officer.put('/api/v1/core/work-week/', {'days': week}, format='json').status_code == 403
    assert admin.put('/api/v1/core/work-week/', {'days': ['OFF'] * 7}, format='json').status_code == 400
    assert admin.put('/api/v1/core/work-week/', {'days': week}, format='json').status_code == 200
    calculate(officer, run)
    # 26 to 30 June: rest, half, full, full, full = 3.5 of the month's 24 days
    assert slip(run, ali)[0] == '320.83'


# ── Access and packages ──────────────────────────────────────────────────────

def test_who_may_open_payroll(run, staff, officer):
    ali = staff('ali')
    for page in ('payroll-runs', 'payroll-calendars', 'payroll-elements', 'payroll-employee-profiles',
                 'payslip-lines', 'payroll-adjustments', 'payroll-gl-postings'):
        assert officer.get(f'{V}{page}/').status_code == 200, page
        assert ali.get(f'{V}{page}/').status_code == 403, page
    assert ali.post(f'{RUNS}{run.pk}/calculate/').status_code == 403


def test_package_breakdown(person, staff):
    hr, ali = person('hr', 'HR_MAKER'), staff('ali')
    url = '/api/v1/compensation/employee-packages/'
    basic, housing = (SalaryComponent.objects.get(code=c) for c in ('SC-BASIC', 'SC-HSNG'))
    items = [{'component_id': str(basic.pk), 'amount': '1000'}, {'component_id': str(housing.pk), 'amount': '200.5'}]
    body = {'employee': str(ali.employee.pk), 'effective_date': '2026-07-01', 'currency': 'BND', 'components': items}
    assert hr.post(url, {**body, 'total_ctc': '1300'}, format='json').status_code == 400
    made = hr.post(url, {**body, 'total_ctc': '1200.5'}, format='json')
    assert made.status_code == 201, made.data
    assert made.data['components'][1]['amount'] == '200.50'
    # An approved package saved as one figure can be split without changing its total.
    EmployeePackage.objects.filter(pk=ali.package.pk).update(components=[], total_ctc='1200.50')
    split = f'{url}{ali.package.pk}/add_breakdown/'
    assert hr.post(split, {'components': items[:1]}, format='json').status_code == 400
    assert hr.post(split, {'components': items}, format='json').status_code == 200
    assert hr.post(split, {'components': items}, format='json').status_code == 400


# ── Two people for every run ─────────────────────────────────────────────────

@pytest.fixture
def boss(person):
    """An HR admin, who may both prepare and approve."""
    return person('boss', 'HR_ADMIN', employee=False)


def lock(who, run):
    assert who.post(f'{RUNS}{run.pk}/lock_run/').status_code == 200


def test_whoever_prepared_a_run_cannot_approve_it(run, staff, boss, person):
    staff('ali')
    second = person('second', 'SYSTEM_ADMIN', employee=False)
    calculate(boss, run)
    lock(second, run)
    for who in (boss, second):
        refused = who.post(f'{RUNS}{run.pk}/approve/')
        assert refused.status_code == 403 and 'someone else' in str(refused.data)
    run.refresh_from_db()
    assert run.status == 'LOCKED'
    third = person('third', 'HR_ADMIN', employee=False)
    done = third.post(f'{RUNS}{run.pk}/approve/')
    assert done.status_code == 200
    assert {p['name'] for p in done.data['prepared_by']} == {'boss', 'second'}


@pytest.mark.parametrize('change', ['line_add', 'line_edit', 'line_delete', 'adjustment', 'dates', 'copy', 'payslips'])
def test_every_way_of_changing_a_run_counts_as_preparing_it(run, staff, officer, boss, calendar, change):
    ali = staff('ali')
    calculate(officer, run)
    bonus = PayrollElement.objects.create(code='BON', name='Bonus', category='ALLOWANCE')
    line = PayslipLine.objects.get(element__category='BASIC')
    row = {'payroll_run': str(run.pk), 'employee': str(ali.employee.pk), 'element': str(bonus.pk), 'amount': '5'}
    if change == 'line_add':
        done = boss.post(f'{V}payslip-lines/', row)
    elif change == 'line_edit':
        done = boss.patch(f'{V}payslip-lines/{line.pk}/', {'amount': '9000'})
    elif change == 'line_delete':
        done = boss.delete(f'{V}payslip-lines/{line.pk}/')
    elif change == 'adjustment':
        done = boss.post(f'{V}payroll-adjustments/', {**row, 'reason': 'x'})
    elif change == 'dates':
        done = boss.patch(f'{RUNS}{run.pk}/', {'pay_date': '2026-06-30'})
    elif change == 'payslips':
        done = boss.post(f'{RUNS}{run.pk}/generate_payslips/')
    else:
        may = PayrollRun.objects.create(calendar=calendar, period_start='2026-05-01', period_end='2026-05-31')
        PayslipLine.objects.create(payroll_run=may, employee=ali.employee, element=bonus, amount=5)
        done = boss.post(f'{RUNS}{run.pk}/copy_payslip_lines_from/', {'source_run': str(may.pk)})
    assert done.status_code in (200, 201, 204), done.data
    PayrollRun.objects.filter(pk=run.pk).update(status='LOCKED')
    assert boss.post(f'{RUNS}{run.pk}/approve/').status_code == 403


def test_looking_and_unlocking_do_not_count_as_preparing(run, staff, officer, checker):
    staff('ali')
    calculate(officer, run)
    lock(officer, run)
    checker.get(f'{RUNS}{run.pk}/')
    assert checker.post(f'{RUNS}{run.pk}/unlock/').status_code == 200
    calculate(officer, run)
    lock(officer, run)
    assert checker.post(f'{RUNS}{run.pk}/approve/').status_code == 200


def test_whoever_added_an_adjustment_cannot_approve_it(run, staff, boss, checker):
    ali = staff('ali')
    bonus = PayrollElement.objects.create(code='BON', name='Bonus', category='ALLOWANCE')
    made = boss.post(f'{V}payroll-adjustments/', {
        'payroll_run': str(run.pk), 'employee': str(ali.employee.pk), 'element': str(bonus.pk),
        'amount': '500', 'reason': 'x'})
    url = f"{V}payroll-adjustments/{made.data['id']}/approve/"
    assert boss.post(url).status_code == 403
    assert checker.post(url).status_code == 200
    # Approving an adjustment is a check, not preparation.
    calculate(boss, run)
    lock(boss, run)
    assert checker.post(f'{RUNS}{run.pk}/approve/').status_code == 200


def test_the_update_finds_who_prepared_waiting_runs(run, staff, officer, boss, checker):
    import importlib
    from django.apps import apps as django_apps
    staff('ali')
    calculate(officer, run)
    line = PayslipLine.objects.get(element__category='BASIC')
    boss.patch(f'{V}payslip-lines/{line.pk}/', {'amount': '3000'}, format='json')
    run.prepared_by.clear()
    importlib.import_module('apps.payroll.migrations.0005_payrollrun_prepared_by').find_preparers(django_apps, None)
    assert {u.username for u in run.prepared_by.all()} == {'officer', 'boss'}
