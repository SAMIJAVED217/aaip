"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { AlertTriangle, Inbox, Loader2, X } from "lucide-react";
import Link from "next/link";
import { forwardRef } from "react";
import { cn, STATUS_TONE, titleCase } from "@/lib/format";

// ------------------------------------------------------------------ buttons

type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "outline";
  size?: "sm" | "md";
  loading?: boolean;
};

export const Button = forwardRef<HTMLButtonElement, BtnProps>(function Button(
  { variant = "secondary", size = "md", loading, className, children, disabled, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        variant === "primary" && "bg-accent text-[#04202a] hover:bg-[#67e8f9]",
        variant === "secondary" && "bg-panel-3 text-ink hover:bg-line-2 border border-line-2",
        variant === "outline" && "border border-line-2 text-ink hover:bg-panel-3",
        variant === "ghost" && "text-muted hover:text-ink hover:bg-panel-3",
        variant === "danger" && "bg-bad/90 text-white hover:bg-bad",
        className,
      )}
      {...rest}
    >
      {loading && <Loader2 className="size-3.5 animate-spin" />}
      {children}
    </button>
  );
});

export function LinkButton({ href, children, variant = "secondary", size = "md", className }: {
  href: string; children: React.ReactNode; variant?: BtnProps["variant"]; size?: "sm" | "md"; className?: string;
}) {
  return (
    <Link
      href={href}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
        variant === "primary" && "bg-accent text-[#04202a] hover:bg-[#67e8f9]",
        variant === "secondary" && "bg-panel-3 text-ink hover:bg-line-2 border border-line-2",
        variant === "outline" && "border border-line-2 text-ink hover:bg-panel-3",
        variant === "ghost" && "text-muted hover:text-ink hover:bg-panel-3",
        className,
      )}
    >
      {children}
    </Link>
  );
}

// ------------------------------------------------------------------ layout

export function PageHeader({ title, subtitle, actions, eyebrow }: {
  title: string; subtitle?: React.ReactNode; actions?: React.ReactNode; eyebrow?: string;
}) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {eyebrow && <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-accent">{eyebrow}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-0.5 max-w-3xl text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, actions, children, className, bodyClassName, subtitle }: {
  title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string;
  bodyClassName?: string; subtitle?: React.ReactNode;
}) {
  return (
    <section className={cn("overflow-hidden rounded-xl border border-line bg-panel shadow-[0_1px_0_rgb(255_255_255/0.03)_inset,0_8px_24px_-16px_rgb(0_0_0/0.7)]", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 className="truncate text-sm font-semibold text-ink">{title}</h2>
            {subtitle && <div className="text-[11px] text-muted">{subtitle}</div>}
          </div>
          {actions && <div className="flex shrink-0 items-center gap-1.5">{actions}</div>}
        </header>
      )}
      <div className={cn("p-3.5", bodyClassName)}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone, icon, href }: {
  label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: "ok" | "warn" | "bad" | "accent";
  icon?: React.ReactNode; href?: string;
}) {
  const inner = (
    <div className="flex items-start gap-3 rounded-lg border border-line bg-panel px-3.5 py-3 transition-colors hover:border-line-2">
      {icon && (
        <div className={cn("mt-0.5 rounded-md p-1.5", tone === "bad" ? "bg-bad/15 text-bad" : tone === "warn"
          ? "bg-warn/15 text-warn" : tone === "ok" ? "bg-ok/15 text-ok" : "bg-accent/15 text-accent")}>{icon}</div>
      )}
      <div className="min-w-0">
        <div className="text-[11px] font-medium uppercase tracking-wide text-muted">{label}</div>
        <div className="text-2xl font-semibold leading-tight text-ink tabular-nums">{value}</div>
        {hint && <div className="truncate text-[11px] text-muted">{hint}</div>}
      </div>
    </div>
  );
  return href ? <Link href={href}>{inner}</Link> : inner;
}

