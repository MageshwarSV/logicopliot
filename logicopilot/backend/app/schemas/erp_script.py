from pydantic import BaseModel, ConfigDict


class ErpStep(BaseModel):
    action: str  # navigate | click | fill | select | wait | submit
    selector: str | None = None
    value: str | None = None
    field_label: str | None = None  # template field mapped to this input (a data "pill")
    # select only: several job fields that may hold the answer, tried in order at run time -
    # the first whose value one of the dropdown's options actually holds is picked (see
    # browser._pick_select_value). E.g. ["branch_name", "Destination"] for the ERP's
    # organisation Address dropdown, named after a customer's own branches ("3 (3)") or,
    # for a forwarder, after ours ("CHENNAI").
    value_fields: list[str] | None = None
    prompt: str | None = None  # AI rule: decide the value at run time from the job's data
    goal: str | None = None  # AI step: natural-language goal for AI to pick what to click
    frames: list[str] | None = None  # iframe chain (top -> innermost) the element lives in
    options: list[str] | None = None  # captured dropdown options
    description: str | None = None

    # --- line-item fields ("multiple values in this document") -------------------------
    # A field marked multi-value yields one value per table row, and an ERP form almost never
    # takes them in a single box: you type row 1, click across to the next input or an "add
    # row" button, type row 2, and so on, then a final action closes the table. So a step
    # bound to such a field records HOW to enter many values, not just where.
    #   all_at_once — put every value in this one input, joined by `join_with`.
    #   per_row     — type value 1, replay `row_steps`, type value 2, replay `row_steps`, …
    #                 and after the last value replay `end_steps` once.
    # The Super Admin records `row_steps` by performing ONE row and marking the end of it, so
    # the same block replays however many rows a given job happens to have.
    # --- reading values back OUT of the ERP, and synchronisation --------------------------
    # Without these declared, pydantic drops them on save and a get_text step would come back
    # with nowhere to store its value and no regex to find it — silently doing nothing.
    capture_as: str | None = None  # key under which get_text stores the value (e.g. be_number)
    timeout: float | str | None = None  # wait_for / wait_gone: seconds before giving up
    # fill: a key pressed IN the box right after typing ("Tab", "Enter") instead of just moving
    # focus away - some lookup boxes (Live Impex's Job No) only resolve on that key.
    commit_key: str | None = None
    prompt_text: str | None = None  # dialog: text typed into a prompt() box
    dialog_type: str | None = None  # dialog: the native kind seen while recording - alert
    # (OK only) | confirm (OK/Cancel) | prompt (OK/Cancel + text box) - purely so the recorded
    # step can show the same buttons the ERP actually raised, not a guess.

    # A step can PUT data into the ERP or PICK data back out of it. When picking, the operator
    # needs to know what they are looking at once the job finishes, so the label and this
    # description travel with the value all the way to their completed screen.
    #   value    — a short field: a reference number, a duty amount
    #   text     — a longer block: a status message, an address
    #   document — a file the ERP produced, captured with the download action
    capture_kind: str | None = None  # "value" | "text" | "document"
    capture_description: str | None = None  # shown to the operator beside the captured item
    # Where the picked value is needed. Data is often read out of an ERP only to be typed back
    # into a later screen of the SAME ERP, in which case the operator never needs to see it.
    #   internal — reuse in a later step as [[label]]; not shown to the operator
    #   output   — shown on the operator's completed screen only
    #   both     — reusable AND shown
    capture_usage: str | None = None  # "internal" | "output" | "both"  (default: both)
    # download: keep the file in this sub-folder of the job's ERP files ("checklist").
    save_folder: str | None = None

    # WHERE INSIDE THE ELEMENT the Super Admin pressed, as a fraction of its width and height.
    # Replaying a click clicks the CENTRE of the element, and for a results row the centre is
    # the middle column - often a link, so a double-click meant to open the row navigated away
    # instead. Kept as a fraction so it lands on the same column when the grid is a different
    # width. Absent means the centre, which is right for a button.
    click_fx: float | None = None
    click_fy: float | None = None

    # Marks this step as the CHECKPOINT: the point the script has finished logging in and
    # navigating, and is standing on the entry screen. The flag lives on the step (not just as
    # an index) so reordering or deleting steps can never leave it pointing at the wrong one.
    is_checkpoint: bool | None = None

    # Marks this step as OPTIONAL: if its element is not on screen, skip it and carry on
    # instead of failing the run.
    #
    # ERPs are full of screens that appear only sometimes — a "your previous session was
    # cleared" warning, an "are you sure?" confirm, a notice about a new version. Recorded as
    # an ordinary click, each one breaks every run where it does NOT appear; left out, it
    # breaks every run where it does. Optional is the honest answer: dismiss it when it is
    # there, ignore it when it is not.
    is_optional: bool | None = None
    # The brain (2026-11-26): on a MANUAL job the AI may take over only inside these steps -
    # when one's element is not on screen, the AI clears whatever is in the way. Outside them
    # the step is skipped as usual. Auto ERP jobs let the AI take over anywhere regardless.
    # See browser._play_steps(ai_scope=...).
    ai_zone: bool | None = None
    # A `dialog` step marked is_optional is an "if this alert comes" step: whenever an alert
    # whose wording matches `description` pops up - anywhere in the run - it gets the button in
    # `value` (accept = OK, dismiss = Cancel); when it never pops up, nothing happens. True here
    # means a REAL job met this alert with no step for it, so the run answered with the default
    # and wrote this step in by itself - the Super Admin should check its button.
    auto_added: bool | None = None

    # Strip the element's `disabled` state (via JS, best-effort) immediately before a
    # click/double_click - some controls (a dependent <select>, say) start disabled until
    # something ELSE the script never actually does would normally enable them, e.g. an
    # organisation with only one branch auto-fills and disables its own address picker since
    # there is nothing left to choose, while one with several branches leaves it enabled for
    # a real pick. Playwright refuses to interact with a disabled element at all - it just
    # waits out the full click timeout - so this is how a Super Admin records "press it
    # anyway" for a control that would otherwise never become clickable on its own.
    force_enable: bool | None = None
    # This button closes the form's boxes itself (Update on the Shipment tab): locked boxes after it
    # are normal and do not stop the run. What the ERP says in words still does.
    locks_ok: bool | None = None
    # Save, before the job number is read: when the ERP answers this press with nothing at all - no
    # message, no number - it is pressed again (twice at most) before the number is given up.
    press_again: bool | None = None

    # Marks this step as the SUCCESS SIGNAL: the text or element that proves the ERP accepted
    # the entry. When it passes the job is completed; when it fails the screen is handed to AI
    # for a plain-words explanation and the entry is reported as failed.
    is_success_check: bool | None = None
    # MUST SEE: text the ERP has to show after this step (e.g. "Excel Uploaded Successfully.")
    # before the run goes on. Not shown within must_see_wait seconds (default 60), or the ERP's
    # error table appears instead = the entry stops there as Failed; an error table is read
    # into "which field to fix" like an "Invalid Data Found" rejection. Empty = no check.
    must_see: str | None = None
    must_see_wait: float | None = None
    # assert_text only: the element must hold EXACTLY the value, not merely contain it - a
    # resubmit into ERP job 273 stops if the screen opened 1273.
    exact: bool | None = None

    multi_mode: str | None = None  # "all_at_once" | "per_row"
    join_with: str | None = None  # all_at_once only; defaults to ", "
    row_steps: list["ErpStep"] | None = None
    end_steps: list["ErpStep"] | None = None

    # action "if_else": test the screen, run ONE of two recorded step sequences, then carry on.
    #   cond        "text" (default) - the value (field_label / value) is on screen as the
    #               exact text of something, in any frame; "element" - `selector` is on screen;
    #               "has_value" - the data field (field_label) has a value on this job, e.g.
    #               ERP_Job_No: already in the ERP -> the resubmit branch, else "+ New".
    #   match       "contains" - the text anywhere in any frame's visible text (an ERP panel
    #               whose heading is mixed with other markup); empty = exact text (default).
    #   timeout     seconds to keep looking before deciding "not there" (default 5).
    #   then_steps  run when the test passes;  then_goto  step number (1-based) to continue at
    #   else_steps  run when it fails;         else_goto  afterwards - empty = the next step.
    cond: str | None = None
    match: str | None = None
    # action "each_document" (core/job_papers.py): run then_steps once for every document of the
    # job with this template document label (`value`) - none when the job has none.
    #   max_mb          the ERP's limit for one file (default 4); a bigger one is made smaller
    #   match_document  the document that lends its fields ("[[Document > Invoice No]]") to one
    #   match_field     that does not print them: the "Invoice" with the same "Invoice No"
    max_mb: float | None = None
    match_document: str | None = None
    match_field: str | None = None
    #   book_sheet / book_match / book_text   its row in the Excel imported into the ERP: the
    #                   sheet, the column holding the invoice number, and a text made of the row
    book_sheet: str | None = None
    book_match: str | None = None
    book_text: str | None = None
    # A step inside an each_document's closing IF: the form was still open after Save, so the ERP
    # did not take that document (it is reported as not attached).
    not_saved: bool | None = None
    # action "each_item" (core/repeat_steps.py): run then_steps once for every choice of the dropdown
    # `selector` points at, or once for every row it matches. One may sit inside another. `timeout`
    # = seconds to wait for the first one.
    # "Work out the number" on a step that types a value: take its n-th number (1 = the first) and
    # divide it - "MAA/SI/04229/26-27", take_number 1, divide_by 10 -> 422.9.
    take_number: int | None = None
    divide_by: float | None = None
    # Switched off in the script editor (eye closed): kept in the script, never performed.
    disabled: bool | None = None
    # RECORDING ONLY: the example value typed for a Manual Entry field while recording, kept on
    # the step for a script with no template (Ex-Bond) - there is no template field to hold it.
    # The recorder and replay type it when the template has no example; a real run never reads
    # it (the value comes from the job, or the mail), so it can never land in a real entry.
    sample: str | None = None
    # "Fill in the same row" (a `fill` step with row_key): type this step's value into the box
    # under the column headed `row_column`, in the table row that holds the value of the field
    # named `row_key` (e.g. Part No -> its Exbond Quantity). The row is found by content, the
    # box by the heading above it - never by recorded position. `row_key_sample` is the key's
    # recording example, like `sample` (a real run uses the job's / mail's own value).
    row_key: str | None = None
    row_column: str | None = None
    row_key_sample: str | None = None
    # Also tick the matched row's own checkbox (set, never toggled) before filling it. The step
    # repeats for EVERY line: several keys (a BOE with two part numbers) = several rows ticked
    # and filled, each with its own value, in whatever order the grid lists them.
    row_tick: bool | None = None
    # RECORDING ONLY, for an AI-rule step: the answer the recorder and its replay use instead
    # of asking the AI (the branch "Chennai" while walking a script by hand). A real run never
    # reads it - the AI decides there from the job's / mail's own values.
    example_result: str | None = None
    then_steps: list["ErpStep"] | None = None
    else_steps: list["ErpStep"] | None = None
    then_goto: int | None = None
    else_goto: int | None = None
    # action "end_run": stop the run here with an outcome of its own, entering nothing more.
    #   value           the outcome - "already_submitted" (the ERP says a job for this
    #                   importer + invoice exists: the job reads "Job Already Exists")
    #   end_reason_from words of the on-screen message saved as the reason (read BEFORE the
    #                   button below is pressed) - e.g. "A job already exists for the Importer"
    #   selector/frames the button to press first, e.g. the popup's Cancel - so nothing is saved
    # Put inside an if_else's then_steps: "if the popup says X -> press Cancel and stop".
    end_reason_from: str | None = None


