/**
 * Ascending green trend-line SVG logo mark shared between the site header and favicon design.
 */

export function BrandMark() {
  return (
    <svg
      className="brand-mark"
      viewBox="0 0 32 32"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="brand-mark-bg" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#1e293b" />
          <stop offset="100%" stopColor="#0f172a" />
        </linearGradient>
        <linearGradient id="brand-mark-line" x1="5.5" y1="23.5" x2="26.5" y2="8.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#16a34a" />
          <stop offset="100%" stopColor="#4ade80" />
        </linearGradient>
        <linearGradient id="brand-mark-area" x1="16" y1="8.5" x2="16" y2="26.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#22c55e" stopOpacity="0.28" />
          <stop offset="100%" stopColor="#22c55e" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="7" fill="url(#brand-mark-bg)" />
      <rect x="0.5" y="0.5" width="31" height="31" rx="6.5" stroke="#94a3b8" strokeOpacity="0.24" />
      <path d="M5.5 23.5L12.5 15.5L17 19.5L26.5 8.5V26.5H5.5V23.5Z" fill="url(#brand-mark-area)" />
      <path
        d="M5.5 23.5L12.5 15.5L17 19.5L26.5 8.5"
        stroke="url(#brand-mark-line)"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M21 8.5H26.5V14"
        stroke="#4ade80"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
