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


class EventMessageUpdateSchema(BaseModel):
    custom_message: str


def translate_whatsapp_error(raw_error: str) -> str:
    """
    Converte códigos técnicos da Meta/API em linguagem clara para o usuário final.
    """
    err = (raw_error or "").lower()
    if "401" in err or "token" in err or "expired" in err or "unauthorized" in err:
        return "A conexão com o WhatsApp expirou ou precisa ser reautorizada pelo administrador."
    if "131030" in err or "not in allowed list" in err or "recipient" in err:
        return "Este número de telefone ainda não está liberado para receber mensagens no modo de teste do WhatsApp."
    if "131026" in err or "undeliverable" in err:
        return "O número informado não possui WhatsApp ativo ou está incorreto."
    if "phone" in err or "invalid" in err or "parameter" in err:
        return "O número de telefone do cliente está em formato inválido. Verifique o DDD e o número."
    if "timeout" in err or "connection" in err:
        return "Não foi possível conectar ao servidor do WhatsApp no momento. Tente novamente em instantes."
    return "Não foi possível concluir o envio pelo WhatsApp. Verifique o número do cliente e tente novamente."


def execute_whatsapp_dispatch(event: Event, db: Session) -> dict:
    """
    Executa a validação LGPD, dispara o envio e grava o resultado na tabela message_logs.
    """
    client = event.client
    if not client or not client.phone:
        raise HTTPException(
            status_code=400,
            detail="O cliente selecionado não possui um número de WhatsApp cadastrado."
        )

    if not client.lgpd_consent:
        friendly_msg = "Envio bloqueado: este cliente ainda não autorizou o contato via WhatsApp (LGPD)."
        log_entry = MessageLog(
            client_id=client.id,
            event_id=event.id,
            recipient_name=client.name,
            recipient_phone=client.phone,
            message_body=event.custom_message,
            status="blocked_lgpd",
            error_message=friendly_msg,
        )
        db.add(log_entry)
        db.commit()
        raise HTTPException(status_code=403, detail=friendly_msg)

    event_date_fmt = event.event_date.strftime("%d/%m/%Y") if event.event_date else ""

    result = EvolutionService.send_event_reminder(
        to_phone=client.phone,
        client_name=client.name,
        event_name=event.title,
        event_date=event_date_fmt,
        custom_message=event.custom_message,
    )

    if not result.get("success"):
        raw_error = str(result.get("error") or "")
        logger.error(f"[WhatsApp API Erro Técnico] Evento ID {event.id}: {raw_error}")
        friendly_error = translate_whatsapp_error(raw_error)

        log_entry = MessageLog(
            client_id=client.id,
            event_id=event.id,
            recipient_name=client.name,
            recipient_phone=client.phone,
            message_body=event.custom_message,
            status="failed",
            error_message=friendly_error,
        )
        db.add(log_entry)
        db.commit()
        raise HTTPException(status_code=502, detail=friendly_error)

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

    return {"message": f"Mensagem enviada com sucesso para {client.name}!"}


@router.post("/", status_code=status.HTTP_201_CREATED)
@router.post("", status_code=status.HTTP_201_CREATED)
async def create_event(data: EventCreateSchema, db: Session = Depends(get_db)):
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
    return new_event


@router.post("/trigger-scheduler")
async def trigger_scheduler_manual(db: Session = Depends(get_db)):
    count = await EventService.process_upcoming_events_ai(db)
    return {
        "status": "success",
        "message": f"Análise concluída! {count} nova(s) mensagem(ns) preparada(s) para revisão.",
    }


@router.put("/{event_id}/message")
async def update_event_message(event_id: int, data: EventMessageUpdateSchema, db: Session = Depends(get_db)):
    """
    Edita o texto da mensagem antes da aprovação e envio.
    """
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado no sistema.")

    if event.status != "pending":
        raise HTTPException(status_code=400, detail="Apenas mensagens pendentes podem ser editadas.")

    clean_text = data.custom_message.strip()
    if not clean_text:
        raise HTTPException(status_code=400, detail="O texto da mensagem não pode ficar em branco.")

    event.custom_message = clean_text
    db.commit()
    return {"message": "Texto da mensagem atualizado com sucesso!"}


@router.post("/{event_id}/cancel")
async def cancel_event_message(event_id: int, db: Session = Depends(get_db)):
    """
    Cancela uma mensagem pendente antes do envio e registra no histórico.
    """
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado no sistema.")

    if event.status != "pending":
        raise HTTPException(status_code=400, detail="Este lembrete já foi finalizado ou cancelado.")

    event.status = "canceled"

    if event.client:
        log_entry = MessageLog(
            client_id=event.client.id,
            event_id=event.id,
            recipient_name=event.client.name,
            recipient_phone=event.client.phone,
            message_body=event.custom_message,
            status="canceled",
            error_message="Envio cancelado manualmente pelo operador antes do disparo.",
        )
        db.add(log_entry)

    db.commit()
    return {"message": "Envio cancelado com sucesso."}


@router.post("/{event_id}/approve-and-send")
async def approve_and_send_event_message(event_id: int, db: Session = Depends(get_db)):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado no sistema.")

    return execute_whatsapp_dispatch(event, db)


@router.post("/logs/{log_id}/retry")
async def retry_failed_message(log_id: int, db: Session = Depends(get_db)):
    """
    Reenvia uma mensagem que falhou ou foi bloqueada anteriormente.
    """
    log_record = db.query(MessageLog).filter(MessageLog.id == log_id).first()
    if not log_record:
        raise HTTPException(status_code=404, detail="Registro de envio não encontrado.")

    if log_record.status == "sent":
        raise HTTPException(status_code=400, detail="Esta mensagem já foi enviada com sucesso anteriormente.")

    event = db.query(Event).filter(Event.id == log_record.event_id).first() if log_record.event_id else None
    if not event:
        raise HTTPException(
            status_code=404,
            detail="O agendamento original desta mensagem foi excluído e não pode ser reenviado."
        )

    if event.status == "sent":
        raise HTTPException(status_code=400, detail="Este agendamento já recebeu uma entrega com sucesso.")

    # Restaura o texto do histórico caso o evento não tenha rascunho
    if not event.custom_message and log_record.message_body:
        event.custom_message = log_record.message_body

    return execute_whatsapp_dispatch(event, db)