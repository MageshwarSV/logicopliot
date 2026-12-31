import getpass
import sys

import typer

import app.db.base  # noqa: F401  (registers all models with the ORM mapper before first query)
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import SUPER_ADMIN, User

cli = typer.Typer()


def _load_ai_keys(db) -> None:
    """Put the OpenAI keys saved in Super Admin > Settings (the stored key and the key pool, per
    tenant) into effect for this process, as the backend does at startup - otherwise a CLI
    command falls back to the .env key."""
    from app.core.openai_pool import refresh_pool, refresh_tenant_modes
    from app.core.system_settings import apply_openai_api_key_override

    apply_openai_api_key_override(db)
    refresh_pool(db)
    refresh_tenant_modes(db)


def _read_password(prompt: str) -> str:
    """getpass reads raw console input on Windows, which hangs on piped/non-tty stdin.
    Fall back to a plain stdin read in that case (still never a bare CLI arg / shell history)."""
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    sys.stderr.write(prompt)
    return sys.stdin.readline().rstrip("\n")


@cli.command("create-superadmin")
def create_superadmin(
    email: str = typer.Option(..., prompt=True),
    full_name: str = typer.Option(..., prompt=True),
) -> None:
    """Seed the very first Super Admin account. Nothing in the app itself can create one."""
    password = _read_password("Password: ")
    confirm = _read_password("Confirm password: ")
    if password != confirm:
        typer.echo("Passwords do not match.", err=True)
        raise typer.Exit(code=1)
    if len(password) < 8:
        typer.echo("Password must be at least 8 characters.", err=True)
        raise typer.Exit(code=1)

    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.email == email).first()
        if existing is not None:
            typer.echo(f"A user with email {email!r} already exists.", err=True)
            raise typer.Exit(code=1)

        user = User(
            email=email,
            hashed_password=hash_password(password),
            full_name=full_name,
            role=SUPER_ADMIN,
            tenant_id=None,
        )
        db.add(user)
        db.commit()
        typer.echo(f"Super admin {email!r} created.")
    finally:
        db.close()


@cli.command("erp-explore-first-look")
def erp_explore_first_look(
    map_id: str = typer.Option("", help="ERP Screen Map id; empty = the only map there is"),
    branch: str = typer.Option("", help="Branch to log in to (e.g. Chennai); empty = .env or the one shown"),
    end_other_session: bool = typer.Option(False, "--end-other-session",
                                           help="Press OK if the ERP asks to end this user's other session. "
                                                "Only when nobody else uses the explorer's login."),
    open_module: str = typer.Option("", "--open-module",
                                    help='Also click ONE top-bar module (e.g. "Customs - IMP") and record what it shows'),
) -> None:
    """ERP Screen Map step 2a, READ-ONLY: log in with the explorer's own ERP user (.env
    LIVEIMPEX_EXPLORER_*), record the home screen, screenshot, log out. Clicks nothing else."""
    import json

    from app.core.erp_explorer import run_first_look
    from app.models.erp_screen_map import ErpScreenMap

    db = SessionLocal()
    try:
        _load_ai_keys(db)
        if map_id:
            smap = db.get(ErpScreenMap, map_id)
        else:
            maps = db.query(ErpScreenMap).all()
            if len(maps) != 1:
                typer.echo(f"{len(maps)} maps exist - pass --map-id (from the ERP Screen Map page).", err=True)
                raise typer.Exit(code=1)
            smap = maps[0]
        if not smap:
            typer.echo("Map not found.", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"First look for map: {smap.erp_name} {smap.site_label} ({smap.id}) - read-only")
        report = run_first_look(db, smap, branch=branch or None, end_other_session=end_other_session,
                                module=open_module)
        typer.echo(json.dumps(report, indent=2))
        if report.get("error"):
            raise typer.Exit(code=2)
    finally:
        db.close()


