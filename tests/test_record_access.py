"""Who can see and change which records, and what is final once approved."""
import datetime

import pytest

pytestmark = pytest.mark.django_db
V = '/api/v1/'
D = datetime.date


def rows(response):
    assert response.status_code == 200, response.data
    return response.data['results']


@pytest.fixture
def team(person):
    class Team:
        boss = person('boss', 'MANAGER')
        other_boss = person('boss2', 'MANAGER')
        hr = person('hr', 'HR_ADMIN')
        maker = person('maker', 'HR_MAKER')
        checker = person('checker', 'HR_CHECKER')
        bob = person('bob')
    Team.ali = person('ali', manager=Team.boss)
    return Team


def claim_body(who, **extra):
    return {'employee': str(who.employee.pk), 'claim_title': 't', 'period_start': '2026-01-01',
            'period_end': '2026-01-31', 'currency': 'BND', **extra}


class TestClaims:
    URL = f'{V}claims/claims/'

    def test_cannot_create_approved_or_for_someone_else(self, team):
        assert team.ali.post(self.URL, claim_body(team.ali, status='APPROVED'), format='json').status_code == 400
        assert team.ali.post(self.URL, claim_body(team.bob), format='json').status_code == 403

    def test_own_claim_lifecycle(self, team):
        r = team.ali.post(self.URL, claim_body(team.ali, status='DRAFT'), format='json')
        assert r.status_code == 201, r.data
        url = f"{self.URL}{r.data['id']}/"
        assert rows(team.bob.get(self.URL)) == [] and team.bob.get(url).status_code == 404
        assert team.bob.delete(url).status_code == 404
        assert len(rows(team.checker.get(self.URL))) == 1
        # Forms resend the current status; that must keep working.
        assert team.ali.patch(url, {'claim_title': 'x', 'status': 'DRAFT'}, format='json').status_code == 200
        assert team.ali.patch(url, {'employee': str(team.bob.employee.pk)}, format='json').status_code == 403
        r = team.ali.post(f'{url}submit/')
        assert r.status_code == 200, r.data
        assert team.ali.patch(url, {'claim_title': 'y'}, format='json').status_code == 400
        assert team.ali.post(f'{url}approve/').status_code == 403
        r = team.checker.post(f'{url}approve/')
        assert r.status_code == 200, r.data
        assert team.maker.patch(url, {'claim_title': 'z'}, format='json').status_code == 400
        assert team.maker.delete(url).status_code == 400

    def test_checker_cannot_approve_their_own(self, team):
        r = team.checker.post(self.URL, claim_body(team.checker), format='json')
        url = f"{self.URL}{r.data['id']}/"
        assert team.checker.post(f'{url}submit/').status_code == 200
        assert team.checker.post(f'{url}approve/').status_code == 403


class TestLeaveAndAttendance:
    @pytest.fixture
    def leave_type(self):
        from apps.workforce.models import LeaveType
        return LeaveType.objects.create(code='AL', name='Annual', days_per_year=10)

    def body(self, who, leave_type):
        return {'employee': str(who.employee.pk), 'leave_type': str(leave_type.pk), 'start_date': '2026-05-04',
                'end_date': '2026-05-05', 'days_requested': '2', 'reason': 'x'}

    def test_leave(self, team, leave_type, workflow_rules):
        url = f'{V}workforce/leave-requests/'
        assert team.ali.post(url, self.body(team.bob, leave_type), format='json').status_code == 403
        assert team.boss.post(url, self.body(team.ali, leave_type), format='json').status_code == 403
        r = team.ali.post(url, self.body(team.ali, leave_type), format='json')
        assert r.status_code == 201, r.data
        one = f"{url}{r.data['id']}/"
        assert len(rows(team.boss.get(url))) == 1 and rows(team.other_boss.get(url)) == []
        assert team.boss.patch(one, {'days_requested': '1.5'}, format='json').status_code == 403
        assert team.ali.post(f'{one}submit_for_approval/').status_code == 200
        assert team.ali.patch(one, {'days_requested': '1.5'}, format='json').status_code == 400
        r = team.boss.post(f'{one}workflow_approve/')
        assert r.status_code == 200, r.data
        r = team.checker.post(f'{one}workflow_approve/')
        assert r.status_code == 200 and r.data['status'] == 'APPROVED', r.data
        assert team.ali.delete(one).status_code == 400

    def test_attendance_logs_cannot_be_rewritten(self, team):
        url = f'{V}workforce/attendance/'
        body = {'employee': str(team.ali.employee.pk), 'date': '2026-01-02', 'source': 'BIOMETRIC',
                'clock_in': '2026-01-02T01:00:00Z', 'clock_out': '2026-01-02T10:00:00Z'}
        assert team.bob.post(url, body, format='json').status_code == 403
        r = team.ali.post(url, body, format='json')
        assert r.status_code == 201 and r.data['source'] == 'MANUAL', r.data
        one = f"{url}{r.data['id']}/"
        assert team.ali.patch(one, {'clock_in': '2026-01-01T20:00:00Z'}, format='json').status_code == 403
        assert team.ali.delete(one).status_code == 403
        assert team.maker.patch(one, {'remarks': 'ok'}, format='json').status_code == 200


