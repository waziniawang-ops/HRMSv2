import datetime
from django.utils import timezone
from rest_framework import generics, status, permissions
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from apps.audit.mixins import AuditMixin

from apps.accounts.permissions import (
    IsHRMaker, IsHRChecker, IsRecruiter, IsInternalUser, IsApplicant,
    IsFinanceChecker, IsHiringManager,
)
from apps.audit.utils import log_action
from apps.accounts.guards import FrozenRecordMixin
from apps.workflow.actions import approve_record, reject_record, submit_record
from .approvals import advance_posting
from .models import (
    JobRequisition, JobPosting, Applicant, ApplicantProfile,
    Application, Interview, InterviewFeedback, Offer, ApplicantDocument,
)
from .serializers import (
    JobRequisitionSerializer, JobPostingSerializer, JobPostingPublicSerializer,
    ApplicantSerializer, ApplicantProfileSerializer, ApplicationSerializer,
    InterviewSerializer, InterviewFeedbackSerializer, OfferSerializer,
    ApplicantDocumentSerializer, OwnApplicationSerializer, OwnOfferSerializer,
)


# ── Automation helpers ────────────────────────────────────────────────────────

def _check_all_interviews_complete(application):
    """
    If all non-cancelled interviews for this application are completed,
    advance the application to INTERVIEW_COMPLETED and the posting to INTERVIEW.
    """
    remaining = application.interviews.exclude(
        status__in=[Interview.STATUS_COMPLETED, Interview.STATUS_CANCELLED, Interview.STATUS_NO_SHOW]
    )
    if not remaining.exists():
        application.stage = Application.STATUS_INTERVIEW_COMPLETED
        application.save(update_fields=['stage'])
        advance_posting(application, JobPosting.STATUS_INTERVIEW)


def _create_onboarding_case(offer):
    """Auto-create an OnboardingCase with default tasks when an offer is accepted."""
    from apps.onboarding.models import OnboardingCase, OnboardingTask, OnboardingTemplate

    target_date = offer.start_date or (timezone.localdate() + datetime.timedelta(days=30))

    case = OnboardingCase.objects.create(
        offer=offer,
        status=OnboardingCase.STATUS_STARTED,
        target_start_date=target_date,
    )

    # Use active template if one exists, otherwise fall back to default task set
    template = OnboardingTemplate.objects.filter(is_active=True).first()
    if template and template.tasks:
        for task_def in template.tasks:
            OnboardingTask.objects.create(
                onboarding_case=case,
                task_code=task_def.get('task_code', OnboardingTask.TASK_CUSTOM),
                title=task_def.get('title', 'Task'),
                description=task_def.get('description', ''),
                is_required=task_def.get('required', True),
                order=task_def.get('order', 0),
            )
    else:
        defaults = [
            (OnboardingTask.TASK_PERSONAL_INFO,    'Personal Information Verification', True,  1),
            (OnboardingTask.TASK_RESUME,            'Resume Verification',               True,  2),
            (OnboardingTask.TASK_ACADEMIC_CERTS,    'Academic Certificates',             True,  3),
            (OnboardingTask.TASK_BANK_DETAILS,      'Bank Account Details',              True,  4),
            (OnboardingTask.TASK_EMERGENCY_CONTACT, 'Emergency Contact',                 True,  5),
            (OnboardingTask.TASK_CONTRACT_SIGNING,  'Employment Contract Signing',       True,  6),
            (OnboardingTask.TASK_ACCESS_REQUEST,    'Access Provisioning Request',       False, 7),
            (OnboardingTask.TASK_PAYROLL_SETUP,     'Payroll Setup',                     False, 8),
        ]
        for code, title, required, order in defaults:
            OnboardingTask.objects.create(
                onboarding_case=case,
                task_code=code,
                title=title,
                is_required=required,
                order=order,
            )

    return case


def sees_all_interviews(user):
    return user.has_role('RECRUITER', 'HR_MAKER', 'HR_CHECKER', 'HR_ADMIN', 'SYSTEM_ADMIN')


