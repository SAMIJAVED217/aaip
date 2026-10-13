"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext } from "react";
import { api, ApiError } from "./api";
import type { Me } from "./types";

type AuthCtx = {
  me: Me | undefined;
  loading: boolean;
  error: unknown;
  can: (perm: string) => boolean;
  logout: () => Promise<void>;
};

const Ctx = createContext<AuthCtx>({ me: undefined, loading: true, error: null, can: () => false, logout: async () => {} });

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const router = useRouter();
  const { data, isLoading, error } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.get<Me>("/auth/me"),
    retry: (count, err) => !(err instanceof ApiError && err.status === 401) && count < 2,
    staleTime: 60_000,
  });
  const can = useCallback((perm: string) => !!data?.permissions.includes(perm), [data]);
  const logout = useCallback(async () => {
    await api.post("/auth/logout");
    qc.clear();
    router.replace("/login");
  }, [qc, router]);
  return <Ctx.Provider value={{ me: data, loading: isLoading, error, can, logout }}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);
