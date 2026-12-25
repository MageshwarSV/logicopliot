"""Common lists (app/core/common_lists.py) - SaaS Admin only. No job or template reads them yet.

  GET  /common-lists                               every list with its counts
  GET  /common-lists/{key}/rows                    search one list
  GET  /common-lists/{key}/history                 fills and uploads
  GET  /common-lists/{key}/compare                 each template's own copy against the list (read only)
  GET  /common-lists/{key}/download                the list as Excel, in the columns an upload reads
  POST /common-lists/{key}/templates[/preview]     add what the approved templates carry
  POST /common-lists/{key}/upload[/preview]        replace the list with a file
"""
from __future__ import annotations

import io

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core import common_lists as cl
from app.core.deps import get_db, require_role
from app.models.common_list import CommonListItem
from app.models.user import SUPER_ADMIN, User

router = APIRouter(prefix="/common-lists", tags=["common lists"])
admin = require_role(SUPER_ADMIN)


def the_list(key: str) -> cl.ListSpec:
    try:
        return cl.spec_of(key)
    except cl.ListError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _from_templates(db: Session, spec: cl.ListSpec) -> cl.Incoming:
    try:
        return cl.from_templates(db, spec)
    except cl.ListError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _from_file(spec: cl.ListSpec, file: UploadFile) -> cl.Incoming:
    try:
        return cl.parse_file(spec, file.file.read(cl.MAX_FILE_BYTES + 1), file.filename or "")
    except cl.ListError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("")
def all_lists(db: Session = Depends(get_db), _user: User = Depends(admin)) -> dict:
    return {"lists": cl.overview(db)}


@router.get("/{key}/rows")
def rows(q: str = Query("", max_length=200), include_inactive: bool = False, page: int = Query(1, ge=1),
         page_size: int = Query(25, ge=1, le=200), spec: cl.ListSpec = Depends(the_list),
         db: Session = Depends(get_db), _user: User = Depends(admin)) -> dict:
    return cl.search(db, spec, q, include_inactive, page, page_size)


@router.get("/{key}/history")
def history(spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db), _user: User = Depends(admin)) -> dict:
    return {"changes": cl.history(db, spec)}


@router.get("/{key}/compare")
def compare(spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db), _user: User = Depends(admin)) -> dict:
    return {"templates": cl.compare(db, spec)}


@router.post("/{key}/templates/preview")
def preview_templates(spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db), _user: User = Depends(admin)) -> dict:
    return cl.preview(db, spec, _from_templates(db, spec), replace=False)


@router.post("/{key}/templates")
def apply_templates(spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db), user: User = Depends(admin)) -> dict:
    return cl.apply(db, spec, _from_templates(db, spec), False, "Built-in list and approved templates", user.email)


@router.post("/{key}/upload/preview")
def preview_upload(file: UploadFile = File(...), spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db),
                   _user: User = Depends(admin)) -> dict:
    return cl.preview(db, spec, _from_file(spec, file), replace=True)


@router.post("/{key}/upload")
def apply_upload(file: UploadFile = File(...), spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db),
                 user: User = Depends(admin)) -> dict:
    return cl.apply(db, spec, _from_file(spec, file), True, file.filename or "file", user.email)


@router.get("/{key}/download")
def download(spec: cl.ListSpec = Depends(the_list), db: Session = Depends(get_db), _user: User = Depends(admin)):
    import openpyxl
    from openpyxl.cell import WriteOnlyCell

    wb = openpyxl.Workbook(write_only=True)
    ws = wb.create_sheet(spec.title[:31].replace("/", "-"))
    for i in range(len(spec.headers)):
        ws.column_dimensions["ABCD"[i]].width = 16 if i == 0 else 40
    ws.append(list(spec.headers))

    def text(value: str):
        # Always text: Excel keeps "01", and a name starting with "=" is never a formula.
        cell = WriteOnlyCell(ws, value=value)
        cell.data_type, cell.number_format = "s", "@"
        return cell

    for i in (db.query(CommonListItem).filter(CommonListItem.list_key == spec.key, CommonListItem.is_active.is_(True))
              .order_by(CommonListItem.code, CommonListItem.name)):
        ws.append([text(getattr(i, f)) for f, _h in zip(cl.FIELDS, spec.headers)])
    buf = io.BytesIO()
    wb.save(buf)
    return Response(content=buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{spec.key}.xlsx"'})
