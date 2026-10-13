import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function fmtTime(iso?: string | null, withDate = true): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  const t = `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
  if (!withDate) return `${t}Z`;
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  return `${p(d.getUTCDate())} ${months[d.getUTCMonth()]} ${t}Z`;
}

export function ago(iso?: string | null, now: number = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (s < 90) return `${Math.round(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${(s / 3600).toFixed(1)} h ago`;
  return `${(s / 86400).toFixed(1)} d ago`;
}

export function fmtSeconds(s?: number | null): string {
  if (s === null || s === undefined) return "—";
  if (s < 90) return `${Math.round(s)} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

export function titleCase(s: string): string {
  return s.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export function toLocalInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

export const CATEGORY_COLORS: Record<string, string> = {
  flooding: "#38bdf8",
  fire_smoke: "#f97316",
  thermal_anomaly: "#f43f5e",
  blocked_access: "#eab308",
  infrastructure_damage: "#f5b544",
  construction_change: "#a3a3a3",
  vegetation_terrain: "#4ade80",
  environmental_reading: "#2dd4bf",
  sensor_anomaly: "#e879f9",
  routine_inspection: "#94a3b8",
  other: "#cbd5e1",
};

export const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "info" | "muted" | "accent"> = {
  New: "accent",
  "Under Review": "info",
  Verified: "ok",
  Conflicting: "bad",
  Dismissed: "muted",
  Archived: "muted",
  online: "ok",
  delayed: "warn",
  stale: "bad",
  offline: "bad",
  unavailable: "muted",
  static: "info",
  on_demand: "info",
  open: "warn",
  acknowledged: "info",
  escalated: "bad",
  dismissed: "muted",
  resolved: "ok",
  pending_review: "warn",
  accepted: "ok",
  rejected: "muted",
  needs_more_evidence: "info",
  Draft: "muted",
  "Awaiting Review": "warn",
  Approved: "ok",
  "Simulated In Progress": "accent",
  Completed: "info",
  "Report Generated": "ok",
  Cancelled: "muted",
  draft: "warn",
  final: "ok",
  low: "ok",
  moderate: "info",
  elevated: "warn",
  high: "bad",
};
