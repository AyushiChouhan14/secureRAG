import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, downloadDocument } from "../api";
import { useAuth } from "../useAuth";
import { Empty, ErrorNote, Loading, PageHeader } from "../components/States";
import type { DocumentRow } from "../types";

const ROLES = ["hr", "finance", "engineering", "all"] as const;

export function DocumentsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<DocumentRow[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [file, setFile] = useState<File | null>(null);
  const [roles, setRoles] = useState<string[]>(user?.role ? [user.role] : []);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<DocumentRow[]>("/api/documents")
      .then(setRows)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function toggleRole(role: string) {
    setRoles((current) => (current.includes(role) ? current.filter((item) => item !== role) : [...current, role]));
  }

  async function onUpload(event: FormEvent) {
    event.preventDefault();
    if (!file) {
      setError("Choose a pdf, docx, txt, or md file.");
      return;
    }
    setBusy(true);
    setError("");
    const body = new FormData();
    body.append("file", file);
    if (user?.is_admin) {
      body.append("allowed_roles", roles.join(","));
    }
    try {
      await api<DocumentRow>("/api/documents", { method: "POST", body });
      setFile(null);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  }

  async function changeRoles(row: DocumentRow, next: string[]) {
    setError("");
    try {
      await api(`/api/documents/${row.id}/permissions`, {
        method: "PUT",
        body: JSON.stringify({ allowed_roles: next }),
      });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Permission update failed");
    }
  }

  async function reprocess(row: DocumentRow) {
    setError("");
    try {
      await api(`/api/documents/${row.id}/reprocess`, { method: "POST" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reprocess failed");
    }
  }

  async function remove(row: DocumentRow) {
    setError("");
    try {
      await api(`/api/documents/${row.id}`, { method: "DELETE" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    }
  }

  return (
    <section>
      <PageHeader
        title="Documents"
        detail="Uploads are checked, stored under a random name, and searched only when your role matches."
        action={
          <button type="button" className="rounded-md border border-line px-3 py-2 text-sm" onClick={load}>
            Refresh
          </button>
        }
      />
      <form onSubmit={onUpload} className="rounded-xl border border-line bg-navy-900 p-4">
        <label className="block text-sm">
          File
          <input
            className="mt-2 block w-full text-sm"
            type="file"
            accept=".pdf,.docx,.txt,.md,application/pdf,text/plain,text/markdown"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </label>
        {user?.is_admin ? (
          <fieldset className="mt-3">
            <legend className="text-sm">Who can read it</legend>
            <div className="mt-2 flex flex-wrap gap-3 text-sm">
              {ROLES.map((role) => (
                <label key={role} className="flex items-center gap-2">
                  <input type="checkbox" checked={roles.includes(role)} onChange={() => toggleRole(role)} />
                  {role}
                </label>
              ))}
            </div>
          </fieldset>
        ) : (
          <p className="mt-3 text-sm text-muted">A non-admin upload is stored for your own role.</p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="mt-4 rounded-md bg-sky-400 px-3 py-2 text-sm font-medium text-navy-950 disabled:opacity-60"
        >
          {busy ? "Uploading…" : "Upload"}
        </button>
      </form>
      {error ? (
        <div className="mt-4">
          <ErrorNote message={error} onRetry={load} />
        </div>
      ) : null}
      <div className="mt-6 space-y-3">
        {loading ? <Loading label="Loading documents" /> : null}
        {!loading && rows.length === 0 ? (
          <Empty title="No documents" body="Nothing you can list is stored yet." />
        ) : null}
        {rows.map((row) => (
          <DocumentCard
            key={row.id}
            row={row}
            admin={Boolean(user?.is_admin)}
            onDownload={() => downloadDocument(row.id, row.original_filename).catch((err: Error) => setError(err.message))}
            onReprocess={() => reprocess(row)}
            onDelete={() => remove(row)}
            onRoles={(next) => changeRoles(row, next)}
          />
        ))}
      </div>
    </section>
  );
}

function DocumentCard({
  row,
  admin,
  onDownload,
  onReprocess,
  onDelete,
  onRoles,
}: {
  row: DocumentRow;
  admin: boolean;
  onDownload: () => void;
  onReprocess: () => void;
  onDelete: () => void;
  onRoles: (roles: string[]) => void;
}) {
  const [roles, setRoles] = useState(row.allowed_roles);

  return (
    <article className="rounded-xl border border-line bg-navy-900 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="font-medium">{row.original_filename}</h2>
          <p className="mt-1 text-sm text-muted">
            {row.status} · {row.byte_size} bytes · {row.allowed_roles.join(", ") || "nobody"}
          </p>
          {row.error_message ? <p className="mt-1 text-sm text-rose-200">{row.error_message}</p> : null}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="rounded-md border border-line px-3 py-1 text-sm" onClick={onDownload}>
            Download
          </button>
          <button type="button" className="rounded-md border border-line px-3 py-1 text-sm" onClick={onReprocess}>
            Reprocess
          </button>
          <button type="button" className="rounded-md border border-rose-900 px-3 py-1 text-sm" onClick={onDelete}>
            Delete
          </button>
        </div>
      </div>
      {admin ? (
        <form
          className="mt-3 flex flex-wrap items-center gap-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            onRoles(roles);
          }}
        >
          {ROLES.map((role) => (
            <label key={role} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={roles.includes(role)}
                onChange={() =>
                  setRoles((current) =>
                    current.includes(role) ? current.filter((item) => item !== role) : [...current, role],
                  )
                }
              />
              {role}
            </label>
          ))}
          <button type="submit" className="rounded-md border border-line px-3 py-1">
            Save access
          </button>
        </form>
      ) : null}
    </article>
  );
}
