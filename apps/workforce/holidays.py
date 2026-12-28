"""Which holidays count for staff in Brunei. The holidays screen and payroll share this."""
from django.db.models import Q
from rest_framework.exceptions import ValidationError

from .models import HolidayCalendar, HolidayCalendarEntry

COUNTRY = 'Brunei'


def _in_brunei(path=''):
    # Holidays of other countries' offices don't count.
    return (Q(**{f'{path}country': ''}) | Q(**{f'{path}country__icontains': 'brunei'})
            | Q(**{f'{path}country__iexact': 'BN'}))


def local_holidays():
    return HolidayCalendarEntry.objects.filter(_in_brunei('calendar__'), calendar__is_active=True)


def calendar_for(year):
    """The year's calendar, made the first time a holiday is added to it."""
    calendars = HolidayCalendar.objects.filter(_in_brunei(), year=year).order_by('-is_active', 'created_at')
    calendar = calendars.first()
    if calendar is None:
        calendar, _ = HolidayCalendar.objects.get_or_create(
            year=year, country=COUNTRY, defaults={'name': f'Brunei holidays {year}'})
    if not calendar.is_active:
        raise ValidationError({'detail': f'The {year} holiday calendar is switched off. Turn it on in Django admin first.'})
    return calendar


def days_off(start, end):
    """{date: name} of the holidays staff have off. Optional holidays are normal days."""
    return dict(local_holidays().filter(date__range=(start, end)).exclude(
        holiday_type=HolidayCalendarEntry.TYPE_RESTRICTED).values_list('date', 'name'))