# ── ViewSets ──────────────────────────────────────────────────────────────────

class JobRequisitionViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    # A rejected requisition can be corrected and submitted again.
    editable_statuses = ('DRAFT', 'REJECTED')
    queryset = JobRequisition.objects.select_related(
        'position', 'requested_by'
    ).order_by('-created_at')
    serializer_class = JobRequisitionSerializer
    filterset_fields = ['status', 'hiring_reason', 'position__org_unit']
    search_fields = ['requisition_number', 'justification']

    def get_permissions(self):
        # The workflow step decides which of these roles may act, and when.
        if self.action in ['approve', 'reject']:
            return [(IsHRChecker | IsHiringManager)()]
        if self.action in ['list', 'retrieve']:
            return [(IsRecruiter | IsHRChecker | IsHiringManager)()]
        return [IsHRMaker()]

    @action(detail=True, methods=['post'], permission_classes=[IsHRMaker])
    def submit(self, request, pk=None):
        req = self.get_object()
        if req.status not in [JobRequisition.STATUS_DRAFT, JobRequisition.STATUS_REJECTED]:
            return Response({'detail': 'Only draft or rejected requisitions can be submitted.'}, status=400)
        if req.position.status not in ['APPROVED', 'VACANT']:
            return Response({'detail': 'Position must be approved or vacant before creating a requisition.'}, status=400)
        return submit_record(request, 'RECRUITMENT_REQUISITION_APPROVAL', req)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve(self, request, pk=None):
        req = self.get_object()
        return approve_record(request, 'RECRUITMENT_REQUISITION_APPROVAL', req)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        req = self.get_object()
        return reject_record(request, 'RECRUITMENT_REQUISITION_APPROVAL', req)


class JobPostingViewSet(AuditMixin, ModelViewSet):
    serializer_class = JobPostingSerializer
    filterset_fields = ['status', 'visibility', 'requisition']
    search_fields = ['title', 'description']

    def get_permissions(self):
        if self.action in ['approve_and_publish', 'reject']:
            return [IsHRChecker()]
        if self.action in ['list', 'retrieve']:
            return [(IsRecruiter | IsHRChecker)()]
        return [IsRecruiter()]

    def get_queryset(self):
        return JobPosting.objects.select_related('requisition', 'created_by').order_by('-created_at')

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def submit_for_approval(self, request, pk=None):
        posting = self.get_object()
        if posting.status != JobPosting.STATUS_DRAFT:
            return Response({'detail': 'Only draft postings can be submitted.'}, status=400)
        if posting.requisition.status != JobRequisition.STATUS_APPROVED:
            return Response({'detail': 'Requisition must be approved before posting.'}, status=400)
        return submit_record(request, 'JOB_POSTING_APPROVAL', posting)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def approve_and_publish(self, request, pk=None):
        posting = self.get_object()
        decided = approve_record(request, 'JOB_POSTING_APPROVAL', posting)
        if decided.status_code != 200:
            return decided
        posting.refresh_from_db()
        return Response(JobPostingSerializer(posting, context={'request': request}).data)
    @action(detail=True, methods=['post'], permission_classes=[IsHRChecker])
    def reject(self, request, pk=None):
        posting = self.get_object()
        return reject_record(request, 'JOB_POSTING_APPROVAL', posting)


class PublicJobListView(generics.ListAPIView):
    """Public endpoint — no auth required."""
    serializer_class = JobPostingPublicSerializer
    permission_classes = [permissions.AllowAny]
    search_fields = ['title', 'description']
    filterset_fields = ['visibility']

    def get_queryset(self):
        return JobPosting.objects.filter(
            status=JobPosting.STATUS_POSTED,
            visibility__in=[JobPosting.VISIBILITY_EXTERNAL, JobPosting.VISIBILITY_BOTH],
        ).order_by('-created_at')


