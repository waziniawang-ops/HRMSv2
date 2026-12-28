import datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.workforce.models import LeaveBalance, LeavePolicy, LeaveRequest, LeaveType

pytestmark = pytest.mark.django_db
LEAVE = '/api/v1/workforce/leave-requests/'
BALANCES = '/api/v1/workforce/leave-balances/'
WF = '/api/v1/workflow/requests/'


@pytest.fixture(autouse=True)
def mid_year(monkeypatch):
    # A fixed "today", so these don't depend on how close to New Year they run.
    monkeypatch.setattr(timezone, 'localdate', lambda *a, **k: datetime.date(2026, 6, 15))


@pytest.fixture
def annual(db):
    return LeaveType.objects.create(
        code='AL', name='Annual', days_per_year=10, carry_forward=True, max_carry_days=5)


@pytest.fixture
def team(person, workflow_rules):
    boss = person('boss', 'MANAGER')
    return {'boss': boss, 'ali': person('ali', manager=boss), 'hr': person('hr', 'HR_CHECKER')}


def ask(who, kind, start, end, days, by=None):
    return (by or who).post(LEAVE, {
        'employee': str(who.employee.pk), 'leave_type': str(kind.pk),
        'start_date': start, 'end_date': end, 'days_requested': days})


def send(who, kind, start, end, days):
    made = ask(who, kind, start, end, days)
    assert made.status_code == 201, made.data
    sent = who.post(f"{LEAVE}{made.data['id']}/submit_for_approval/")
    assert sent.status_code == 200, sent.data
    return LeaveRequest.objects.get(pk=made.data['id'])


def figures(who, kind, year=2026):
    b = LeaveBalance.objects.get(employee=who.employee, leave_type=kind, year=year)
    return tuple(int(x) for x in (b.used_days, b.pending_days, b.available_days))


def approve(team, leave):
    for who in ('boss', 'hr'):
        done = team[who].post(f'{WF}{leave.workflow_request_id}/approve/')
        assert done.status_code == 200, done.data


def test_days_are_held_then_deducted_then_given_back(team, annual):
    ali = team['ali']
    leave = send(ali, annual, '2026-07-01', '2026-07-03', '3')
    assert figures(ali, annual) == (0, 3, 7)
    approve(team, leave)
    assert figures(ali, annual) == (3, 0, 7)
    assert ali.post(f'{LEAVE}{leave.pk}/cancel/').status_code == 200
    assert figures(ali, annual) == (0, 0, 10)
    assert ali.post(f'{LEAVE}{leave.pk}/cancel/').status_code == 400


def test_rejection_gives_the_days_back(team, annual):
    leave = send(team['ali'], annual, '2026-07-01', '2026-07-03', '3')
    done = team['boss'].post(f'{WF}{leave.workflow_request_id}/reject/', {'comment': 'busy week'})
    assert done.status_code == 200, done.data
    assert figures(team['ali'], annual) == (0, 0, 10)


def test_one_click_approval_deducts_too(team, annual):
    ali = team['ali']
    leave = LeaveRequest.objects.create(employee=ali.employee, leave_type=annual, status='PENDING',
                                        start_date='2026-07-01', end_date='2026-07-03', days_requested=3)
    assert len(ali.get(f'{BALANCES}my_balances/').data) == 1
    assert figures(ali, annual) == (0, 3, 7)
    assert team['hr'].post(f'{LEAVE}{leave.pk}/approve/').status_code == 200
    assert figures(ali, annual) == (3, 0, 7)


def test_more_than_the_balance_is_refused_and_not_saved(team, annual):
    ali = team['ali']
    send(ali, annual, '2026-07-01', '2026-07-10', '8')
    refused = ask(ali, annual, '2026-08-03', '2026-08-05', '3')
    assert refused.status_code == 400
    assert 'Not enough Annual: 2 days left for 2026' in str(refused.data)
    assert LeaveRequest.objects.count() == 1
    assert ask(ali, annual, '2026-08-03', '2026-08-04', '2').status_code == 201


