from pathlib import Path
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, joinedload
import logging

from app.database.session import get_db
from app.models.client_model import Client
from app.models.event_model import Event
from app.models.message_log_model import MessageLog

logger = logging.getLogger("uvicorn")

router = APIRouter(tags=["Dashboard"])

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@router.get("/dashboard", response_class=HTMLResponse)
async def read_dashboard(request: Request, db: Session = Depends(get_db)):
    """
    Carrega clientes, eventos, mensagens pendentes e histórico de envios (auditoria).
    """
    clients = db.query(Client).order_by(Client.id.desc()).all()
    events = db.query(Event).options(joinedload(Event.client)).all()

    pending_events = (
        db.query(Event)
        .options(joinedload(Event.client))
        .filter(Event.status == "pending")
        .filter(Event.custom_message.isnot(None))
        .all()
    )

    message_logs = (
        db.query(MessageLog)
        .order_by(MessageLog.attempted_at.desc())
        .limit(50)
        .all()
    )

    logger.info(
        f"[Dashboard] {len(clients)} clientes, {len(pending_events)} pendentes "
        f"e {len(message_logs)} logs carregados."
    )

    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "clients": clients,
            "events": events,
            "pending_events": pending_events,
            "message_logs": message_logs,
        },
    )