@cli.command("erp-explore-pick-jobs")
def erp_explore_pick_jobs(
    map_id: str = typer.Option("", help="ERP Screen Map id; empty = the only map there is"),
    module: str = typer.Option("Customs - IMP", help="Top-bar module that holds the job list"),
    mode: str = typer.Option("Air", help="Mode filter choice"),
    older_than_days: int = typer.Option(60, help="Only jobs older than this many days"),
    pick: int = typer.Option(5, help="How many job numbers to note"),
    status: str = typer.Option("", help='Status filter, e.g. "Completed"; empty = any status (4S rarely sets Completed)'),
    branch: str = typer.Option("", help="Branch to log in to; empty = .env or the one shown"),
    end_other_session: bool = typer.Option(False, "--end-other-session"),
) -> None:
    """ERP Screen Map step 2b part 1, READ-ONLY: open the module's job list, filter (Mode, older than
    N days), press Search and note the first jobs' number and date. No job is opened."""
    import json

    from app.core.erp_explorer import run_first_look
    from app.models.erp_screen_map import ErpScreenMap

    db = SessionLocal()
    try:
        _load_ai_keys(db)
        smap = db.get(ErpScreenMap, map_id) if map_id else (db.query(ErpScreenMap).all() or [None])[0]
        if not smap or (not map_id and db.query(ErpScreenMap).count() != 1):
            typer.echo("Pass --map-id (from the ERP Screen Map page).", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"Pick {pick} {mode} jobs older than {older_than_days} days - read-only, no job is opened")
        report = run_first_look(db, smap, branch=branch or None, end_other_session=end_other_session, module=module,
                                jobs={"mode": mode, "older_than_days": older_than_days, "pick": pick, "status": status})
        typer.echo(json.dumps(report, indent=2))
        if report.get("error") or (report.get("jobs") or {}).get("error"):
            raise typer.Exit(code=2)
    finally:
        db.close()


@cli.command("erp-explore-open-job")
def erp_explore_open_job(
    map_id: str = typer.Option("", help="ERP Screen Map id; empty = the only map there is"),
    job_no: str = typer.Option("", help="Job to open; empty = the first job the picker finds"),
    module: str = typer.Option("Customs - IMP", help="Top-bar module that holds the job list"),
    mode: str = typer.Option("Air", help="Mode filter choice"),
    older_than_days: int = typer.Option(60, help="Pick from jobs older than this many days"),
    max_tabs: int = typer.Option(25, help="Most tabs to open inside the job"),
    be_type: str = typer.Option("", help='B/E Type filter for picking (e.g. In-Bond, Ex-Bond, SEZ-Z); empty = any'),
    span_days: int = typer.Option(120, help="How many days back the picking date range covers"),
    no_ai: bool = typer.Option(False, "--no-ai", help="Choose tabs by rule only (no AI)"),
    branch: str = typer.Option("", help="Branch to log in to; empty = .env or the one shown"),
    end_other_session: bool = typer.Option(False, "--end-other-session"),
) -> None:
    """ERP Screen Map step 2b part 2, READ-ONLY: find the job in the list, open it (double-click),
    let the AI pick its tabs (hard rules veto), record labels only, close the window without saving."""
    import json

    from app.core.erp_explorer import run_first_look
    from app.models.erp_screen_map import ErpScreenMap

    db = SessionLocal()
    try:
        _load_ai_keys(db)
        smap = db.get(ErpScreenMap, map_id) if map_id else (db.query(ErpScreenMap).all() or [None])[0]
        if not smap or (not map_id and db.query(ErpScreenMap).count() != 1):
            typer.echo("Pass --map-id (from the ERP Screen Map page).", err=True)
            raise typer.Exit(code=1)
        typer.echo(f"Open one {mode} {be_type} job read-only ({job_no or 'first picked'}) - nothing is saved")
        report = run_first_look(db, smap, branch=branch or None, end_other_session=end_other_session, module=module,
                                jobs={"mode": mode, "older_than_days": older_than_days, "pick": 5,
                                      "be_type": be_type, "span_days": span_days},
                                open_job={"job_no": job_no, "max_tabs": max_tabs, "use_ai": not no_ai})
        typer.echo(json.dumps(report, indent=2))
        if report.get("error") or (report.get("job") or {}).get("error"):
            raise typer.Exit(code=2)
    finally:
        db.close()


