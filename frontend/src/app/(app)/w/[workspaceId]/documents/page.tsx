"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Combine, ExternalLink, FileText, Files, RotateCw, ScanText, Trash2, Upload } from "lucide-react";
import { useParams } from "next/navigation";
import { useRef, useState, type DragEvent } from "react";

import { MergeDialog, PageToolsDialog, describeOrigin } from "@/components/page-tools";
import { Badge, Button, Card, EmptyState, ErrorText, PageHeader, Spinner } from "@/components/ui";
import { api, fileUrl } from "@/lib/api";
import { cn, formatBytes, formatDate } from "@/lib/format";
import { keys, useDocuments } from "@/lib/queries";
import type { DocumentItem, DocumentStatusInfo, DocumentUploadResult } from "@/types/api";

const ACCEPT = ".pdf,.jpg,.jpeg,.png,.docx,.txt,.md";
const PDF = "application/pdf";

const statusBadge: Record<DocumentItem["status"], { color: "gray" | "yellow" | "green" | "red"; label: string }> = {
  pending: { color: "gray", label: "Queued" },
  processing: { color: "yellow", label: "Processing" },
  completed: { color: "green", label: "Ready" },
  failed: { color: "red", label: "Failed" },
};

function FailureReason({ documentId }: { documentId: string }) {
  const [reason, setReason] = useState<string | null>(null);
  return reason ? (
    <p className="mt-1 text-xs text-red-600">{reason}</p>
  ) : (
    <button
      className="mt-1 text-xs text-red-600 underline"
      onClick={async () =>
        setReason((await api<DocumentStatusInfo>(`documents/${documentId}/status`)).error_message ?? "Unknown error")
      }
    >
      Why?
    </button>
  );
}