class PublicJobDetailView(generics.RetrieveAPIView):
    serializer_class = JobPostingPublicSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        return JobPosting.objects.filter(
            status=JobPosting.STATUS_POSTED,
            visibility__in=[JobPosting.VISIBILITY_EXTERNAL, JobPosting.VISIBILITY_BOTH],
        )


class ApplicantViewSet(AuditMixin, ModelViewSet):
    queryset = Applicant.objects.select_related('user').order_by('-created_at')
    serializer_class = ApplicantSerializer
    filterset_fields = ['profile_status']
    search_fields = ['full_name', 'email']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsRecruiter()]
        if self.action == 'me':
            return [IsApplicant()]
        return [IsApplicant()]

    def get_object(self):
        if self.request.user.role == 'APPLICANT':
            return self.request.user.applicant
        return super().get_object()

    @action(detail=False, methods=['get', 'patch'], permission_classes=[IsApplicant])
    def me(self, request):
        applicant = request.user.applicant
        if request.method == 'PATCH':
            serializer = self.get_serializer(applicant, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
            return Response(serializer.data)
        return Response(self.get_serializer(applicant).data)


class ApplicantProfileView(generics.RetrieveUpdateAPIView):
    serializer_class = ApplicantProfileSerializer
    permission_classes = [IsApplicant]

    def get_object(self):
        applicant = self.request.user.applicant
        profile, _ = ApplicantProfile.objects.get_or_create(applicant=applicant)
        return profile


class ApplicationViewSet(AuditMixin, ModelViewSet):
    serializer_class = ApplicationSerializer
    filterset_fields = ['stage', 'job_posting']

    def get_permissions(self):
        if self.action in ['create', 'list', 'retrieve', 'withdraw']:
            return [(IsApplicant | IsRecruiter)()]
        return [IsRecruiter()]

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and user.is_applicant_user:
            return OwnApplicationSerializer
        return ApplicationSerializer

    def get_queryset(self):
        user = self.request.user
        if user.is_applicant_user:
            return Application.objects.filter(applicant__user=user).order_by('-applied_at')
        return Application.objects.select_related(
            'applicant', 'job_posting'
        ).order_by('-applied_at')

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def shortlist(self, request, pk=None):
        app = self.get_object()
        if app.stage not in [Application.STATUS_APPLIED, Application.STATUS_UNDER_REVIEW]:
            return Response({'detail': 'Application is not in a shortlistable stage.'}, status=400)

        # AUTO: advance posting to SCREENING
        advance_posting(app, JobPosting.STATUS_SCREENING)

        # AUTO: create first-round interview scheduled 7 days from now
        interview = Interview.objects.create(
            application=app,
            interview_type=Interview.TYPE_VIDEO,
            status=Interview.STATUS_SCHEDULED,
            scheduled_at=timezone.now() + datetime.timedelta(days=7),
            round_number=1,
            notes='Auto-scheduled after shortlisting. Adjust date/time and add panel members as needed.',
            created_by=request.user,
        )

        app.stage = Application.STATUS_INTERVIEW_SCHEDULED
        app.save()
        log_action(request, 'UPDATE', 'Application', str(app.id), module='recruitment',
                   after_json={'stage': app.stage, 'auto_interview_id': str(interview.id)})
        return Response(ApplicationSerializer(app, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def reject(self, request, pk=None):
        app = self.get_object()
        reason = request.data.get('reason', '')
        app.stage = Application.STATUS_REJECTED
        app.rejection_reason = reason
        app.save()
        return Response(ApplicationSerializer(app, context={'request': request}).data)

    @action(detail=True, methods=['post'])
    def withdraw(self, request, pk=None):
        app = self.get_object()
        if app.applicant.user != request.user:
            return Response({'detail': 'Not your application.'}, status=403)
        if app.stage in [Application.STATUS_HIRED, Application.STATUS_REJECTED, Application.STATUS_WITHDRAWN]:
            return Response({'detail': 'This application is already closed.'}, status=400)
        app.stage = Application.STATUS_WITHDRAWN
        app.save()
        return Response(self.get_serializer(app).data)

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'APPLICANT_SHORTLIST_APPROVAL', obj)
    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'APPLICANT_SHORTLIST_APPROVAL', obj)
    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'APPLICANT_SHORTLIST_APPROVAL', obj)


