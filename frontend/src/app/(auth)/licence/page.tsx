"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";

import { Button, Card, ErrorText, Field, Input, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { licenceStatus, type LicenceStatus } from "@/lib/licence";

const TITLES: Record<LicenceStatus["code"], string> = {
  setup: "Not set up yet",
  active: "Licence active",
  grace: "Subscription ended: renew now",
  refused: "Licence stopped",
  expired: "Subscription ended",
  offline: "Connect to the internet",
  clock_wrong: "Check the date and time",
  locked: "Licence ended",
};

const day = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—";

/** Installed app: why work is stopped (or about to be), and what to do. Works even when everything else is locked. */
export default function LicencePage() {
  const queryClient = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ["licence"], queryFn: licenceStatus, refetchInterval: 30_000 });
  const [key, setKey] = useState("");
  const done = () => queryClient.invalidateQueries({ queryKey: ["licence"] });
  const checkin = useMutation({ mutationFn: () => api("licence/checkin", { method: "POST" }), onSettled: done });
  const redeem = useMutation({
    mutationFn: () => api("licence/redeem", { method: "POST", json: { renewal_key: key } }),
    onSuccess: () => setKey(""),
    onSettled: done,
  });

  if (isLoading || !data) return <Spinner />;
  if (data.mode === "off") return <Card className="p-6 text-sm">No licence is needed in this version.</Card>;

  return (
    <Card className="space-y-4 p-6 text-sm">
      <h1 className="text-base font-semibold">{TITLES[data.code]}</h1>
      <p className={data.can_work ? "text-slate-600" : "text-amber-800"}>{data.message}</p>
      {data.code === "setup" ? (
        <Link href="/setup" className="font-medium text-indigo-600 hover:text-indigo-500">
          Set up this computer
        </Link>
      ) : (
        <>
          {data.firm && (
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-slate-600">
              <dt>Firm</dt>
              <dd className="font-medium text-slate-900">{data.firm}</dd>
              <dt>Plan</dt>
              <dd>
                {data.plan}
                {data.trial ? " (trial)" : ""}
              </dd>
              <dt>Paid until</dt>
              <dd>{data.ends_on ?? "—"}</dd>
              <dt>Works offline until</dt>
              <dd>{day(data.offline_until)}</dd>
              <dt>Export possible until</dt>
              <dd>{day(data.export_until)}</dd>
              <dt>Last check-in</dt>
              <dd>{day(data.last_checkin_at)}</dd>
            </dl>
          )}
          {data.warnings?.map((w) => (
            <p key={w} className="rounded-md bg-amber-50 px-3 py-2 text-amber-800">
              {w}
            </p>
          ))}
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" loading={checkin.isPending} onClick={() => checkin.mutate()}>
              Check now
            </Button>
            {data.can_export && (
              <Link
                href="/"
                className="inline-flex items-center rounded-md px-3 py-2 font-medium text-indigo-600 hover:bg-slate-100"
              >
                {data.can_work ? "Back to the app" : "View and export your data"}
              </Link>
            )}
          </div>
          <ErrorText error={checkin.error} />
          {data.code !== "clock_wrong" && (
            <form
              className="space-y-2 border-t border-slate-100 pt-4"
              onSubmit={(event) => {
                event.preventDefault();
                redeem.mutate();
              }}
            >
              <Field label="Renewal key" hint="Sent to you after payment. The owner or an admin enters it (sign in first).">
                <Input
                  value={key}
                  onChange={(event) => setKey(event.target.value)}
                  placeholder="KH-7Q4MX-9XPA2-RTLH8-WD3KE"
                  autoComplete="off"
                  spellCheck={false}
                  className="font-mono uppercase"
                />
              </Field>
              <ErrorText error={redeem.error} />
              <Button type="submit" loading={redeem.isPending} disabled={!key.trim()}>
                Renew
              </Button>
              <p className="text-xs text-slate-500">
                Not signed in?{" "}
                <Link href="/login?next=/licence" className="text-indigo-600">
                  Sign in
                </Link>
              </p>
            </form>
          )}
        </>
      )}
    </Card>
  );
}