@cli.command("erp-map-suggest-meanings")
def erp_map_suggest_meanings(
    map_id: str = typer.Option("", help="ERP Screen Map id; empty = the only map there is"),
    screens: str = typer.Option("job:%", help='Screens to cover, as a key pattern ("job:%" = the job screen and its tabs)'),
    max_screens: int = typer.Option(0, help="Stop after this many screens (0 = all)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the suggestions, save nothing"),
) -> None:
    """ERP Screen Map step 4: the AI suggests each unreviewed field's meaning and standard field, from
    the map and the saved screenshots (no ERP login). A person reviews them on the ERP Screen Map page."""
    import json

    from app.core.erp_field_meaning import suggest_meanings
    from app.models.erp_screen_map import ErpScreenMap

    db = SessionLocal()
    try:
        _load_ai_keys(db)
        smap = db.get(ErpScreenMap, map_id) if map_id else (db.query(ErpScreenMap).all() or [None])[0]
        if not smap or (not map_id and db.query(ErpScreenMap).count() != 1):
            typer.echo("Pass --map-id (from the ERP Screen Map page).", err=True)
            raise typer.Exit(code=1)
        out = suggest_meanings(db, smap, key_like=screens, max_screens=max_screens, dry_run=dry_run)
        typer.echo(json.dumps(out, indent=2))
        if out["errors"] and not out["suggested"]:
            raise typer.Exit(code=2)
    finally:
        db.close()



@cli.command("erp-learn-map")
def erp_learn_map(
    template_id: str = typer.Option(..., help="Template (group) id whose ERP Excel layout to show"),
    workbook: str = typer.Option("", help="Optional: an ERP workbook to read back into template fields"),
) -> None:
    """Self-learning ERP, phase 1: show a template's learning map (ERP column <-> template field)
    and, with --workbook, read that workbook back as template-field values. Read only."""
    import json

    from app.core.erp_learning_map import field_map, read_as_fields
    from app.models.template_group import TemplateGroup

    db = SessionLocal()
    try:
        grp = db.get(TemplateGroup, template_id)
        if not grp or not grp.excel_config:
            typer.echo("No template with an ERP Excel layout under that id.", err=True)
            raise typer.Exit(code=1)
        fmap = field_map(grp.excel_config)
        for e in fmap:
            typer.echo(f"{e['sheet']:<14} {e['header']:<32} {e['kind']:<8} {e['field']}")
        if workbook:
            typer.echo(json.dumps(read_as_fields(workbook, grp.excel_config), indent=2, ensure_ascii=False))
    finally:
        db.close()



@cli.command("erp-learn-pull")
def erp_learn_pull(
    job_no: str = typer.Option("", help="Live IMPEX job number, e.g. BLR/AI/3161/26-27; empty = the list's first job"),
    discover: bool = typer.Option(False, "--discover", help="Only open the job's Excel pop-up and record it; download nothing"),
    template_id: str = typer.Option("", help="Read the downloaded Excel with this template's layout when no Cargora job has this reference (a trial)"),
    mode: str = typer.Option("Air", help="Mode filter on the job list"),
    older_than_days: int = typer.Option(2, help="The list's date range ends this many days ago"),
    span_days: int = typer.Option(30, help="How many days the list's date range covers"),
    be_type: str = typer.Option("", help="B/E Type filter (In-Bond, Ex-Bond ...); empty = any"),
    accept_portal_prompt: bool = typer.Option(False, "--accept-portal-prompt",
                                              help='OK on "logged in from another web portal" when the pop-up opens (the spare user\'s own session)'),
    dry_click: bool = typer.Option(False, "--dry-click", help="Also press Download Job Data with every request blocked and recorded"),
    dry_close: bool = typer.Option(False, "--dry-close", help="Press the job's Close with every request blocked and recorded"),
    end_other_session: bool = typer.Option(False, "--end-other-session"),
    branch: str = typer.Option("", help="Branch to log in to; empty = .env or the one shown"),
) -> None:
    """Self-learning ERP phase 2, READ-ONLY, spare explorer login: open one job and its Excel
    Import/Export pop-up, press Download Job Data (the one request allowed) and keep the Excel as the
    job's FINAL data - or with --discover only record the pop-up. Closes without saving, logs out.
    Upload is never touched."""
    import json

    from app.core.erp_final_pull import run_final_pull

    if not discover and not job_no:
        typer.echo("Downloading needs --job-no.", err=True)
        raise typer.Exit(code=1)
    db = SessionLocal()
    try:
        report = run_final_pull(db, job_no=job_no, mode=mode, older_than_days=older_than_days, span_days=span_days,
                                be_type=be_type, discover=discover, accept_portal_prompt=accept_portal_prompt, dry_click=dry_click, dry_close=dry_close,
                                template_id=template_id or None,
                                end_other_session=end_other_session, branch=branch or None)
        typer.echo(json.dumps(report, indent=2))
        if report.get("error"):
            raise typer.Exit(code=2)
    finally:
        db.close()


