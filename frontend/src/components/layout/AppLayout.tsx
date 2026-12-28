import { useEffect, useState, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { Sidebar } from './Sidebar'
import { Header } from './Header'

interface AppLayoutProps {
  title: string
  children: ReactNode
}

// Every page mounts its own layout, so the choice has to be kept outside it.
const COLLAPSED_KEY = 'sidebar-collapsed'

export function AppLayout({ title, children }: AppLayoutProps) {
  // Wide screens: the sidebar shrinks to icons. Narrow ones: it slides over the page.
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(COLLAPSED_KEY) === '1')
  const [drawerOpen, setDrawerOpen] = useState(false)

  function collapse(value: boolean) {
    localStorage.setItem(COLLAPSED_KEY, value ? '1' : '0')
    setCollapsed(value)
  }

  useEffect(() => {
    if (!drawerOpen) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setDrawerOpen(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawerOpen])

  return (
    <div className="flex h-dvh bg-gray-50">
      <Sidebar
        collapsed={collapsed}
        onExpand={() => collapse(false)}
        drawerOpen={drawerOpen}
        onCloseDrawer={() => setDrawerOpen(false)}
      />
      {drawerOpen && (
        <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" aria-hidden="true" onClick={() => setDrawerOpen(false)} />
      )}
      <div className={cn('flex-1 flex flex-col min-w-0 transition-[margin] duration-200', collapsed ? 'lg:ml-16' : 'lg:ml-60')}>
        <Header
          title={title}
          collapsed={collapsed}
          onToggleCollapsed={() => collapse(!collapsed)}
          onOpenDrawer={() => setDrawerOpen(true)}
        />
        <main className="flex-1 overflow-y-auto p-4 sm:p-6">
          {children}
        </main>
      </div>
    </div>
  )
}
