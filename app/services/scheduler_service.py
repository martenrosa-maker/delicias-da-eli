import logging
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.services.event_service import EventService
from app.database.session import SessionLocal

logger = logging.getLogger("uvicorn")
BRAZIL_TZ = ZoneInfo("America/Sao_Paulo")
scheduler = AsyncIOScheduler(timezone=BRAZIL_TZ)


async def run_daily_ai_drafts():
    """
    Rotina diária automática: busca eventos cuja data menos a antecedência é hoje
    e gera os rascunhos de mensagem com IA.
    """
    logger.info("[Scheduler] Executando rotina diária de geração de mensagens via IA...")
    db = SessionLocal()
    try:
        events_processed = await EventService.process_upcoming_events_ai(db)
        logger.info(f"[Scheduler] Concluído! {events_processed} mensagens rascunhadas pela IA.")
    except Exception as e:
        logger.error(f"[Scheduler] Erro ao processar rascunhos de IA: {str(e)}")
    finally:
        db.close()


def start_scheduler():
    """
    Inicia o agendador de tarefas em segundo plano às 08:00 (horário de Brasília).
    """
    if not scheduler.running:
        scheduler.add_job(
            run_daily_ai_drafts,
            "cron",
            hour=8,
            minute=0,
            id="daily_ai_drafts_job",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("[Scheduler] Agendador automático iniciado (Execução diária às 08:00 America/Sao_Paulo).")