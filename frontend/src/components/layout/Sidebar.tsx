import { NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, Users, Building2, Briefcase, UserPlus,
  UserCheck, Calendar, BarChart3, GitBranch, TrendingUp,
  BookOpen, Bell, Shield, ChevronDown, ChevronRight, ScanFace, Settings2,
  DollarSign, Gift, Inbox, HeadphonesIcon, Scale, FileText, LogOut,
  AlertTriangle, Receipt, Zap, Award, X, CircleHelp
} from 'lucide-react'
import { useState } from 'react'
import { cn } from '@/lib/utils'
import { useAuth } from '@/context/AuthContext'
import { APP_NAME, APP_TAGLINE, ORG_NAME, CURRENT_YEAR } from '@/lib/branding'

type RoleCode = string

interface NavChild {
  label: string
  path: string
  roles?: RoleCode[]
}

interface NavItem {
  label: string
  path?: string
  icon: React.ElementType
  roles?: RoleCode[]
  /** Module.code from tenant-admin's plan catalog (config.settings.base.GATEABLE_MODULES).
   * Omit for infra items (Dashboard, Workflow, Reports, Users, ...) that are never gated. */
  module?: string
  children?: NavChild[]
}

// Role group shorthands
const ADMIN = ['SYSTEM_ADMIN', 'HR_ADMIN']
const ALL_HR = [...ADMIN, 'HR_MAKER', 'HR_CHECKER']
const PAYROLL = [...ALL_HR, 'PAYROLL_OFFICER']
const BENEFITS_ROLES = [...ADMIN, 'BENEFITS_ADMIN', 'HR_MAKER']
const ER_ROLES = [...ADMIN, 'ER_OFFICER']
const HSE_ROLES = [...ADMIN, 'HSE_OFFICER']
const SD_ROLES = [...ADMIN, 'SERVICE_DESK_AGENT', 'HR_MAKER', 'EMPLOYEE', 'MANAGER']
const ALL_INTERNAL = [...ALL_HR, 'MANAGER', 'EMPLOYEE', 'RECRUITER', 'HIRING_MANAGER', 'INTERVIEWER', 'FINANCE_CHECKER', 'TALENT_COMMITTEE', 'HR_PERFORMANCE', 'LD_OFFICER', 'LD_CHECKER', 'PAYROLL_OFFICER', 'HSE_OFFICER', 'SERVICE_DESK_AGENT', 'ER_OFFICER', 'BENEFITS_ADMIN']
const RECRUITMENT = [...ALL_HR, 'RECRUITER', 'HIRING_MANAGER', 'INTERVIEWER', 'FINANCE_CHECKER']
const LD = [...ADMIN, 'LD_OFFICER', 'LD_CHECKER']
const SUCCESSION = [...ALL_HR, 'TALENT_COMMITTEE', 'MANAGER']
const PERF = [...ADMIN, 'HR_PERFORMANCE', 'HR_CHECKER', 'MANAGER', 'EMPLOYEE']
const WORKFORCE = [...ALL_HR, 'MANAGER', 'EMPLOYEE', 'RECRUITER', 'HIRING_MANAGER']
const REPORTS = [...ALL_HR, 'HR_PERFORMANCE', 'TALENT_COMMITTEE', 'MANAGER', 'RECRUITER', 'HIRING_MANAGER', 'LD_OFFICER']