class TestTickets:
    def test_private_to_requester_and_agents(self, team, person):
        from apps.service_desk.models import TicketCategory
        agent = person('agent', 'SERVICE_DESK_AGENT')
        category = TicketCategory.objects.create(code='c', name='c')
        url = f'{V}service-desk/tickets/'
        r = team.ali.post(url, {'category': str(category.pk), 'subject': 's', 'description': 'd'}, format='json')
        assert r.status_code == 201, r.data
        one = f"{url}{r.data['id']}/"
        assert team.bob.get(one).status_code == 404 and rows(team.bob.get(url)) == []
        assert team.bob.delete(one).status_code == 403
        for action in ('close', 'resolve', 'assign'):
            assert team.ali.post(f'{one}{action}/').status_code == 403
        assert team.ali.delete(one).status_code == 403
        assert team.ali.patch(one, {'status': 'CLOSED'}, format='json').status_code == 400

        comments = f'{V}service-desk/ticket-comments/'
        base = {'ticket': r.data['id'], 'is_internal': True}
        assert agent.post(comments, {**base, 'content': 'suspicious'}, format='json').data['is_internal'] is True
        mine = team.ali.post(comments, {**base, 'content': 'hello?'}, format='json')
        assert mine.status_code == 201 and mine.data['is_internal'] is False
        assert team.bob.post(comments, {**base, 'content': 'x'}, format='json').status_code == 403
        assert [c['content'] for c in rows(team.ali.get(comments))] == ['hello?']
        assert [c['content'] for c in team.ali.get(one).data['comments']] == ['hello?']
        assert len(agent.get(one).data['comments']) == 2
        assert agent.post(f'{one}resolve/', {'resolution_notes': 'x'}, format='json').status_code == 200


class TestDocumentsAndProfile:
    def test_records_are_own_only_and_confidential_stays_with_hr(self, team):
        from apps.documents.models import DocCategory, DocRecord
        category = DocCategory.objects.create(code='c', name='c')
        for title, who, secret in (('mine', team.ali, False), ('secret', team.ali, True), ('bobs', team.bob, False)):
            DocRecord.objects.create(title=title, category=category, employee=who.employee, is_confidential=secret,
                                     uploaded_by=team.hr.user)
        url = f'{V}documents/records/'
        assert [r['title'] for r in rows(team.ali.get(url))] == ['mine']
        assert len(rows(team.hr.get(url))) == 3

    def test_profile_changes(self, team):
        url = f'{V}ess/profile-changes/'
        body = {'employee': str(team.ali.employee.pk), 'field_name': 'phone', 'field_label': 'Phone',
                'old_value': '', 'new_value': '1', 'reason': 'x'}
        assert team.bob.post(url, body, format='json').status_code == 403
        r = team.ali.post(url, {**body, 'status': 'APPROVED'}, format='json')
        assert r.status_code == 201 and r.data['status'] == 'PENDING', r.data
        assert rows(team.bob.get(url)) == []


