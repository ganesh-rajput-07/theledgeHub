"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Building2, Pencil, Trash2 } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";

import { Badge, Button, Card, EmptyState, ErrorText, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/format";
import { useOrganizations, useWorkspace } from "@/lib/queries";

type Vendor = {
  gstin: string;
  name: string | null;
  aliases: string[];
  invoices: number;
  approved: number;
  approved_total: number;
  last_invoice_date: string | null;
  memory_samples: number;
  memory_fields: string[];
};

type VendorInvoice = {
  document_id: string;
  filename: string;
  status: string;
  invoice_number: string | null;
  invoice_date: string | null;
  total: number | string | null;
};

const money = (n: number | string | null) =>
  typeof n === "number" ? n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : (n ?? "");

function Invoices({ workspaceId, gstin }: { workspaceId: string; gstin: string }) {
  const { data, isLoading } = useQuery({
    queryKey: ["vendor-invoices", workspaceId, gstin],
    queryFn: () => api<VendorInvoice[]>(`workspaces/${workspaceId}/vendors/${gstin}/invoices`),
  });
  if (isLoading) return <Spinner />;
  return (
    <table className="w-full text-xs">
      <thead className="text-left text-slate-500">
        <tr>
          <th className="py-1 font-medium">Invoice</th>
          <th className="py-1 font-medium">Date</th>
          <th className="py-1 font-medium">File</th>
          <th className="py-1 font-medium">Status</th>
          <th className="py-1 text-right font-medium">Total</th>
        </tr>
      </thead>
      <tbody>
        {data?.map((i) => (
          <tr key={i.document_id} className="border-t border-slate-100">
            <td className="py-1">{i.invoice_number}</td>
            <td className="py-1">{i.invoice_date}</td>
            <td className="py-1 text-slate-500">{i.filename}</td>
            <td className="py-1">{i.status.replace("_", " ")}</td>
            <td className="py-1 text-right">{money(i.total)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function VendorsPage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const queryClient = useQueryClient();
  const { data: workspace } = useWorkspace(workspaceId);
  const { data: orgs } = useOrganizations();
  const role = orgs?.find((o) => o.id === workspace?.organization_id)?.role;
  const canManage = role === "owner" || role === "admin";
  const key = ["vendors", workspaceId];
  const { data: vendors, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => api<Vendor[]>(`workspaces/${workspaceId}/vendors`),
  });
  const [open, setOpen] = useState<string | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });

  const rename = useMutation({
    mutationFn: ({ gstin, name }: { gstin: string; name: string }) =>
      api(`workspaces/${workspaceId}/vendors/${gstin}/name`, { method: "PUT", json: { name } }),
    onSuccess: refresh,
  });
  const forget = useMutation({
    mutationFn: (gstin: string) => api(`workspaces/${workspaceId}/vendors/${gstin}/memory`, { method: "DELETE" }),
    onSuccess: refresh,
  });

  return (
    <>
      <PageHeader
        title="Vendors"
        description="Every supplier on this client's invoices, by GSTIN. Vendor memory learns each supplier's layout from approved invoices."
      />
      <div className="space-y-4 p-8">
        <ErrorText error={error ?? rename.error ?? forget.error} />
        {isLoading ? (
          <Spinner />
        ) : !vendors?.length ? (
          <Card>
            <EmptyState icon={<Building2 className="size-5" />} title="No vendors yet">
              Vendors appear here once invoices have been extracted in Review.
            </EmptyState>
          </Card>
        ) : (
          <Card className="divide-y divide-slate-100">
            {vendors.map((v) => (
              <div key={v.gstin} className="p-4">
                <div className="flex items-start justify-between gap-4">
                  <button className="min-w-0 text-left" onClick={() => setOpen(open === v.gstin ? null : v.gstin)}>
                    <p className="font-medium">{v.name ?? "Unnamed vendor"}</p>
                    <p className="font-mono text-xs text-slate-500">{v.gstin}</p>
                    {v.aliases.length > 0 && (
                      <p className="text-xs text-slate-400">Also seen as: {v.aliases.join(" · ")}</p>
                    )}
                  </button>
                  <div className="flex shrink-0 items-center gap-4 text-right text-xs text-slate-500">
                    <span>
                      <b className="block text-sm text-slate-800">{v.invoices}</b>invoices
                    </span>
                    <span>
                      <b className="block text-sm text-slate-800">₹{money(v.approved_total)}</b>
                      {v.approved} approved
                    </span>
                    <span>
                      <b className="block text-sm text-slate-800">{v.last_invoice_date ?? "—"}</b>last invoice
                    </span>
                    {v.memory_samples > 0 ? (
                      <Badge color="green">
                        <Brain className="mr-1 inline size-3" />
                        Memory: {v.memory_samples} approved
                      </Badge>
                    ) : (
                      <Badge>No memory yet</Badge>
                    )}
                  </div>
                </div>
                {open === v.gstin && (
                  <div className="mt-3 space-y-3 rounded-md bg-slate-50 p-3">
                    {v.memory_fields.length > 0 && (
                      <p className="text-xs text-slate-500">Learned positions: {v.memory_fields.join(", ")}</p>
                    )}
                    <Invoices workspaceId={workspaceId} gstin={v.gstin} />
                    {canManage && (
                      <div className={cn("flex gap-2")}>
                        <Button
                          variant="secondary"
                          loading={rename.isPending}
                          onClick={() => {
                            const name = window.prompt("Vendor name to use on future invoices", v.name ?? "");
                            if (name && name.trim()) rename.mutate({ gstin: v.gstin, name: name.trim() });
                          }}
                        >
                          <Pencil className="size-4" />
                          Rename
                        </Button>
                        {v.memory_samples > 0 && (
                          <Button
                            variant="secondary"
                            loading={forget.isPending}
                            onClick={() => {
                              if (window.confirm("Forget this vendor's layout? It is learned again from the next approvals.")) {
                                forget.mutate(v.gstin);
                              }
                            }}
                          >
                            <Trash2 className="size-4" />
                            Forget memory
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </Card>
        )}
      </div>
    </>
  );
}
