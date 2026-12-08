import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.orm import Session

from app.models.event_model import Event
from app.repositories.event_repository import EventRepository
from app.schemas.event_schema import EventCreate
from app.services.ai_service import AIService

logger = logging.getLogger("uvicorn")
BRAZIL_TZ = ZoneInfo("America/Sao_Paulo")


class EventService:
    def __init__(self, db: Session):
        self.repository = EventRepository(db)

    def create_event(self, event_data: EventCreate):
        return self.repository.create(event_data)

    def get_client_events(self, client_id: int):
        return self.repository.get_by_client_id(client_id)

    @staticmethod
    async def process_upcoming_events_ai(db: Session, include_overdue_window: bool = False) -> int:
        """
        Busca eventos pendentes cuja data menos a antecedência (event_date - advance_days)
        é hoje (horário de Brasília) e gera a mensagem personalizada via IA.

        Se include_overdue_window=True, também captura eventos que já entraram na janela
        de antecedência (trigger_date <= today <= event_date) e ainda não possuem rascunho.
        """
        today = datetime.now(BRAZIL_TZ).date()
        pending_events = db.query(Event).filter(Event.status == "pending").all()
        processed_count = 0

        for event in pending_events:
            # Ignora se já existe rascunho gerado ou editado
            if event.custom_message and event.custom_message.strip():
                continue

            if not event.event_date or not event.client:
                continue

            advance = event.advance_days if event.advance_days is not None else 7
            trigger_date = event.event_date - timedelta(days=advance)

            # Regra principal: data do evento menos a antecedência é hoje
            is_due_today = (trigger_date == today)
            is_within_window = include_overdue_window and (trigger_date <= today <= event.event_date)

            if not (is_due_today or is_within_window):
                continue

            try:
                event_date_fmt = event.event_date.strftime("%d/%m/%Y")
                draft = await AIService.generate_reminder_message(
                    client_name=event.client.name,
                    event_name=event.title,
                    event_date=event_date_fmt,
                )
                event.custom_message = draft
                processed_count += 1
                logger.info(
                    f"[EventService] Mensagem gerada para Evento ID {event.id} "
                    f"('{event.title}' - Cliente: {event.client.name})."
                )
            except Exception as e:
                logger.error(
                    f"[EventService] Erro ao gerar mensagem IA para Evento ID {event.id}: {str(e)}"
                )

        if processed_count > 0:
            db.commit()

        return processed_count