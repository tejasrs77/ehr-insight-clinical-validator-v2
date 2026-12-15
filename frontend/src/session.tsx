import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { request, RequestError } from "./api";
import type { AuthMode, Session } from "./api";
import { publicDemo as buildPublicDemo } from "./public-demo";

export const json = (payload: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(payload) });
const context = createContext<{
  loading: boolean; session: Session | null; isPublicDemo: boolean; answeringMode: string;
  login: (values: unknown) => Promise<void>; demoLogin: () => Promise<void>;
  logout: () => Promise<void>; call: <T>(path: string, init?: RequestInit) => Promise<T>;
} | null>(null);

export function Provider({ children }: { children: ReactNode }) {
  const client = useQueryClient();
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [isPublicDemo, setIsPublicDemo] = useState(buildPublicDemo);
  const [answeringMode, setAnsweringMode] = useState("extractive");
  const current = useRef<Session | null>(null);
  const refreshing = useRef<Promise<Session> | null>(null);
  const save = useCallback((value: Session | null) => { current.current = value; setSession(value); }, []);
  const refresh = useCallback(() => {
    refreshing.current ??= request<Session>("/auth/refresh", undefined, { method: "POST" })
      .then((value) => { save(value); return value; }).finally(() => { refreshing.current = null; });
    return refreshing.current;
  }, [save]);
  useEffect(() => {
    const modeCheck = request<AuthMode>("/auth/mode")
      .then((info) => {
        setIsPublicDemo(buildPublicDemo || info.public_demo);
        setAnsweringMode(info.answering);
      })
      .catch(() => undefined);
    Promise.all([modeCheck, refresh().catch(() => save(null))]).finally(() => setLoading(false));
  }, [refresh, save]);
  async function call<T>(path: string, init?: RequestInit) {
    const token = current.current?.access_token;
    try {
      return await request<T>(path, token, init);
    } catch (error) {
      if (!token || !(error instanceof RequestError) || error.status !== 401) throw error;
      try {
        const next = current.current && current.current.access_token !== token ? current.current : await refresh();
        return await request<T>(path, next.access_token, init);
      } catch (retryError) {
        if (retryError instanceof RequestError && retryError.status === 401) {
          save(null);
          client.clear();
        }
        throw retryError;
      }
    }
  }
  return <context.Provider value={{ session, loading, isPublicDemo, answeringMode, call,
    login: async (values) => { client.clear(); save(await request<Session>("/auth/login", undefined, json(values))); },
    demoLogin: async () => { client.clear(); save(await request<Session>("/auth/demo", undefined, json({}))); },
    logout: async () => { await call("/auth/logout", { method: "POST" }); save(null); client.clear(); },
  }}>{children}</context.Provider>;
}

export function useSession() {
  const auth = useContext(context);
  if (!auth) throw new Error("Session provider required.");
  return auth;
}

export function useData<T>(path: string | null) {
  const { session, call } = useSession();
  return useQuery({ queryKey: [session?.user.id, path], queryFn: () => call<T>(path!), enabled: Boolean(path && session) });
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<ReactNode>(null);
  async function run(task: () => Promise<unknown>, message?: string) {
    setBusy(true);
    setNotice(null);
    try {
      await task();
      if (message) setNotice(<p className="notice" role="status">{message}</p>);
    } catch (error) {
      setNotice(<p className="notice error" role="alert">{error instanceof Error ? error.message : "The request failed."}</p>);
    } finally {
      setBusy(false);
    }
  }
  return { busy, notice, run };
}

export function Loading({ error }: { error?: Error | null }) {
  return error ? <p className="notice error" role="alert">{error.message}</p> : <div className="skeleton" role="status">Loading…</div>;
}

export function Panel({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return <><header><h1>{title}</h1>{description && <p>{description}</p>}</header>{children}</>;
}
