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
  ["analyst@ridgeline.demo", "Secure-site demo: Analyst"],
  ["operator@ridgeline.demo", "Secure-site demo: Flight Operations"],
  ["supervisor@ridgeline.demo", "Secure-site demo: Supervisor"],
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

const POINTS = [
  ["See the whole site", "Drones, cameras and sensors on one map and timeline"],
  ["Spot what changed", "Compare two flights and review each difference"],
  ["Trace every finding", "Each conclusion links back to its evidence and reviewer"],
];

export default function LoginPage() {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1.35fr_1fr]">
      <section className="relative hidden overflow-hidden lg:block">
        <img src="/demo/hero.jpg" alt="" className="absolute inset-0 size-full object-cover object-right" />
        <div className="absolute inset-0 bg-gradient-to-t from-bg via-bg/35 to-transparent" />
        <div className="absolute inset-x-0 bottom-0 p-10 xl:p-14">
          <p className="max-w-xl text-3xl font-semibold leading-tight tracking-tight text-white xl:text-4xl">From aerial data to decisions you can explain.</p>
          <ul className="mt-7 grid max-w-3xl gap-6 xl:grid-cols-3">
            {POINTS.map(([title, text]) => (
              <li key={title}>
                <div className="text-sm font-semibold text-white">{title}</div>
                <div className="mt-1 text-[13px] leading-snug text-[#c3d2e2]">{text}</div>
              </li>
            ))}
          </ul>
          <p className="mt-7 text-[11px] text-[#9fb3c8]">AI-generated illustration of a fictional site</p>
        </div>
      </section>
      <div className="grid place-items-center p-4 sm:p-8">
        <div className="w-full max-w-md">
          <div className="mb-6 flex items-center gap-3">
            <svg viewBox="0 0 64 64" className="size-11 shrink-0" aria-hidden><path d="M32 9 54 51H10Z" fill="none" stroke="#22d3ee" strokeWidth="5" strokeLinejoin="round" /><path d="M32 25 42 45H22Z" fill="#2dd4bf" /></svg>
            <div>
              <h1 className="text-xl font-semibold text-ink">Aegis Aerial Intelligence Platform</h1>
              <p className="text-sm text-muted">From aerial data to traceable, human-reviewed assessments</p>
            </div>
          </div>
          <Suspense><LoginForm /></Suspense>
          <Notice tone="sim" className="mt-4">
            Prototype with fictional demo data. The demo facility does not exist and its pictures are AI-generated.
          </Notice>
        </div>
      </div>
    </div>
  );
}
