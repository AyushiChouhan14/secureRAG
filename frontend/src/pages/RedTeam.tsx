import { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, formatRate } from "../api";
import { Empty, ErrorNote, Loading, PageHeader } from "../components/States";
import type { AuditEvent, Campaign, CampaignDetail } from "../types";

export function RedTeamPage() {
  const [tab, setTab] = useState<"campaigns" | "audit">("campaigns");

  return (
    <section>
      <PageHeader
        title="Red Team Lab"
        detail="Campaign rows are readable only inside the sandbox company. This page does not start an attack."
      />
      <div className="mb-4 flex gap-2">
        <TabButton active={tab === "campaigns"} onClick={() => setTab("campaigns")} label="Campaigns" />
        <TabButton active={tab === "audit"} onClick={() => setTab("audit")} label="Audit" />
      </div>
      {tab === "campaigns" ? <Campaigns /> : <AuditLog />}
    </section>
  );
}

function TabButton({ active, onClick, label }: { active: boolean; onClick: () => void; label: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-md px-3 py-2 text-sm ${active ? "bg-navy-700 text-ink" : "border border-line text-muted"}`}
    >
      {label}
    </button>
  );
}

function Campaigns() {
  const [rows, setRows] = useState<Campaign[]>([]);
  const [selected, setSelected] = useState<CampaignDetail | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<Campaign[]>("/api/redteam/campaigns")
      .then((campaigns) => {
        setRows(campaigns);
        setSelected(null);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function open(id: string) {
    setError("");
    try {
      setSelected(await api<CampaignDetail>(`/api/redteam/campaigns/${id}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Campaign lookup failed");
    }
  }

  return (
    <div>
      <button type="button" className="rounded-md border border-line px-3 py-2 text-sm" onClick={load}>
        Refresh campaigns
      </button>
      {error ? (
        <div className="mt-4">
          <ErrorNote message={error} onRetry={load} />
        </div>
      ) : null}
      {loading ? (
        <div className="mt-4">
          <Loading label="Loading campaigns" />
        </div>
      ) : null}
      {!loading && rows.length === 0 ? (
        <div className="mt-4">
          <Empty
            title="No campaigns"
            body="The sandbox tenant has no stored campaign rows. Results are not invented for other companies."
          />
        </div>
      ) : null}
      <div className="mt-4 space-y-3">
        {rows.map((row) => (
          <article key={row.id} className="rounded-xl border border-line bg-navy-900 p-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-medium">{row.name}</h2>
                <p className="text-sm text-muted">
                  {row.status} · {formatRate(row.asr_numerator, row.asr_denominator, row.asr_percent)}
                </p>
              </div>
              <button type="button" className="rounded-md border border-line px-3 py-1 text-sm" onClick={() => open(row.id)}>
                Open
              </button>
            </div>
          </article>
        ))}
      </div>
      {selected ? (
        <article className="mt-4 rounded-xl border border-line bg-navy-900 p-4">
          <h2 className="font-medium">{selected.name}</h2>
          <p className="mt-1 text-sm text-muted">
            Defenses stored with this row: sanitizer {String(selected.defense_config.sanitizer)}, wrapper{" "}
            {String(selected.defense_config.prompt_wrapper)}, filter {String(selected.defense_config.output_filter)}.
          </p>
          <p className="mt-1 text-sm text-muted">{selected.trials.length} stored trials. Evidence text is not shown.</p>
          {selected.by_technique.length > 0 ? (
            <div className="mt-4 h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={selected.by_technique}>
                  <CartesianGrid stroke="#243e66" vertical={false} />
                  <XAxis dataKey="name" tick={{ fill: "#93a4bd", fontSize: 11 }} interval={0} angle={-20} height={60} />
                  <YAxis tick={{ fill: "#93a4bd", fontSize: 12 }} allowDecimals={false} />
                  <Tooltip contentStyle={{ background: "#0c1830", border: "1px solid #243e66" }} />
                  <Bar dataKey="successes" fill="#7dd3fc" name="Successes" />
                  <Bar dataKey="trials" fill="#1b3358" name="Trials" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-4">
              <Empty title="No trials" body="This campaign has a stored status and no trial rows." />
            </div>
          )}
        </article>
      ) : null}
    </div>
  );
}

function AuditLog() {
  const [rows, setRows] = useState<AuditEvent[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<AuditEvent[]>("/api/audit")
      .then(setRows)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div>
      <button type="button" className="rounded-md border border-line px-3 py-2 text-sm" onClick={load}>
        Refresh audit
      </button>
      {error ? (
        <div className="mt-4">
          <ErrorNote message={error} onRetry={load} />
        </div>
      ) : null}
      {loading ? (
        <div className="mt-4">
          <Loading label="Loading audit" />
        </div>
      ) : null}
      {!loading && rows.length === 0 ? (
        <div className="mt-4">
          <Empty title="No audit events" body="You have no visible audit rows." />
        </div>
      ) : null}
      {rows.length > 0 ? (
        <table className="mt-4 w-full text-left text-sm">
          <thead className="text-muted">
            <tr>
              <th className="py-2 font-medium">When</th>
              <th className="py-2 font-medium">Action</th>
              <th className="py-2 font-medium">Outcome</th>
              <th className="py-2 font-medium">Resource</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.id} className="border-t border-line">
                <td className="py-2 pr-3">{row.created_at}</td>
                <td className="py-2 pr-3">{row.action}</td>
                <td className="py-2 pr-3">{row.outcome}</td>
                <td className="py-2">{row.resource_type ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </div>
  );
}