const ALL_NAV_ITEMS: NavItem[] = [
  { label: 'Dashboard', path: '/', icon: LayoutDashboard },
  { label: 'My Payslips', path: '/my/payslips', icon: DollarSign, module: 'payroll' },
  { label: 'My Policies', path: '/my/policies', icon: FileText },
  { label: 'Help', path: '/help', icon: CircleHelp },
  {
    label: 'Core HR', icon: Building2, roles: ALL_HR, module: 'core_hr',
    children: [
      { label: 'Org Units', path: '/core/org-units' },
      { label: 'Positions', path: '/core/positions' },
      { label: 'Employees', path: '/core/employees' },
      { label: 'Assignments', path: '/core/assignments' },
      { label: 'Job Grades', path: '/core/grades' },
      { label: 'Jobs', path: '/core/jobs' },
      { label: 'Cost Centres', path: '/core/cost-centers' },
    ],
  },
  {
    label: 'Recruitment', icon: UserPlus, roles: RECRUITMENT, module: 'recruitment',
    children: [
      { label: 'Requisitions', path: '/recruitment/requisitions', roles: [...ALL_HR, 'RECRUITER', 'HIRING_MANAGER'] },
      { label: 'Job Postings', path: '/recruitment/postings', roles: [...ALL_HR, 'RECRUITER', 'HIRING_MANAGER'] },
      { label: 'Applicants', path: '/recruitment/applicants', roles: [...ADMIN, 'HR_MAKER', 'RECRUITER'] },
      { label: 'Applications', path: '/recruitment/applications', roles: [...ADMIN, 'HR_MAKER', 'RECRUITER'] },
      { label: 'Interviews', path: '/recruitment/interviews', roles: [...ALL_HR, 'RECRUITER', 'HIRING_MANAGER', 'INTERVIEWER'] },
      { label: 'Offers', path: '/recruitment/offers', roles: [...ALL_HR, 'RECRUITER', 'FINANCE_CHECKER'] },
    ],
  },
  {
    label: 'Onboarding', icon: UserCheck, roles: [...ALL_HR, 'RECRUITER'], module: 'onboarding',
    children: [
      { label: 'Cases', path: '/onboarding/cases' },
    ],
  },
  {
    label: 'Attendance', icon: ScanFace, roles: ALL_HR, module: 'attendance',
    children: [
      { label: 'Face Enrolment', path: '/attendance/enroll', roles: ALL_HR },
      { label: 'Records', path: '/attendance/records', roles: ALL_HR },
    ],
  },
  {
    label: 'Workforce', icon: Calendar, roles: WORKFORCE, module: 'workforce',
    children: [
      { label: 'Leave Types', path: '/workforce/leave-types', roles: ALL_HR },
      { label: 'Leave Policies', path: '/workforce/leave-policies', roles: ALL_HR },
      { label: 'Leave Balances', path: '/workforce/leave-balances', roles: ALL_HR },
      { label: 'Leave Requests', path: '/workforce/leave-requests' },
      { label: 'Public Holidays', path: '/workforce/holidays' },
      { label: 'Attendance', path: '/workforce/attendance' },
      { label: 'Overtime', path: '/workforce/overtime' },
      { label: 'Transfers', path: '/workforce/transfers', roles: [...ALL_HR, 'MANAGER'] },
    ],
  },
  {
    label: 'Succession', icon: GitBranch, roles: SUCCESSION, module: 'succession',
    children: [
      { label: 'Plans', path: '/succession/plans' },
      { label: 'Talent Pools', path: '/succession/talent-pools', roles: [...ALL_HR, 'TALENT_COMMITTEE'] },
      { label: 'Talent Profiles', path: '/succession/talent-profiles', roles: [...ALL_HR, 'TALENT_COMMITTEE', 'MANAGER'] },
    ],
  },
  {
    label: 'Performance', icon: TrendingUp, roles: PERF, module: 'performance',
    children: [
      { label: 'Cycles', path: '/performance/cycles', roles: [...ADMIN, 'HR_PERFORMANCE'] },
      { label: 'Goal Plans', path: '/performance/goals' },
      { label: 'Reviews', path: '/performance/reviews' },
      { label: 'Outcomes', path: '/performance/outcomes', roles: [...ADMIN, 'HR_PERFORMANCE', 'HR_CHECKER'] },
    ],
  },
  {
    label: 'Learning', icon: BookOpen, roles: [...LD, 'HR_MAKER', 'MANAGER', 'EMPLOYEE'], module: 'learning',
    children: [
      { label: 'Courses', path: '/learning/courses', roles: LD },
      { label: 'Assignments', path: '/learning/assignments', roles: [...LD, 'HR_MAKER', 'MANAGER', 'EMPLOYEE'] },
      { label: 'Completions', path: '/learning/completions', roles: LD },
      { label: 'Skill Gaps', path: '/learning/skill-gaps', roles: ALL_HR },
    ],
  },
  {
    label: 'Workflow', icon: GitBranch,
    children: [
      { label: 'Rules', path: '/workflow/rules', roles: ADMIN },
      { label: 'Requests', path: '/workflow/requests' },
    ],
  },
  { label: 'Notifications', path: '/notifications', icon: Bell },
  {
    label: 'Reports', icon: BarChart3, roles: REPORTS,
    children: [
      { label: 'HR Dashboard', path: '/reports/dashboard', roles: ALL_HR },
      { label: 'Headcount', path: '/reports/headcount', roles: ALL_HR },
      { label: 'Hiring Funnel', path: '/reports/hiring-funnel', roles: [...ALL_HR, 'RECRUITER', 'HIRING_MANAGER'] },
      { label: 'Performance', path: '/reports/performance', roles: [...ADMIN, 'HR_PERFORMANCE'] },
      { label: 'Learning', path: '/reports/learning', roles: LD },
    ],
  },
  {
    label: 'Payroll', icon: DollarSign, roles: PAYROLL, module: 'payroll',
    children: [
      { label: 'Calendars', path: '/payroll/calendars', roles: PAYROLL },
      { label: 'Profiles', path: '/payroll/profiles', roles: PAYROLL },
      { label: 'Payroll Runs', path: '/payroll/runs', roles: PAYROLL },
      { label: 'Adjustments', path: '/payroll/adjustments', roles: PAYROLL },
      { label: 'Payslip Lines', path: '/payroll/payslip-lines', roles: PAYROLL },
      { label: 'Payslips', path: '/payroll/payslips', roles: PAYROLL },
      { label: 'Elements', path: '/payroll/elements', roles: PAYROLL },
      { label: 'GL Postings', path: '/payroll/gl-postings', roles: PAYROLL },
    ],
  },
  {
    label: 'Compensation', icon: BarChart3, roles: ALL_HR, module: 'compensation',
    children: [
      { label: 'Salaries', path: '/compensation/salaries', roles: [...ADMIN, 'HR_MAKER'] },
      { label: 'Packages', path: '/compensation/packages', roles: [...ADMIN, 'HR_MAKER'] },
      { label: 'Bonus Cycles', path: '/compensation/bonus-cycles' },
    ],
  },
  {
    label: 'Benefits', icon: Gift, roles: BENEFITS_ROLES, module: 'benefits',
    children: [
      { label: 'Benefit Plans', path: '/benefits/plans' },
      { label: 'Enrollments', path: '/benefits/enrollments' },
    ],
  },
  {
    label: 'ESS', icon: Inbox, roles: ALL_INTERNAL, module: 'ess',
    children: [
      { label: 'All Requests', path: '/ess/requests', roles: ALL_HR },
      { label: 'My Requests', path: '/ess/my-requests' },
      { label: 'Profile Changes', path: '/ess/profile-changes' },
    ],
  },
  {
    label: 'Service Desk', icon: HeadphonesIcon, roles: [...SD_ROLES, 'HR_CHECKER'], module: 'service_desk',
    children: [
      { label: 'Tickets', path: '/service-desk/tickets', roles: SD_ROLES },
      { label: 'Knowledge Base', path: '/service-desk/knowledge-base', roles: ALL_HR },
    ],
  },
  {
    label: 'Employee Relations', icon: Scale, roles: ER_ROLES, module: 'employee_relations',
    children: [
      { label: 'ER Cases', path: '/er/cases' },
    ],
  },
  {
    label: 'Documents', icon: FileText, roles: ALL_HR,
    children: [
      { label: 'Records', path: '/documents/records' },
      { label: 'Policies', path: '/documents/policies' },
    ],
  },
  {
    label: 'Offboarding', icon: LogOut, roles: ALL_HR, module: 'offboarding',
    children: [
      { label: 'Cases', path: '/offboarding/cases' },
    ],
  },
  {
    label: 'Engagement', icon: Award, roles: ALL_HR, module: 'engagement',
    children: [
      { label: 'Recognition', path: '/engagement/nominations' },
      { label: 'Surveys', path: '/engagement/surveys' },
    ],
  },
  {
    label: 'HSE', icon: AlertTriangle, roles: HSE_ROLES, module: 'hse',
    children: [
      { label: 'Incidents', path: '/hse/incidents' },
      { label: 'Wellbeing', path: '/hse/wellbeing' },
    ],
  },
  {
    label: 'Claims', icon: Receipt, roles: [...ALL_HR, 'MANAGER', 'EMPLOYEE'], module: 'claims',
    children: [
      { label: 'Claim Requests', path: '/claims/requests' },
    ],
  },
  {
    label: 'Skills', icon: Zap, roles: [...ALL_HR, 'MANAGER'], module: 'skills',
    children: [
      { label: 'Skill Inventory', path: '/skills/inventory', roles: ALL_HR },
      { label: 'Employee Skills', path: '/skills/employee-skills' },
    ],
  },
  { label: 'Users', path: '/users', icon: Users, roles: ADMIN },
  { label: 'Audit', path: '/audit', icon: Shield, roles: ADMIN },
  { label: 'Settings', path: '/settings', icon: Settings2, roles: ['SYSTEM_ADMIN'] },
]

