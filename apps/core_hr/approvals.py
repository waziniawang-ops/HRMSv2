from apps.workflow.outcomes import register, set_fields

from .models import Employee, EmploymentContract, Grade, Job, OrgUnit, Position


def _approve_contract(contract, user, comment):
    if contract.status == EmploymentContract.STATUS_DRAFT:
        set_fields(contract, status=EmploymentContract.STATUS_ACTIVE)


register('ORG_UNIT_APPROVAL', OrgUnit)
register('JOB_APPROVAL', Job)
register('JOB_GRADE_APPROVAL', Grade)
register('EMPLOYEE_RECORD_APPROVAL', Employee)
register(
    'POSITION_APPROVAL', Position, open_statuses=(Position.STATUS_DRAFT,),
    on_approved=lambda position, user, comment: set_fields(position, status=Position.STATUS_APPROVED),
)
register(
    'EMPLOYMENT_CONTRACT_APPROVAL', EmploymentContract, subject='employee',
    open_statuses=(EmploymentContract.STATUS_DRAFT, EmploymentContract.STATUS_ACTIVE),
    on_approved=_approve_contract,
)