class InterviewViewSet(AuditMixin, ModelViewSet):
    queryset = Interview.objects.select_related(
        'application__applicant', 'application__job_posting', 'created_by'
    ).prefetch_related('panel', 'feedbacks__interviewer').order_by('-scheduled_at')
    serializer_class = InterviewSerializer
    permission_classes = [IsRecruiter]
    filterset_fields = ['status', 'interview_type', 'application']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [IsInternalUser()]  # limited to their own interviews by get_queryset
        return super().get_permissions()

    def get_queryset(self):
        qs = super().get_queryset()
        if sees_all_interviews(self.request.user):
            return qs
        # Not a join on panel: that would hide the other panel members.
        return qs.filter(pk__in=self.request.user.panel_interviews.values('pk'))

    @action(detail=False, methods=['get'])
    def panel_candidates(self, request):
        """Staff who can be put on an interview panel."""
        from apps.accounts.models import CustomUser
        staff = CustomUser.objects.filter(
            is_active=True, user_type=CustomUser.USER_TYPE_INTERNAL,
        ).order_by('first_name', 'last_name', 'username')
        return Response([{'id': str(u.id), 'name': u.get_full_name() or u.username} for u in staff])

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def complete(self, request, pk=None):
        interview = self.get_object()
        if interview.status == Interview.STATUS_COMPLETED:
            return Response({'detail': 'Interview already completed.'}, status=400)
        interview.status = Interview.STATUS_COMPLETED
        interview.save()
        # AUTO: only advance application when ALL interviews for it are done
        _check_all_interviews_complete(interview.application)
        return Response(InterviewSerializer(interview, context={'request': request}).data)

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def submit_for_approval(self, request, pk=None):
        obj = self.get_object()
        return submit_record(request, 'INTERVIEW_SCHEDULE_APPROVAL', obj)
    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def workflow_approve(self, request, pk=None):
        obj = self.get_object()
        return approve_record(request, 'INTERVIEW_SCHEDULE_APPROVAL', obj)
    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def workflow_reject(self, request, pk=None):
        obj = self.get_object()
        return reject_record(request, 'INTERVIEW_SCHEDULE_APPROVAL', obj)


class InterviewFeedbackViewSet(AuditMixin, ModelViewSet):
    queryset = InterviewFeedback.objects.all().order_by('-submitted_at')
    serializer_class = InterviewFeedbackSerializer
    filterset_fields = ['interview', 'recommendation']

    def get_permissions(self):
        # Being on the panel is what matters, whatever the person's role.
        return [IsInternalUser()]

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        return qs if sees_all_interviews(user) else qs.filter(interviewer=user)

    def perform_create(self, serializer):
        interview = serializer.validated_data['interview']
        user = self.request.user
        if not interview.panel.filter(pk=user.pk).exists() and not user.has_role('HR_ADMIN', 'SYSTEM_ADMIN'):
            raise PermissionDenied('Only members of the interview panel can give feedback.')
        if interview.feedbacks.filter(interviewer=user).exists():
            raise ValidationError({'detail': 'You have already given feedback on this interview.'})
        feedback = serializer.save()
        # Lock immediately so feedback cannot be edited after submission
        feedback.is_locked = True
        feedback.save(update_fields=['is_locked'])
        # AUTO: if all panel members have submitted, auto-complete the interview
        interview = feedback.interview
        panel_count = interview.panel.count()
        feedback_count = interview.feedbacks.count()
        if panel_count > 0 and feedback_count >= panel_count:
            interview.status = Interview.STATUS_COMPLETED
            interview.save(update_fields=['status'])
            _check_all_interviews_complete(interview.application)

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.is_locked:
            return Response({'detail': 'Feedback is locked and cannot be edited.'}, status=400)
        return super().update(request, *args, **kwargs)


