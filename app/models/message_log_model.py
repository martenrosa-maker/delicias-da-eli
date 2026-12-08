from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text
from sqlalchemy.orm import relationship
from datetime import datetime
from zoneinfo import ZoneInfo
from app.database.base import Base

BRAZIL_TZ = ZoneInfo("America/Sao_Paulo")


def now_brazil():
    return datetime.now(BRAZIL_TZ).replace(tzinfo=None)


class MessageLog(Base):
    __tablename__ = "message_logs"

    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id", ondelete="SET NULL"), nullable=True)
    event_id = Column(Integer, ForeignKey("events.id", ondelete="SET NULL"), nullable=True)
    recipient_name = Column(String, nullable=False)
    recipient_phone = Column(String, nullable=False)
    message_body = Column(Text, nullable=True)
    status = Column(String, nullable=False)  # "sent", "failed", "blocked_lgpd"
    error_message = Column(Text, nullable=True)
    attempted_at = Column(DateTime, default=now_brazil, nullable=False)

    client = relationship("Client")
    event = relationship("Event")