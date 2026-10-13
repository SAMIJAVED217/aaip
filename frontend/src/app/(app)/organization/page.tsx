"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, UserPlus } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorState, Field, Input, KV, Modal, Notice, PageHeader, Select, Skeleton, StatusBadge, Table, Td, Th } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { ago, fmtTime } from "@/lib/format";

type U = { id: string; email: string; full_name: string; role_id: string; role: string; is_active: boolean; last_login_at: string | null };
type Roles = { permissions: { code: string; description: string }[]; roles: { id: string; name: string; description: string; permissions: string[] }[] };

export default function OrganizationPage() {
  const { can, me } = useAuth();
  const qc = useQueryClient();
  const org = useQuery({ queryKey: ["org"], queryFn: () => api.get<{ id: string; name: string; slug: string; is_demo: boolean; user_count: number; created_at: string }>("/org") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api.get<Roles>("/org/roles") });
  const users = useQuery({ queryKey: ["users"], queryFn: () => api.get<U[]>("/org/users"), enabled: can("users:manage") });
  const feedback = useQuery({ queryKey: ["feedback"], queryFn: () => api.get<{ id: string; page: string; category: string; message: string; status: string; user: string; created_at: string }[]>("/feedback"), enabled: can("feedback:manage") });
  const [inviteOpen, setInviteOpen] = useState(false);
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api.patch(`/org/users/${id}`, body),
    onSuccess: () => { toast.success("User updated"); qc.invalidateQueries({ queryKey: ["users"] }); }, onError: (e) => toast.error(errorMessage(e)),
  });
  const fb = useMutation({
    mutationFn: ({ id, status }: { id: string; status: string }) => api.patch(`/feedback/${id}`, { status }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["feedback"] }), onError: (e) => toast.error(errorMessage(e)),
  });

  return (
    <div className="space-y-4">
      <PageHeader eyebrow="Tenancy & access" title="Organization & Users"
        subtitle="Each organisation's data is isolated server-side. Roles grant permissions; every protected API call checks them."
        actions={can("users:manage") && <Button variant="primary" onClick={() => setInviteOpen(true)}><UserPlus className="size-4" /> Add user</Button>} />
      <div className="grid gap-4 lg:grid-cols-[1fr_2fr]">
        <Card title="Organisation">
          {org.data ? <KV items={[["Name", org.data.name], ["ID", org.data.id], ["Slug", org.data.slug], ["Demo org", org.data.is_demo ? "yes — synthetic data" : "no"],
            ["Users", org.data.user_count], ["Created", fmtTime(org.data.created_at)], ["Your role", me?.user.role]]} /> : <Skeleton className="h-32" />}
        </Card>
        <Card title="Users" bodyClassName="p-0">
          {!can("users:manage") ? <div className="p-3"><Notice tone="info">User administration requires the Administrator role.</Notice></div>
            : users.error ? <ErrorState error={users.error} /> : !users.data ? <Skeleton className="m-3 h-40" /> : (
              <Table><thead><tr><Th>User</Th><Th>Role</Th><Th>Status</Th><Th>Last sign-in</Th><Th /></tr></thead>
                <tbody>{users.data.map((u) => (
                  <tr key={u.id}>
                    <Td><div className="font-medium">{u.full_name}</div><div className="text-[11.5px] text-muted">{u.email}</div></Td>
                    <Td><Select aria-label={`Role for ${u.email}`} value={u.role_id} disabled={u.id === me?.user.id} onChange={(e) => update.mutate({ id: u.id, body: { role_id: e.target.value } })} className="h-8 w-44 text-[12.5px]">
                      {roles.data?.roles.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Td>
                    <Td><StatusBadge status={u.is_active ? "online" : "unavailable"} /></Td>
                    <Td className="text-muted">{u.last_login_at ? ago(u.last_login_at) : "never"}</Td>
                    <Td>{u.id !== me?.user.id && <Button size="sm" variant="ghost" onClick={() => update.mutate({ id: u.id, body: { is_active: !u.is_active } })}>{u.is_active ? "Deactivate" : "Activate"}</Button>}</Td>
                  </tr>
                ))}</tbody></Table>
            )}
        </Card>
      </div>
      <Card title="Role-based access matrix" bodyClassName="p-0">
        {roles.data ? (
          <Table>
            <thead><tr><Th>Permission</Th>{roles.data.roles.map((r) => <Th key={r.id} className="text-center">{r.name}</Th>)}</tr></thead>
            <tbody>{roles.data.permissions.map((p) => (
              <tr key={p.code}><Td><span className="mono text-[11.5px] text-accent">{p.code}</span><div className="text-[11.5px] text-muted">{p.description}</div></Td>
                {roles.data.roles.map((r) => <Td key={r.id} className="text-center">{r.permissions.includes(p.code) ? <Check className="mx-auto size-4 text-ok" aria-label="granted" /> : <span className="text-faint">—</span>}</Td>)}</tr>
            ))}</tbody>
          </Table>
        ) : <Skeleton className="m-3 h-60" />}
      </Card>
      {can("feedback:manage") && (
        <Card title="Customer feedback workflow" subtitle="Submitted from the Feedback button in the top bar" bodyClassName="p-0">
          <Table><thead><tr><Th>Received</Th><Th>From</Th><Th>Page</Th><Th>Category</Th><Th>Message</Th><Th>Status</Th></tr></thead>
            <tbody>{feedback.data?.map((f) => (
              <tr key={f.id}><Td className="whitespace-nowrap text-muted">{ago(f.created_at)}</Td><Td>{f.user}</Td><Td className="mono text-[11.5px]">{f.page}</Td><Td><Badge>{f.category}</Badge></Td><Td className="max-w-md">{f.message}</Td>
                <Td><Select aria-label="Feedback status" value={f.status} onChange={(e) => fb.mutate({ id: f.id, status: e.target.value })} className="h-8 w-32 text-[12.5px]">
                  {["new", "triaged", "planned", "closed"].map((s) => <option key={s}>{s}</option>)}</Select></Td></tr>
            ))}</tbody></Table>
        </Card>
      )}
      {inviteOpen && <InviteUser roles={roles.data?.roles ?? []} onClose={() => setInviteOpen(false)} />}
    </div>
  );
}

function InviteUser({ roles, onClose }: { roles: Roles["roles"]; onClose: () => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState({ email: "", full_name: "", role_id: "viewer", password: "" });
  const m = useMutation({
    mutationFn: () => api.post("/org/users", f),
    onSuccess: () => { toast.success("User created"); qc.invalidateQueries({ queryKey: ["users"] }); onClose(); }, onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Modal open onOpenChange={(o) => !o && onClose()} title="Add user" description="Share the initial password through a separate secure channel."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={m.isPending} disabled={f.password.length < 12 || !f.email.includes("@") || f.full_name.length < 2} onClick={() => m.mutate()}>Create</Button></>}>
      <div className="space-y-3">
        <Field label="Email"><Input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Full name"><Input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Role"><Select value={f.role_id} onChange={(e) => setF({ ...f, role_id: e.target.value })}>{roles.map((r) => <option key={r.id} value={r.id}>{r.name} — {r.description}</option>)}</Select></Field>
        <Field label="Initial password" hint="Minimum 12 characters; stored as a bcrypt hash."><Input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}
