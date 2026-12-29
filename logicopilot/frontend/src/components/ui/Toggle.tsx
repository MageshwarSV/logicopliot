interface ToggleProps {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  /** Read by screen readers only - the switch itself carries no visible label. */
  label: string;
  /** Writes the state on the switch: a green "On" or a red "Off". For a row where Off means that work
   *  has stopped (a branch's ERP login), so it is seen from across the page. */
  showState?: boolean;
}

/** A standard on/off switch, not a checkbox - used wherever ONE row among many needs its own
 *  independent on/off state (a single mailbox's poll switch, say) rather than a page-level
 *  action button. */
export function Toggle({ checked, onChange, disabled, label, showState = false }: ToggleProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={`relative inline-flex ${showState ? "h-8 w-20" : "h-6 w-11"} shrink-0 items-center rounded-full transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-600 disabled:cursor-not-allowed disabled:opacity-50 ${
        checked ? (showState ? "bg-emerald-600" : "bg-emerald-500") : showState ? "bg-rose-600" : "bg-slate-300 dark:bg-slate-700"
      }`}
    >
      {showState && (
        <span aria-hidden className={`absolute text-sm font-semibold text-white ${checked ? "left-3.5" : "right-3.5"}`}>
          {checked ? "On" : "Off"}
        </span>
      )}
      <span
        className={`inline-block transform rounded-full bg-white shadow transition-transform ${showState ? "h-6 w-6" : "h-4 w-4"} ${
          checked ? (showState ? "translate-x-13" : "translate-x-6") : "translate-x-1"
        }`}
      />
    </button>
  );
}