@cli.command("erp-learn-sent")
def erp_learn_sent(
    job_id: str = typer.Option("", help="Cargora job id"),
    reference: str = typer.Option("", help="Or the job's reference / ERP job number, e.g. BLR/AI/4136/26-27"),
    force: bool = typer.Option(False, "--force", help="Make a new SENT snapshot even when one exists"),
) -> None:
    """Self-learning ERP phase 3: save the SENT side of one job - its edited Excel, or the workbook
    rebuilt the way the robot's upload builds it (in a session that is always rolled back: the job is
    never changed). No ERP login."""
    import json

    from app.core.erp_learning import record_sent
    from app.models.job import Job

    db = SessionLocal()
    try:
        job = db.get(Job, job_id) if job_id else (
            db.query(Job).filter(Job.reference == reference).order_by(Job.created_at.desc()).first() if reference else None)
        if job is None:
            typer.echo("Pass --job-id or --reference of an existing job.", err=True)
            raise typer.Exit(code=1)
        out = record_sent(db, job.id, force=force)
        typer.echo(json.dumps(out, indent=2))
        if out.get("error"):
            raise typer.Exit(code=2)
    finally:
        db.close()


@cli.command("erp-learn-compare")
def erp_learn_compare(
    job_id: str = typer.Option("", help="One Cargora job id; empty = every job with both a SENT and a FINAL snapshot"),
) -> None:
    """Self-learning ERP phase 4: compare SENT with FINAL and store the corrections (business /
    format). Reads snapshots only - no job, template, skill or ERP is changed."""
    import json

    from app.core.erp_learning import compare_jobs
    from app.models.erp_learning import ErpJobSnapshot

    db = SessionLocal()
    try:
        if job_id:
            ids = [job_id]
        else:
            sent = {j for (j,) in db.query(ErpJobSnapshot.job_id).filter(ErpJobSnapshot.kind == "sent").distinct()}
            ids = sorted(sent & {j for (j,) in db.query(ErpJobSnapshot.job_id).filter(ErpJobSnapshot.kind == "final").distinct()})
        typer.echo(json.dumps(compare_jobs(db, ids), indent=2))
    finally:
        db.close()


@cli.command("erp-register-pull")
def erp_register_pull(run_id: str = typer.Option(..., help="The requested register run (Skill Studio or the schedule)")) -> None:
    """ERP job register: read Live IMPEX's Pending Jobs and Completed Jobs reports for the run's days
    with the spare read-only login and save them to the register. Read only."""
    import json
    from datetime import date

    from app.core.erp_register_pull import mark_day_read, run_register_pull, stop_requested
    from app.models.erp_learning import ErpLearningRun

    db = SessionLocal()
    try:
        run = db.get(ErpLearningRun, run_id)
        rep = (run.report or {}) if run else {}
        out = run_register_pull(db, run.tenant_id, date.fromisoformat(rep["from"]), date.fromisoformat(rep["to"]),
                                should_stop=lambda: stop_requested(run_id),
                                skip_days={date.fromisoformat(d) for d in rep.get("skip") or []},
                                on_day=lambda kind, day: mark_day_read(run_id, kind, day),
                                kinds=rep.get("kinds") or None)
        typer.echo(json.dumps(out, indent=2, default=str))
    finally:
        db.close()


