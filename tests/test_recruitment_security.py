"""The candidate's view of recruitment, and the approval chain from requisition to offer."""
import datetime

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
V = '/api/v1/recruitment/'


@pytest.fixture
def cast(person, workflow_rules):
    from apps.core_hr.models import CostCenter, Grade, Job, JobFamily, OrgUnit, Position
    from apps.recruitment.models import Applicant

    class Cast:
        maker = person('maker', 'HR_MAKER')
        recruiter = person('recruiter', 'RECRUITER')
        checker = person('checker', 'HR_CHECKER')
        finance = person('finance', 'FINANCE_CHECKER')
        hr = person('hr', 'HR_ADMIN')
        manager = person('manager', 'HIRING_MANAGER')

        @staticmethod
        def candidate(name):
            c = person(name, 'APPLICANT', employee=False, user_type='EXTERNAL')
            Applicant.objects.get_or_create(user=c.user, defaults={'email': c.user.email, 'full_name': name})
            return c
    unit = OrgUnit.objects.create(code='o', name='o', type='COMPANY')
    job = Job.objects.create(job_code='j', job_title='j', job_family=JobFamily.objects.create(code='f', name='f'))
    Cast.grade = Grade.objects.create(grade_code='g', grade_name='g', level=1, pay_band_min=1, pay_band_max=2)
    Cast.position = Position.objects.create(
        position_code='p', title='Engineer', job=job, org_unit=unit, grade=Cast.grade, status='VACANT',
        cost_center=CostCenter.objects.create(code='c', name='c', org_unit=unit), created_by=Cast.maker.user,
    )
    return Cast


@pytest.fixture
def posting(cast):
    from apps.recruitment.models import JobPosting, JobRequisition
    requisition = JobRequisition.objects.create(
        position=cast.position, requested_by=cast.maker.user, justification='x',
        hiring_reason='REPLACEMENT', status='APPROVED',
    )
    return JobPosting.objects.create(requisition=requisition, title='Engineer', description='d', status='POSTED',
                                     visibility='BOTH', created_by=cast.maker.user)


def apply(candidate, posting, **extra):
    return candidate.post(f'{V}applications/', {'job_posting': str(posting.pk), **extra}, format='json')


def test_candidate_cannot_set_or_see_internal_fields(cast, posting):
    from apps.recruitment.models import Application
    cand = cast.candidate('cand')
    r = apply(cand, posting, stage='OFFERED', score='100', notes='hire me')
    assert r.status_code == 201, r.data
    assert not {'score', 'notes', 'rejection_reason'} & set(r.data)
    application = Application.objects.get()
    assert (application.stage, application.score, application.notes) == ('APPLIED', None, '')
    one = f'{V}applications/{application.pk}/'
    assert not {'score', 'notes', 'rejection_reason'} & set(cand.get(one).data)
    assert cand.patch(one, {'stage': 'HIRED'}, format='json').status_code == 403
    assert cast.candidate('other').get(one).status_code == 404
    assert cast.recruiter.patch(one, {'score': '70', 'stage': 'UNDER_REVIEW'}, format='json').status_code == 200
    assert apply(cand, posting).status_code == 400, 'applying twice'
    assert cand.post(f'{one}withdraw/').data['stage'] == 'WITHDRAWN'


@pytest.mark.parametrize('change', [
    {'status': 'DRAFT'}, {'status': 'CLOSED'}, {'visibility': 'INTERNAL'}, {'visibility': 'CONFIDENTIAL'},
    {'closing_date': datetime.date(2020, 1, 1)},
])
def test_only_open_public_jobs_take_applications(cast, posting, change):
    for name, value in change.items():
        setattr(posting, name, value)
    posting.save()
    assert apply(cast.candidate('cand'), posting).status_code == 400
    if 'closing_date' not in change:
        assert APIClient().get(f'{V}jobs/{posting.pk}/').status_code == 404


def test_requisition_and_posting_approval(cast):
    body = {'position': str(cast.position.pk), 'hiring_reason': 'NEW_ROLE', 'justification': 'x', 'headcount': 1}
    assert cast.maker.post(f'{V}requisitions/', {**body, 'status': 'APPROVED'}, format='json').status_code == 400
    r = cast.maker.post(f'{V}requisitions/', body, format='json')
    assert r.status_code == 201, r.data
    one = f"{V}requisitions/{r.data['id']}/"
    assert cast.maker.patch(one, {'status': 'APPROVED'}, format='json').status_code == 400
    assert cast.maker.post(f'{one}submit/').status_code == 200
    for approver in (cast.manager, cast.hr):
        r = approver.post(f'{one}approve/')
        assert r.status_code == 200, r.data
    assert cast.maker.get(one).data['status'] == 'APPROVED'

    posting = cast.recruiter.get(f'{V}postings/').data['results'][0]
    one = f"{V}postings/{posting['id']}/"
    assert cast.recruiter.patch(one, {'status': 'POSTED'}, format='json').status_code == 400
    assert cast.recruiter.post(f'{one}submit_for_approval/').status_code == 200
    assert cast.checker.post(f'{one}reject/', {'comment': 'typo'}, format='json').status_code == 200
    assert cast.recruiter.post(f'{one}submit_for_approval/').status_code == 200
    r = cast.checker.post(f'{one}approve_and_publish/')
    assert r.status_code == 200 and r.data['status'] == 'POSTED', r.data
    assert cast.recruiter.patch(one, {'status': 'CLOSED'}, format='json').status_code == 200


