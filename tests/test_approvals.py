"""An approval must have the same effect wherever it is given, and by the right person."""
import datetime

import pytest

from apps.core_hr.models import OrgUnit
from apps.workflow.models import WorkflowRequest, WorkflowRule
from apps.workforce.models import LeaveRequest, LeaveType, OvertimeRequest

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures('workflow_rules')]
LEAVE = '/api/v1/workforce/leave-requests/'
WF = '/api/v1/workflow/requests/'


@pytest.fixture
def team(person):
    boss = person('boss', 'MANAGER')
    return {
        'boss': boss, 'ali': person('ali', manager=boss), 'other': person('other', 'MANAGER'),
        'checker': person('checker', 'HR_CHECKER'), 'admin': person('admin', 'HR_ADMIN'),
        'root': person('root', 'SYSTEM_ADMIN'), 'maker': person('maker', 'HR_MAKER'),
    }


@pytest.fixture
def leave(team):
    kind = LeaveType.objects.create(code='AL', name='Annual')
    ali = team['ali']
    made = ali.post(LEAVE, {
        'employee': str(ali.employee.pk), 'leave_type': str(kind.pk),
        'start_date': '2026-03-02', 'end_date': '2026-03-03', 'days_requested': '2',
    })
    assert made.status_code == 201, made.data
    sent = ali.post(f"{LEAVE}{made.data['id']}/submit_for_approval/")
    assert sent.status_code == 200, sent.data
    return LeaveRequest.objects.get(pk=made.data['id'])


def test_approving_on_the_workflow_page_approves_the_leave(team, leave):
    url = f'{WF}{leave.workflow_request_id}/approve/'
    assert team['boss'].post(url).status_code == 200
    leave.refresh_from_db()
    assert leave.status == 'PENDING'
    assert team['checker'].post(url, {'comment': 'enjoy'}).status_code == 200
    leave.refresh_from_db()
    assert (leave.status, leave.reviewed_by, leave.review_notes) == ('APPROVED', team['checker'].user, 'enjoy')


def test_rejecting_on_the_workflow_page_rejects_the_leave(team, leave):
    team['boss'].post(f'{WF}{leave.workflow_request_id}/reject/', {'comment': 'busy week'})
    leave.refresh_from_db()
    assert leave.status == 'REJECTED'


def test_leave_screen_and_workflow_page_agree(team, leave):
    assert team['boss'].post(f'{LEAVE}{leave.pk}/workflow_approve/').status_code == 200
    assert team['checker'].post(f'{LEAVE}{leave.pk}/workflow_approve/').status_code == 200
    leave.refresh_from_db()
    assert leave.status == leave.workflow_request.status == 'APPROVED'


def test_only_the_line_manager_sees_and_decides_the_manager_step(team, leave):
    def listed(client):
        return [r['id'] for r in client.get(WF).data['results']]

    assert listed(team['boss']) == [str(leave.workflow_request_id)]
    assert listed(team['other']) == []
    assert team['other'].post(f'{WF}{leave.workflow_request_id}/approve/').status_code == 404
    # HR sees it, but isn't the one it is waiting for.
    row = team['checker'].get(WF).data['results'][0]
    assert row['can_act'] is False
    assert 'Annual' in row['record_summary']
    assert team['checker'].post(f'{WF}{leave.workflow_request_id}/approve/').status_code == 403
    assert team['boss'].get(WF).data['results'][0]['can_act'] is True


def test_line_manager_does_not_need_the_manager_role(person, team):
    lead = person('lead')
    team['ali'].employee.manager = lead.employee
    team['ali'].employee.save()
    ot = OvertimeRequest.objects.create(
        employee=team['ali'].employee, date=datetime.date(2026, 3, 1), hours_requested=2, reason='x')
    team['ali'].post(f'/api/v1/workforce/overtime/{ot.pk}/submit_for_approval/')
    ot.refresh_from_db()
    assert lead.post(f'{WF}{ot.workflow_request_id}/approve/').status_code == 200


def test_manager_step_falls_to_any_manager_when_there_is_no_line_manager(team, leave):
    team['ali'].employee.manager = None
    team['ali'].employee.save()
    assert team['other'].post(f'{WF}{leave.workflow_request_id}/approve/').status_code == 200


def test_employee_cannot_approve_leave_hr_filed_for_them(team):
    kind = LeaveType.objects.create(code='SL', name='Sick')
    row = LeaveRequest.objects.create(
        employee=team['checker'].employee, leave_type=kind, days_requested=1,
        start_date=datetime.date(2026, 3, 1), end_date=datetime.date(2026, 3, 1))
    team['maker'].post(f'{LEAVE}{row.pk}/submit_for_approval/')
    row.refresh_from_db()
    assert team['boss'].post(f'{WF}{row.workflow_request_id}/approve/').status_code == 200
    assert team['checker'].post(f'{WF}{row.workflow_request_id}/approve/').status_code == 403