def test_a_draft_that_no_longer_fits_cannot_be_sent(team, annual):
    ali = team['ali']
    drafts = [ask(ali, annual, start, end, '6').data['id']
              for start, end in (('2026-07-01', '2026-07-08'), ('2026-08-03', '2026-08-10'))]
    assert ali.post(f'{LEAVE}{drafts[0]}/submit_for_approval/').status_code == 200
    assert ali.post(f'{LEAVE}{drafts[1]}/submit_for_approval/').status_code == 400
    assert LeaveRequest.objects.get(pk=drafts[1]).status == 'DRAFT'
    assert figures(ali, annual) == (0, 6, 4)


def test_editing_checks_the_new_days(team, annual):
    draft = ask(team['ali'], annual, '2026-07-01', '2026-07-02', '2').data['id']
    assert team['ali'].patch(f'{LEAVE}{draft}/', {'end_date': '2026-07-15'}).status_code == 400
    assert team['ali'].patch(f'{LEAVE}{draft}/', {'end_date': '2026-07-14'}).status_code == 200


def test_overlapping_leave_is_refused_but_two_half_days_are_fine(team, annual):
    ali = team['ali']
    send(ali, annual, '2026-07-01', '2026-07-03', '3')
    assert 'overlap' in str(ask(ali, annual, '2026-07-03', '2026-07-06', '2').data)
    send(ali, annual, '2026-07-10', '2026-07-10', '0.5')
    assert ask(ali, annual, '2026-07-10', '2026-07-10', '1').status_code == 400
    send(ali, annual, '2026-07-10', '2026-07-10', '0.5')


def test_leave_type_without_days_or_policy_has_no_limit(team):
    unpaid = LeaveType.objects.create(code='UL', name='Unpaid', is_paid=False)
    send(team['ali'], unpaid, '2026-07-01', '2026-09-30', '66')
    assert not LeaveBalance.objects.exists()


def test_leave_counts_in_the_year_it_starts(team, annual):
    send(team['ali'], annual, '2026-12-30', '2027-01-04', '4')
    send(team['ali'], annual, '2027-02-01', '2027-02-02', '2')
    assert figures(team['ali'], annual, 2026) == (0, 4, 6)
    assert figures(team['ali'], annual, 2027) == (0, 2, 8)


def test_moving_leave_to_another_type_moves_the_days(team, annual):
    sick = LeaveType.objects.create(code='SL', name='Sick', days_per_year=14)
    leave = send(team['ali'], annual, '2026-07-01', '2026-07-03', '3')
    leave.leave_type = sick
    leave.save()
    team['ali'].get(f'{BALANCES}my_balances/')
    assert figures(team['ali'], annual) == (0, 0, 10)
    assert figures(team['ali'], sick) == (0, 3, 11)


# ── Cancelling ───────────────────────────────────────────────────────────────

def test_cancelling_during_approval_closes_the_approval(team, annual):
    leave = send(team['ali'], annual, '2026-07-01', '2026-07-03', '3')
    assert team['boss'].post(f'{LEAVE}{leave.pk}/cancel/').status_code == 403
    assert team['ali'].post(f'{LEAVE}{leave.pk}/cancel/').status_code == 200
    leave.refresh_from_db()
    assert (leave.status, leave.workflow_request.status) == ('CANCELLED', 'CANCELLED')
    assert team['boss'].post(f'{WF}{leave.workflow_request_id}/approve/').status_code == 400
    assert figures(team['ali'], annual) == (0, 0, 10)


def test_leave_that_has_started_takes_hr_to_cancel(team, annual):
    leave = send(team['ali'], annual, '2026-06-15', '2026-06-16', '2')
    approve(team, leave)
    assert team['ali'].post(f'{LEAVE}{leave.pk}/cancel/').status_code == 400
    assert team['hr'].post(f'{LEAVE}{leave.pk}/cancel/', {'reason': 'recalled'}).status_code == 200
    assert figures(team['ali'], annual) == (0, 0, 10)


# ── HR ───────────────────────────────────────────────────────────────────────

