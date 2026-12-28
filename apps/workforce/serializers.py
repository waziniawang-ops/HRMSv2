from rest_framework import serializers
from apps.accounts.guards import HR_ROLES, ControlledFieldsMixin
from apps.accounts.guards import employee_belongs_to

from .holidays import calendar_for
from .leave_days import HALF_DAY, LONGEST, count_days
from .models import (
    WorkforcePlan, AttendancePolicy, AttendanceLog, LeaveType, LeaveBalance,
    LeaveRequest, OvertimeRequest, Roster, Transfer, Separation,
    ShiftTemplate, AttendanceException, HolidayCalendar, HolidayCalendarEntry,
    LeavePolicy, LeaveDocument,
)


class WorkforcePlanSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    org_unit_name = serializers.CharField(source='org_unit.name', read_only=True)
    prepared_by_display = serializers.CharField(source='prepared_by.get_full_name', read_only=True)

    class Meta:
        model = WorkforcePlan
        fields = [
            'id', 'plan_year', 'org_unit', 'org_unit_name', 'prepared_by', 'prepared_by_display',
            'status', 'headcount_current', 'headcount_target', 'attrition_forecast',
            'notes', 'approved_by', 'approved_at', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'prepared_by', 'approved_by', 'approved_at', 'created_at', 'updated_at']

    def create(self, validated_data):
        validated_data['prepared_by'] = self.context['request'].user
        return super().create(validated_data)


class AttendancePolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = AttendancePolicy
        fields = ['id', 'name', 'policy_type', 'standard_hours_per_day', 'grace_minutes', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


class AttendanceLogSerializer(ControlledFieldsMixin, serializers.ModelSerializer):
    controlled_fields = ('is_late',)
    controlled_exempt_roles = HR_ROLES

    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)

    class Meta:
        model = AttendanceLog
        fields = [
            'id', 'employee', 'employee_name', 'date', 'clock_in', 'clock_out',
            'hours_worked', 'is_present', 'is_late', 'source', 'remarks', 'created_at',
        ]
        read_only_fields = ['id', 'hours_worked', 'created_at']


class LeaveTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveType
        fields = [
            'id', 'code', 'name', 'days_per_year', 'is_paid', 'requires_approval',
            'carry_forward', 'max_carry_days', 'counts_every_day', 'is_active', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class LeaveBalanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    employee_number = serializers.CharField(source='employee.employee_number', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    available_days = serializers.ReadOnlyField()

    class Meta:
        model = LeaveBalance
        fields = [
            'id', 'employee', 'employee_name', 'employee_number', 'leave_type', 'leave_type_name', 'year',
            'entitled_days', 'opening_used_days', 'used_days', 'pending_days', 'carried_forward',
            'available_days', 'updated_at',
        ]
        read_only_fields = ['id', 'used_days', 'pending_days', 'updated_at']
        extra_kwargs = {
            name: {'min_value': 0} for name in ('entitled_days', 'opening_used_days', 'carried_forward')
        }


def check_dates(start, end):
    if end < start:
        raise serializers.ValidationError({'end_date': ['The end date is before the start date.']})
    if (end - start).days >= LONGEST:
        raise serializers.ValidationError({'end_date': ['That is more than three years of leave. Check the dates.']})


class LeaveDatesSerializer(serializers.Serializer):
    leave_type = serializers.PrimaryKeyRelatedField(queryset=LeaveType.objects.all())
    start_date = serializers.DateField()
    end_date = serializers.DateField()

    def validate(self, data):
        check_dates(data['start_date'], data['end_date'])
        return data


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    # Where its approval stands: SUBMITTED, IN_REVIEW, RETURNED… or null if never sent.
    approval_status = serializers.CharField(source='workflow_request.status', read_only=True, default=None)

    class Meta:
        model = LeaveRequest
        fields = [
            'id', 'employee', 'employee_name', 'leave_type', 'leave_type_name',
            'start_date', 'end_date', 'days_requested', 'reason', 'status', 'approval_status',
            'reviewed_by', 'reviewed_at', 'review_notes', 'created_at', 'updated_at',
        ]
        read_only_fields = ['review_notes', 'id', 'status', 'reviewed_by', 'reviewed_at', 'created_at', 'updated_at']
        # Left out, the days are counted from the dates.
        extra_kwargs = {'days_requested': {'required': False}}

    def validate(self, data):
        def value(name):
            return data.get(name, getattr(self.instance, name, None))

        fields = ('employee', 'leave_type', 'start_date', 'end_date', 'days_requested')
        if self.instance and all(value(name) == getattr(self.instance, name) for name in fields):
            return data  # only the reason changed; the days stay as agreed

        start, end = value('start_date'), value('end_date')
        check_dates(start, end)
        counted, _ = count_days(value('leave_type'), start, end)
        days = data.setdefault('days_requested', counted)

        # HR may set other days for someone else, such as shift staff who work weekends.
        user, employee = self.context['request'].user, value('employee')
        if user.is_hr_staff and employee and not employee_belongs_to(employee, user) and days != counted:
            if days <= 0:
                raise serializers.ValidationError({'days_requested': ['Must be more than zero.']})
            if days > (end - start).days + 1:
                raise serializers.ValidationError({'days_requested': ['More days than the dates cover.']})
            return data
        if not counted:
            raise serializers.ValidationError({'detail': (
                'There are no working days in these dates. If you work shifts, ask HR to enter this leave for you.')})
        if days <= 0 or days not in (counted, counted - HALF_DAY):
            raise serializers.ValidationError({'days_requested': [
                f'These dates come to {counted.normalize():f} days, or half a day less with a half day.']})
        return data


class OvertimeRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    approval_status = serializers.CharField(source='workflow_request.status', read_only=True, default=None)

    class Meta:
        model = OvertimeRequest
        fields = [
            'id', 'employee', 'employee_name', 'date', 'hours_requested', 'hours_approved',
            'reason', 'status', 'approval_status', 'approved_by', 'approved_at', 'created_at',
        ]
        read_only_fields = ['id', 'status', 'hours_approved', 'approved_by', 'approved_at', 'created_at']


class RosterSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)

    class Meta:
        model = Roster
        fields = [
            'id', 'employee', 'employee_name', 'shift_name', 'shift_start', 'shift_end',
            'effective_date', 'end_date', 'notes', 'created_by', 'created_at',
        ]
        read_only_fields = ['id', 'created_by', 'created_at']

    def create(self, validated_data):
        validated_data['created_by'] = self.context['request'].user
        return super().create(validated_data)


class TransferSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)
    from_position_title = serializers.CharField(source='from_position.title', read_only=True)
    to_position_title = serializers.CharField(source='to_position.title', read_only=True)

    class Meta:
        model = Transfer
        fields = [
            'id', 'employee', 'employee_name', 'movement_type',
            'from_position', 'from_position_title', 'to_position', 'to_position_title',
            'from_grade', 'to_grade', 'effective_date', 'reason', 'status',
            'initiated_by', 'approved_by', 'approved_at', 'workflow_request',
            'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'initiated_by', 'status', 'approved_by', 'approved_at',
            'workflow_request', 'created_at', 'updated_at',
        ]

    def create(self, validated_data):
        validated_data['initiated_by'] = self.context['request'].user
        return super().create(validated_data)


class ShiftTemplateSerializer(serializers.ModelSerializer):
    policy_name = serializers.CharField(source='policy.name', read_only=True, allow_null=True, default=None)

    class Meta:
        model = ShiftTemplate
        fields = ['id', 'name', 'shift_start', 'shift_end', 'days_of_week', 'policy', 'policy_name', 'is_active', 'created_by', 'created_at']
        read_only_fields = ['id', 'created_by', 'created_at']

    def create(self, validated_data):
        validated_data['created_by'] = self.context['request'].user
        return super().create(validated_data)


class AttendanceExceptionSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='log.employee.person.legal_name', read_only=True)
    log_date = serializers.DateField(source='log.date', read_only=True)

    class Meta:
        model = AttendanceException
        fields = ['id', 'log', 'employee_name', 'log_date', 'exception_type', 'detected_at', 'is_resolved', 'resolution_notes', 'resolved_by', 'resolved_at']
        read_only_fields = ['id', 'detected_at']