def test_one_click_decision_cannot_cut_across_a_running_approval(team, leave):
    for action in ('approve', 'reject'):
        assert team['checker'].post(f'{LEAVE}{leave.pk}/{action}/').status_code == 400
    leave.refresh_from_db()
    assert leave.status == 'PENDING'


def test_approved_leave_cannot_be_submitted_again(team, leave):
    for who in ('boss', 'checker'):
        team[who].post(f'{WF}{leave.workflow_request_id}/approve/')
    assert team['ali'].post(f'{LEAVE}{leave.pk}/submit_for_approval/').status_code == 400
    leave.refresh_from_db()
    assert leave.status == 'APPROVED'


def _org_unit(team):
    unit = OrgUnit.objects.create(code='IT', name='IT')
    url = f'/api/v1/core/org-units/{unit.pk}/'
    assert team['maker'].post(f'{url}submit_for_approval/').status_code == 200
    unit.refresh_from_db()
    return unit, url


def test_one_admin_cannot_clear_every_step(team):
    unit, _ = _org_unit(team)
    approve = f'{WF}{unit.workflow_request_id}/approve/'
    assert team['admin'].post(approve).status_code == 200
    assert team['admin'].post(approve).status_code == 403
    assert team['root'].post(approve).status_code == 200
    unit.refresh_from_db()
    assert unit.workflow_request.status == 'APPROVED'


def test_one_admin_may_clear_every_step_when_the_rule_allows_it(team):
    WorkflowRule.objects.filter(workflow_code='ORG_UNIT_APPROVAL').update(segregation_of_duties=False)
    unit, _ = _org_unit(team)
    for _ in range(2):
        assert team['admin'].post(f'{WF}{unit.workflow_request_id}/approve/').status_code == 200


def test_rejected_request_can_be_submitted_again_and_keeps_its_history(team):
    unit, url = _org_unit(team)
    first = unit.workflow_request_id
    team['checker'].post(f'{url}workflow_reject/', {'comment': 'wrong parent'})
    team['admin'].post(f'{WF}{first}/reject/', {'comment': 'wrong parent'})
    again = team['maker'].post(f'{url}submit_for_approval/')
    assert again.status_code == 200, again.data
    assert again.data['id'] != str(first)
    assert WorkflowRequest.objects.get(pk=first).status == 'REJECTED'


def test_returned_request_can_be_corrected_and_resubmitted(team, leave):
    team['boss'].post(f'{WF}{leave.workflow_request_id}/return/', {'comment': 'shorten it'})
    edit = team['ali'].patch(f'{LEAVE}{leave.pk}/', {'end_date': '2026-03-02', 'days_requested': '1'})
    assert edit.status_code == 200, edit.data
    assert team['ali'].post(f'{LEAVE}{leave.pk}/submit_for_approval/').status_code == 200
    assert team['boss'].post(f'{WF}{leave.workflow_request_id}/approve/').status_code == 200


def test_every_seeded_rule_knows_its_record():
    from apps.workflow.outcomes import REGISTRY
    assert set(WorkflowRule.objects.values_list('workflow_code', flat=True)) == set(REGISTRY)


def test_benefit_enrolment_approval(team):
    from apps.benefits.models import BenefitEnrollment, BenefitPlan
    fields = {f.name for f in BenefitPlan._meta.fields}
    extra = {k: v for k, v in {'code': 'MED', 'name': 'Medical', 'plan_type': 'MEDICAL',
                               'effective_date': '2026-01-01', 'created_by': team['maker'].user}.items() if k in fields}
    enrolment = BenefitEnrollment.objects.create(
        employee=team['ali'].employee, plan=BenefitPlan.objects.create(**extra), enrollment_date='2026-01-01')
    url = f'/api/v1/benefits/benefit-enrollments/{enrolment.pk}/'
    sent = team['maker'].post(f'{url}submit_for_approval/')
    assert sent.status_code == 200, sent.data
    team['checker'].post(f"{WF}{sent.data['id']}/reject/", {'comment': 'not eligible'})
    enrolment.refresh_from_db()
    assert enrolment.status == 'SUSPENDED'
    sent = team['maker'].post(f'{url}submit_for_approval/')
    for who in ('checker', 'admin'):
        assert team[who].post(f"{WF}{sent.data['id']}/approve/").status_code == 200
    enrolment.refresh_from_db()
    assert (enrolment.status, enrolment.approved_by) == ('ACTIVE', team['admin'].user)
