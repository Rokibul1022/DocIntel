"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { AlertIcon, CheckIcon, CrossIcon } from "@/components/Icons";
import { send } from "@/lib/client";
import { fieldLabel, trimDecimal } from "@/lib/format";
import type { Field, Invoice, Issue } from "@/lib/types";
import { button, card, input, label, muted } from "@/lib/ui";
import { confidenceLevel } from "@/lib/visual";

const FIELDS: { name: string; type?: string }[] = [
  { name: "invoice_number" },
  { name: "invoice_date", type: "date" },
  { name: "supplier_name" },
  { name: "customer_name" },
  { name: "subtotal" },
  { name: "tax" },
  { name: "total" },
  { name: "currency" },
];
const LINE_KEYS = ["description", "quantity", "unit_price", "amount"] as const;
// Fixed widths keep long numbers readable; the description takes what is left.
const lineHead = "py-2 pr-2 text-left text-xs font-semibold uppercase tracking-wide text-neutral-500";
const LINE_WIDTHS = { description: "", quantity: "w-20", unit_price: "w-28", amount: "w-32" };
type Line = Record<(typeof LINE_KEYS)[number], string>;

function toLines(invoice: Invoice): Line[] {
  return invoice.line_items.map((line) => ({
    description: line.description ?? "",
    quantity: trimDecimal(line.quantity),
    unit_price: trimDecimal(line.unit_price, 2),
    amount: line.amount ?? "",
  }));
}

function Messages({ issues }: { issues: Issue[] }) {
  return issues.map((issue, index) => {
    const serious = issue.severity === "error";
    const Mark = serious ? CrossIcon : AlertIcon;
    return (
      <p
        key={index}
        className={`flex animate-pop items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
          serious ? "border-bad/30 bg-bad-soft" : "border-warn/40 bg-warn-soft"
        }`}
      >
        <Mark className={`mt-px size-3.5 ${serious ? "text-bad" : "text-[#a86f00]"}`} />
        <span>
          <span className="font-semibold">{serious ? "Error" : "Warning"}</span> {issue.message}{" "}
          <span className="text-neutral-500">{issue.rule}</span>
        </span>
      </p>
    );
  });
}

/** A short bar for the model's confidence, with the percentage written beside it. */
function Confidence({ value }: { value: number }) {
  const percent = Math.round(value * 100);
  const low = confidenceLevel(value) === "low";
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span aria-hidden className="inline-block h-1.5 w-14 overflow-hidden rounded-full bg-brand-100">
        <span
          className={`block h-full origin-left animate-grow rounded-full ${low ? "bg-warn" : "bg-brand-500"}`}
          style={{ width: `${percent}%` }}
        />
      </span>
      {low && <AlertIcon className="size-3 text-[#a86f00]" />}
      {percent}% confidence
    </span>
  );
}

function Source({ field }: { field: Field }) {
  if (field.flags.includes("manual_correction")) {
    return (
      <p className="flex items-center gap-1.5 text-xs text-neutral-600">
        <CheckIcon className="size-3.5 text-good" />
        Corrected by hand
      </p>
    );
  }
  return (
    <div className="space-y-1 text-xs text-neutral-500">
      {field.evidence && (
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="rounded bg-brand-50 px-1.5 py-0.5 text-neutral-700">
            “{field.evidence}”
          </span>
          {field.page ? <span>page {field.page}</span> : null}
          <Confidence value={field.confidence} />
        </p>
      )}
      {field.rejected_value && <p>Removed value: {field.rejected_value}</p>}
      {field.note && <p>{field.note}</p>}
    </div>
  );
}