@cli.command("erp-learn-shadow")
def erp_learn_shadow(
    limit: int = typer.Option(0, help="Jobs this run (0 = ERP_LEARNING_BATCH)"),
    any_time: bool = typer.Option(False, "--any-time", help="Run outside ERP_LEARNING_HOURS too (a person is watching)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only list the jobs that are due; no ERP visit, nothing saved"),
    even_if_off: bool = typer.Option(False, "--even-if-off", help="Run although learning is switched off (Skill Studio Run now, a test)"),
    stream: str = typer.Option("", help="Only this stream (e.g. Air Import) - a manual run of one stream"),
) -> None:
    """Self-learning ERP phase 5, LEARN ONLY: for jobs sent 2+ days ago (per stream), save SENT,
    pull FINAL from the ERP with the spare read-only login (one login per batch, each job closed with
    its own Close) and compare. Off unless switched on in Skill Studio > Learn & apply; only in ERP_LEARNING_HOURS.
    Changes no job, template, skill, and nothing in the ERP."""
    import json

    from app.core.erp_learning import run_shadow

    db = SessionLocal()
    try:
        import os

        run_id = os.environ.get("CARGORA_LEARNING_RUN_ID", "")       # set by the scheduler: live progress
        progress = None
        if run_id:
            from app.core.erp_learning_scheduler import progress_writer
            progress = progress_writer(run_id)
        typer.echo(json.dumps(run_shadow(db, limit=limit or None, any_time=any_time, dry_run=dry_run,
                                         even_if_off=even_if_off or dry_run, progress=progress, stream=stream,
                                         run_id=run_id),
                                    indent=2, default=str))
    finally:
        db.close()

@cli.command("erp-learn-suggest")
def erp_learn_suggest(
    tenant_id: str = typer.Option("", help="One customer only (default: all)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Only list the suggestions; nothing saved"),
    min_jobs: int = typer.Option(0, help="Corrected jobs needed (0 = ERP_LEARNING_MIN_JOBS)"),
    min_share: float = typer.Option(0.0, help="Share of jobs that must agree (0 = ERP_LEARNING_MIN_SHARE)"),
) -> None:
    """Self-learning ERP phase 6: repeated ERP corrections -> DRAFT skills in Skill Studio (Learned
    from ERP corrections), for the Cargora team to test and approve. Applies nothing to jobs.
    The nightly erp-learn-shadow runs this by itself after comparing."""
    import json

    from app.core.erp_learning_suggest import suggest_skills

    db = SessionLocal()
    try:
        out = suggest_skills(db, tenant_id=tenant_id or None, dry_run=dry_run, min_jobs=min_jobs or None,
                             min_share=min_share or None)
        typer.echo(json.dumps(out, indent=2, default=str))
    finally:
        db.close()


@cli.command("erp-learn-screen-tasks")
def erp_learn_screen_tasks(
    suggest: bool = typer.Option(False, "--suggest", help="Also match screen-only tasks on the screen map (work paths)"),
) -> None:
    """Self-learning ERP phase 8.1/8.2: the ERP-only work found in FINAL downloads (screen-only, or an
    Excel gap), and with --suggest each screen-only task matched to its job tab on the screen map.
    Reads Cargora's tables only; never visits the ERP."""
    import json

    from app.core.erp_screen_tasks import screen_tasks, suggest_work_paths

    db = SessionLocal()
    try:
        out: dict = {"tasks": [{k: t[k] for k in ("sheet", "kind", "jobs", "template_id")} | {"columns": len(t["headers"])}
                               for t in screen_tasks(db)]}
        if suggest:
            out["work_paths"] = suggest_work_paths(db)
        typer.echo(json.dumps(out, indent=2, default=str))
    finally:
        db.close()


@cli.command("erp-learn-show-me")
def erp_learn_show_me(
    job_no: str = typer.Option(..., help="The ERP job number, e.g. BLR/AI/4136/26-27"),
    work_path_id: str = typer.Option("", help="A work path (phase 8.2); or use --tab"),
    tab: str = typer.Option("", help="Try the navigation on one job tab of the screen map, e.g. 'Bond/Cert.'"),
    importer: str = typer.Option("", help="With a work path: show the values learned for this importer"),
    tenant_id: str = typer.Option("", help="The customer, with --importer"),
    mode: str = typer.Option("Air", help="Air / Sea (the job list's Mode)"),
    older_than_days: int = typer.Option(2, help="The job list's date range: jobs older than this"),
    span_days: int = typer.Option(30, help="... over this many days"),
    accept_portal_prompt: bool = typer.Option(False, "--accept-portal-prompt", help="OK on the spare user's own other-session prompt"),
) -> None:
    """Self-learning ERP phase 8.3, SHOW ME: with the spare read-only login, open the job, click the
    work path's tabs, outline each field with what Cargora would fill, screenshot, close the job with
    its own Close and log out. Types nothing, saves nothing."""
    import json

    from app.core.erp_final_pull import run_final_pull
    from app.core.erp_screen_tasks import plan_for, show_me_step

    if bool(work_path_id) == bool(tab):
        raise typer.BadParameter("give --work-path-id or --tab (one of them)")
    db = SessionLocal()
    try:
        plan = plan_for(db, work_path_id=work_path_id or None, tab=tab, tenant_id=tenant_id, importer=importer)
        rep = run_final_pull(db, job_no=job_no, mode=mode, older_than_days=older_than_days, span_days=span_days,
                             discover=False, accept_portal_prompt=accept_portal_prompt, show_me=show_me_step(plan))
        rep.pop("non_get_requests", None)
        typer.echo(json.dumps(rep, indent=2, default=str))
    finally:
        db.close()


