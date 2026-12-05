/**
 * Reusable table pagination bar displaying the visible item range, previous/next controls,
 * and compact page-number buttons with ellipsis collapsing for large result sets.
 */

import { number } from "./format";

interface Props {
  page: number;
  pageSize: number;
  totalItems: number;
  itemLabel?: string;
  onPageChange: (nextPage: number) => void;
}

/** Compute visible page numbers with `"ellipsis"` markers when total pages exceed 7. */
function pageItems(current: number, total: number): Array<number | "ellipsis"> {
  if (total <= 7) {
    return Array.from({ length: total }, (_, index) => index + 1);
  }
  const items: Array<number | "ellipsis"> = [1];
  const start = Math.max(2, current - 1);
  const end = Math.min(total - 1, current + 1);

  if (start > 2) items.push("ellipsis");
  for (let p = start; p <= end; p += 1) {
    items.push(p);
  }
  if (end < total - 1) items.push("ellipsis");
  items.push(total);
  return items;
}

/** Render a bottom pagination footer aligned to the table card's outer padding. */
export function Pagination({
  page,
  pageSize,
  totalItems,
  itemLabel = "只",
  onPageChange,
}: Props) {
  const totalPages = Math.ceil(totalItems / pageSize);
  if (totalPages <= 1) return null;

  const safePage = Math.min(Math.max(1, page), totalPages);
  const start = (safePage - 1) * pageSize + 1;
  const end = Math.min(safePage * pageSize, totalItems);
  const items = pageItems(safePage, totalPages);

  return (
    <nav className="table-pagination" aria-label="表格分页">
      <span className="pagination-summary">
        显示第 {number.format(start)}–{number.format(end)} {itemLabel}，共 {number.format(totalItems)} {itemLabel}
      </span>
      <div className="pagination-controls">
        <button
          type="button"
          className="pagination-btn"
          disabled={safePage <= 1}
          onClick={() => onPageChange(safePage - 1)}
        >
          上一页
        </button>
        {items.map((item, index) =>
          item === "ellipsis" ? (
            <span key={`ellipsis-${index}`} className="pagination-ellipsis" aria-hidden="true">
              …
            </span>
          ) : (
            <button
              key={item}
              type="button"
              className="pagination-btn pagination-page"
              aria-current={item === safePage ? "page" : undefined}
              onClick={() => onPageChange(item)}
            >
              {item}
            </button>
          ),
        )}
        <button
          type="button"
          className="pagination-btn"
          disabled={safePage >= totalPages}
          onClick={() => onPageChange(safePage + 1)}
        >
          下一页
        </button>
      </div>
    </nav>
  );
}
