// Standard header for top-level pages (Projects, Jobs, Souls, Setup, Options, Workflows).
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { cn } from '@/lib/utils'

export function PageHeader({ title, description, actions, className }: {
  title: ReactNode
  description?: ReactNode
  actions?: ReactNode
  className?: string
}) {
  return (
    <div className={cn('mb-6 flex flex-wrap items-start gap-3', className)}>
      <div className="min-w-0 flex-1">
        <h1 className="text-[22px] leading-tight font-semibold tracking-tight">{title}</h1>
        {description && <p className="mt-1 max-w-prose text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  )
}

/** Content frame for top-level pages (scrolling + max width + margins). */
export function PageBody({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="h-full overflow-auto">
      <div className={cn('mx-auto w-full p-4 md:p-6', wide ? 'max-w-6xl' : 'max-w-5xl')}>{children}</div>
    </div>
  )
}

/** Bar at the top of a project page: where you are, the page's own controls and its main action. */
export function PageBar({ crumbs = [], title, children, actions }: {
  crumbs?: { to: string; label: string }[]
  title: ReactNode
  children?: ReactNode
  actions?: ReactNode
}) {
  return (
    <header className="glass flex min-h-13 flex-wrap items-center gap-x-4 gap-y-2 border-b px-4 py-2 md:px-6">
      <div className="flex min-w-0 items-center gap-1.5 text-sm">
        {crumbs.map((c) => (
          <span key={c.to} className="hidden min-w-0 items-center gap-1.5 text-muted-foreground sm:flex">
            <Link to={c.to} className="truncate hover:text-foreground">{c.label}</Link><span aria-hidden>/</span>
          </span>
        ))}
        <h1 className="flex min-w-0 items-center gap-2 truncate text-[15px] font-semibold">{title}</h1>
      </div>
      {children}
      {actions && <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  )
}
