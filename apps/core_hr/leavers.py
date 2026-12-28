"""What happens to a person's access when they leave."""
from apps.audit.utils import log_action

from .models import Employee

LEAVER_STATUSES = {Employee.STATUS_TERMINATED, Employee.STATUS_RESIGNED, Employee.STATUS_RETIRED}


def deactivate_login(request, employee, reason):
    """Stops a leaver's login (and frees its plan seat). Tokens already issued
    stop working too, because inactive users are refused on every request."""
    user = employee.person.user if employee.person_id else None
    if user and user.is_active:
        user.is_active = False
        user.save(update_fields=['is_active'])
        log_action(request, 'LOGIN_DEACTIVATED', 'CustomUser', str(user.id), module='core_hr',
                   extra={'employee': str(employee.id), 'reason': reason})
