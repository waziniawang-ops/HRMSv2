from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from apps.audit.mixins import AuditMixin
from apps.accounts.permissions import IsHRStaff, IsInternalUser
from apps.audit.utils import log_action
from apps.accounts.guards import FrozenRecordMixin, OwnRecordsMixin, forbid_own_record

from .profile_changes import CHANGEABLE_FIELDS, apply_change, current_value
from .models import ESSRequestType, ESSRequest, ProfileChangeRequest, ManagerDelegation
from .serializers import (
    ESSRequestTypeSerializer, ESSRequestSerializer,
    ProfileChangeRequestSerializer, PolicyAcknowledgementSerializer,
    ManagerDelegationSerializer,
)
from apps.documents.models import DocAcknowledgement as PolicyAcknowledgement


class ESSRequestTypeViewSet(AuditMixin, ModelViewSet):
    queryset = ESSRequestType.objects.filter(is_active=True).order_by('name')
    serializer_class = ESSRequestTypeSerializer
    filterset_fields = ['category', 'is_active', 'requires_approval']
    search_fields = ['code', 'name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return [IsHRStaff()]


class ESSRequestViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    queryset = ESSRequest.objects.select_related(
        'employee__person', 'request_type', 'resolved_by'
    ).order_by('-created_at')
    serializer_class = ESSRequestSerializer
    filterset_fields = ['status', 'request_type', 'employee']
    search_fields = ['subject']

    def get_permissions(self):
        if self.action in ['create', 'my_requests', 'submit']:
            return [IsInternalUser()]
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return [IsHRStaff()]

    def perform_create(self, serializer):
        try:
            employee = self.request.user.person.employee
        except Exception:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'employee': 'No employee profile linked to this user.'})
        serializer.save(employee=employee)

    @action(detail=True, methods=['post'])
    def submit(self, request, pk=None):
        obj = self.get_object()
        if obj.status != ESSRequest.STATUS_DRAFT:
            return Response({'detail': 'Only draft requests can be submitted.'}, status=400)
        obj.status = ESSRequest.STATUS_SUBMITTED
        obj.save(update_fields=['status', 'updated_at'])
        log_action(request, 'SUBMIT', 'ESSRequest', str(obj.id), module='ess')
        return Response(ESSRequestSerializer(obj).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def resolve(self, request, pk=None):
        obj = self.get_object()
        if obj.status not in [ESSRequest.STATUS_SUBMITTED, ESSRequest.STATUS_IN_REVIEW, ESSRequest.STATUS_APPROVED]:
            return Response({'detail': 'Request cannot be resolved in its current state.'}, status=400)
        obj.status = ESSRequest.STATUS_COMPLETED
        obj.resolved_by = request.user
        obj.resolved_at = timezone.now()
        obj.resolution_notes = request.data.get('resolution_notes', '')
        obj.save(update_fields=['status', 'resolved_by', 'resolved_at', 'resolution_notes', 'updated_at'])
        log_action(request, 'RESOLVE', 'ESSRequest', str(obj.id), module='ess')
        return Response(ESSRequestSerializer(obj).data)

    @action(detail=False, methods=['get'])
    def my_requests(self, request):
        try:
            employee = request.user.person.employee
        except Exception:
            return Response({'detail': 'No employee profile found for this user.'}, status=404)
        rows = self.paginate_queryset(self.queryset.filter(employee=employee))
        return self.get_paginated_response(self.get_serializer(rows, many=True).data)


class ProfileChangeRequestViewSet(OwnRecordsMixin, FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('PENDING',)
    queryset = ProfileChangeRequest.objects.select_related(
        'employee__person', 'reviewed_by'
    ).order_by('-created_at')
    serializer_class = ProfileChangeRequestSerializer
    filterset_fields = ['status', 'employee', 'field_name']

    def get_permissions(self):
        if self.action in ['list', 'retrieve', 'create', 'fields']:
            return [IsInternalUser()]
        return [IsHRStaff()]

    @action(detail=False, methods=['get'])
    def fields(self, request):
        """What can be changed this way, with the caller's current values."""
        person = getattr(request.user, 'person', None)
        return Response([
            {'name': name, 'label': label, 'current': current_value(person, name) if person else ''}
            for name, label in CHANGEABLE_FIELDS.items()
        ])

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def approve(self, request, pk=None):
        obj = self.get_object()
        if obj.status != ProfileChangeRequest.STATUS_PENDING:
            return Response({'detail': 'Only pending requests can be approved.'}, status=400)
        forbid_own_record(request.user, obj.employee)
        with transaction.atomic():
            before, after = apply_change(obj)
            obj.status = ProfileChangeRequest.STATUS_APPROVED
            obj.reviewed_by = request.user
            obj.review_notes = request.data.get('review_notes', '')
            obj.save(update_fields=['status', 'reviewed_by', 'review_notes', 'updated_at'])
            log_action(request, 'APPROVE', 'ProfileChangeRequest', str(obj.id), module='ess',
                       before_json={obj.field_name: before}, after_json={obj.field_name: after},
                       extra={'person': str(obj.employee.person_id)})
        return Response(ProfileChangeRequestSerializer(obj).data)

    @action(detail=True, methods=['post'], permission_classes=[IsHRStaff])
    def reject(self, request, pk=None):
        obj = self.get_object()
        if obj.status != ProfileChangeRequest.STATUS_PENDING:
            return Response({'detail': 'Only pending requests can be rejected.'}, status=400)
        obj.status = ProfileChangeRequest.STATUS_REJECTED
        obj.reviewed_by = request.user
        obj.review_notes = request.data.get('review_notes', '')
        obj.save(update_fields=['status', 'reviewed_by', 'review_notes', 'updated_at'])
        log_action(request, 'REJECT', 'ProfileChangeRequest', str(obj.id), module='ess')
        return Response(ProfileChangeRequestSerializer(obj).data)


class PolicyAcknowledgementViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    queryset = PolicyAcknowledgement.objects.select_related(
        'employee__person', 'policy'
    ).order_by('-acknowledged_at')
    serializer_class = PolicyAcknowledgementSerializer
    filterset_fields = ['employee', 'policy']
    http_method_names = ['get', 'post', 'head', 'options']

    def get_permissions(self):
        return [IsInternalUser()]

    def perform_create(self, serializer):
        self.check_ownership(serializer)
        ip = self.request.META.get('REMOTE_ADDR')
        serializer.save(ip_address=ip)


class ManagerDelegationViewSet(OwnRecordsMixin, AuditMixin, ModelViewSet):
    employee_path = 'delegator'
    owner_user_paths = ('delegate__person__user',)
    queryset = ManagerDelegation.objects.select_related(
        'delegator__person', 'delegate__person', 'created_by'
    ).order_by('-valid_from')
    serializer_class = ManagerDelegationSerializer
    filterset_fields = ['delegator', 'delegate', 'is_active', 'delegation_type']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]
        return [IsHRStaff()]
