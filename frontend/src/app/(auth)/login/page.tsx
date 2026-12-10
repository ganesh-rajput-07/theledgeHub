"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { Button, Card, ErrorText, Field, Input } from "@/components/ui";
import { authRequest } from "@/lib/api";
import { DESKTOP, SITE_URL, licenceStatus } from "@/lib/licence";

export default function LoginPage() {
  const router = useRouter();
  const search = useSearchParams();
  const next = search.get("next");
  const justSetUp = search.get("setup") === "done";
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    // Installed app on a computer that isn't set up yet: the owner sets it up first.
    if (DESKTOP) licenceStatus().then((status) => status.code === "setup" && router.replace("/setup"));
  }, [router]);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setLoading(true);
    setError(null);
    try {
      await authRequest("login", { email: form.get("email"), password: form.get("password") });
      // Only allow same-site paths, so ?next= can't be used as an open redirect.
      router.replace(next?.startsWith("/") && !next.startsWith("//") ? next : "/");
      router.refresh();
    } catch (err) {
      setError(err);
      setLoading(false);
    }
  }

  return (
    <Card className="p-6">
      <form onSubmit={onSubmit} className="space-y-4">
        <h1 className="text-base font-semibold">Sign in</h1>
        {justSetUp && (
          <p className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
            This computer is set up. Sign in with the same email and password; from now on it works offline.
          </p>
        )}
        {DESKTOP && !justSetUp && (
          <p className="text-sm text-slate-500">
            Sign in with your account on this computer. No internet needed.{" "}
            <Link href="/licence" className="text-indigo-600 hover:text-indigo-500">
              Licence
            </Link>
          </p>
        )}
        <Field label="Email">
          <Input name="email" type="email" autoComplete="email" required autoFocus />
        </Field>
        <Field label="Password">
          <Input name="password" type="password" autoComplete="current-password" required />
        </Field>
        <ErrorText error={error} />
        <Button type="submit" loading={loading} className="w-full">
          Sign in
        </Button>
        {DESKTOP ? (
          SITE_URL && (
            <p className="text-center text-sm text-slate-500">
              No account or forgot your password? Ask your firm&apos;s owner, or{" "}
              <a href={SITE_URL} target="_blank" rel="noreferrer" className="font-medium text-indigo-600 hover:text-indigo-500">
                Visit our website
              </a>
            </p>
          )
        ) : (
          <p className="text-center text-sm text-slate-500">
            New here?{" "}
            <Link href="/register" className="font-medium text-indigo-600 hover:text-indigo-500">
              Create an account
            </Link>
          </p>
        )}
      </form>
    </Card>
  );
}
