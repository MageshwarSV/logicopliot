"""WhatsApp Cloud API endpoints (app/core/wa_cloud.py).

/whatsapp/cloud/webhook   Meta calling the server: GET = the subscription handshake (verify
                          token), POST = status updates, signed with the app secret. No login -
                          the signature is the authentication; exempt from the browser-header
                          check in main.py for that reason.
/whatsapp/cloud/status    Super Admin: the connection check (name, number, status, quality only).
/whatsapp/cloud/test-send Super Admin: one approved template to a number in the test list.
/whatsapp/cloud/usage     Super Admin: messages and Meta's pricing per tenant, for billing.
"""
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import wa_cloud
from app.core.deps import get_db, require_role
from app.models.user import SUPER_ADMIN, User
from app.models.wa_cloud import WaCloudMessage

logger = logging.getLogger(__name__)

WEBHOOK_PATH = "/api/v1/whatsapp/cloud/webhook"

webhook_router = APIRouter(prefix="/whatsapp/cloud", tags=["whatsapp cloud webhook"])
router = APIRouter(prefix="/whatsapp/cloud", tags=["whatsapp cloud"])


@webhook_router.get("/webhook", response_class=PlainTextResponse)
def verify_webhook(mode: str | None = Query(None, alias="hub.mode"),
                   token: str | None = Query(None, alias="hub.verify_token"),
                   challenge: str | None = Query(None, alias="hub.challenge")) -> str:
    answer = wa_cloud.verify_subscription(mode, token, challenge)
    if answer is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Verification failed")
    return answer


@webhook_router.post("/webhook")
async def receive_webhook(request: Request, db: Session = Depends(get_db)) -> dict:
    """Always 200 for a correctly signed body, so Meta stops retrying it; processing is idempotent."""
    raw = await request.body()
    if not wa_cloud.verify_signature(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid body")
    counts = wa_cloud.process_webhook(db, payload)
    if counts["new"] or counts["incoming"]:
        logger.info("wa_cloud webhook: %s", counts)
    return {"ok": True}


@router.get("/status")
def cloud_status(_: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    return wa_cloud.connection_status()


class TestSendIn(BaseModel):
    to: str = Field(min_length=8, max_length=32)
    template: str = Field(default="hello_world", min_length=1, max_length=120)
    language: str = Field(default="en_US", min_length=2, max_length=20)


@router.post("/test-send")
def test_send(body: TestSendIn, db: Session = Depends(get_db),
              _: User = Depends(require_role(SUPER_ADMIN))) -> dict:
    try:
        msg = wa_cloud.send_template(db, to=body.to, template=body.template, language=body.language,
                                     purpose="test")
    except wa_cloud.WaCloudBlocked as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    return {"status": msg.status, "to": wa_cloud.masked(msg.to_phone), "attempts": msg.attempts,
            "error": msg.error_title or None, "message_id": msg.id}


@router.get("/usage")
def usage(tenant_id: str | None = None, db: Session = Depends(get_db),
          _: User = Depends(require_role(SUPER_ADMIN))) -> list[dict]:
    q = db.query(WaCloudMessage.tenant_id, WaCloudMessage.pricing_category, WaCloudMessage.billable,
                 func.count(WaCloudMessage.id)).group_by(
        WaCloudMessage.tenant_id, WaCloudMessage.pricing_category, WaCloudMessage.billable)
    if tenant_id:
        q = q.filter(WaCloudMessage.tenant_id == tenant_id)
    return [{"tenant_id": t, "category": c or "", "billable": b, "messages": n} for t, c, b, n in q.all()]
