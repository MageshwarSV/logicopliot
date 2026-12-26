import { Fragment, type ReactNode } from "react";

export interface Column<T> {
  /** Also the column's key - keep it unique. */
  header: string;
  /** Drawn in place of `header` when given (e.g. a sort button). */
  headerNode?: ReactNode;
  /** index = the row's place in the list, from 0 (a serial number). */
  render: (row: T, index: number) => ReactNode;
  className?: string;
}

interface DataTableProps<T> {
  columns: Column<T>[];
  rows: T[];
  keyFor: (row: T) => string;
  emptyMessage?: string;
  /** Makes the whole row the target. A row carrying one obvious action does not need a button
   *  saying so — the row IS the button, which is how every list of things behaves. Controls
   *  inside a clickable row must stop the event, or Delete would also open the thing it
   *  just deleted. */
  onRowClick?: (row: T) => void;
  /** Extra classes for the header row (e.g. a tinted background). */
  headClassName?: string;
  /** A drawer under a row: drawn across the full width right below it whenever this returns
   *  something (the page keeps which rows are open). */
  renderExpanded?: (row: T) => ReactNode;
}

export function DataTable<T>({
  columns,
  rows,
  keyFor,
  emptyMessage = "Nothing here yet.",
  onRowClick,
  headClassName = "",
  renderExpanded,
}: DataTableProps<T>) {
  if (rows.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center gap-1 py-16 text-center">
        <p className="text-sm text-slate-500 dark:text-slate-400">{emptyMessage}</p>
      </div>
    );
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead>
          <tr className={`border-b border-slate-200 dark:border-slate-800 ${headClassName}`}>
            {columns.map((col) => (
              <th key={col.header} className="whitespace-nowrap px-5 py-3 font-medium text-slate-500 dark:text-slate-400">
                {col.headerNode ?? col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
          {rows.map((row, i) => {
            const drawer = renderExpanded ? renderExpanded(row) : null;
            return (
            <Fragment key={keyFor(row)}>
            <tr
              onClick={onRowClick ? () => onRowClick(row) : undefined}
              className={`transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/50 ${
                onRowClick ? "cursor-pointer" : ""
              }`}
            >
              {columns.map((col) => (
                <td key={col.header} className={`whitespace-nowrap px-5 py-3.5 text-slate-700 dark:text-slate-300 ${col.className ?? ""}`}>
                  {col.render(row, i)}
                </td>
              ))}
            </tr>
            {drawer && (
              <tr>
                <td colSpan={columns.length} className="bg-slate-50 px-5 py-4">
                  {drawer}
                </td>
              </tr>
            )}
            </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
