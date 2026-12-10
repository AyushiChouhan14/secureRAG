import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { useAuth } from "../useAuth";
import { Empty, ErrorNote, Loading, PageHeader } from "../components/States";
import type { ManagedUser } from "../types";

const ROLES = ["hr", "finance", "engineering"] as const;

export function UsersPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<ManagedUser[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<(typeof ROLES)[number]>("engineering");
  const [isAdmin, setIsAdmin] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<ManagedUser[]>("/api/users")
      .then(setRows)
      .catch((err: Error) => {
        setRows([]);
        setError(err.message);
      })
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function onCreate(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/users", {
        method: "POST",
        body: JSON.stringify({
          email,
          display_name: displayName,
          password,
          role,
          is_admin: isAdmin,
        }),
      });
      setEmail("");
      setDisplayName("");
      setPassword("");
      setIsAdmin(false);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function saveRole(person: ManagedUser, nextRole: string, nextAdmin: boolean) {
    setError("");
    try {
      await api(`/api/users/${person.id}/role`, {
        method: "PUT",
        body: JSON.stringify({ role: nextRole, is_admin: nextAdmin }),
      });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Role update failed");
    }
  }

  async function saveActive(person: ManagedUser, isActive: boolean) {
    setError("");
    try {
      await api(`/api/users/${person.id}/active`, {
        method: "PUT",
        body: JSON.stringify({ is_active: isActive }),
      });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Status update failed");
    }
  }

  return (
    <section>
      <PageHeader
        title="Users & Access"
        detail="Admins manage people in their own company. An admin flag does not grant document text."
        action={
          <button type="button" className="rounded-md border border-line px-3 py-2 text-sm" onClick={load}>
            Refresh
          </button>
        }
      />
      {user?.is_admin ? (
        <form onSubmit={onCreate} className="grid gap-3 rounded-xl border border-line bg-navy-900 p-4 md:grid-cols-2">
          <label className="text-sm">
            Email
            <input
              className="mt-1 w-full rounded-md border border-line bg-navy-950 px-3 py-2"
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              required
            />
          </label>
          <label className="text-sm">
            Display name
            <input
              className="mt-1 w-full rounded-md border border-line bg-navy-950 px-3 py-2"
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              required
            />
          </label>
          <label className="text-sm">
            Password
            <input
              className="mt-1 w-full rounded-md border border-line bg-navy-950 px-3 py-2"
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
            />
          </label>
          <label className="text-sm">
            Role
            <select
              className="mt-1 w-full rounded-md border border-line bg-navy-950 px-3 py-2"
              value={role}
              onChange={(event) => setRole(event.target.value as (typeof ROLES)[number])}
            >
              {ROLES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={isAdmin} onChange={(event) => setIsAdmin(event.target.checked)} />
            Admin
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded-md bg-sky-400 px-3 py-2 text-sm font-medium text-navy-950 disabled:opacity-60"
          >
            {busy ? "Creating…" : "Create user"}
          </button>
        </form>
      ) : null}
      {error ? (
        <div className="mt-4">
          <ErrorNote message={error} onRetry={load} />
        </div>
      ) : null}
      <div className="mt-6 space-y-3">
        {loading ? <Loading label="Loading users" /> : null}
        {!loading && rows.length === 0 && !error ? (
          <Empty title="No users" body="The user list is empty." />
        ) : null}
        {rows.map((person) => (
          <UserCard
            key={person.id}
            person={person}
            self={person.id === user?.id}
            onRole={saveRole}
            onActive={saveActive}
          />
        ))}
      </div>
    </section>
  );
}

function UserCard({
  person,
  self,
  onRole,
  onActive,
}: {
  person: ManagedUser;
  self: boolean;
  onRole: (person: ManagedUser, role: string, isAdmin: boolean) => void;
  onActive: (person: ManagedUser, isActive: boolean) => void;
}) {
  const [role, setRole] = useState(person.role);
  const [isAdmin, setIsAdmin] = useState(person.is_admin);

  return (
    <article className="rounded-xl border border-line bg-navy-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-medium">{person.display_name}</h2>
          <p className="text-sm text-muted">
            {person.email} · {person.is_active ? "active" : "inactive"}
            {self ? " · you" : ""}
          </p>
        </div>
        <button
          type="button"
          className="rounded-md border border-line px-3 py-1 text-sm"
          onClick={() => onActive(person, !person.is_active)}
        >
          {person.is_active ? "Deactivate" : "Activate"}
        </button>
      </div>
      <form
        className="mt-3 flex flex-wrap items-center gap-3 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          onRole(person, role, isAdmin);
        }}
      >
        <select
          className="rounded-md border border-line bg-navy-950 px-3 py-1"
          value={role}
          onChange={(event) => setRole(event.target.value)}
        >
          {ROLES.map((item) => (
            <option key={item} value={item}>
              {item}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={isAdmin} onChange={(event) => setIsAdmin(event.target.checked)} />
          Admin
        </label>
        <button type="submit" className="rounded-md border border-line px-3 py-1">
          Save role
        </button>
      </form>
    </article>
  );
}
