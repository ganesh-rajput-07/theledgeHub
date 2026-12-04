"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Download, FileDown, Pencil, Plus, Trash2, X } from "lucide-react";
import { useParams } from "next/navigation";
import { useState } from "react";

import { Button, Card, EmptyState, ErrorText, Field, Input, PageHeader, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useExtractionSchemas, useOrganizations, useWorkspace } from "@/lib/queries";
import type { ExportColumn, ExportTemplate } from "@/types/api";

const FORMATS = [
  { value: "xlsx", label: "Excel (.xlsx)" },
  { value: "csv", label: "CSV (.csv)" },
  { value: "json", label: "JSON (.json)" },
];

type Draft = { id: string | null; name: string; columns: { key: string; header: string }[] };

function Editor({
  draft,
  available,
  saving,
  onChange,
  onSave,
  onCancel,
}: {
  draft: Draft;
  available: ExportColumn[];
  saving: boolean;
  onChange: (draft: Draft) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  const byKey = Object.fromEntries(available.map((c) => [c.key, c]));
  const unused = available.filter((c) => !draft.columns.some((d) => d.key === c.key));
  const setColumns = (columns: Draft["columns"]) => onChange({ ...draft, columns });
  const move = (index: number, by: number) => {
    const next = [...draft.columns];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    setColumns(next);
  };
  const perLine = draft.columns.some((c) => byKey[c.key]?.level === "item");
  const headings = draft.columns.map((c) => c.header.trim().toLowerCase());
  const repeated = headings.filter((h, i) => h && headings.indexOf(h) !== i);

  return (
    <Card className="space-y-4 p-4">
      <Field label="Template name">
        <Input
          value={draft.name}
          maxLength={80}
          placeholder="e.g. Tally purchase register"
          onChange={(e) => onChange({ ...draft, name: e.target.value })}
        />
      </Field>
      <div>
        <p className="text-sm font-medium text-slate-700">Columns, in order</p>
        <p className="text-xs text-slate-500">
          Rename a heading to match your own sheet.{" "}
          {perLine
            ? "Has line-item columns: one row per invoice line, invoice columns repeated."
            : "Add a line-item column to get one row per invoice line."}
        </p>
        <ol className="mt-2 space-y-1.5">
          {draft.columns.map((column, index) => (
            <li key={column.key} className="flex items-center gap-2">
              <span className="w-6 text-right text-xs text-slate-400">{index + 1}</span>
              <Input
                aria-label={`Heading for ${byKey[column.key]?.label ?? column.key}`}
                value={column.header}
                maxLength={100}
                onChange={(e) =>
                  setColumns(draft.columns.map((c, i) => (i === index ? { ...c, header: e.target.value } : c)))
                }
                className="max-w-xs"
              />
              <span className="min-w-0 flex-1 truncate text-xs text-slate-500">
                {byKey[column.key]?.label ?? column.key}
                {byKey[column.key]?.level === "item" && " · line item"}
              </span>
              <Button variant="ghost" aria-label="Move up" disabled={index === 0} onClick={() => move(index, -1)}>
                <ArrowUp className="size-4" />
              </Button>
              <Button
                variant="ghost"
                aria-label="Move down"
                disabled={index === draft.columns.length - 1}
                onClick={() => move(index, 1)}
              >
                <ArrowDown className="size-4" />
              </Button>
              <Button
                variant="ghost"
                aria-label="Remove column"
                onClick={() => setColumns(draft.columns.filter((_, i) => i !== index))}
              >
                <X className="size-4" />
              </Button>
            </li>
          ))}
        </ol>
        {unused.length > 0 && (
          <Select
            aria-label="Add a column"
            className="mt-2 max-w-xs"
            value=""
            onChange={(e) => {
              const column = byKey[e.target.value];
              if (column) setColumns([...draft.columns, { key: column.key, header: column.label }]);
            }}
          >
            <option value="">+ Add a column…</option>
            <optgroup label="Invoice">
              {unused
                .filter((c) => c.level === "document")
                .map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label}
                  </option>
                ))}
            </optgroup>
            <optgroup label="Line items (one row per line)">
              {unused
                .filter((c) => c.level === "item")
                .map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label}
                  </option>
                ))}
            </optgroup>
          </Select>
        )}
      </div>
      {repeated.length > 0 && (
        <p className="text-sm text-red-600">Each heading can be used once: “{repeated[0]}” is repeated.</p>
      )}
      <div className="flex gap-2">
        <Button
          onClick={onSave}
          loading={saving}
          disabled={
            !draft.name.trim() ||
            !draft.columns.length ||
            draft.columns.some((c) => !c.header.trim()) ||
            repeated.length > 0
          }
        >
          Save template
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </Card>
  );
}