def test_offer_chain(cast, posting):
    cand, other = cast.candidate('cand'), cast.candidate('other')
    application = apply(cand, posting).data['id']
    body = {'application': application, 'position': str(cast.position.pk), 'grade': str(cast.grade.pk),
            'basic_salary': '100', 'total_package': '100', 'start_date': '2026-06-01', 'expiry_date': '2026-05-01',
            'employment_type': 'PERMANENT'}
    assert cast.recruiter.post(f'{V}offers/', {**body, 'status': 'APPROVED'}, format='json').status_code == 400
    r = cast.recruiter.post(f'{V}offers/', body, format='json')
    assert r.status_code == 201, r.data
    one = f"{V}offers/{r.data['id']}/"
    assert cast.recruiter.patch(one, {'status': 'SENT'}, format='json').status_code == 400
    assert cast.recruiter.post(f'{one}submit_for_approval/').status_code == 200
    assert cast.checker.post(f'{one}reject/', {'comment': 'too low'}, format='json').status_code == 200
    assert cast.recruiter.patch(one, {'basic_salary': '110'}, format='json').status_code == 200
    assert cast.recruiter.post(f'{one}submit_for_approval/').status_code == 200
    assert cast.recruiter.patch(one, {'basic_salary': '999'}, format='json').status_code == 400
    assert cast.recruiter.post(f'{one}approve/').status_code == 403
    for approver in (cast.checker, cast.finance, cast.hr):
        r = approver.post(f'{one}approve/')
        assert r.status_code == 200, r.data
    assert cand.get(one).status_code == 404, 'not visible until sent'
    assert cast.recruiter.post(f'{one}send/').status_code == 200
    seen = cand.get(one)
    assert seen.status_code == 200 and 'negotiation_notes' not in seen.data
    assert other.get(one).status_code == other.post(f'{one}accept/').status_code == 404
    r = cand.post(f'{one}accept/')
    assert r.status_code == 200 and r.data['status'] == 'ACCEPTED', r.data
    assert cand.post(f'{one}decline/').status_code == 400
    assert cast.recruiter.delete(one).status_code == 400


# ── Interviewers ─────────────────────────────────────────────────────────────

def test_interviewers_see_and_score_only_their_own_interviews(person, cast, posting):
    import datetime
    from django.utils import timezone
    from apps.recruitment.models import Applicant, Application, Interview

    recruiter, ivy, ian = person('rec2', 'RECRUITER'), person('ivy', 'INTERVIEWER'), person('ian', 'EMPLOYEE')
    application = Application.objects.create(
        applicant=Applicant.objects.create(user=person('cat', 'APPLICANT', employee=False, user_type='EXTERNAL').user,
                                           full_name='Cat', email='cat@x.test'), job_posting=posting)
    mine, other = (Interview.objects.create(
        application=application, scheduled_at=timezone.now() + datetime.timedelta(days=1),
        created_by=recruiter.user) for _ in range(2))
    mine.panel.set([ivy.user, ian.user])
    url = '/api/v1/recruitment/interviews/'

    rows = ivy.get(url).data['results']
    assert [r['id'] for r in rows] == [str(mine.pk)]
    assert len(rows[0]['panel']) == 2
    assert ivy.patch(f'{url}{mine.pk}/', {'notes': 'x'}).status_code == 403
    assert ivy.get(f'{url}panel_candidates/').status_code == 403
    assert len(recruiter.get(url).data['results']) == 2
    assert 'ivy' in [c['name'] for c in recruiter.get(f'{url}panel_candidates/').data]

    def score(who, interview):
        return who.post('/api/v1/recruitment/interview-feedbacks/', {
            'interview': str(interview.pk), 'overall_score': 4, 'recommendation': 'PROCEED', 'comments': 'ok'})
    assert score(ivy, other).status_code == 403
    first = score(ivy, mine)
    assert first.status_code == 201, first.data
    assert score(ivy, mine).status_code == 400
    assert ivy.get(url).data['results'][0]['feedbacks'] != []
    assert ian.get('/api/v1/recruitment/interview-feedbacks/').data['results'] == []
