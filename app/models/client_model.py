from sqlalchemy import Column, Integer, String, DateTime, Boolean, func
from sqlalchemy.orm import relationship
from datetime import datetime
from app.database.base import Base


class Client(Base):
    __tablename__ = "clients"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, nullable=False, index=True)
    phone = Column(String, nullable=False)

    # Conformidade LGPD: Consentimento e Revogação
    lgpd_consent = Column(Boolean, default=False, nullable=False)
    lgpd_consent_at = Column(DateTime, nullable=True)
    lgpd_consent_source = Column(String, nullable=True)  # Ex: "Formulário Web Dashboard"
    lgpd_revoked_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.now, server_default=func.now(), nullable=False)

    events = relationship("Event", back_populates="client", cascade="all, delete-orphan")