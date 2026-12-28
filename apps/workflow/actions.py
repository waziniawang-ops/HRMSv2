"""The submit / approve / reject endpoints every approvable record shares."""
from django.db import transaction
from rest_framework.response import Response

from .engine import WorkflowEngine
from .serializers import WorkflowRequestSerializer


@transaction.atomic
def submit_record(request, workflow_code, record):
    engine = WorkflowEngine(workflow_code)
    workflow = record.workflow_request
    # A finished request stays as history; submitting again starts a new one.
    if workflow is None or workflow.is_terminal:
        engine.check_open(record)
        workflow = engine.create_request(request.user, type(record).__name__, record.pk)
        record.workflow_request = workflow
        record.save(update_fields=['workflow_request'])
    workflow = engine.submit(request, workflow)
    record.refresh_from_db()
    return Response(WorkflowRequestSerializer(workflow, context={'request': request}).data)


def _decide(request, workflow_code, record, decision):
    if not record.workflow_request:
        return Response({'detail': 'This record has not been submitted for approval.'}, status=400)
    engine = WorkflowEngine(workflow_code)
    workflow = getattr(engine, decision)(request, record.workflow_request, request.data.get('comment', ''))
    return Response(WorkflowRequestSerializer(workflow, context={'request': request}).data)


def approve_record(request, workflow_code, record):
    return _decide(request, workflow_code, record, 'approve')


def reject_record(request, workflow_code, record):
    return _decide(request, workflow_code, record, 'reject')