export function KV({ items, className }: { items: [React.ReactNode, React.ReactNode][]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[minmax(110px,auto)_1fr] gap-x-3 gap-y-1.5 text-[13px]", className)}>
      {items.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

// ------------------------------------------------------------------ badges

const TONES = {
  ok: "bg-ok/12 text-ok border-ok/30",
  warn: "bg-warn/12 text-warn border-warn/30",
  bad: "bg-bad/12 text-bad border-bad/35",
  info: "bg-[#60a5fa]/12 text-[#93c5fd] border-[#60a5fa]/30",
  muted: "bg-faint/15 text-muted border-faint/30",
  accent: "bg-accent/12 text-accent border-accent/30",
  model: "bg-model/12 text-model border-model/35",
  sim: "bg-sim/12 text-sim border-sim/35",
} as const;

export type Tone = keyof typeof TONES;

export function Badge({ tone = "muted", children, className, title }: {
  tone?: Tone; children: React.ReactNode; className?: string; title?: string;
}) {
  return (
    <span title={title} className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-px text-[10.5px] font-semibold uppercase tracking-wide", TONES[tone], className)}>
      {children}
    </span>
  );
}

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "muted"} className={className}>{titleCase(status)}</Badge>;
}

export function SimBadge({ className }: { className?: string }) {
  return <Badge tone="sim" className={className} title="Synthetic demonstration data — not real-world telemetry">Simulated</Badge>;
}

export function InfoClassBadge({ value }: { value: string }) {
  if (value === "observed_fact") return <Badge tone="ok" title="Direct sensor or visual record">Observed</Badge>;
  if (value === "model_interpretation") return <Badge tone="model" title="Generated by an algorithm or model — a hypothesis">Model interp.</Badge>;
  return <Badge tone="warn" title="Human or third-party report not yet verified">Unverified</Badge>;
}

export function TemporalBadge({ value }: { value: string }) {
  const tone: Tone = value === "live" ? "ok" : value === "delayed" ? "warn" : "muted";
  const title = value === "live" ? "Ingested promptly and recent" : value === "delayed"
    ? "Arrived late relative to when it was observed" : "Older than the historical threshold";
  return <Badge tone={tone} title={title}>{value}</Badge>;
}

export function HealthBadge({ status, reason }: { status: string; reason?: string }) {
  return <Badge tone={STATUS_TONE[status] ?? "muted"} title={reason}>{titleCase(status)}</Badge>;
}

export function SeverityBadge({ severity }: { severity: string }) {
  return <Badge tone={severity === "critical" ? "bad" : severity === "warning" ? "warn" : "info"}>{severity}</Badge>;
}

export function Id({ children, href }: { children: React.ReactNode; href?: string }) {
  const el = <span className="mono text-[11.5px] text-accent">{children}</span>;
  return href ? <Link href={href} className="hover:underline">{el}</Link> : el;
}

// ------------------------------------------------------------------ forms

export function Field({ label, error, hint, children, required, htmlFor, group }: {
  label: string; error?: string; hint?: React.ReactNode; children: React.ReactNode; required?: boolean; htmlFor?: string;
  /** use for a set of several controls (checkbox lists) — renders a fieldset/legend instead of a label */
  group?: boolean;
}) {
  const text = <>{label} {required && <span className="text-bad">*</span>}</>;
  const note = error ? <p role="alert" className="text-[11.5px] text-bad">{error}</p>
    : hint ? <p className="text-[11.5px] text-faint">{hint}</p> : null;
  if (group) {
    return (
      <fieldset className="space-y-1">
        <legend className="mb-1 block text-[12px] font-medium text-muted">{text}</legend>
        {children}
        {note}
      </fieldset>
    );
  }
  // The control is nested inside the <label>, so it is labelled even without an explicit id.
  return (
    <div className="space-y-1">
      <label htmlFor={htmlFor} className="block space-y-1">
        <span className="block text-[12px] font-medium text-muted">{text}</span>
        {children}
      </label>
      {note}
    </div>
  );
}

const inputCls = "w-full rounded-md border border-line-2 bg-panel-2 px-2.5 text-sm text-ink placeholder:text-faint focus:border-accent focus:outline-none disabled:opacity-60";

export const Input = forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(function Input(
  { className, ...rest }, ref) {
  return <input ref={ref} className={cn(inputCls, "h-9", className)} {...rest} />;
});

export const Textarea = forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  function Textarea({ className, ...rest }, ref) {
    return <textarea ref={ref} className={cn(inputCls, "min-h-20 py-2", className)} {...rest} />;
  });

export const Select = forwardRef<HTMLSelectElement, React.SelectHTMLAttributes<HTMLSelectElement>>(function Select(
  { className, children, ...rest }, ref) {
  return <select ref={ref} className={cn(inputCls, "h-9 pr-7", className)} {...rest}>{children}</select>;
});

// ------------------------------------------------------------------ feedback states

