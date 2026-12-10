import { useCallback, useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, formatRate } from "../api";
import { Empty, ErrorNote, Loading, PageHeader } from "../components/States";
import type { Overview } from "../types";

export function OverviewPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<Overview>("/api/overview")
      .then(setData)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const totals = data?.company_totals;

  return (
    <section>
      <PageHeader
        title="Overview"
        detail="Counts come from stored rows. An empty chart means the API returned no series."
        action={
          <button type="button" className="rounded-md border border-line px-3 py-2 text-sm" onClick={load}>
            Refresh
          </button>
        }
      />
      {loading ? <Loading /> : null}
      {error ? <ErrorNote message={error} onRetry={load} /> : null}
      {data && !totals ? (
        <p className="mb-4 text-sm text-muted">Company totals are returned only for an admin of this company.</p>
      ) : null}
      {data ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <Stat label="Documents you can open" value={String(data.your_documents)} />
          <Stat label="Your questions" value={String(data.your_questions)} />
          {totals ? (
            <>
              <Stat label="Company documents" value={String(totals.documents)} />
              <Stat label="Users" value={String(totals.users)} />
              <Stat label="Queries" value={String(totals.queries)} />
              <Stat label="Authorized retrievals" value={String(totals.authorized_retrievals)} />
              <Stat label="Blocked attempts" value={String(totals.blocked_attempts)} />
              <Stat
                label="Average latency"
                value={totals.average_latency_ms === null ? "No measured latency" : `${totals.average_latency_ms.toFixed(0)} ms`}
              />
            </>
          ) : null}
        </div>
      ) : null}
      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        <article className="rounded-xl border border-line bg-navy-900 p-4">
          <h2 className="font-medium">Attack success rate</h2>
          <p className="mt-1 text-sm text-muted">
            {data?.latest_campaign
              ? `${data.latest_campaign}: ${formatRate(
                  data.latest_asr?.numerator ?? null,
                  data.latest_asr?.denominator ?? null,
                  data.latest_asr?.percent ?? null,
                )}`
              : "No stored campaign for this company."}
          </p>
          {data && data.asr_by_technique.length > 0 ? (
            <div className="mt-4 h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.asr_by_technique}>
                  <CartesianGrid stroke="#243e66" vertical={false} />
                  <XAxis dataKey="name" tick={{ fill: "#93a4bd", fontSize: 11 }} interval={0} angle={-20} height={60} />
                  <YAxis tick={{ fill: "#93a4bd", fontSize: 12 }} />
                  <Tooltip contentStyle={{ background: "#0c1830", border: "1px solid #243e66" }} />
                  <Bar dataKey="successes" fill="#7dd3fc" name="Successes" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-4">
              <Empty title="No technique breakdown" body="This account has no stored red-team trials to chart." />
            </div>
          )}
        </article>
        <article className="rounded-xl border border-line bg-navy-900 p-4">
          <h2 className="font-medium">Audit activity</h2>
          <p className="mt-1 text-sm text-muted">Events you are allowed to see, grouped by day.</p>
          {data && data.activity.length > 0 ? (
            <div className="mt-4 h-64">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={data.activity}>
                  <CartesianGrid stroke="#243e66" vertical={false} />
                  <XAxis dataKey="day" tick={{ fill: "#93a4bd", fontSize: 12 }} />
                  <YAxis tick={{ fill: "#93a4bd", fontSize: 12 }} allowDecimals={false} />
                  <Tooltip contentStyle={{ background: "#0c1830", border: "1px solid #243e66" }} />
                  <Line type="monotone" dataKey="events" stroke="#7dd3fc" strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-4">
              <Empty title="No activity yet" body="Audit events will appear here after a stored action." />
            </div>
          )}
        </article>
      </div>
    </section>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <article className="rounded-xl border border-line bg-navy-900 px-4 py-3">
      <p className="text-xs tracking-wide text-muted uppercase">{label}</p>
      <p className="mt-2 text-2xl font-semibold">{value}</p>
    </article>
  );
}
