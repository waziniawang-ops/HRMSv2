"""Brunei pay rules, as plain functions of figures.

Contributions: TAP, "Prescribed Contribution Rates for Employer" and the SPK FAQ
(tap.com.bn). SPK took over from TAP and SCP from the July 2023 contribution. Members
who put off joining stay in TAP/SCP but pay the same totals, divided differently.

Pay: Employment Order 2009, s.38 (part months and unpaid leave), s.64 and s.70 (work
on rest days and public holidays) and s.65 (overtime).
"""
import datetime
from decimal import ROUND_HALF_UP, Decimal

RATES_START = datetime.date(2023, 7, 1)
CONTRIBUTION_END_AGE = 60

EMPLOYEE_RATE = Decimal('0.085')
TAP_RATE = Decimal('0.05')
EMPLOYER_MINIMUM = Decimal('57.50')
# (wages up to and including, employer's rate)
EMPLOYER_TIERS = (
    (Decimal('1500'), Decimal('0.105')),
    (Decimal('2800'), Decimal('0.095')),
    (None, Decimal('0.085')),
)

OVERTIME_RATE = Decimal('1.5')
WEEKS_A_YEAR, HOURS_A_WEEK, HOURS_A_DAY = 52, 44, 8

FULL, HALF, OFF, REST = 'FULL', 'HALF', 'OFF', 'REST'
DAY_WEIGHT = {FULL: Decimal('1'), HALF: Decimal('0.5'), OFF: Decimal('0'), REST: Decimal('0')}


def cents(amount):
    return Decimal(amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def employer_contribution(wages):
    for limit, rate in EMPLOYER_TIERS:
        if limit is None or wages <= limit:
            return max(EMPLOYER_MINIMUM, cents(wages * rate))


def contributions(scheme, wages):
    """{element code: amount}. -EE comes out of pay; -ER is paid on top by the employer."""
    if scheme == 'NONE' or wages <= 0:
        return {}
    if scheme == 'TAP_ONLY':  # government pensioners aged 50 to 59 who haven't joined SPK
        return {'TAP-EE': cents(wages * TAP_RATE), 'TAP-ER': cents(wages * TAP_RATE)}
    employee, employer = cents(wages * EMPLOYEE_RATE), employer_contribution(wages)
    if scheme == 'SPK':
        return {'SPK-EE': employee, 'SPK-ER': employer}
    tap = cents(wages * TAP_RATE)
    return {'TAP-EE': tap, 'SCP-EE': employee - tap, 'TAP-ER': tap, 'SCP-ER': employer - tap}


def hourly_rate(monthly_basic):
    return 12 * monthly_basic / (WEEKS_A_YEAR * HOURS_A_WEEK)


def daily_rate(monthly_basic, days_a_week):
    """The Order gives a formula for the hourly rate only; this is the same one for a day."""
    return 12 * monthly_basic / (WEEKS_A_YEAR * days_a_week)


def overtime_pay(monthly_basic, hours, day_type, is_holiday, days_a_week):
    """Pay for extra work on one date, taken as done at the employer's request."""
    per_hour, per_day = hourly_rate(monthly_basic), daily_rate(monthly_basic, days_a_week)
    if day_type == REST:
        days = 1 if hours <= Decimal(HOURS_A_DAY) / 2 else 2
    elif is_holiday:
        days = 1  # on top of the holiday itself, which the monthly salary already pays
    else:
        return hours * per_hour * OVERTIME_RATE
    return days * per_day + max(Decimal(0), hours - HOURS_A_DAY) * per_hour * OVERTIME_RATE


def age_on(born, day):
    return day.year - born.year - ((day.month, day.day) < (born.month, born.day))