@cli.command("erp-quotation-read")
def erp_quotation_read(
    job_no: str = typer.Option(..., help="The ERP job number, e.g. MAA/AI/38102/26-27"),
    live: bool = typer.Option(False, "--live", help="Allow ONLY the Edit and Cancel clicks (default: learn - every click recorded and blocked)"),
    allow: str = typer.Option("", help="Learned event targets to allow with --live, comma separated (default lnkEdit,lnkCancel)"),
    mode: str = typer.Option("", help="Air / Sea (default: from the job number)"),
    branch: str = typer.Option("", help="The ERP branch whose job list to search (default: from the job number, MAA = Chennai)"),
    job_date: str = typer.Option("", help="The job's date, YYYY-MM-DD (the list's date range is set around it)"),
    older_than_days: int = typer.Option(0, help="Without --job-date: the list's date range ends this many days ago"),
    span_days: int = typer.Option(60, help="... and covers this many days"),
    end_other_session: bool = typer.Option(False, "--end-other-session",
                                           help="At login: OK on 'kill the other session?' (the spare user's own old session)"),
) -> None:
    """OOC phase 3: with the spare read-only login, open the job, Entity > Customer > Edit, read Name
    (quotation name) and the Address drop-down (branch), Cancel, the job's own Close, log out. Never
    saves. Prints what was read, each click's recorded post and the screenshots. Saves nothing in Cargora."""
    import json

    from app.core.erp_final_pull import run_final_pull
    from app.integrations.erp_quotation_read import job_branch, job_mode, quotation_step

    allowed = {x.strip() for x in allow.split(",") if x.strip()} or None
    if job_date:
        from datetime import date as _date

        age = (_date.today() - _date.fromisoformat(job_date)).days
        older_than_days, span_days = max(age - 3, 0), 7          # the job's day, 3 days either side
    db = SessionLocal()
    try:
        rep = run_final_pull(db, job_no=job_no, mode=mode or job_mode(job_no), older_than_days=older_than_days,
                             span_days=span_days, discover=False, branch=branch or job_branch(job_no),
                             end_other_session=end_other_session, search_job_no=True,
                             show_me=quotation_step(live=live, allowed=allowed))
        got = rep.get("show_me") or {}
        typer.echo(json.dumps({"job_no": job_no, "mode": got.get("mode"), "quotation_no": got.get("quotation_no"),
                               "name": got.get("name"), "branch": got.get("branch"), "branch_sno": got.get("branch_sno"),
                               "branch_shown": got.get("branch_shown"), "error": got.get("error") or rep.get("error"),
                               "steps": got.get("steps"), "posts": got.get("posts"),
                               "screenshots": got.get("screenshots"), "login": rep.get("login"),
                               "closed": (rep.get("job") or {}).get("closed"), "logged_out": rep.get("logged_out"),
                               "blocked": rep.get("blocked_requests", [])[:20]}, indent=2, default=str))
    finally:
        db.close()


@cli.command("ooc-quotation-run")
def ooc_quotation_run(run_id: str = typer.Option(..., help="The quotation read run (requested or scheduled)")) -> None:
    """OOC Copy Automation: read the queued import jobs' quotation name + branch from Live IMPEX with the
    spare read-only login (Entity > Customer > Edit, read, Cancel, Close - never Save) into the register."""
    import json

    from app.core.ooc_quotation_read import run as run_quotation
    from app.models.erp_learning import ErpLearningRun

    db = SessionLocal()
    try:
        row = db.get(ErpLearningRun, run_id)
        out = run_quotation(db, row.tenant_id)
        typer.echo(json.dumps(out, indent=2, default=str))
    finally:
        db.close()


