/**
 * Shared page header shell rendering an optional back link, title + subtitle, and a
 * right-aligned KPI metadata strip used across both industry leaderboards and market scan.
 */

import type { ReactNode } from "react";
import { Link } from "react-router";

export interface PageMetaItem {
  label: string;
  value: ReactNode;
  valueClassName?: string;
}

interface Props {
  title: string;
  subtitle: ReactNode;
  meta: PageMetaItem[];
  back?: { to: string; label: string };
}

/** Consistent top header framing title, description, optional breadcrumb, and key metrics. */
export function PageHeader({ title, subtitle, meta, back }: Props) {
  return (
    <>
      {back && (
        <Link className="back-link" to={back.to}>
          <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path
              d="M10 3.5L5.5 8L10 12.5"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span>{back.label}</span>
        </Link>
      )}
      <section className="page-heading">
        <div className="page-heading-copy">
          <h1>{title}</h1>
          <p className="page-subtitle">{subtitle}</p>
        </div>
        {meta.length > 0 && (
          <dl className="market-meta">
            {meta.map((item) => (
              <div key={item.label} className="market-meta-item">
                <dt>{item.label}</dt>
                <dd className={item.valueClassName}>{item.value}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
    </>
  );
}