# row_steps/end_steps refer to ErpStep itself, so the forward reference must be resolved.
ErpStep.model_rebuild()


class ErpScriptCreate(BaseModel):
    name: str
    url: str
    has_login: bool = False
    login_username: str | None = None
    login_password: str | None = None
    template_ids: list[str] = []


class ErpScriptUpdate(BaseModel):
    # 0-based index of the step marked as the checkpoint; null clears it.
    checkpoint_index: int | None = None
    stay_open: bool | None = None
    # The job field naming the job's ERP branch - routes it to that branch's always-on login.
    branch_field: str | None = None
    name: str | None = None
    url: str | None = None
    has_login: bool | None = None
    login_username: str | None = None
    login_password: str | None = None
    template_ids: list[str] | None = None
    # Job action: the button label on finished jobs, and the templates whose jobs show it.
    action_label: str | None = None
    action_template_ids: list[str] | None = None
    steps: list[ErpStep] | None = None
    status: str | None = None
    notes: str | None = None


class ErpScriptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    checkpoint_index: int | None = None
    stay_open: bool = False
    branch_field: str | None = None

    id: str
    tenant_id: str
    name: str
    url: str
    has_login: bool
    login_username: str | None
    template_ids: list[str] | None
    action_label: str | None = None
    action_template_ids: list[str] | None = None
    steps: list[ErpStep] | None
    status: str
    notes: str | None