class TestPerformance:
    @pytest.fixture
    def cycle(self):
        from apps.performance.models import PerformanceCycle
        day = D(2026, 1, 1)
        return PerformanceCycle.objects.create(
            name='c', cycle_year=2026, goal_setting_start=day, goal_setting_end=day,
            year_end_start=day, year_end_end=day,
        )

    def test_goals_are_visible_to_owner_and_own_manager_only(self, team, cycle):
        url = f'{V}performance/goal-plans/'
        body = {'employee': str(team.ali.employee.pk), 'cycle': str(cycle.pk)}
        assert team.other_boss.post(url, body, format='json').status_code == 403
        r = team.ali.post(url, body, format='json')
        assert r.status_code == 201, r.data
        assert len(rows(team.boss.get(url))) == 1
        assert rows(team.other_boss.get(url)) == [] and rows(team.bob.get(url)) == []
        one = f"{url}{r.data['id']}/"
        assert team.ali.patch(one, {'status': 'HR_APPROVED'}, format='json').status_code == 400

    def test_nobody_writes_their_own_managers_review(self, team, cycle):
        url = f'{V}performance/review-forms/'
        body = {'employee': str(team.ali.employee.pk), 'cycle': str(cycle.pk), 'review_type': 'MANAGER',
                'overall_rating': '5'}
        assert team.ali.post(url, body, format='json').status_code == 403
        # Naming yourself as reviewer doesn't make you one.
        assert team.bob.post(url, {**body, 'reviewer': str(team.bob.user.pk)}, format='json').status_code == 403
        r = team.boss.post(url, {**body, 'overall_rating': '2'}, format='json')
        assert r.status_code == 201, r.data
        one = f"{url}{r.data['id']}/"
        assert rows(team.ali.get(url)) == [], 'a draft review is not visible to its subject'
        assert team.boss.patch(one, {'status': 'IN_PROGRESS'}, format='json').status_code == 200
        assert team.boss.post(f'{one}submit/').status_code == 200
        assert len(rows(team.ali.get(url))) == 1
        assert team.ali.patch(one, {'overall_rating': '5'}, format='json').status_code == 403
        assert team.boss.post(f'{one}acknowledge/').status_code == 403
        assert team.ali.post(f'{one}acknowledge/').status_code == 200
        assert team.ali.post(url, {**body, 'review_type': 'SELF'}, format='json').status_code == 201

    def test_check_ins(self, team):
        from apps.performance.models import CheckIn
        CheckIn.objects.create(employee=team.ali.employee, manager=team.boss.employee, check_in_date=D(2026, 1, 1))
        url = f'{V}performance/check-ins/'
        assert len(rows(team.ali.get(url))) == len(rows(team.boss.get(url))) == 1
        assert rows(team.bob.get(url)) == rows(team.other_boss.get(url)) == []


class TestPayroll:
    @pytest.fixture
    def run(self):
        from apps.payroll.models import PayrollCalendar, PayrollRun
        return PayrollRun.objects.create(calendar=PayrollCalendar.objects.create(code='m', name='m'),
                                         period_start=D(2026, 1, 1), period_end=D(2026, 1, 31))

    def test_status_moves_only_through_actions(self, team, run):
        url = f'{V}payroll/payroll-runs/{run.pk}/'
        for value in ('LOCKED', 'APPROVED', 'PAID'):
            assert team.maker.patch(url, {'status': value}, format='json').status_code == 400
        assert team.maker.post(f'{url}lock_run/').status_code == 200
        assert team.maker.post(f'{url}approve/').status_code == 403
        assert team.checker.post(f'{url}approve/').status_code == 200
        assert team.maker.patch(url, {'pay_date': '2026-02-01'}, format='json').status_code == 400
        assert team.maker.delete(url).status_code == 400

    def test_pay_lines_are_final_after_approval(self, team, run):
        from apps.payroll.models import PayrollElement, PayslipLine
        element = PayrollElement.objects.create(code='B', name='Basic', category='BASIC')
        line = PayslipLine.objects.create(payroll_run=run, employee=team.ali.employee, element=element, amount=100)
        url = f'{V}payroll/payslip-lines/'
        one = f'{url}{line.pk}/'
        assert team.maker.patch(one, {'amount': '200'}, format='json').status_code == 200
        run.status = 'APPROVED'
        run.save()
        new = {'payroll_run': str(run.pk), 'employee': str(team.bob.employee.pk), 'element': str(element.pk),
               'amount': '5'}
        for r in (team.maker.patch(one, {'amount': '999'}, format='json'), team.maker.delete(one),
                  team.maker.post(url, new, format='json')):
            assert r.status_code == 400, r.data
        line.refresh_from_db()
        assert line.amount == 200

    def test_package_approval(self, team, workflow_rules):
        url = f'{V}compensation/employee-packages/'
        body = {'employee': str(team.ali.employee.pk), 'effective_date': '2026-01-01', 'total_ctc': '100',
                'currency': 'BND'}
        assert team.maker.post(url, {**body, 'status': 'ACTIVE'}, format='json').status_code == 400
        r = team.maker.post(url, body, format='json')
        assert r.status_code == 201, r.data
        one = f"{url}{r.data['id']}/"
        assert team.maker.post(f'{one}submit_for_approval/').status_code == 200
        assert team.maker.patch(one, {'total_ctc': '999'}, format='json').status_code == 400
        assert team.checker.post(f'{one}reject/', {'comment': 'typo'}, format='json').status_code == 200
        assert team.maker.patch(one, {'total_ctc': '110'}, format='json').status_code == 200
        assert team.maker.post(f'{one}submit_for_approval/').status_code == 200
        for approver in (team.checker, team.hr):
            r = approver.post(f'{one}approve/')
            assert r.status_code == 200, r.data
        assert team.maker.get(one).data['status'] == 'ACTIVE'


