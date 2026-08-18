"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";
import { ThemeToggle } from "@/components/ThemeProvider";
import { login, register } from "@/lib/api-client";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("demo@example.com");
  const [password, setPassword] = useState("password123");
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [pending, setPending] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPending(true);
    try {
      const tokens =
        mode === "login" ? await login(email, password) : await register(email, password);
      localStorage.setItem("access_token", tokens.access_token);
      localStorage.setItem("refresh_token", tokens.refresh_token);
      router.push("/leagues");
    } catch (err) {
      const raw = err instanceof Error ? err.message : "Auth failed";
      if (raw.toLowerCase().includes("email") || raw.toLowerCase().includes(".local")) {
        setError(`${raw} — use demo@example.com / password123`);
      } else {
        setError(raw);
      }
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="relative grid min-h-screen place-items-center overflow-hidden px-6 py-12">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top,_rgba(15,118,110,0.18),_transparent_55%)]" />
      <div className="relative w-full max-w-md animate-rise">
        <p className="font-display text-5xl font-bold leading-[0.95] tracking-tight text-ink">
          Fantasy
          <br />
          Copilot
        </p>
        <p className="mt-4 max-w-sm text-mist">
          Connect your league. We sync real rosters and score advice against your rules.
        </p>
        <form onSubmit={onSubmit} className="panel mt-8 space-y-4 p-6">
          <label className="block">
            <span className="label-caps">Email</span>
            <input
              className="input-field mt-2"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              type="email"
              required
            />
          </label>
          <label className="block">
            <span className="label-caps">Password</span>
            <input
              className="input-field mt-2"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              type="password"
              required
              minLength={8}
            />
          </label>
          {error ? <p className="text-sm text-danger">{error}</p> : null}
          <button type="submit" className="btn-primary w-full" disabled={pending}>
            {pending ? "Working…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
          <button
            type="button"
            className="w-full text-sm text-mist"
            onClick={() => setMode(mode === "login" ? "register" : "login")}
          >
            {mode === "login" ? "Need an account? Register" : "Have an account? Sign in"}
          </button>
        </form>
        <p className="mt-4 text-center text-xs text-mist">
          Demo: demo@example.com / password123
        </p>
        <div className="mt-4 flex justify-center">
          <ThemeToggle />
        </div>
      </div>
    </div>
  );
}
