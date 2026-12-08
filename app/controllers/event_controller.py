from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional
from datetime import date
import logging

from app.database.session import get_db
from app.models.event_model import Event
from app.models.message_log_model import MessageLog
from app.services.evolution_service import EvolutionService
from app.services.event_service import EventService

logger = logging.getLogger("uvicorn")

router = APIRouter(prefix="/events", tags=["Events"])


class EventCreateSchema(BaseModel):
    title: str
    event_date: date
    advance_days: int = 7
    custom_message: Optional[str] = None
    client_id: int


@router.post("/", status_code=status.HTTP_201_CREATED)
@router.post("", status_code=status.HTTP_201_CREATED)
async def create_event(data: EventCreateSchema, db: Session = Depends(get_db)):
    """
    Cria um evento associado a um cliente.
    """
    new_event = Event(
        title=data.title,
        event_date=data.event_date,
        advance_days=data.advance_days,
        custom_message=data.custom_message,
        client_id=data.client_id,
        status="pending",
    )
    db.add(new_event)
    db.commit()
    db.refresh(new_event)
    logger.info(f"[Events] Evento '{data.title}' criado com sucesso para o Cliente ID {data.client_id}.")
    return new_event


@router.post("/trigger-scheduler")
async def trigger_scheduler_manual(db: Session = Depends(get_db)):
    """
    Executa manualmente a mesma rotina do agendador diário para os eventos
    cuja data menos a antecedência é hoje.
    """
    count = await EventService.process_upcoming_events_ai(db)
    return {
        "status": "success",
        "message": f"Processamento concluído. {count} mensagens foram geradas pela IA.",
    }


@router.post("/{event_id}/approve-and-send")
async def approve_and_send_event_message(event_id: int, db: Session = Depends(get_db)):
    """
    Verifica o consentimento LGPD, envia via WhatsApp Cloud API e registra
    a tentativa na tabela message_logs.
    """
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Evento não encontrado")

    if not event.client or not event.client.phone:
        raise HTTPException(status_code=400, detail="Cliente não possui telefone cadastrado")

    client = event.client

    # 1. Bloqueio obrigatório de conformidade LGPD
    if not client.lgpd_consent:
        error_msg = "Envio bloqueado pela LGPD: cliente não possui consentimento ativo ou revogou a autorização."
        log_entry = MessageLog(
            client_id=client.id,
            event_id=event.id,
            recipient_name=client.name,
            recipient_phone=client.phone,
            message_body=event.custom_message,
            status="blocked_lgpd",
            error_message=error_msg,
        )
        db.add(log_entry)
        db.commit()
        logger.warning(f"[LGPD] {error_msg} (Cliente ID {client.id})")
        raise HTTPException(status_code=403, detail=error_msg)

    event_date_fmt = event.event_date.strftime("%d/%m/%Y") if event.event_date else ""

    # 2. Disparo através da WhatsApp Cloud API
    result = EvolutionService.send_event_reminder(
        to_phone=client.phone,
        client_name=client.name,
        event_name=event.title,
        event_date=event_date_fmt,
        custom_message=event.custom_message,
    )

    if not result.get("success"):
        error_detail = str(result.get("error") or "Erro desconhecido na API do WhatsApp")
        log_entry = MessageLog(
            client_id=client.id,
            event_id=event.id,
            recipient_name=client.name,
            recipient_phone=client.phone,
            message_body=event.custom_message,
            status="failed",
            error_message=error_detail,
        )
        db.add(log_entry)
        db.commit()
        raise HTTPException(
            status_code=500,
            detail=f"Falha ao enviar mensagem pelo WhatsApp: {error_detail}",
        )

    # 3. Sucesso: atualiza status do evento e grava log de auditoria
    event.status = "sent"
    log_entry = MessageLog(
        client_id=client.id,
        event_id=event.id,
        recipient_name=client.name,
        recipient_phone=client.phone,
        message_body=event.custom_message,
        status="sent",
        error_message=None,
    )
    db.add(log_entry)
    db.commit()

    return {"message": "Mensagem aprovada e enviada com sucesso!"}