class TestOtherModules:
    def test_awards(self, team):
        from apps.engagement.models import EmployeePoints, RecognitionType
        kind = RecognitionType.objects.create(name='Star', points_value=10)
        url = f'{V}engagement/awards/'

        def body(giver, to, **extra):
            return {'nominated_by': str(giver.employee.pk), 'recipient': str(to.employee.pk),
                    'recognition_type': str(kind.pk), 'message': 'x', **extra}
        assert team.ali.post(url, body(team.ali, team.ali), format='json').status_code == 403
        assert team.ali.post(url, body(team.bob, team.ali), format='json').status_code == 403
        assert team.ali.post(url, body(team.ali, team.bob, points_awarded=9999), format='json').status_code == 400
        r = team.ali.post(url, body(team.ali, team.bob), format='json')
        assert r.status_code == 201 and r.data['status'] == 'PENDING', r.data
        one = f"{url}{r.data['id']}/"
        assert team.hr.post(f'{one}approve/').status_code == 200
        assert team.hr.post(f'{one}approve/').status_code == 400
        assert EmployeePoints.objects.get(employee=team.bob.employee).total_earned == 10

    def test_onboarding_files_and_hse(self, team):
        for path in ('onboarding/tasks/', 'onboarding/documents/', 'hse/incidents/', 'learning/enrollments/',
                     'learning/assessments/', 'learning/training-requests/', 'skills/evidence/'):
            r = team.ali.get(f'{V}{path}')
            assert r.status_code == 200 and r.data['count'] == 0, path
        assert team.ali.post(f'{V}learning/assessments/', {}, format='json').status_code == 403

    def test_workflow_requests_are_for_participants(self, team, workflow_rules):
        from apps.workflow.engine import WorkflowEngine
        from apps.workforce.models import OvertimeRequest
        overtime = OvertimeRequest.objects.create(
            employee=team.ali.employee, date='2026-05-04', hours_requested=2, reason='x')
        wf = WorkflowEngine('OVERTIME_APPROVAL').create_request(team.ali.user, 'OvertimeRequest', overtime.pk)
        one = f'{V}workflow/requests/{wf.pk}/'
        assert team.bob.get(one).status_code == 404
        assert team.bob.post(f'{one}submit/').status_code == 404
        assert team.boss.post(f'{one}submit/').status_code == 403
        assert team.ali.post(f'{one}submit/').status_code == 200
        assert team.boss.get(one).status_code == 200
        assert team.boss.post(f'{one}approve/', {}, format='json').status_code == 200
        attachments = f'{V}workflow/attachments/'
        assert rows(team.bob.get(attachments)) == []


def test_every_own_records_list_works_for_a_plain_employee(person, admin_client):
    """Catches a mistyped ownership path, which would only fail at query time."""
    from django.urls import get_resolver
    from apps.accounts.guards import OwnRecordsMixin
    ali, checked = person('ali'), set()

    def walk(patterns, prefix=''):
        for p in patterns:
            if hasattr(p, 'url_patterns'):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            else:
                yield prefix + str(p.pattern), p
    for route, pattern in walk(get_resolver().url_patterns):
        cls = getattr(pattern.callback, 'cls', None)
        if cls and issubclass(cls, OwnRecordsMixin) and pattern.name.endswith('-list') and 'format' not in route:
            url = '/' + route.replace('^', '').replace('$', '')
            assert ali.get(url).status_code in (200, 403), url
            checked.add(cls)
    assert len(checked) >= 25