class OfferViewSet(FrozenRecordMixin, AuditMixin, ModelViewSet):
    editable_statuses = ('DRAFT',)
    queryset = Offer.objects.select_related('application', 'position', 'grade').order_by('-created_at')
    serializer_class = OfferSerializer
    filterset_fields = ['status', 'application']

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [(IsRecruiter | IsHRChecker | IsFinanceChecker | IsApplicant)()]
        if self.action in ['approve', 'reject']:
            return [(IsHRChecker | IsFinanceChecker)()]
        if self.action in ['accept', 'decline']:
            # Recruiters record answers given on paper or by phone.
            return [(IsApplicant | IsRecruiter)()]
        return [IsRecruiter()]

    def get_serializer_class(self):
        user = self.request.user
        if user.is_authenticated and user.is_applicant_user:
            return OwnOfferSerializer
        return OfferSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if user.is_authenticated and user.is_applicant_user:
            return qs.filter(
                application__applicant__user=user,
                status__in=[Offer.STATUS_SENT, Offer.STATUS_ACCEPTED, Offer.STATUS_DECLINED],
            )
        return qs

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def submit_for_approval(self, request, pk=None):
        offer = self.get_object()
        if offer.status != Offer.STATUS_DRAFT:
            return Response({'detail': 'Only draft offers can be submitted.'}, status=400)
        return submit_record(request, 'OFFER_APPROVAL', offer)
    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        offer = self.get_object()
        return approve_record(request, 'OFFER_APPROVAL', offer)
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        offer = self.get_object()
        return reject_record(request, 'OFFER_APPROVAL', offer)
    @action(detail=True, methods=['post'])
    def accept(self, request, pk=None):
        offer = self.get_object()
        if offer.status != Offer.STATUS_SENT:
            return Response({'detail': 'Only sent offers can be accepted.'}, status=400)
        offer.status = Offer.STATUS_ACCEPTED
        offer.accepted_at = timezone.now()
        offer.save()

        application = offer.application
        application.stage = Application.STATUS_ONBOARDING
        application.save()

        log_action(request, 'APPROVE', 'Offer', str(offer.id), module='recruitment',
                   after_json={'status': 'ACCEPTED'},
                   extra={'recorded_by_staff': not request.user.is_applicant_user})

        # AUTO: advance posting and create onboarding case
        advance_posting(application, JobPosting.STATUS_ONBOARDING_STARTED)
        onboarding_case = _create_onboarding_case(offer)

        return Response({
            **self.get_serializer(offer).data,
            'onboarding_case_id': str(onboarding_case.id),
        })

    @action(detail=True, methods=['post'])
    def decline(self, request, pk=None):
        offer = self.get_object()
        if offer.status != Offer.STATUS_SENT:
            return Response({'detail': 'Only sent offers can be declined.'}, status=400)
        offer.status = Offer.STATUS_DECLINED
        offer.declined_reason = request.data.get('reason', '')
        offer.save()
        log_action(request, 'DECLINE', 'Offer', str(offer.id), module='recruitment',
                   extra={'recorded_by_staff': not request.user.is_applicant_user})
        return Response(self.get_serializer(offer).data)

    @action(detail=True, methods=['post'], permission_classes=[IsRecruiter])
    def send(self, request, pk=None):
        offer = self.get_object()
        if offer.status != Offer.STATUS_APPROVED:
            return Response({'detail': 'Offer must be approved before sending.'}, status=400)
        offer.status = Offer.STATUS_SENT
        offer.save()
        offer.application.stage = Application.STATUS_OFFERED
        offer.application.save()
        return Response(OfferSerializer(offer, context={'request': request}).data)


class ApplicantDocumentViewSet(ModelViewSet):
    serializer_class = ApplicantDocumentSerializer
    permission_classes = [IsApplicant]

    def get_queryset(self):
        return ApplicantDocument.objects.filter(applicant__user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(applicant=self.request.user.applicant)
