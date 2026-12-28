from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin

from apps.accounts.permissions import IsSystemAdmin, IsHRStaff, IsInternalUser
from .engine import WorkflowEngine
from .models import WorkflowRule, WorkflowRequest, WorkflowComment, WorkflowAttachment, WorkflowActor
from .outcomes import manager_step_q
from .serializers import (
    WorkflowRuleSerializer, WorkflowRequestSerializer,
    WorkflowCommentSerializer, WorkflowActionSerializer, WorkflowRejectSerializer,
    WorkflowAttachmentSerializer, WorkflowActorSerializer,
)


def visible_requests(user):
    """HR sees every request; anyone else the ones they raised, were added to,
    hold an approver role for, or approve as someone's line manager."""
    qs = WorkflowRequest.objects.select_related('workflow_rule', 'maker_user')
    if user.is_hr_staff:
        return qs
    return qs.filter(
        Q(maker_user=user) | Q(actors__user=user)
        | Q(steps__approver_role__in=set(user.role_codes) - {'MANAGER'}) | manager_step_q(user)
    ).distinct()


class WorkflowRuleViewSet(AuditMixin, ModelViewSet):
    queryset = WorkflowRule.objects.all().order_by('module_code', 'workflow_code')
    serializer_class = WorkflowRuleSerializer
    filterset_fields = ['module_code', 'is_active']

    def get_permissions(self):
        # Anyone on HR staff can read; only System Admin can create/edit/delete
        if self.action in ('list', 'retrieve'):
            return [IsHRStaff()]
        return [IsSystemAdmin()]
    search_fields = ['workflow_code', 'description']


class WorkflowRequestListView(generics.ListAPIView):
    serializer_class = WorkflowRequestSerializer
    permission_classes = [IsInternalUser]
    filterset_fields = ['status', 'module_code', 'object_type']
    search_fields = ['object_id']

    def get_queryset(self):
        return visible_requests(self.request.user).order_by('-created_at')


class WorkflowRequestDetailView(generics.RetrieveAPIView):
    serializer_class = WorkflowRequestSerializer
    permission_classes = [IsInternalUser]

    def get_queryset(self):
        return visible_requests(self.request.user)


class WorkflowSubmitView(APIView):
    permission_classes = [IsInternalUser]

    def post(self, request, pk):
        wf_request = get_object_or_404(visible_requests(request.user), pk=pk)
        if wf_request.maker_user_id != request.user.pk and not request.user.is_hr_staff:
            raise PermissionDenied('Only the person who raised this request can submit it.')
        engine = WorkflowEngine(wf_request.workflow_rule.workflow_code)
        wf_request = engine.submit(request, wf_request)
        return Response(WorkflowRequestSerializer(wf_request, context={'request': request}).data)


class WorkflowApproveView(APIView):
    permission_classes = [IsInternalUser]

    def post(self, request, pk):
        serializer = WorkflowActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wf_request = get_object_or_404(visible_requests(request.user), pk=pk)
        engine = WorkflowEngine(wf_request.workflow_rule.workflow_code)
        wf_request = engine.approve(request, wf_request, serializer.validated_data.get('comment', ''))
        return Response(WorkflowRequestSerializer(wf_request, context={'request': request}).data)


class WorkflowRejectView(APIView):
    permission_classes = [IsInternalUser]

    def post(self, request, pk):
        serializer = WorkflowRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wf_request = get_object_or_404(visible_requests(request.user), pk=pk)
        engine = WorkflowEngine(wf_request.workflow_rule.workflow_code)
        wf_request = engine.reject(request, wf_request, serializer.validated_data['comment'])
        return Response(WorkflowRequestSerializer(wf_request, context={'request': request}).data)


class WorkflowReturnView(APIView):
    permission_classes = [IsInternalUser]

    def post(self, request, pk):
        serializer = WorkflowRejectSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        wf_request = get_object_or_404(visible_requests(request.user), pk=pk)
        engine = WorkflowEngine(wf_request.workflow_rule.workflow_code)
        wf_request = engine.return_for_amendment(request, wf_request, serializer.validated_data['comment'])
        return Response(WorkflowRequestSerializer(wf_request, context={'request': request}).data)


class WorkflowAddCommentView(generics.CreateAPIView):
    serializer_class = WorkflowCommentSerializer
    permission_classes = [IsInternalUser]

    def perform_create(self, serializer):
        wf_request = get_object_or_404(visible_requests(self.request.user), pk=self.kwargs['pk'])
        serializer.save(workflow_request=wf_request, user=self.request.user)


class WorkflowAttachmentViewSet(AuditMixin, ModelViewSet):
    queryset = WorkflowAttachment.objects.select_related('workflow_request', 'uploaded_by').order_by('uploaded_at')
    serializer_class = WorkflowAttachmentSerializer
    filterset_fields = ['workflow_request']
    http_method_names = ['get', 'post', 'delete', 'head', 'options']

    def get_permissions(self):
        return [IsInternalUser()]

    def get_queryset(self):
        return super().get_queryset().filter(workflow_request__in=visible_requests(self.request.user))

    def perform_create(self, serializer):
        get_object_or_404(visible_requests(self.request.user), pk=serializer.validated_data['workflow_request'].pk)
        super().perform_create(serializer)

    def perform_destroy(self, instance):
        if instance.uploaded_by_id != self.request.user.pk and not self.request.user.is_hr_staff:
            raise PermissionDenied('You can only remove files you uploaded.')
        super().perform_destroy(instance)


class WorkflowActorViewSet(AuditMixin, ModelViewSet):
    queryset = WorkflowActor.objects.select_related('workflow_request', 'user').order_by('assigned_at')
    serializer_class = WorkflowActorSerializer
    filterset_fields = ['workflow_request', 'role', 'user']
    http_method_names = ['get', 'post', 'delete', 'head', 'options']

    def get_permissions(self):
        return [IsHRStaff()]
