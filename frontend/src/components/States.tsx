import type { ReactNode } from "react";

export function Loading({ label = "Loading" }: { label?: string }) {
  return <p className="text-sm text-muted">{label}…</p>;
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="rounded-md border border-rose-900 bg-rose-950/40 px-3 py-2 text-sm text-rose-100">
      <p>{message}</p>
      {onRetry ? (
        <button type="button" className="mt-2 underline" onClick={onRetry}>
          Try again
        </button>
      ) : null}
    </div>
  );
}

export function Empty({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-md border border-dashed border-line px-4 py-6 text-sm">
      <p className="font-medium text-ink">{title}</p>
      <p className="mt-1 text-muted">{body}</p>
    </div>
  );
}

export function PageHeader({ title, detail, action }: { title: string; detail: string; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted">{detail}</p>
      </div>
      {action}
    </div>
  );
}
