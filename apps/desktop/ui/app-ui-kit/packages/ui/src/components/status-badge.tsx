import type { ReactNode } from "react"
import { cn } from "cn"
import { Badge } from "./badge"

export type StatusTone = "success" | "warning" | "danger" | "info" | "neutral"

const dot: Record<StatusTone, string> = {
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
  info: "bg-cyber",
  neutral: "bg-muted-foreground",
}

/** A coloured status pill with a leading dot. Colour is never the only signal: the label stays visible. */
export function StatusBadge({
  tone = "neutral",
  children,
  pulse = false,
  className,
}: {
  tone?: StatusTone
  children: ReactNode
  pulse?: boolean
  className?: string
}) {
  return (
    <Badge
      variant={tone === "neutral" ? "outline" : tone}
      className={cn("h-6 gap-1.5 px-2.5", className)}
    >
      <span
        aria-hidden="true"
        className={cn(
          "size-1.5 rounded-full",
          dot[tone],
          pulse && "animate-pulse"
        )}
      />
      {children}
    </Badge>
  )
}