/** A user with ANY of the required roles may access the item. */
function canAccess(requiredRoles: RoleCode[] | undefined, userRoles: RoleCode[]): boolean {
  return !requiredRoles || requiredRoles.some(r => userRoles.includes(r))
}

/** null enabledModules means ungated (flagship/local deployment) — everything passes. */
function canAccessModule(requiredModule: string | undefined, enabledModules: string[] | null): boolean {
  return !requiredModule || enabledModules === null || enabledModules.includes(requiredModule)
}

function filterNavItems(items: NavItem[], userRoles: RoleCode[], enabledModules: string[] | null): NavItem[] {
  return items
    .filter(item => canAccess(item.roles, userRoles) && canAccessModule(item.module, enabledModules))
    .map(item => {
      if (!item.children) return item
      const children = item.children.filter(c => canAccess(c.roles, userRoles))
      return { ...item, children }
    })
    .filter(item => !item.children || item.children.length > 0)
}

/** The sidebar only shrinks to icons on wide screens, so its labels hide there alone. */
function hideWhen(collapsed: boolean) {
  return collapsed && 'lg:hidden'
}

interface NavGroupProps {
  item: NavItem
  collapsed: boolean
  onExpand: () => void
  onNavigate: () => void
}

function NavGroup({ item, collapsed, onExpand, onNavigate }: NavGroupProps) {
  const location = useLocation()
  const isActive = item.children?.some(c => location.pathname.startsWith(c.path))
  const [open, setOpen] = useState(isActive ?? false)

  function toggle() {
    // As icons there is no room for the pages below, so make room first.
    if (collapsed && window.matchMedia('(min-width: 64rem)').matches) {
      onExpand()
      setOpen(true)
    } else {
      setOpen(o => !o)
    }
  }

  return (
    <div>
      <button
        onClick={toggle}
        aria-expanded={open}
        aria-label={item.label}
        title={collapsed ? item.label : undefined}
        className={cn(
          'w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors text-left',
          isActive ? 'text-white' : 'text-slate-400 hover:text-white hover:bg-slate-800',
          collapsed && 'lg:justify-center',
          collapsed && isActive && 'lg:bg-orange-600'
        )}
      >
        <item.icon size={18} className="shrink-0" />
        <span className={cn('flex-1', hideWhen(collapsed))}>{item.label}</span>
        <span className={cn(hideWhen(collapsed))}>{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</span>
      </button>
      {open && (
        <div className={cn('ml-7 mt-1 space-y-0.5', hideWhen(collapsed))}>
          {item.children!.map(child => (
            <NavLink
              key={child.path}
              to={child.path}
              onClick={onNavigate}
              className={({ isActive }) => cn(
                'block px-3 py-2.5 lg:py-1.5 rounded-lg text-xs font-medium transition-colors',
                isActive ? 'bg-orange-600 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-800'
              )}
            >
              {child.label}
            </NavLink>
          ))}
        </div>
      )}
    </div>
  )
}

interface SidebarProps {
  collapsed: boolean
  onExpand: () => void
  drawerOpen: boolean
  onCloseDrawer: () => void
}

export function Sidebar({ collapsed, onExpand, drawerOpen, onCloseDrawer }: SidebarProps) {
  const { user } = useAuth()
  // user.roles is the full effective set; fall back to [primary role] if missing
  const userRoles = user?.roles?.length ? user.roles : (user?.role ? [user.role] : [])
  const navItems = filterNavItems(ALL_NAV_ITEMS, userRoles, user?.enabled_modules ?? null)

  return (
    <aside
      className={cn(
        'fixed inset-y-0 left-0 w-64 bg-gradient-to-b from-slate-900 via-orange-950 to-slate-900 flex flex-col z-40',
        'transition-[translate,width,visibility] duration-200 lg:visible lg:translate-x-0',
        drawerOpen ? 'visible translate-x-0' : 'invisible -translate-x-full',
        collapsed ? 'lg:w-16' : 'lg:w-60'
      )}
    >
      <div className="px-4 py-5 border-b border-slate-800">
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg bg-orange-600 flex items-center justify-center shrink-0">
            <Briefcase size={16} className="text-white" />
          </div>
          <div className={cn('flex-1', hideWhen(collapsed))}>
            <p className="text-sm font-bold text-white leading-none">{APP_NAME}</p>
            <p className="text-[10px] text-slate-400 mt-0.5">{APP_TAGLINE}</p>
          </div>
          <button
            onClick={onCloseDrawer}
            aria-label="Close menu"
            className="lg:hidden p-2 -mr-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
          >
            <X size={18} />
          </button>
        </div>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-3 space-y-0.5">
        {navItems.map(item =>
          item.children ? (
            <NavGroup key={item.label} item={item} collapsed={collapsed} onExpand={onExpand} onNavigate={onCloseDrawer} />
          ) : (
            <NavLink
              key={item.path}
              to={item.path!}
              end
              onClick={onCloseDrawer}
              aria-label={item.label}
              title={collapsed ? item.label : undefined}
              className={({ isActive }) => cn(
                'flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors',
                isActive ? 'bg-orange-600 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-800',
                collapsed && 'lg:justify-center'
              )}
            >
              <item.icon size={18} className="shrink-0" />
              <span className={cn(hideWhen(collapsed))}>{item.label}</span>
            </NavLink>
          )
        )}
      </nav>

      <div className={cn('px-3 py-3 border-t border-slate-800', hideWhen(collapsed))}>
        <p className="text-[10px] text-slate-500 text-center">{ORG_NAME} © {CURRENT_YEAR}</p>
      </div>
    </aside>
  )
}
