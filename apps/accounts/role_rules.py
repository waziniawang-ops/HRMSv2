"""Who may hand out, or act on accounts holding, the privileged roles."""
from rest_framework.exceptions import PermissionDenied

from .models import CustomUser

ROLE_GRANTERS = {
    CustomUser.ROLE_SYSTEM_ADMIN: {CustomUser.ROLE_SYSTEM_ADMIN},
    CustomUser.ROLE_HR_ADMIN: {CustomUser.ROLE_HR_ADMIN, CustomUser.ROLE_SYSTEM_ADMIN},
}


def check_can_grant(actor, role_codes):
    for code in role_codes:
        allowed = ROLE_GRANTERS.get(code)
        if allowed and not actor.has_role(*allowed):
            raise PermissionDenied(f'You are not allowed to grant the {code} role.')


def check_can_manage(actor, target):
    """Editing, resetting the password of, or deleting an account that holds a
    privileged role needs the same authority as granting that role."""
    if target.is_superuser and not actor.has_role(CustomUser.ROLE_SYSTEM_ADMIN):
        raise PermissionDenied('Only a System Admin can change this account.')
    for code in target.role_codes:
        allowed = ROLE_GRANTERS.get(code)
        if allowed and not actor.has_role(*allowed):
            raise PermissionDenied(f'You are not allowed to change an account with the {code} role.')
