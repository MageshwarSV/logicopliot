import getpass
import sys

import typer

import app.db.base  # noqa: F401  (registers all models with the ORM mapper before first query)
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import SUPER_ADMIN, User

cli = typer.Typer()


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


if __name__ == "__main__":
    cli()