export function Loading({ label = "Loading…", className }: { label?: string; className?: string }) {
  return (
    <div className={cn("flex items-center gap-2 p-4 text-sm text-muted", className)} role="status">
      <Loader2 className="size-4 animate-spin text-accent" /> {label}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-md bg-panel-3", className)} />;
}

export function EmptyState({ title, hint, action }: { title: string; hint?: string; action?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-1.5 rounded-md border border-dashed border-line-2 px-4 py-8 text-center">
      <Inbox className="size-6 text-faint" />
      <div className="text-sm font-medium text-ink">{title}</div>
      {hint && <div className="max-w-sm text-xs text-muted">{hint}</div>}
      {action}
    </div>
  );
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  const msg = error instanceof Error ? error.message : "Could not load data";
  return (
    <div role="alert" className="flex items-start gap-2.5 rounded-md border border-bad/40 bg-bad/10 p-3 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-bad" />
      <div className="flex-1">
        <div className="font-medium text-ink">Something went wrong</div>
        <div className="text-muted">{msg}</div>
      </div>
      {retry && <Button size="sm" onClick={retry}>Retry</Button>}
    </div>
  );
}

export function Notice({ tone = "warn", children, className }: { tone?: Tone; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex items-start gap-2 rounded-md border px-3 py-2 text-[12.5px] leading-snug", TONES[tone], "normal-case tracking-normal font-normal", className)}>
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0" />
      <div className="text-ink/90">{children}</div>
    </div>
  );
}

// ------------------------------------------------------------------ overlays

export function Modal({ open, onOpenChange, title, description, children, footer, wide }: {
  open: boolean; onOpenChange: (o: boolean) => void; title: string; description?: string; children: React.ReactNode;
  footer?: React.ReactNode; wide?: boolean;
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-[1000] bg-black/60 backdrop-blur-[2px]" />
        <DialogPrimitive.Content className={cn(
          "fixed left-1/2 top-1/2 z-[1001] max-h-[88vh] w-[calc(100vw-32px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-lg border border-line-2 bg-panel shadow-2xl",
          wide ? "max-w-3xl" : "max-w-lg")}>
          <div className="flex items-start justify-between border-b border-line px-4 py-3">
            <div>
              <DialogPrimitive.Title className="text-sm font-semibold text-ink">{title}</DialogPrimitive.Title>
              {description && <DialogPrimitive.Description className="mt-0.5 text-xs text-muted">{description}</DialogPrimitive.Description>}
            </div>
            <DialogPrimitive.Close className="rounded p-1 text-muted hover:bg-panel-3 hover:text-ink" aria-label="Close">
              <X className="size-4" />
            </DialogPrimitive.Close>
          </div>
          <div className="p-4">{children}</div>
          {footer && <div className="flex justify-end gap-2 border-t border-line px-4 py-3">{footer}</div>}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

export const Tabs = TabsPrimitive.Root;
export function TabsList({ children, className }: { children: React.ReactNode; className?: string }) {
  return <TabsPrimitive.List className={cn("mb-3 flex gap-1 border-b border-line", className)}>{children}</TabsPrimitive.List>;
}
export function TabsTrigger({ value, children }: { value: string; children: React.ReactNode }) {
  return (
    <TabsPrimitive.Trigger value={value}
      className="-mb-px border-b-2 border-transparent px-3 py-2 text-[13px] font-medium text-muted hover:text-ink data-[state=active]:border-accent data-[state=active]:text-ink">
      {children}
    </TabsPrimitive.Trigger>
  );
}
export const TabsContent = TabsPrimitive.Content;

export function Tip({ content, children }: { content: React.ReactNode; children: React.ReactNode }) {
  return (
    <TooltipPrimitive.Provider delayDuration={200}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content sideOffset={6} className="z-[1100] max-w-xs rounded-md border border-line-2 bg-panel-2 px-2.5 py-1.5 text-xs text-ink shadow-lg">
            {content}
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  );
}

// ------------------------------------------------------------------ tables

export function Table({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("overflow-x-auto", className)}>
      <table className="w-full border-collapse text-[13px]">{children}</table>
    </div>
  );
}
export function Th({ children, className }: { children?: React.ReactNode; className?: string }) {
  return <th className={cn("border-b border-line px-2.5 py-2 text-left text-[11px] font-semibold uppercase tracking-wide text-muted", className)}>{children}</th>;
}
export function Td({ children, className, ...rest }: React.TdHTMLAttributes<HTMLTableCellElement>) {
  return <td className={cn("border-b border-line/70 px-2.5 py-2 align-top", className)} {...rest}>{children}</td>;
}

export function Meter({ value, max = 100, tone = "accent", className }: { value: number; max?: number; tone?: Tone; className?: string }) {
  const pct = Math.max(0, Math.min(100, (value / max) * 100));
  const bg = tone === "bad" ? "bg-bad" : tone === "warn" ? "bg-warn" : tone === "ok" ? "bg-ok" : "bg-accent";
  return (
    <div className={cn("h-1.5 w-full overflow-hidden rounded-full bg-panel-3", className)}>
      <div className={cn("h-full rounded-full", bg)} style={{ width: `${pct}%` }} />
    </div>
  );
}