@cli.command("dsr-run")
def dsr_run(run_id: str = typer.Option(..., help="The DSR read run (requested or scheduled)")) -> None:
    """The quotation robot's night turn: the open jobs of the switched-on Daily Status Reports, read only, into
    erp_job_details - Tracking + Icegate, or every tab of a job never read in full (app/core/dsr.py run)."""
    import json
    from datetime import datetime

    from app.core.dsr import run as run_dsr
    from app.models.erp_learning import ErpLearningRun

    db = SessionLocal()
    try:
        row = db.get(ErpLearningRun, run_id)
        rep = row.report or {}
        since = datetime.fromisoformat(rep["first_started"]) if rep.get("first_started") else None   # after a restart
        out = run_dsr(db, row.tenant_id, profile_id=rep.get("profile_id") or "", since=since)
        typer.echo(json.dumps(out, indent=2, default=str))
    finally:
        db.close()


@cli.command("brain-pull")
def brain_pull(run_id: str = typer.Option(..., help="The night's run row (app/core/cargora_brain_pull.py)")) -> None:
    """Cargora Brain: tonight's final Excel files from Live IMPEX, read only, on the branch logins."""
    import json
    from datetime import datetime

    from app.core.cargora_brain_pull import run as run_night
    from app.models.erp_learning import ErpLearningRun

    with SessionLocal() as db:
        row = db.get(ErpLearningRun, run_id)
        tenant_id, end = row.tenant_id, datetime.fromisoformat(row.report["end"])
    typer.echo(json.dumps(run_night(tenant_id, end), indent=2, default=str))


@cli.command("erp-job-details-read")
def erp_job_details_read(
    job_no: str = typer.Option(..., help="The ERP job number, e.g. MAA/SI/04224/26-27"),
    branch: str = typer.Option("Chennai", help="The Live IMPEX branch whose job list to search"),
    age_days: int = typer.Option(10, help="Days since the job date (narrows the job list's dates)"),
    raw: bool = typer.Option(False, "--raw", help="Also print the raw capture (every field and table)"),
) -> None:
    """DSR: open ONE job read-only with the spare login and print what the DSR would take from it (testing)."""
    import json

    from app.core.erp_final_pull import run_final_pull
    from app.integrations.erp_job_details_read import details_step
    from app.integrations.erp_quotation_read import job_mode

    db = SessionLocal()
    got: dict = {}
    try:
        rep = run_final_pull(db, next_job=iter([{"job_no": job_no, "age_days": age_days}, None]).__next__,
                             mode=job_mode(job_no), branch=branch, show_me=details_step(),
                             on_job_done=lambda item, jr: got.update(jr or {}), discover=False,
                             accept_portal_prompt=True, end_other_session=True)
        sm = got.get("show_me") or {}
        typer.echo(json.dumps({"job_no": job_no, "error": got.get("error") or rep.get("error"), "tabs": sm.get("tabs"),
                               "data": sm.get("data"), "closed": (got.get("close") or {}).get("closed_by_erp"),
                               "blocked": rep.get("blocked_requests", [])[:20],
                               **({"raw": sm.get("raw")} if raw else {})}, indent=2, default=str))
    finally:
        db.close()


