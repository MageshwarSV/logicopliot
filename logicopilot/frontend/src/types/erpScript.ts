export interface ErpStep {
  action: "navigate" | "click" | "fill" | "select" | "wait" | "submit" | "scroll" | string;
  selector?: string | null;
  value?: string | null;
  field_label?: string | null; // template field mapped into this input
  prompt?: string | null; // AI rule: decide the value at run time from the job's data
  goal?: string | null; // AI step: natural-language goal for AI to pick what to click
  frames?: string[] | null; // iframe chain (top -> innermost) the element lives in
  options?: string[] | null; // captured dropdown options
  description?: string | null;
  /** Line-item fields only. An ERP form rarely takes a whole table in one box:
   *  "all_at_once" puts every value in this input joined by `join_with`;
   *  "per_row" types value 1, replays `row_steps`, types value 2, replays `row_steps`, …
   *  and runs `end_steps` once after the last value. `row_steps` is recorded by doing ONE
   *  row, so the same block replays for however many rows a job turns out to have. */
  /** get_text: the key this value is stored under in job.erp_captured (e.g. "be_number"). */
  capture_as?: string | null;
  /** wait_for / wait_gone: seconds before giving up. Default 20. */
  timeout?: number | string | null;
  /** dialog: text to type into a prompt() box. Empty for alert/confirm. */
  prompt_text?: string | null;
  /** dialog: the native kind seen while recording - alert (OK only), confirm (OK/Cancel),
   *  or prompt (OK/Cancel + text box) - so the recorded step shows the real buttons. */
  dialog_type?: string | null;
  /** "Pick data" steps: what kind of thing is being read out, and the description the
   *  operator sees beside it on their Completed screen. */
  capture_kind?: "value" | "text" | "document" | null;
  capture_description?: string | null;
  /** Where the picked value is needed. "internal" = reusable as [[label]] in a later step but
   *  hidden from the operator; "output" = shown to the operator only; "both" = default.
   *  A "screenshot" step (the success screenshot) reuses this same field as a plain eye
   *  toggle - "both" (shown, the default) or "internal" (hidden) - "output" has no extra
   *  meaning there since a screenshot is never reused as a [[label]] value. */
  capture_usage?: "internal" | "output" | "both" | null;
  /** download: keep the file in this sub-folder of the job's ERP files (e.g. "checklist"). */
  save_folder?: string | null;
  /** fill: key pressed in the box right after typing ("Tab" / "Enter") instead of just leaving
   *  it - for lookup boxes that only resolve on that key. */
  commit_key?: string | null;
  /** Where inside the element to click, as a fraction of its width and height. Recorded from
   *  where the Super Admin actually pressed. Absent = the centre, which is right for a button
   *  and wrong for a table row, whose centre is whatever column sits in the middle. */
  click_fx?: number | null;
  click_fy?: number | null;
  /** Optional step: if its element isn't on screen, skip it instead of failing the run.
   *  For screens that only appear sometimes — a "previous session was cleared" warning, an
   *  "are you sure?" confirm, a new-version notice. Recorded as an ordinary click, each of
   *  those breaks every run where it does NOT appear. */
  is_optional?: boolean | null;
  /** On a `dialog` step with is_optional: a REAL job met this alert with no step for it, pressed
   *  the default button, and wrote this "if this alert comes" step in by itself. */
  auto_added?: boolean | null;
  /** Strip the element's `disabled` state (JS, best-effort) right before a click/double_click -
   *  for a control that starts disabled until something the script never does would normally
   *  enable it (e.g. a dependent dropdown auto-filled and locked when there's only one option).
   *  Playwright otherwise just waits out the full click timeout on a disabled element. */
  force_enable?: boolean | null;
  /** This button closes the form's boxes itself (Update on a list of lines) - that is normal, the
   *  run goes on. Without it, a form whose boxes are nearly all locked stops the run. */
  locks_ok?: boolean | null;
  /** Pressed again (twice at most) when the ERP answered with nothing and the success check finds no number. */
  press_again?: boolean | null;
  /** 🧠 AI zone: on a MANUAL job the AI may take over only inside these steps (when a step's
   *  element is not on screen, the AI clears whatever is in the way). Outside them the step is
   *  just skipped. Auto ERP jobs let the AI take over anywhere regardless. */
  ai_zone?: boolean | null;
  /** Switched off (eye closed): kept in the script, skipped on every run. */
  disabled?: boolean | null;
  /** Recording only: the Manual Entry example, typed while recording / replaying when the
   *  template has none (a script with no template). Never used on a real run. */
  sample?: string | null;
  /** "Fill in the same row" (a fill step): the field whose value finds the table row
   *  (e.g. Part No), the heading of the column whose box gets this step's value (e.g. Exbond
   *  Quantity), and the key's recording example. */
  row_key?: string | null;
  row_column?: string | null;
  row_key_sample?: string | null;
  /** Tick the matched row's checkbox too. The step repeats for every line (key, value). */
  row_tick?: boolean | null;
  /** AI-rule step, recording only: the answer the recorder / replay use instead of asking the
   *  AI. A real run always asks the AI. */
  example_result?: string | null;
  /** This step is THE success signal — the text/element proving the ERP accepted the entry.
   *  Passes -> job completed. Fails -> the screen is diagnosed by AI and the job is failed. */
  is_success_check?: boolean | null;
  /** Text the ERP must show after this step (e.g. "Excel Uploaded Successfully.") before the run
   *  goes on; not shown within must_see_wait seconds (default 60) = the entry is Failed there. */
  must_see?: string | null;
  must_see_wait?: number | null;
  /** Work out the number to type: the value's n-th number (1 = first), divided by `divide_by`. */
  take_number?: number | null;
  divide_by?: number | null;
  multi_mode?: "all_at_once" | "per_row" | null;
  join_with?: string | null;
  row_steps?: ErpStep[] | null;
  end_steps?: ErpStep[] | null;
  /** This step is the CHECKPOINT — login and navigation are done, the entry screen is up. */
  is_checkpoint?: boolean | null;
  /** action "if_else": test the screen, run ONE of two recorded sequences, then carry on.
   *  cond "text" (default): the value (field_label / value) is on screen as exact text, in any
   *  frame. cond "element": `selector` is on screen. `timeout` = seconds to keep looking.
   *  *_goto = step number (1-based) to continue at afterwards; empty = the next step. */
  cond?: "text" | "element" | null;
  /** Also the steps of action "each_item": run once for every choice of the dropdown `selector`
   *  points at, or for every row it matches. */
  then_steps?: ErpStep[] | null;
  else_steps?: ErpStep[] | null;
  then_goto?: number | null;
  else_goto?: number | null;
}

export interface ErpScript {
  id: string;
  tenant_id: string;
  name: string;
  url: string;
  has_login: boolean;
  login_username: string | null;
  template_ids: string[] | null;
  steps: ErpStep[] | null;
  status: string; // draft | ready
  notes: string | null;
  /** 0-based index of the step marked as the checkpoint; null = no checkpoint. */
  checkpoint_index: number | null;
  /** Reuse the logged-in session reached at the checkpoint for the next job. */
  stay_open: boolean;
  /** Job field naming the ERP branch - routes each job to that branch's always-on login. */
  branch_field?: string | null;
  /** Job action: a button with this label on finished jobs of action_template_ids ("Get checklist").
   *  Not an entry script - see app/core/job_actions.py. */
  action_label?: string | null;
  action_template_ids?: string[] | null;
}
