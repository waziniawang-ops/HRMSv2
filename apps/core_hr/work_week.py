"""The company's normal working week. Leave counts days with it and payroll pays by it."""
import json
from datetime import timedelta
from decimal import Decimal

from .models import SystemSetting

FULL, HALF, OFF, REST = 'FULL', 'HALF', 'OFF', 'REST'
DAY_WEIGHT = {FULL: Decimal('1'), HALF: Decimal('0.5'), OFF: Decimal('0'), REST: Decimal('0')}

KEY = 'PAYROLL_WORK_WEEK'  # Monday first
DEFAULT = [FULL] * 5 + [OFF, REST]


def work_week():
    saved = SystemSetting.objects.filter(key=KEY).values_list('value', flat=True).first()
    return json.loads(saved) if saved else list(DEFAULT)


def days_between(start, end):
    return (start + timedelta(days=n) for n in range((end - start).days + 1))
