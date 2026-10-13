"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Button, Field, Input, Notice } from "@/components/ui";
import { api, errorMessage } from "@/lib/api";

const schema = z.object({
  email: z.string().email("Enter a valid email address"),
  password: z.string().min(1, "Password is required"),
});
type Form = z.infer<typeof schema>;

const DEMO = [
  ["analyst@harborline.demo", "Intelligence Analyst"],
  ["operator@harborline.demo", "Flight Operations"],
  ["supervisor@harborline.demo", "Supervisor (approves missions)"],
  ["admin@harborline.demo", "Administrator"],
  ["viewer@harborline.demo", "Read-only viewer"],
];

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  // Never allow a pre-hydration native submit (it would put credentials in the URL).
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  const { register, handleSubmit, setValue, formState } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { email: "analyst@harborline.demo", password: "" },
  });

  const onSubmit = async (v: Form) => {
    setError(null);
    try {
      await api.post("/auth/login", v);
      await qc.invalidateQueries();
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/");
    } catch (e) {
      setError(errorMessage(e));
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} method="post" action="/login" className="space-y-3.5" noValidate>
      <Field label="Email" htmlFor="email" error={formState.errors.email?.message}>
        <Input id="email" type="email" autoComplete="username" {...register("email")} />
      </Field>
      <Field label="Password" htmlFor="password" error={formState.errors.password?.message}>
        <Input id="password" type="password" autoComplete="current-password" {...register("password")} />
      </Field>
      {error && <p role="alert" className="text-sm text-bad">{error}</p>}
      <Button type="submit" variant="primary" className="w-full" disabled={!ready} loading={formState.isSubmitting}>Sign in</Button>
      <div className="rounded-md border border-line bg-panel-2 p-3 text-xs text-muted">
        <div className="mb-1.5 font-semibold text-ink">Demo accounts (password: <span className="mono">demo-password</span>)</div>
        <ul className="space-y-1">
          {DEMO.map(([email, role]) => (
            <li key={email}>
              <button type="button" className="mono text-accent hover:underline" onClick={() => { setValue("email", email); setValue("password", "demo-password"); }}>
                {email}
              </button>{" "}— {role}
            </li>
          ))}
        </ul>
      </div>
    </form>
  );
}

export default function LoginPage() {
  return (
    <div className="grid min-h-screen place-items-center bg-[radial-gradient(ellipse_at_top,#0f2a47_0%,#060f1c_60%)] p-4">
      <div className="w-full max-w-md">
        <div className="mb-6 flex items-center gap-3">
          <svg viewBox="0 0 64 64" className="size-11" aria-hidden><path d="M32 9 54 51H10Z" fill="none" stroke="#22d3ee" strokeWidth="5" strokeLinejoin="round" /><path d="M32 25 42 45H22Z" fill="#2dd4bf" /></svg>
          <div>
            <h1 className="text-xl font-semibold text-ink">Aegis Aerial Intelligence Platform</h1>
            <p className="text-sm text-muted">From aerial data to traceable, human-reviewed assessments</p>
          </div>
        </div>
        <div className="rounded-lg border border-line bg-panel p-5 shadow-xl">
          <Suspense><LoginForm /></Suspense>
        </div>
        <Notice tone="sim" className="mt-4">
          Prototype with fictional, simulated data only. The demo facility does not exist; no real aircraft, cameras or
          external services are connected.
        </Notice>
      </div>
    </div>
  );
}
