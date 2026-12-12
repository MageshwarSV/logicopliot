import {
  forwardRef,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

interface FieldProps {
  label: string;
  error?: string;
  /** Rendered inside the input's own box, pinned to the right - e.g. a show/hide password
   *  toggle. Positioned against the input itself (a dedicated wrapper around just that
   *  element), not the label above it, so it stays correctly placed whether or not an error
   *  message is showing below. */
  trailingAdornment?: ReactNode;
}

export const Input = forwardRef<HTMLInputElement, FieldProps & InputHTMLAttributes<HTMLInputElement>>(
  ({ label, error, trailingAdornment, className = "", id, ...rest }, ref) => {
    const inputId = id ?? label.toLowerCase().replace(/\s+/g, "-");
    return (
      <div className="flex flex-col gap-1.5">
        <label htmlFor={inputId} className="text-sm font-medium text-slate-700 dark:text-slate-300">
          {label}
        </label>
        <div className="relative w-full">
          <input
            ref={ref}
            id={inputId}
            className={`w-full rounded-lg border px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition-shadow focus:ring-2 focus:ring-brand-500/30 dark:text-slate-100 dark:placeholder:text-slate-500 ${
              error
                ? "border-rose-400 focus:border-rose-500"
                : "border-slate-200 bg-white focus:border-brand-500 dark:border-slate-700 dark:bg-slate-900"
            } ${trailingAdornment ? "pr-10" : ""} ${className}`}
            {...rest}
          />
          {trailingAdornment && (
            <div className="absolute inset-y-0 right-2 flex items-center">{trailingAdornment}</div>
          )}
        </div>
        {error && <p className="text-sm text-rose-600 dark:text-rose-400">{error}</p>}
      </div>
    );
  },
);
Input.displayName = "Input";

interface SelectFieldProps extends FieldProps, SelectHTMLAttributes<HTMLSelectElement> {}

export const Select = forwardRef<HTMLSelectElement, SelectFieldProps>(
  ({ label, error, className = "", id, children, ...rest }, ref) => {
    const selectId = id ?? label.toLowerCase().replace(/\s+/g, "-");
    return (
      <div className="flex flex-col gap-1.5">
        <label htmlFor={selectId} className="text-sm font-medium text-slate-700 dark:text-slate-300">
          {label}
        </label>
        <select
          ref={ref}
          id={selectId}
          className={`rounded-lg border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 outline-none transition-shadow focus:border-brand-500 focus:ring-2 focus:ring-brand-500/30 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 ${className}`}
          {...rest}
        >
          {children}
        </select>
        {error && <p className="text-sm text-rose-600 dark:text-rose-400">{error}</p>}
      </div>
    );
  },
);
Select.displayName = "Select";

interface TextareaFieldProps extends FieldProps, TextareaHTMLAttributes<HTMLTextAreaElement> {
  /** Shown under the box in small grey text - what to write and an example. */
  hint?: ReactNode;
}

/** A labelled multi-line text box, styled like Input (light mode only). */
export const Textarea = forwardRef<HTMLTextAreaElement, TextareaFieldProps>(
  ({ label, error, hint, className = "", id, rows = 4, ...rest }, ref) => {
    const areaId = id ?? label.toLowerCase().replace(/\s+/g, "-");
    return (
      <div className="flex flex-col gap-1.5">
        <label htmlFor={areaId} className="text-sm font-medium text-slate-700">
          {label}
        </label>
        <textarea
          ref={ref}
          id={areaId}
          rows={rows}
          className={`w-full rounded-lg border px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition-shadow focus:ring-2 focus:ring-brand-500/30 ${
            error ? "border-rose-400 focus:border-rose-500" : "border-slate-200 bg-white focus:border-brand-500"
          } ${className}`}
          {...rest}
        />
        {hint && !error && <p className="text-xs text-slate-500">{hint}</p>}
        {error && <p className="text-sm text-rose-600">{error}</p>}
      </div>
    );
  },
);
Textarea.displayName = "Textarea";
