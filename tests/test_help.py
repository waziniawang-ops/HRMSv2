import re
from pathlib import Path

import pytest
from django.conf import settings
from django.utils import timezone

from apps.service_desk.models import KnowledgeArticle, KnowledgeCategory
from apps.service_desk.starter_guides import add_guides, read_guides

pytestmark = pytest.mark.django_db
GUIDES = '/api/v1/help/guides/'
ARTICLES = '/api/v1/service-desk/knowledge-articles/'


def slugs(who, **params):
    r = who.get(GUIDES, params)
    assert r.status_code == 200, r.data
    return {g['slug'] for g in r.data}


def test_each_role_sees_its_own_guides(person):
    boss = person('boss')
    ali = person('ali', manager=boss)
    everyone, manager, hr, payroll = 'apply-for-leave', 'approve-your-teams-requests', 'set-a-salary', 'run-the-monthly-payroll'
    for who, expected in (
        (ali, {everyone}), (boss, {everyone, manager}), (person('rec', 'RECRUITER'), {everyone}),
        (person('mgr', 'MANAGER'), {everyone, manager}), (person('pay', 'PAYROLL_OFFICER'), {everyone, payroll}),
        (person('checker', 'HR_CHECKER'), {everyone, manager, hr, payroll}),
    ):
        assert slugs(who) & {everyone, manager, hr, payroll} == expected, who.user.username
        assert who.get(f'{GUIDES}{hr}/').status_code == (200 if hr in expected else 404)
    # The service desk's own list follows the same rule.
    assert hr not in {a['slug'] for a in ali.get(ARTICLES, {'page_size': 100}).data['results']}


def test_reading_and_searching(person, api_client):
    ali = person('ali')
    guide = ali.get(f'{GUIDES}see-your-payslips/').data
    assert '**Net Pay:**' in guide['content']
    assert ali.post(f'{GUIDES}see-your-payslips/viewed/').status_code == 204
    assert KnowledgeArticle.objects.get(slug='see-your-payslips').views_count == 1
    assert 'apply-for-leave' in slugs(ali, search='half day')   # the text, not only the title
    assert slugs(ali, search='nothing has this') == set()
    assert api_client.get(GUIDES).status_code == 401
    assert person('out', 'APPLICANT', employee=False, user_type='EXTERNAL').get(GUIDES).status_code == 403


def test_guides_follow_the_plan(person, settings):
    settings.ENABLED_MODULES = frozenset({'core_hr', 'workforce'})   # no service desk, no payroll
    found = slugs(person('admin', 'HR_ADMIN'))
    assert {'apply-for-leave', 'common-questions'} <= found
    assert not found & {'run-the-monthly-payroll', 'raise-a-ticket', 'write-a-help-guide'}


def test_hr_edits_a_guide_and_updates_leave_it_alone(person):
    hr, ali = person('hr', 'HR_MAKER'), person('ali')
    guide = KnowledgeArticle.objects.get(slug='apply-for-leave')
    url = f'{ARTICLES}{guide.pk}/'
    assert ali.patch(url, {'content': 'x'}, format='json').status_code == 403
    assert hr.patch(url, {'content': 'Our own way', 'audience': 'HR'}, format='json').status_code == 200
    assert 'apply-for-leave' not in slugs(ali)
    before = KnowledgeArticle.objects.count()
    add_guides(KnowledgeCategory, KnowledgeArticle, timezone.now())
    guide.refresh_from_db()
    assert (guide.content, KnowledgeArticle.objects.count()) == ('Our own way', before)
    assert hr.patch(url, {'status': 'ARCHIVED'}, format='json').status_code == 200
    assert 'apply-for-leave' not in slugs(hr)


def test_the_starter_guides_are_well_formed():
    guides = list(read_guides())
    known = {code for code, _ in KnowledgeArticle.AUDIENCE_CHOICES}
    pages = set(re.findall(r'path="(/[^":*]*)"', (Path(settings.BASE_DIR) / 'frontend/src/App.tsx').read_text()))
    assert len(guides) == KnowledgeArticle.objects.count()
    for guide in guides:
        assert guide['title'] and guide['category'] and guide['content'] and guide['audience'] in known, guide['slug']
        assert not guide['module'] or guide['module'] in settings.GATEABLE_MODULES
        for link in re.findall(r'\]\((/[^)]*)\)', guide['content']):
            target = link.removeprefix('/help/')
            assert link in pages or target in {g['slug'] for g in guides}, f"{guide['slug']}: {link}"
