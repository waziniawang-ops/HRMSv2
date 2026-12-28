"""Shared access-control building blocks used by every module.

OwnRecordsMixin         (viewset)    people without a full-access role only reach their own rows
FrozenRecordMixin       (viewset)    a row can't be edited or deleted once it has left its draft stage
ControlledFieldsMixin   (serializer) approval fields change through their action, never a plain write

List them BEFORE AuditMixin / ModelSerializer so they run first.
"""
from django.db.models import Q
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

IN_REVIEW = ('SUBMITTED', 'IN_REVIEW', 'RESUBMITTED')
HR_ROLES = ('HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')


def _walk(obj, path):
    """Follows an ORM-style path ('claim__employee') on a live object."""
    for part in path.split('__'):
        obj = getattr(obj, part, None)
        if obj is None:
            return None
    return obj


def employee_belongs_to(employee, user):
    return bool(employee and employee.person_id and employee.person.user_id == user.pk)


def employee_managed_by(employee, user):
    return bool(employee and employee_belongs_to(employee.manager, user))


def forbid_own_record(user, employee):
    """Nobody approves or pays their own request, whatever roles they hold."""
    if employee_belongs_to(employee, user):
        raise PermissionDenied('You cannot approve or process your own request.')


def forbid_during_workflow(record):
    """One-click decisions must not cut across an approval that is under way."""
    workflow = record.workflow_request
    if workflow is not None and workflow.status in IN_REVIEW:
        raise ValidationError({'detail': 'This is going through approval. Decide it on its current step instead.'})


class OwnRecordsMixin:
    # Path from the row to the Employee it is about, and any paths straight to a user.
    employee_path = 'employee'
    owner_user_paths = ()
    # Roles, besides HR, that work with everyone's rows.
    full_access_roles = ()
    # What a line manager may do with direct reports' rows: None, 'read' or 'write'.
    team_access = None

    def has_full_access(self):
        return self.request.user.has_role(*HR_ROLES, *self.full_access_roles)

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self, 'swagger_fake_view', False) or self.has_full_access():
            return qs
        return qs.filter(self.own_rows_q())

    def own_rows_q(self):
        user = self.request.user
        q = Q(pk__in=[])
        if self.employee_path:
            q |= Q(**{f'{self.employee_path}__person__user': user})
            if self.team_access:
                q |= Q(**{f'{self.employee_path}__manager__person__user': user})
        for path in self.owner_user_paths:
            q |= Q(**{path: user})
        return q

    def may_write_for(self, employee):
        user = self.request.user
        return employee_belongs_to(employee, user) or (
            self.team_access == 'write' and employee_managed_by(employee, user)
        )

    def may_write_row(self, row):
        """row: an instance, or an object exposing the not-yet-saved values."""
        if any(_walk(row, path) == self.request.user for path in self.owner_user_paths):
            return True
        return bool(self.employee_path) and self.may_write_for(_walk(row, self.employee_path))

    def check_ownership(self, serializer=None, instance=None):
        if self.has_full_access():
            return
        if instance is not None and not self.may_write_row(instance):
            raise PermissionDenied('You can only change your own records.')
        if serializer is None or not self.employee_path:
            return
        # The row the write would point at — stops creating for, or moving to, someone else.
        root, _, rest = self.employee_path.partition('__')
        if root in serializer.validated_data:
            target = serializer.validated_data[root]
            employee = _walk(target, rest) if rest else target
            if not self.may_write_for(employee):
                raise PermissionDenied('You can only submit records for yourself.')
        elif instance is None:
            raise ValidationError({root: ['This field is required.']})

    def perform_create(self, serializer):
        self.check_ownership(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self.check_ownership(serializer, serializer.instance)
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        self.check_ownership(instance=instance)
        super().perform_destroy(instance)


class FrozenRecordMixin:
    # Statuses in which the row may still be edited or deleted.
    editable_statuses = ()
    # Path to the row whose status decides; '' means the row itself.
    frozen_by = ''
    status_field = 'status'

    def check_editable(self, holder):
        value = getattr(holder, self.status_field, None)
        if holder is None:
            return
        if value not in self.editable_statuses:
            state = f'is {value}' if isinstance(value, str) else 'has been processed'
            raise ValidationError({'detail': f'This record {state} and can no longer be changed or deleted.'})
        # What the approvers are looking at must be what they approve.
        workflow = getattr(holder, 'workflow_request', None)
        if workflow is not None and workflow.status in IN_REVIEW:
            raise ValidationError({'detail': 'This record is being reviewed and cannot be changed or deleted.'})

    def _check_target(self, serializer):
        root, _, rest = self.frozen_by.partition('__')
        if root and root in serializer.validated_data:
            target = serializer.validated_data[root]
            self.check_editable(_walk(target, rest) if rest else target)

    def perform_create(self, serializer):
        self._check_target(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        instance = serializer.instance
        changed = {
            name for name, value in serializer.validated_data.items()
            if getattr(instance, name, None) != value
        }
        # A bare status move was already vetted by ControlledFieldsMixin.
        if changed - ({self.status_field} if not self.frozen_by else set()):
            self.check_editable(_walk(instance, self.frozen_by) if self.frozen_by else instance)
            self._check_target(serializer)
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        self.check_editable(_walk(instance, self.frozen_by) if self.frozen_by else instance)
        super().perform_destroy(instance)


class ControlledFieldsMixin:
    controlled_fields = ('status',)
    # (from, to) pairs that carry no approval meaning and may be set directly.
    manual_transitions = frozenset()
    # Roles allowed to set these fields directly (the staff who process the record).
    controlled_exempt_roles = ()

    def to_internal_value(self, data):
        values = super().to_internal_value(data)
        user = getattr(self.context.get('request'), 'user', None)
        if self.controlled_exempt_roles and user is not None and user.is_authenticated \
                and user.has_role(*self.controlled_exempt_roles):
            return values
        for name in self.controlled_fields:
            if name not in values:
                continue
            new = values[name]
            if self.instance is not None:
                current = getattr(self.instance, name)
            else:
                current = self.Meta.model._meta.get_field(name).get_default()
            if new == current:
                # Forms resend the value they loaded; that isn't a change.
                values.pop(name)
            elif self.instance is None or (current, new) not in self.manual_transitions:
                raise serializers.ValidationError({
                    name: ['This can only be changed through its submit, approve or process action.']
                })
        return values