export default function ExportPage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const queryClient = useQueryClient();
  const { data: workspace } = useWorkspace(workspaceId);
  const { data: orgs } = useOrganizations();
  const { data: schemas } = useExtractionSchemas();
  const orgId = workspace?.organization_id;
  const role = orgs?.find((o) => o.id === orgId)?.role;
  const canManage = role === "owner" || role === "admin";
  const available = schemas?.find((s) => s.key === "invoice")?.export_columns ?? [];
  const key = ["export-templates", orgId];
  const { data: templates, error } = useQuery({
    queryKey: key,
    queryFn: () => api<ExportTemplate[]>(`organizations/${orgId}/export-templates?schema_key=invoice`),
    enabled: !!orgId,
  });
  const [format, setFormat] = useState("xlsx");
  const [templateId, setTemplateId] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });

  const save = useMutation({
    mutationFn: (d: Draft) =>
      api(`organizations/${orgId}/export-templates${d.id ? `/${d.id}` : ""}`, {
        method: d.id ? "PUT" : "POST",
        json: { name: d.name, schema_key: "invoice", columns: d.columns },
      }),
    onSuccess: () => {
      setDraft(null);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`organizations/${orgId}/export-templates/${id}`, { method: "DELETE" }),
    onSuccess: (_data, id) => {
      if (templateId === id) setTemplateId("");
      refresh();
    },
  });

  const params = new URLSearchParams({ format, ...(templateId ? { template_id: templateId } : {}) });
  const label = (k: string) => available.find((c) => c.key === k)?.label ?? k;

  return (
    <>
      <PageHeader
        title="Export"
        description="Approved invoices only, as Excel, CSV or JSON: in the standard layout or your own column template."
      />
      <div className="max-w-4xl space-y-6 p-8">
        <ErrorText error={error ?? remove.error} />
        <Card className="flex flex-wrap items-end gap-4 p-4">
          <div className="w-48">
            <Field label="Format">
              <Select value={format} onChange={(e) => setFormat(e.target.value)}>
                {FORMATS.map((f) => (
                  <option key={f.value} value={f.value}>
                    {f.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <div className="w-72">
            <Field label="Layout">
              <Select value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
                <option value="">Standard layout (every field)</option>
                {templates?.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <a
            href={`/api/backend/workspaces/${workspaceId}/extractions/export?${params}`}
            className="inline-flex items-center gap-2 rounded-md bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            <Download className="size-4" />
            Download
          </a>
        </Card>

        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-semibold">Column templates</h2>
              <p className="text-sm text-slate-500">
                Shared by every client of this organization.{" "}
                {canManage ? "" : "Owners and admins can create and change them."}
              </p>
            </div>
            {canManage && !draft && (
              <Button
                variant="secondary"
                onClick={() =>
                  setDraft({
                    id: null,
                    name: "",
                    columns: ["invoice_date", "invoice_number", "vendor_name", "vendor_gstin", "total"].map((k) => ({
                      key: k,
                      header: label(k),
                    })),
                  })
                }
              >
                <Plus className="size-4" />
                New template
              </Button>
            )}
          </div>
          <ErrorText error={save.error} />
          {draft && (
            <Editor
              draft={draft}
              available={available}
              saving={save.isPending}
              onChange={setDraft}
              onSave={() => save.mutate(draft)}
              onCancel={() => {
                setDraft(null);
                save.reset();
              }}
            />
          )}
          {!templates?.length && !draft ? (
            <Card>
              <EmptyState icon={<FileDown className="size-5" />} title="No templates yet">
                The standard layout has every field. A template picks the columns, order and headings your sheet or
                accounting software expects.
              </EmptyState>
            </Card>
          ) : (
            !!templates?.length && (
              <Card className="divide-y divide-slate-100">
                {templates?.map((t) => (
                  <div key={t.id} className="flex items-start justify-between gap-4 p-4">
                    <div className="min-w-0">
                      <p className="font-medium">{t.name}</p>
                      <p className="mt-1 text-xs text-slate-500">{t.columns.map((c) => c.header).join(" · ")}</p>
                    </div>
                    {canManage && (
                      <div className="flex shrink-0 gap-2">
                        <Button
                          variant="secondary"
                          onClick={() => setDraft({ id: t.id, name: t.name, columns: t.columns })}
                        >
                          <Pencil className="size-4" />
                          Edit
                        </Button>
                        <Button
                          variant="danger"
                          loading={remove.isPending && remove.variables === t.id}
                          onClick={() => window.confirm(`Delete the template "${t.name}"?`) && remove.mutate(t.id)}
                        >
                          <Trash2 className="size-4" />
                          Delete
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </Card>
            )
          )}
        </section>
      </div>
    </>
  );
}