export default function DocumentsPage() {
  const { workspaceId } = useParams<{ workspaceId: string }>();
  const queryClient = useQueryClient();
  const { data: documents, isLoading, error } = useDocuments(workspaceId);
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [merging, setMerging] = useState(false);
  const [pagesOf, setPagesOf] = useState<DocumentItem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [repeats, setRepeats] = useState<string[]>([]);
  const refresh = () => queryClient.invalidateQueries({ queryKey: keys.documents(workspaceId) });

  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const failures: string[] = [];
      const again: string[] = [];
      setRepeats([]);
      for (const file of files) {
        const body = new FormData();
        body.append("file", file);
        try {
          const result = await api<DocumentUploadResult>(`workspaces/${workspaceId}/documents`, {
            method: "POST",
            body,
          });
          if (result.duplicate_of) {
            again.push(
              `${file.name} is the same file as ${result.duplicate_of.filename}, uploaded ${formatDate(result.duplicate_of.created_at)}`,
            );
            setRepeats([...again]);
          }
        } catch (err) {
          failures.push(`${file.name}: ${(err as Error).message}`);
        }
        await refresh();
      }
      if (failures.length) throw new Error(failures.join("\n"));
    },
  });

  const reprocess = useMutation({
    mutationFn: (id: string) => api(`documents/${id}/reprocess`, { method: "POST" }),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`documents/${id}`, { method: "DELETE" }),
    onSettled: refresh,
  });

  const pdfs = documents?.filter((d) => d.mime_type === PDF) ?? [];
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const finished = (message: string) => {
    setMerging(false);
    setPagesOf(null);
    setSelected([]);
    setNotice(message);
    refresh();
  };

  function onDrop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    if (event.dataTransfer.files.length) upload.mutate(Array.from(event.dataTransfer.files));
  }

  return (
    <>
      <PageHeader
        title="Documents"
        description="PDFs, photos (JPG/PNG), DOCX, TXT and Markdown. Scans and photos are read with OCR."
        actions={
          <div className="flex items-center gap-2">
            <Button variant="secondary" disabled={selected.length < 2} onClick={() => setMerging(true)}>
              <Combine className="size-4" />
              Merge{selected.length >= 2 ? ` ${selected.length}` : ""} selected
            </Button>
            <Button onClick={() => inputRef.current?.click()} loading={upload.isPending}>
              <Upload className="size-4" />
              Upload
            </Button>
          </div>
        }
      />
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPT}
        multiple
        hidden
        onChange={(e) => {
          if (e.target.files?.length) upload.mutate(Array.from(e.target.files));
          e.target.value = "";
        }}
      />
      <div className="space-y-4 p-8">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            "rounded-lg border-2 border-dashed px-6 py-8 text-center text-sm transition-colors",
            dragging ? "border-indigo-400 bg-indigo-50 text-indigo-700" : "border-slate-300 text-slate-500",
          )}
        >
          Drag files here, or{" "}
          <button className="font-medium text-indigo-600" onClick={() => inputRef.current?.click()}>
            browse
          </button>
          . Max 25 MB each.
        </div>
        {upload.error && (
          <pre className="whitespace-pre-wrap">
            <ErrorText error={upload.error} />
          </pre>
        )}
        <ErrorText error={error ?? reprocess.error ?? remove.error} />
        {notice && <p className="rounded-md bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{notice}</p>}
        {repeats.length > 0 && (
          <div role="status" className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">
            <p className="font-medium">Already uploaded — kept, and flagged as a duplicate when extracted:</p>
            <ul className="mt-1 list-disc pl-5">
              {repeats.map((line, index) => (
                <li key={index}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        <Card className="overflow-hidden">
          {isLoading ? (
            <Spinner />
          ) : !documents?.length ? (
            <EmptyState icon={<FileText className="size-5" />} title="No documents yet">
              Upload reports, policies or manuals. Once a document is ready you can ask questions about it in Research.
            </EmptyState>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="w-10 py-3 pl-5">
                    <input
                      type="checkbox"
                      className="size-4 rounded border-slate-300"
                      aria-label="Select all PDFs"
                      checked={pdfs.length > 0 && selected.length === pdfs.length}
                      onChange={(e) => setSelected(e.target.checked ? pdfs.map((d) => d.id) : [])}
                    />
                  </th>
                  <th className="px-5 py-3 font-medium">Name</th>
                  <th className="px-5 py-3 font-medium">Status</th>
                  <th className="px-5 py-3 font-medium">Pages</th>
                  <th className="px-5 py-3 font-medium">Size</th>
                  <th className="px-5 py-3 font-medium">Uploaded</th>
                  <th className="px-5 py-3" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {documents.map((doc) => (
                  <tr key={doc.id} className="align-top">
                    <td className="py-3 pl-5">
                      {doc.mime_type === PDF && (
                        <input
                          type="checkbox"
                          className="size-4 rounded border-slate-300"
                          aria-label={`Select ${doc.filename}`}
                          checked={selected.includes(doc.id)}
                          onChange={() => toggle(doc.id)}
                        />
                      )}
                    </td>
                    <td className="max-w-xs px-5 py-3">
                      <div className="flex items-center gap-2">
                        <FileText className="size-4 shrink-0 text-slate-400" />
                        <span className="truncate font-medium">{doc.filename}</span>
                      </div>
                      {describeOrigin(doc.origin) && (
                        <p className="mt-0.5 truncate pl-6 text-xs text-slate-400">{describeOrigin(doc.origin)}</p>
                      )}
                    </td>
                    <td className="px-5 py-3">
                      <Badge color={statusBadge[doc.status].color}>{statusBadge[doc.status].label}</Badge>
                      {doc.status === "failed" && <FailureReason documentId={doc.id} />}
                    </td>
                    <td className="px-5 py-3 text-slate-600">{doc.page_count ?? "—"}</td>
                    <td className="px-5 py-3 text-slate-600">{formatBytes(doc.file_size)}</td>
                    <td className="px-5 py-3 text-slate-600">{formatDate(doc.created_at)}</td>
                    <td className="px-5 py-3">
                      <div className="flex justify-end gap-1">
                        {doc.mime_type === PDF && (
                          <button
                            title="Pages: keep, split or rotate"
                            onClick={() => setPagesOf(doc)}
                            className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100"
                          >
                            <Files className="size-4" />
                          </button>
                        )}
                        <a
                          href={fileUrl(doc.id)}
                          target="_blank"
                          rel="noreferrer"
                          title="Open file"
                          className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100"
                        >
                          <ExternalLink className="size-4" />
                        </a>
                        <button
                          title="Process again"
                          disabled={doc.status === "processing"}
                          onClick={() => reprocess.mutate(doc.id)}
                          className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 disabled:opacity-40"
                        >
                          <RotateCw className="size-4" />
                        </button>
                        <button
                          title="Delete"
                          onClick={() =>
                            confirm(`Delete “${doc.filename}” and its indexed data?`) && remove.mutate(doc.id)
                          }
                          className="rounded-md p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="size-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
        <p className="flex items-center gap-1.5 text-xs text-slate-400">
          <ScanText className="size-3.5" /> Text is extracted page by page so every answer can cite its exact page.
        </p>
      </div>
      {merging && (
        <MergeDialog
          workspaceId={workspaceId}
          documents={selected.map((id) => documents!.find((d) => d.id === id)!).filter(Boolean)}
          onClose={() => setMerging(false)}
          onDone={finished}
        />
      )}
      {pagesOf && <PageToolsDialog document={pagesOf} onClose={() => setPagesOf(null)} onDone={finished} />}
    </>
  );
}
