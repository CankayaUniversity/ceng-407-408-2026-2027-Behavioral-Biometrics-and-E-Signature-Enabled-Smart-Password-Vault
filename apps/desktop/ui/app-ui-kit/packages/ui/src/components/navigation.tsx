import type { ReactNode } from "react"
import { cn } from "cn"

export type NavigationItem = {
  id: string
  label: string
  icon?: ReactNode
  disabled?: boolean
  /** Shown as a tooltip, e.g. why an item is unavailable. */
  hint?: string
}

export type NavigationProps = {
  items: readonly NavigationItem[]
  activeId: string
  onNavigate: (id: string) => void
  ariaLabel?: string
  className?: string
}

/** Presentation-only navigation; authorization remains in the application/services. */
export function Navigation({
  items,
  activeId,
  onNavigate,
  ariaLabel = "Main navigation",
  className,
}: NavigationProps) {
  return (
    <nav aria-label={ariaLabel} className={cn("flex w-60 flex-col gap-1 rounded-lg border bg-card p-2", className)}>
      {items.map(({ id, label, icon, disabled, hint }) => (
        <button
          key={id}
          type="button"
          disabled={disabled}
          title={hint}
          aria-current={id === activeId ? "page" : undefined}
          onClick={() => onNavigate(id)}
          className={cn(
            "relative flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition-colors",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            "disabled:cursor-not-allowed disabled:opacity-40",
            id === activeId
              ? "bg-primary/15 text-primary before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full before:bg-primary"
              : "text-muted-foreground hover:bg-muted hover:text-foreground",
          )}
        >
          {icon}
          <span>{label}</span>
        </button>
      ))}
    </nav>
  )
}