def test_setting_up_a_year_carries_days_over_and_keeps_hr_figures(team, annual):
    ali, boss, hr = team['ali'], team['boss'], team['hr']
    LeaveBalance.objects.create(employee=ali.employee, leave_type=annual, year=2025, entitled_days=10, used_days=2)
    LeaveBalance.objects.create(employee=boss.employee, leave_type=annual, year=2026, entitled_days=30)
    gone = team['hr'].employee
    gone.employment_status = 'RESIGNED'
    gone.save()
    assert ali.post(f'{BALANCES}set_up_year/', {'year': 2026}).status_code == 403
    done = hr.post(f'{BALANCES}set_up_year/', {'year': 2026})
    assert (done.data['created'], done.data['updated']) == (1, 0)
    assert figures(ali, annual) == (0, 0, 15)   # 10 + 8 left over, capped at 5
    assert figures(boss, annual) == (0, 0, 30)
    assert hr.post(f'{BALANCES}set_up_year/', {'year': 2026}).data['created'] == 0
    hr.post(f'{BALANCES}set_up_year/', {'year': 2027})
    assert figures(ali, annual, 2027) == (0, 0, 10)  # 2026 isn't over, so nothing carried yet
    assert hr.post(f'{BALANCES}set_up_year/', {'year': 2031}).status_code == 400


def test_running_set_up_again_in_january_adds_carried_days_but_keeps_zeros(team, annual, monkeypatch):
    ali, boss, hr = team['ali'], team['boss'], team['hr']
    LeaveBalance.objects.create(employee=ali.employee, leave_type=annual, year=2026, entitled_days=10, used_days=7)
    hr.post(f'{BALANCES}set_up_year/', {'year': 2027})
    LeaveBalance.objects.filter(employee=boss.employee, year=2027).update(entitled_days=0)
    monkeypatch.setattr(timezone, 'localdate', lambda *a, **k: datetime.date(2027, 1, 4))
    assert hr.post(f'{BALANCES}set_up_year/', {'year': 2027}).data['created'] == 0
    assert figures(ali, annual, 2027) == (0, 0, 13)
    assert figures(boss, annual, 2027)[2] <= 5
    assert LeaveBalance.objects.get(employee=boss.employee, year=2027).entitled_days == 0


def test_hr_can_enter_days_taken_elsewhere_but_not_on_their_own_balance(team, annual):
    ali, hr = team['ali'], team['hr']
    send(ali, annual, '2026-07-01', '2026-07-03', '3')
    row = LeaveBalance.objects.get(employee=ali.employee)
    changed = hr.patch(f'{BALANCES}{row.pk}/', {'opening_used_days': '4', 'used_days': '0'})
    assert changed.status_code == 200, changed.data
    assert Decimal(changed.data['used_days']) == 4
    assert figures(ali, annual) == (4, 3, 3)
    hr.get(f'{BALANCES}my_balances/')
    own = LeaveBalance.objects.get(employee=hr.employee)
    assert hr.patch(f'{BALANCES}{own.pk}/', {'entitled_days': '99'}).status_code == 403


@pytest.mark.parametrize('gender,expected', [('F', 98), ('FEMALE', 98), ('M', 0), ('', 0)])
def test_policies_decide_who_is_entitled(team, gender, expected):
    ali = team['ali']
    maternity = LeaveType.objects.create(code='ML', name='Maternity', days_per_year=60)
    LeavePolicy.objects.create(leave_type=maternity, gender='FEMALE', days_entitled=98)
    ali.employee.person.gender = gender
    ali.employee.person.save()
    ali.get(f'{BALANCES}my_balances/')
    assert figures(ali, maternity) == (0, 0, expected)


def test_longer_service_wins(team, annual):
    for months, days in ((0, 12), (24, 18), (120, 25)):   # ali joined in January 2024
        LeavePolicy.objects.create(leave_type=annual, days_entitled=days, min_service_months=months)
    team['ali'].get(f'{BALANCES}my_balances/')
    assert figures(team['ali'], annual) == (0, 0, 18)


def test_migration_keeps_hand_entered_days(team, annual):
    from importlib import import_module
    from django.apps import apps
    ali, boss = team['ali'], team['boss']
    for who in (ali, boss):
        LeaveRequest.objects.create(employee=who.employee, leave_type=annual, status='APPROVED',
                                    start_date='2026-03-02', end_date='2026-03-04', days_requested=3)
    LeaveBalance.objects.create(employee=ali.employee, leave_type=annual, year=2026, entitled_days=10)
    LeaveBalance.objects.create(employee=boss.employee, leave_type=annual, year=2026, entitled_days=10, used_days=5)
    import_module('apps.workforce.migrations.0004_leavebalance_opening_used_days').recalculate(apps, None)
    assert figures(ali, annual) == (3, 0, 7)
    assert figures(boss, annual) == (5, 0, 5)
