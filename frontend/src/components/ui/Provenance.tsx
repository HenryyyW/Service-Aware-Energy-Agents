import { useState } from 'react';
import { Link } from 'react-router-dom';
import { clsx } from 'clsx';

/**
 * Provenance block — Product Design Lead, Stage 1 content spec §3.
 *
 * A definition list of the fields that make a record reproducible: run id,
 * scenario, config hash, seed, CityLearn version, controller, provider/model,
 * weather/dataset, grid model, generated_at, app version/commit.
 *
 * Rules: missing values read `—` (never `Unknown`), every id has a copy
 * button with an accessible name, and the block collapses on narrow screens.
 */

export interface ProvenanceField {
  /** Field label, e.g. `run_id`. */
  label: string;
  /** Value; `null`/`undefined` renders as `—`. */
  value?: string | number | null;
  /** Show a copy button (for ids and hashes). */
  copyable?: boolean;
  /** Render the value as a link to the owning record. */
  href?: string;
}

export interface ProvenanceProps {
  fields: ProvenanceField[];
  title?: string;
  className?: string;
}

export function Provenance({ fields, title = 'Provenance', className }: ProvenanceProps) {
  const [copied, setCopied] = useState<string | null>(null);

  async function copyValue(label: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
      setTimeout(() => setCopied((current) => (current === label ? null : current)), 2000);
    } catch {
      // Clipboard access can be denied; the value stays selectable on screen.
    }
  }

  return (
    <details open className={clsx('glass-card p-4', className)}>
      <summary className="text-body-sm font-medium text-text cursor-pointer md:hidden">
        {title}
      </summary>
      {/* The title is an <h2>: the block sits directly under the page <h1>,
          and an <h3> there would be a heading-level skip (axe
          `heading-order`). */}
      <h2 className="text-body-sm font-medium text-text mb-3 hidden md:block">{title}</h2>
      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2">
        {fields.map((field) => {
          const missing = field.value === null || field.value === undefined || field.value === '';
          const display = missing ? '—' : String(field.value);
          return (
            <div key={field.label} className="flex items-baseline gap-2 min-w-0">
              <dt className="text-caption text-text-muted shrink-0">{field.label}</dt>
              <dd className="font-mono text-data text-text flex items-center gap-1 min-w-0">
                {field.href && !missing ? (
                  <Link
                    to={field.href}
                    className="underline underline-offset-4 hover:no-underline truncate"
                  >
                    {display}
                  </Link>
                ) : (
                  <span className={missing ? 'text-text-muted' : undefined}>{display}</span>
                )}
                {field.copyable && !missing ? (
                  <button
                    type="button"
                    onClick={() => copyValue(field.label, display)}
                    className="text-caption text-text-muted hover:text-text underline underline-offset-4 shrink-0"
                    aria-label={`Copy ${field.label}`}
                  >
                    {copied === field.label ? 'copied' : 'copy'}
                  </button>
                ) : null}
              </dd>
            </div>
          );
        })}
      </dl>
    </details>
  );
}

export default Provenance;
