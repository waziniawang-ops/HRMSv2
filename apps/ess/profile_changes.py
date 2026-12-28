"""Which personal details staff can ask to change, and applying an approved change.

The work email is left out on purpose: single sign-on matches accounts by it.
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError

from apps.core_hr.models import Person

CHANGEABLE_FIELDS = {
    'legal_name': 'Legal name',
    'preferred_name': 'Preferred name',
    'phone': 'Phone',
    'personal_email': 'Personal email',
    'address': 'Home address',
    'date_of_birth': 'Date of birth',
    'nationality': 'Nationality',
    'gender': 'Gender',
}


def current_value(person, field_name):
    value = getattr(person, field_name)
    return '' if value is None else str(value)


def clean_value(field_name, raw):
    """The value as the Person column stores it, or a ValidationError."""
    if field_name not in CHANGEABLE_FIELDS:
        raise ValidationError({'field_name': [
            f'"{field_name}" cannot be changed through this form. Update the employee record directly.'
        ]})
    try:
        return Person._meta.get_field(field_name).clean(raw.strip(), None)
    except DjangoValidationError as exc:
        raise ValidationError({'new_value': exc.messages})


def apply_change(change):
    """Writes an approved change to the employee's record; returns (before, after)."""
    value = clean_value(change.field_name, change.new_value)
    person = Person.objects.select_for_update().get(pk=change.employee.person_id)
    before = current_value(person, change.field_name)
    setattr(person, change.field_name, value)
    person.save(update_fields=[change.field_name, 'updated_at'])
    return before, current_value(person, change.field_name)
