"""How many days of leave a pair of dates comes to."""
from decimal import Decimal

from apps.core_hr.work_week import DAY_WEIGHT, days_between, work_week

from .holidays import days_off

HALF_DAY = Decimal('0.5')
LONGEST = 1100  # days; about three years, well past any real leave


def count_days(leave_type, start, end):
    """(days, the holidays left out of them)

    Only working days count, unless the leave type counts every day. Holidays are left
    out of paid leave (Employment Order 2009, s.71(1)) but count in unpaid leave, when no
    holiday pay is due (s.70(2)).
    """
    if leave_type.counts_every_day:
        return Decimal((end - start).days + 1), []
    week = work_week()
    holidays = days_off(start, end) if leave_type.is_paid else {}
    total, skipped = Decimal('0'), []
    for day in days_between(start, end):
        weight = DAY_WEIGHT[week[day.weekday()]]
        if weight and day in holidays:
            skipped.append({'date': day, 'name': holidays[day]})
        else:
            total += weight
    return total, skipped