class HolidayCalendarSerializer(serializers.ModelSerializer):
    class Meta:
        model = HolidayCalendar
        fields = ['id', 'name', 'year', 'country', 'description', 'is_active', 'created_at']
        read_only_fields = ['id', 'created_at']


class HolidayCalendarEntrySerializer(serializers.ModelSerializer):
    calendar_name = serializers.CharField(source='calendar.name', read_only=True)

    class Meta:
        model = HolidayCalendarEntry
        fields = ['id', 'calendar', 'calendar_name', 'date', 'name', 'holiday_type', 'is_paid']
        read_only_fields = ['id']
        # Left out, the calendar is Brunei's for the holiday's year.
        extra_kwargs = {'calendar': {'required': False}}
        validators = []  # validate() covers calendar + date, with a clearer message

    def validate(self, attrs):
        date = attrs.get('date') or self.instance.date
        calendar = attrs.get('calendar')
        if calendar is None:
            same_year = self.instance and self.instance.calendar.year == date.year
            calendar = self.instance.calendar if same_year else calendar_for(date.year)
        if calendar.year != date.year:
            raise serializers.ValidationError({'date': f'{date:%d %b %Y} is not in the {calendar.year} calendar.'})
        there = calendar.entries.filter(date=date).exclude(pk=self.instance and self.instance.pk).first()
        if there:
            raise serializers.ValidationError({'date': f'{date:%d %b %Y} is already a holiday: {there.name}.'})
        attrs['calendar'] = calendar
        return attrs


class LeavePolicySerializer(serializers.ModelSerializer):
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    grade_display = serializers.CharField(source='grade.grade_name', read_only=True, allow_null=True, default=None)
    # How many current staff get their days from this policy today.
    people = serializers.SerializerMethodField()

    class Meta:
        model = LeavePolicy
        fields = ['id', 'leave_type', 'leave_type_name', 'grade', 'grade_display', 'employment_type', 'gender', 'days_entitled', 'accrual_method', 'max_carry_forward', 'requires_medical_cert', 'min_service_months', 'is_active', 'people', 'created_at']
        read_only_fields = ['id', 'created_at']
        extra_kwargs = {
            'days_entitled': {'min_value': 0, 'max_value': 366},
            'max_carry_forward': {'min_value': 0, 'max_value': 366},
        }

    def get_people(self, policy):
        return self.context.get('people', {}).get(policy.pk, 0)

    def validate(self, attrs):
        def value(name, default=None):
            return attrs.get(name, getattr(self.instance, name, default))

        # Two active policies for exactly the same people would leave the days to chance.
        same = LeavePolicy.objects.filter(
            is_active=True, leave_type=value('leave_type'), grade=value('grade'),
            employment_type=value('employment_type', ''), gender=value('gender', ''),
            min_service_months=value('min_service_months', 0),
        ).exclude(pk=self.instance and self.instance.pk)
        if value('is_active', True) and same.exists():
            raise serializers.ValidationError(
                {'detail': 'There is already an active policy for this leave type and these staff. Edit that one instead.'})
        return attrs


class LeaveDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveDocument
        fields = ['id', 'leave_request', 'document', 'document_type', 'description', 'uploaded_at']
        read_only_fields = ['id', 'uploaded_at']


class SeparationSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.person.legal_name', read_only=True)

    class Meta:
        model = Separation
        fields = [
            'id', 'employee', 'employee_name', 'separation_type',
            'notice_date', 'last_working_date', 'reason', 'status',
            'clearance_completed', 'exit_interview_done',
            'initiated_by', 'approved_by', 'approved_at', 'created_at', 'updated_at',
        ]
        read_only_fields = [
            'id', 'initiated_by', 'status', 'approved_by', 'approved_at',
            'created_at', 'updated_at',
        ]

    def create(self, validated_data):
        validated_data['initiated_by'] = self.context['request'].user
        return super().create(validated_data)
