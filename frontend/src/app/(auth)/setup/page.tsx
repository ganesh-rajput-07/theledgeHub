"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { Button, Card, ErrorText, Field, Input } from "@/components/ui";
import { ApiError } from "@/lib/api";

/** Installed app, first start on the main computer: the owner (or an admin) signs in online once. */
export default function SetupPage() {
  const router = useRouter();
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setLoading(true);
    setError(null);
    const response = await fetch("/api/licence/activate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(form)),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      setError(new ApiError(response.status, body.detail ?? "Set-up failed. Try again."));
      setLoading(false);
      return;
    }
    router.replace("/login?setup=done");
  }

  return (
    <Card className="p-6">
      <form onSubmit={onSubmit} className="space-y-4">
        <h1 className="text-base font-semibold">Set up this main computer</h1>
        <p className="text-sm text-slate-500">
          Sign in once as the firm&apos;s <b>owner or an admin</b>, with the email and password from our website.
          This needs the internet for a few seconds; afterwards the app works offline.
        </p>
        <Field label="Email">
          <Input name="email" type="email" autoComplete="email" required autoFocus />
        </Field>
        <Field label="Password">
          <Input name="password" type="password" autoComplete="current-password" required />
        </Field>
        <Field label="Renewal key" hint="From your payment, if your subscription isn't active yet. e.g. KH-7Q4MX-9XPA2-…">
          <Input name="renewal_key" autoComplete="off" spellCheck={false} className="font-mono uppercase" />
        </Field>
        <ErrorText error={error} />
        <Button type="submit" loading={loading} className="w-full">
          Set up
        </Button>
      </form>
    </Card>
  );
}
