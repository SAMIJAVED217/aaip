"use client";

import { useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  Bell,
  Building2,
  Cpu,
  FileText,
  Gauge,
  Images,
  LogOut,
  Map as MapIcon,
  MessageSquarePlus,
  Plane,
  Bot, Route,
  ScrollText,
  Settings,
  Sparkles,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, ErrorState, Field, Loading, Modal, Select, SimBadge, Textarea } from "@/components/ui";
import { api, ApiError, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/format";
import type { Alert, Page } from "@/lib/types";

const NAV = [
  { href: "/", label: "Overview", icon: Gauge },
  { href: "/operational-picture", label: "Operational Picture", icon: MapIcon },
  { href: "/fleet", label: "Drone & Sensor Fleet", icon: Plane },
  { href: "/missions", label: "Mission Planning", icon: Route },
  { href: "/solver-lab", label: "3D MAPF Solver", icon: Bot, perm: "mission:edit" },
  { href: "/data-center", label: "Aerial Data Center", icon: Images },
  { href: "/analysis", label: "AI Analysis", icon: Sparkles },
  { href: "/insights", label: "Predictive Insights", icon: BarChart3 },
  { href: "/reports", label: "Intelligence Reports", icon: FileText },
  { href: "/events", label: "Alerts & Events", icon: Bell, badge: true },
  { href: "/organization", label: "Organization & Users", icon: Building2 },
  { href: "/audit", label: "Audit Log", icon: ScrollText, perm: "audit:view" },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { me, loading, error, can, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [now, setNow] = useState<Date | null>(null);
  const [feedbackOpen, setFeedbackOpen] = useState(false);

  const alerts = useQuery({
    queryKey: ["alerts-open-count"],
    queryFn: () => api.get<Page<Alert>>("/alerts", { status: ["open", "escalated"], limit: 1 }),
    refetchInterval: 20_000,
    enabled: !!me,
  });

  useEffect(() => {
    setNow(new Date());
    const t = setInterval(() => setNow(new Date()), 30_000);
    return () => clearInterval(t);
  }, []);

  const unauthenticated = !loading && !me && (!error || (error instanceof ApiError && error.status === 401));
  useEffect(() => {
    if (unauthenticated) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [unauthenticated, router, pathname]);

  if (!loading && !me && error && !unauthenticated)
    return <div className="mx-auto mt-24 max-w-lg"><ErrorState error={error} retry={() => location.reload()} /></div>;
  if (loading || !me) return <div className="grid min-h-screen place-items-center"><Loading label="Checking session…" /></div>;

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-[232px] shrink-0 flex-col border-r border-line bg-[#071426] lg:flex">
        <Link href="/" className="flex items-center gap-2.5 px-4 py-4">
          <svg viewBox="0 0 64 64" className="size-8" aria-hidden><path d="M32 9 54 51H10Z" fill="none" stroke="#22d3ee" strokeWidth="5" strokeLinejoin="round" /><path d="M32 25 42 45H22Z" fill="#2dd4bf" /></svg>
          <div className="leading-tight">
            <div className="text-[15px] font-semibold text-ink">{me.app.short_name}</div>
            <div className="text-[10.5px] uppercase tracking-[0.12em] text-muted">Aerial Intelligence</div>
          </div>
        </Link>
        <nav className="flex-1 space-y-0.5 overflow-y-auto px-2 py-1" aria-label="Main">
          {NAV.filter((n) => !n.perm || can(n.perm)).map((n) => {
            const active = n.href === "/" ? pathname === "/" : pathname.startsWith(n.href);
            const Icon = n.icon;
            return (
              <Link key={n.href} href={n.href}
                className={cn("flex items-center gap-2.5 rounded-md px-2.5 py-2 text-[13px] font-medium transition-colors",
                  active ? "bg-accent/12 text-accent shadow-[inset_2px_0_0_var(--color-accent)]" : "text-muted hover:bg-panel-3 hover:text-ink")}>
                <Icon className="size-4 shrink-0" />
                <span className="flex-1 truncate">{n.label}</span>
                {n.badge && !!alerts.data?.total && (
                  <span className="rounded-full bg-bad/90 px-1.5 text-[10px] font-bold text-white">{alerts.data.total}</span>
                )}
              </Link>
            );
          })}
        </nav>
        <div className="m-2 rounded-md border border-line bg-panel p-2.5 text-[11px] leading-snug text-muted">
          <div className="mb-1 flex items-center gap-1.5"><Cpu className="size-3.5 text-sim" /><span className="font-semibold text-ink">Prototype {me.app.version}</span></div>
          Demo data, imagery and scenarios are fictional and simulated. No aircraft is controlled by this software.
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-[500] flex h-12 items-center gap-3 border-b border-line bg-bg/90 px-4 backdrop-blur">
          <div className="flex min-w-0 items-center gap-2 text-[12.5px]">
            <Building2 className="size-3.5 text-muted" />
            <span className="truncate text-ink">{me.organization.name}</span>
            {me.organization.is_demo && <SimBadge />}
            <Badge tone="muted" className="hidden sm:inline-flex">{me.app.environment}</Badge>
          </div>
          <nav className="flex gap-1 overflow-x-auto lg:hidden" aria-label="Mobile">
            {NAV.slice(0, 6).map((n) => <Link key={n.href} href={n.href} className="whitespace-nowrap rounded px-2 py-1 text-xs text-muted hover:text-ink">{n.label}</Link>)}
          </nav>
          <div className="ml-auto flex items-center gap-3">
            <span className="mono hidden text-[12px] text-muted md:inline" suppressHydrationWarning>
              {now ? `${now.toISOString().slice(0, 16).replace("T", " ")} UTC` : ""}
            </span>
            <Button variant="ghost" size="sm" onClick={() => setFeedbackOpen(true)} title="Send product feedback">
              <MessageSquarePlus className="size-3.5" /> Feedback
            </Button>
            <div className="hidden text-right leading-tight sm:block">
              <div className="text-[12.5px] text-ink">{me.user.full_name}</div>
              <div className="text-[10.5px] text-muted">{me.user.role}</div>
            </div>
            <Button variant="ghost" size="sm" onClick={logout} aria-label="Sign out"><LogOut className="size-3.5" /></Button>
          </div>
        </header>
        <main className="min-w-0 flex-1 p-4 lg:p-5">{children}</main>
      </div>
      <FeedbackDialog open={feedbackOpen} onOpenChange={setFeedbackOpen} page={pathname} />
    </div>
  );
}

function FeedbackDialog({ open, onOpenChange, page }: { open: boolean; onOpenChange: (o: boolean) => void; page: string }) {
  const [category, setCategory] = useState("usability");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      await api.post("/feedback", { page, category, message });
      toast.success("Thanks — feedback recorded for the product team");
      setMessage("");
      onOpenChange(false);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="Product feedback" description={`Page: ${page}`}
      footer={<><Button variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
        <Button variant="primary" loading={busy} disabled={message.trim().length < 5} onClick={submit}>Send</Button></>}>
      <div className="space-y-3">
        <Field label="Category">
          <Select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="usability">Usability</option><option value="feature_request">Feature request</option>
            <option value="data_quality">Data quality</option><option value="bug">Bug</option><option value="other">Other</option>
          </Select>
        </Field>
        <Field label="What should we know?" hint="Minimum 5 characters">
          <Textarea value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Describe the problem or idea…" />
        </Field>
      </div>
    </Modal>
  );
}