@cli.command("tracking-erp-look")
def tracking_erp_look(
    job_no: str = typer.Option(..., help="The ERP job number, e.g. MAA/SI/04084/26-27"),
    tabs: str = typer.Option("Tracking,Icegate", help="Job tabs to open, comma separated"),
    mode: str = typer.Option("Sea", help="Air / Sea (the job list's Mode)"),
    branch: str = typer.Option("Chennai", help="The ERP branch whose job list to search (MAA jobs = Chennai)"),
    older_than_days: int = typer.Option(0, help="The job list's date range: jobs older than this"),
    span_days: int = typer.Option(60, help="... over this many days"),
    accept_portal_prompt: bool = typer.Option(False, "--accept-portal-prompt", help="OK on the spare user's own other-session prompt"),
    end_other_session: bool = typer.Option(False, "--end-other-session",
                                           help="At login: OK on 'kill the other session?' (the spare user's own old session)"),
) -> None:
    """Container Tracking T12: with the spare read-only login, open the job, click its Tracking (milestones)
    and Icegate (ICEGATE messages) tabs, keep a screenshot + the lists' text of each, close the job with its
    own Close and log out. Types nothing, saves nothing (app/integrations/tracking_erp_look.py)."""
    import json

    from app.core.erp_final_pull import run_final_pull
    from app.integrations.tracking_erp_look import look_step

    db = SessionLocal()
    try:
        rep = run_final_pull(db, job_no=job_no, mode=mode, older_than_days=older_than_days, span_days=span_days,
                             discover=False, accept_portal_prompt=accept_portal_prompt, branch=branch,
                             end_other_session=end_other_session,
                             show_me=look_step([x.strip() for x in tabs.split(",") if x.strip()]))
        look = rep.get("show_me") or {}
        for tab in look.get("tabs", []):
            typer.echo(f"\n===== {tab.get('tab')}  clicked={tab.get('clicked')}  {tab.get('error', '')}")
            typer.echo(f"screenshot: {tab.get('screenshot', '')}")
            for i, table in enumerate(tab.get("tables") or []):
                typer.echo(f"--- table {i + 1}")
                for row in table:
                    typer.echo("  | " + " | ".join(row))
        typer.echo("\n----- run: " + json.dumps({k: rep.get(k) for k in ("job_no", "login", "close", "error")}, default=str))
    finally:
        db.close()


@cli.command("tracking-erp-lists")
def tracking_erp_lists(
    screens: str = typer.Option("ICEGATE Communicator,Tracking,Import Job", help="Customs - IMP menu screens, comma separated"),
    branch: str = typer.Option("Chennai", help="The ERP branch to log in to"),
    end_other_session: bool = typer.Option(False, "--end-other-session",
                                           help="At login: OK on 'kill the other session?' (the spare user's own old session)"),
    rows: int = typer.Option(25, help="Rows to print per list"),
) -> None:
    """Container Tracking T12: with the spare read-only login, open Live IMPEX list screens (ICEGATE
    Communicator, Import > Tracking, Import Job), press only Search, keep screenshots + the lists' text, log
    out. Never opens a job (app/integrations/tracking_erp_lists.py)."""
    import json

    from app.integrations.tracking_erp_lists import look_lists

    rep = look_lists([x.strip() for x in screens.split(",") if x.strip()], branch=branch,
                     end_other_session=end_other_session)
    for sc in rep.get("screens", []):
        typer.echo(f"\n===== {sc['screen']}  clicked={sc.get('clicked')} searched={sc.get('searched')} "
                   f"windows={sc.get('windows')} {sc.get('seconds')}s")
        typer.echo("screenshots: " + ", ".join(sc.get("screenshots") or []))
        for i, table in enumerate(sc.get("tables") or []):
            if len(table) < 2:
                continue
            typer.echo(f"--- list {i + 1} ({len(table)} rows)")
            for row in table[:rows]:
                typer.echo("  | " + " | ".join(row))
    typer.echo("\n----- run: " + json.dumps({k: rep.get(k) for k in ("login", "module", "logged_out", "error", "dialogs",
                                                                        "folder")}, default=str)[:1500])


@cli.command("tracking-be-read")
def tracking_be_read() -> None:
    """Container Tracking T12: read BE status from the ERP NOW for every customer with "BE status from the
    ERP" switched on (whatever the slot): Import Job list + ICEGATE Communicator, spare read-only login,
    never opens a job (app/integrations/tracking_be_reader.py)."""
    import json

    from app.integrations.tracking_be_reader import run_once

    typer.echo(json.dumps(run_once(force=True), indent=2, default=str))


@cli.command("erp-learn-cleanup")
def erp_learn_cleanup(
    dry_run: bool = typer.Option(False, "--dry-run", help="Count what would go, delete nothing"),
) -> None:
    """Self-learning ERP: delete snapshots, corrections and runs older than the retention
    (ERP_LEARNING_RETENTION_DAYS, default 183 days) and their files."""
    import json

    from app.core.erp_learning import cleanup

    db = SessionLocal()
    try:
        typer.echo(json.dumps(cleanup(db, dry_run=dry_run), indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    cli()
