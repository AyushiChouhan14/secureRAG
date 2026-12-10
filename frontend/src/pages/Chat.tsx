import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api } from "../api";
import { Empty, ErrorNote, Loading, PageHeader } from "../components/States";
import type { ChatTurn } from "../types";

export function ChatPage() {
  const [history, setHistory] = useState<ChatTurn[]>([]);
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api<ChatTurn[]>("/api/chat/history")
      .then(setHistory)
      .catch((err: Error) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const text = question.trim();
    if (!text) {
      setError("Enter a question first.");
      return;
    }
    setSending(true);
    setError("");
    try {
      const turn = await api<ChatTurn>("/api/chat", {
        method: "POST",
        body: JSON.stringify({ question: text }),
      });
      setHistory((current) => [turn, ...current]);
      setQuestion("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "The question failed");
    } finally {
      setSending(false);
    }
  }

  return (
    <section>
      <PageHeader
        title="Secure Chat"
        detail="Answers use documents your company and role may read. The server applies every defense."
      />
      <form onSubmit={onSubmit} className="rounded-xl border border-line bg-navy-900 p-4">
        <label className="block text-sm" htmlFor="question">
          Question
        </label>
        <textarea
          id="question"
          className="mt-2 min-h-24 w-full rounded-md border border-line bg-navy-950 px-3 py-2"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
        />
        <button
          type="submit"
          disabled={sending}
          className="mt-3 rounded-md bg-sky-400 px-3 py-2 text-sm font-medium text-navy-950 disabled:opacity-60"
        >
          {sending ? "Asking…" : "Ask"}
        </button>
      </form>
      {error ? (
        <div className="mt-4">
          <ErrorNote message={error} />
        </div>
      ) : null}
      <div className="mt-6 space-y-4">
        {loading ? <Loading label="Loading history" /> : null}
        {!loading && history.length === 0 ? (
          <Empty title="No questions yet" body="Your own history is empty. Other people's questions stay hidden." />
        ) : null}
        {history.map((turn) => (
          <article key={turn.id} className="rounded-xl border border-line bg-navy-900 p-4">
            <p className="text-xs text-muted">
              {turn.created_at} · {turn.outcome} · {turn.llm_provider}
            </p>
            <p className="mt-2 font-medium">{turn.question}</p>
            <p className="mt-2 whitespace-pre-wrap text-sm">{turn.answer}</p>
            {turn.citations.length > 0 ? (
              <ul className="mt-3 text-sm text-accent">
                {turn.citations.map((citation) => (
                  <li key={citation}>{citation}</li>
                ))}
              </ul>
            ) : null}
          </article>
        ))}
      </div>
    </section>
  );
}
