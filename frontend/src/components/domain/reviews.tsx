"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Field, Modal, Notice, Select, Textarea } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { titleCase } from "@/lib/format";
import type { Observation } from "@/lib/types";

export function ReviewDialog({ kind, id, decision, onClose, conflicting }: { kind: "events" | "observations"; id: string; decision: string; onClose: () => void; conflicting?: boolean }) {
  const qc = useQueryClient();
  const [reason, setReason] = useState("");
  const needs = ["verify", "dismiss", "archive", "annotate"].includes(decision);
  const m = useMutation({
    mutationFn: () => api.post(`/${kind}/${id}/review`, { decision, reason }),
    onSuccess: () => { toast.success(`${id}: ${titleCase(decision)} recorded`); qc.invalidateQueries(); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title={`${titleCase(decision)} ${id}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={needs && reason.trim().length < 5} loading={m.isPending} onClick={() => m.mutate()}>Record</Button></>}>
      <div className="space-y-3">
        {conflicting && decision === "verify" && <Notice tone="warn">This event has contradicting evidence. Verifying records your judgement — cite the independent evidence you relied on.</Notice>}
        <Field label={needs ? "Reason (required, ≥5 characters)" : "Reason (optional)"}><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <p className="text-[11.5px] text-muted">Recorded as an analyst review and in the audit log.</p>
      </div>
    </Modal>
  );
}

export function DuplicateDialog({ o, onClose }: { o: Observation; onClose: () => void }) {
  const qc = useQueryClient();
  const [action, setAction] = useState<"confirm_duplicate" | "not_duplicate">("confirm_duplicate");
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () => api.post(`/observations/${o.id}/duplicate-resolution`, { action, reason }),
    onSuccess: () => { toast.success("Duplicate review recorded"); qc.invalidateQueries(); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(x) => !x && onClose()} title={`Review possible duplicate ${o.id}`} description={`Flagged against ${o.duplicate_of_id}`}
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" disabled={reason.trim().length < 5} loading={m.isPending} onClick={() => m.mutate()}>Record decision</Button></>}>
      <div className="space-y-3">
        <Select value={action} onChange={(e) => setAction(e.target.value as typeof action)}>
          <option value="confirm_duplicate">Confirm duplicate — dismiss this copy (record kept)</option>
          <option value="not_duplicate">Not a duplicate — independent corroboration; clear flag</option>
        </Select>
        <Field label="Reason (required)"><Textarea value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
      </div>
    </Modal>
  );
}