export function InvoiceEditor({ documentId, invoice }: { documentId: string; invoice: Invoice }) {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(FIELDS.map(({ name }) => [name, invoice.fields[name]?.value ?? ""])),
  );
  const [lines, setLines] = useState(() => toLines(invoice));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const changedFields = FIELDS.filter(
    ({ name }) => values[name] !== (invoice.fields[name]?.value ?? ""),
  );
  const linesChanged = JSON.stringify(lines) !== JSON.stringify(toLines(invoice));
  const changed = changedFields.length > 0 || linesChanged;

  const issuesFor = (name: string) => invoice.validation_errors.filter((i) => i.field === name);
  const shown = new Set<string>(FIELDS.map((f) => f.name));
  const otherIssues = invoice.validation_errors.filter(
    (issue) => !issue.field || !shown.has(issue.field),
  );

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const body: Record<string, unknown> = {};
    for (const { name } of changedFields) {
      const value = values[name].trim();
      body[name] = value === "" ? null : name === "currency" ? value.toUpperCase() : value;
    }
    if (linesChanged) {
      body.line_items = lines.map((line) =>
        Object.fromEntries(LINE_KEYS.map((key) => [key, line[key].trim() || null])),
      );
    }
    try {
      await send(`documents/${documentId}/result?invoice_index=${invoice.invoice_index}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      router.refresh();
    } catch (failure) {
      setError((failure as Error).message);
      setBusy(false);
    }
  }

  function setLine(index: number, key: keyof Line, value: string) {
    setLines(lines.map((line, other) => (other === index ? { ...line, [key]: value } : line)));
  }

  /** Mark inputs that have a problem, or that the user has changed. */
  function fieldStyle(name: string) {
    if (changedFields.some((field) => field.name === name)) return "border-brand-500 bg-brand-50";
    const found = issuesFor(name);
    if (found.some((issue) => issue.severity === "error")) return "border-bad/60";
    return found.length > 0 ? "border-warn" : "";
  }

  return (
    <form onSubmit={save} className="space-y-6">
      {otherIssues.length > 0 && (
        <div className="space-y-2">
          <Messages issues={otherIssues} />
        </div>
      )}

      <div className={`${card} divide-y divide-brand-50 px-4`}>
        {FIELDS.map(({ name, type }, index) => (
          <div
            key={name}
            className="stagger grid gap-x-4 gap-y-1 py-3 sm:grid-cols-[9rem_1fr]"
            style={{ "--i": index } as React.CSSProperties}
          >
            <label htmlFor={name} className={`${label} pt-2.5`}>
              {fieldLabel(name)}
            </label>
            <div className="space-y-1.5">
              <input
                id={name}
                type={type ?? "text"}
                value={values[name]}
                placeholder="Not found"
                onChange={(event) => setValues({ ...values, [name]: event.target.value })}
                className={`${input} ${fieldStyle(name)}`}
              />
              {invoice.fields[name] && <Source field={invoice.fields[name]} />}
              <Messages issues={issuesFor(name)} />
            </div>
          </div>
        ))}
      </div>

      <div className={`${card} space-y-3 p-4`}>
        <h3 className={label}>Line items</h3>
        {lines.length === 0 ? (
          <p className={muted}>No line items were found.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[38rem] table-fixed border-collapse">
              <thead>
                <tr className="border-b border-brand-100">
                  <th className={`${lineHead} w-8`}>#</th>
                  {LINE_KEYS.map((key) => (
                    <th key={key} className={`${lineHead} ${LINE_WIDTHS[key]}`}>
                      {fieldLabel(key)}
                    </th>
                  ))}
                  <th className="w-9" />
                </tr>
              </thead>
              <tbody>
                {lines.map((line, index) => (
                  <tr
                    key={index}
                    className="stagger border-b border-brand-50 transition-colors last:border-0 hover:bg-brand-50/50"
                    style={{ "--i": index } as React.CSSProperties}
                  >
                    <td className="py-1.5 pr-2 text-sm text-neutral-500 first:pl-1">{index + 1}</td>
                    {LINE_KEYS.map((key) => (
                      <td key={key} className="py-1.5 pr-2">
                        <input
                          aria-label={`Line ${index + 1} ${fieldLabel(key)}`}
                          value={line[key]}
                          onChange={(event) => setLine(index, key, event.target.value)}
                          className={`${input} px-2! py-1.5! ${key === "description" ? "" : "text-right tabular-nums"}`}
                        />
                      </td>
                    ))}
                    <td className="py-1.5">
                      <button
                        type="button"
                        className="rounded-full p-1.5 text-neutral-400 transition hover:bg-bad-soft hover:text-bad"
                        onClick={() => setLines(lines.filter((_, other) => other !== index))}
                        aria-label={`Remove line ${index + 1}`}
                      >
                        <CrossIcon className="size-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <button
          type="button"
          className="text-sm font-medium text-brand-700 transition hover:text-brand-500"
          onClick={() =>
            setLines([...lines, { description: "", quantity: "", unit_price: "", amount: "" }])
          }
        >
          + Add line
        </button>
        <div className="space-y-2">
          <Messages
            issues={invoice.validation_errors.filter((i) => i.field?.startsWith("line_items["))}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <button type="submit" className={button} disabled={!changed || busy}>
          <CheckIcon />
          {busy ? "Saving…" : "Save corrections"}
        </button>
        {error && (
          <p role="alert" className="animate-pop rounded-lg bg-bad-soft px-3 py-2 text-sm">
            {error}
          </p>
        )}
      </div>
    </form>
  );
}
