"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Send, ShieldCheck, User } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Input, Modal, Notice } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { cn } from "@/lib/format";

type Citation = { type: string; id: string; label: string };
type Action = { id: string; label: string; method: string; endpoint: string; body: Record<string, unknown>; confirmation_text: string };
type Answer = {
  intent: string; answer: string; citations: Citation[]; assumptions: string[]; uncertainty: string[];
  insufficient_evidence: boolean; proposed_actions: Action[]; provider: string; notes: string[]; generated_at: string;
};
type Msg = { role: "user"; text: string } | { role: "assistant"; data: Answer } | { role: "error"; text: string };

const SUGGESTIONS = [
  "Summarize the observations from this inspection.",
  "Which sections of the facility have not been observed?",
  "Compare these route options.",
  "What assumptions were used in the battery estimate?",
  "Which weather inputs are missing?",
  "Prepare a preflight safety checklist.",
  "Summarize unresolved reports for the selected area.",
  "Generate a post-mission report.",
];

const LINK: Record<string, (id: string) => string> = {
  observation: (id) => `/observations/${id}`, event: (id) => `/events/${id}`, mission: (id) => `/missions/${id}`,
  report: (id) => `/reports/${id}`, data_source: (id) => `/fleet?source=${id}`, forecast: () => `/insights?tab=forecasts`,
  area: () => `/operational-picture`, aircraft: () => `/fleet`, route: () => "#routes",
};

export function AssistantPanel({ missionId, areaId, className, height = 520 }: {
  missionId?: string; areaId?: string; className?: string; height?: number;
}) {
  const qc = useQueryClient();
  const router = useRouter();
  const status = useQuery({ queryKey: ["assistant-status"], queryFn: () => api.get<{ llm_active: boolean; rules_engine: string; explanation: string }>("/assistant/status") });
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Action | null>(null);
  const [running, setRunning] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => end.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }), [msgs]);

  const ask = async (message: string) => {
    if (!message.trim()) return;
    setMsgs((m) => [...m, { role: "user", text: message }]);
    setText("");
    setBusy(true);
    try {
      const data = await api.post<Answer>("/assistant/query", { message, mission_id: missionId, area_id: areaId });
      setMsgs((m) => [...m, { role: "assistant", data }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "error", text: errorMessage(e) }]);
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (!pending) return;
    setRunning(true);
    try {
      const res = await api.post<{ id?: string }>(pending.endpoint.replace(/^\/api/, ""), pending.body);
      toast.success(`${pending.label}: done`);
      qc.invalidateQueries();
      if (pending.id === "generate_report" && res?.id) router.push(`/reports/${res.id}`);
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setRunning(false);
      setPending(null);
    }
  };

  return (
    <div className={cn("flex flex-col rounded-lg border border-line bg-panel", className)} style={{ height }} data-testid="assistant">
      <div className="flex items-center justify-between gap-2 border-b border-line px-3.5 py-2.5">
        <div className="flex items-center gap-2 text-[13px] font-semibold"><Bot className="size-4 text-accent" /> Mission-support assistant</div>
        <div className="flex items-center gap-1.5">
          <Badge tone="ok" title={status.data?.explanation}><ShieldCheck className="size-3" /> evidence-linked</Badge>
          <Badge tone={status.data?.llm_active ? "model" : "muted"} title={status.data?.explanation}>
            {status.data?.llm_active ? "LLM + rules" : "rules engine (no external AI)"}
          </Badge>
        </div>
      </div>
      <div className="flex-1 space-y-3 overflow-y-auto p-3.5">
        {msgs.length === 0 && (
          <div className="space-y-2">
            <p className="text-[12.5px] text-muted">
              Answers come only from this organisation&apos;s records and cite their IDs. The assistant cannot control aircraft or change
              records — it can propose actions you confirm.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => ask(s)} className="rounded-full border border-line-2 px-2.5 py-1 text-[11.5px] text-muted hover:border-accent hover:text-ink">{s}</button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => m.role === "user" ? (
          <div key={i} className="flex justify-end gap-2"><div className="max-w-[85%] rounded-lg bg-accent/15 px-3 py-2 text-[13px]">{m.text}</div><User className="mt-1 size-4 text-muted" /></div>
        ) : m.role === "error" ? (
          <Notice key={i} tone="bad">{m.text}</Notice>
        ) : (
          <div key={i} className="flex gap-2">
            <Bot className="mt-1 size-4 shrink-0 text-accent" />
            <div className="min-w-0 flex-1 space-y-2 rounded-lg border border-line bg-panel-2 px-3 py-2.5 text-[13px]">
              {m.data.insufficient_evidence && <Badge tone="warn">insufficient evidence</Badge>}
              <div className="whitespace-pre-wrap leading-relaxed">{m.data.answer}</div>
              {m.data.citations.length > 0 && (
                <div className="flex flex-wrap gap-1 border-t border-line pt-2">
                  <span className="text-[11px] text-faint">Sources:</span>
                  {m.data.citations.map((c) => (
                    <Link key={c.id} href={(LINK[c.type] ?? (() => "#"))(c.id)} title={c.label}
                      className="mono rounded border border-line-2 px-1.5 text-[11px] text-accent hover:border-accent">{c.id}</Link>
                  ))}
                </div>
              )}
              {m.data.assumptions.length > 0 && (
                <details className="text-[12px] text-muted"><summary className="cursor-pointer">Assumptions ({m.data.assumptions.length})</summary>
                  <ul className="ml-4 mt-1 list-disc space-y-0.5">{m.data.assumptions.map((a, j) => <li key={j}>{a}</li>)}</ul></details>
              )}
              {m.data.uncertainty.length > 0 && (
                <div className="rounded border border-warn/30 bg-warn/5 px-2 py-1.5 text-[12px] text-muted">
                  <span className="font-semibold text-warn">Uncertainty: </span>{m.data.uncertainty.join(" ")}
                </div>
              )}
              {m.data.notes.map((n, j) => <div key={j} className="text-[11.5px] italic text-faint">{n}</div>)}
              {m.data.proposed_actions.length > 0 && (
                <div className="flex flex-wrap gap-1.5 border-t border-line pt-2">
                  {m.data.proposed_actions.map((a) => (
                    <Button key={a.id} size="sm" variant="outline" onClick={() => setPending(a)}>{a.label}…</Button>
                  ))}
                </div>
              )}
              <div className="text-[10.5px] text-faint">{m.data.provider} · intent: {m.data.intent}</div>
            </div>
          </div>
        ))}
        {busy && <div className="text-[12px] text-muted">Retrieving records…</div>}
        <div ref={end} />
      </div>
      <form className="flex gap-2 border-t border-line p-2.5" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <Input aria-label="Ask the assistant" value={text} onChange={(e) => setText(e.target.value)} placeholder="Ask about missions, coverage, evidence…" />
        <Button type="submit" variant="primary" loading={busy} disabled={!text.trim()}><Send className="size-3.5" /></Button>
      </form>
      <Modal open={!!pending} onOpenChange={(o) => !o && setPending(null)} title="Confirm action" description="The assistant never changes records on its own."
        footer={<><Button variant="ghost" onClick={() => setPending(null)}>Cancel</Button><Button variant="primary" loading={running} onClick={confirm}>Confirm</Button></>}>
        <p className="text-sm">{pending?.confirmation_text}</p>
        <p className="mt-2 text-[12px] text-muted">Runs <span className="mono">{pending?.method} {pending?.endpoint}</span> with your permissions and is recorded in the audit log.</p>
      </Modal>
    </div>
  );
}
