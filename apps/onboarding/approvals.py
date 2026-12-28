from apps.workflow.outcomes import register

from .models import OnboardingCase

register('ONBOARDING_CASE_APPROVAL', OnboardingCase)
