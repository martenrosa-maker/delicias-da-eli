from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime
from zoneinfo import ZoneInfo
import logging

from app.database.session import get_db
from app.models.client_model import Client

logger = logging.getLogger("uvicorn")
BRAZIL_TZ = ZoneInfo("America/Sao_Paulo")

router = APIRouter(prefix="/clients", tags=["Clients"])


def now_brazil():
    return datetime.now(BRAZIL_TZ).replace(tzinfo=None)


class ClientCreateSchema(BaseModel):
    name: str
    email: EmailStr
    phone: str
    lgpd_consent: bool = False
    lgpd_consent_source: Optional[str] = "Painel Administrativo Web"


class ClientLGPDUpdateSchema(BaseModel):
    consent: bool
    source: Optional[str] = "Painel Administrativo Web"


@router.post("/", status_code=status.HTTP_201_CREATED)
@router.post("", status_code=status.HTTP_201_CREATED)
async def create_client_json(data: ClientCreateSchema, db: Session = Depends(get_db)):
    """
    Cria um cliente registrando o status, data/hora e origem do consentimento LGPD.
    """
    existing_client = db.query(Client).filter(Client.email == data.email).first()
    if existing_client:
        logger.warning(f"[Clients] Tentativa de cadastro com e-mail duplicado: {data.email}")
        raise HTTPException(
            status_code=400,
            detail="Este e-mail já está cadastrado para outro cliente."
        )

    try:
        timestamp = now_brazil() if data.lgpd_consent else None
        new_client = Client(
            name=data.name,
            email=data.email,
            phone=data.phone,
            lgpd_consent=data.lgpd_consent,
            lgpd_consent_at=timestamp,
            lgpd_consent_source=data.lgpd_consent_source if data.lgpd_consent else None,
            lgpd_revoked_at=None,
        )
        db.add(new_client)
        db.commit()
        db.refresh(new_client)
        logger.info(
            f"[Clients] Cliente '{data.name}' cadastrado (ID: {new_client.id}) | "
            f"LGPD Consentimento: {new_client.lgpd_consent}."
        )
        return new_client
    except IntegrityError as e:
        db.rollback()
        logger.error(f"[Clients] Erro de integridade ao salvar cliente: {str(e)}")
        raise HTTPException(
            status_code=400,
            detail="Erro de integridade ao salvar cliente no banco de dados."
        )


@router.patch("/{client_id}/lgpd")
async def update_client_lgpd(client_id: int, data: ClientLGPDUpdateSchema, db: Session = Depends(get_db)):
    """
    Registra novo aceite ou revogação do consentimento LGPD com data, hora e origem.
    """
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")

    now = now_brazil()
    if data.consent:
        client.lgpd_consent = True
        client.lgpd_consent_at = now
        client.lgpd_consent_source = data.source or "Painel Administrativo Web"
        client.lgpd_revoked_at = None
        logger.info(f"[LGPD] Consentimento concedido para Cliente ID {client_id} em {now} ({client.lgpd_consent_source}).")
    else:
        client.lgpd_consent = False
        client.lgpd_revoked_at = now
        client.lgpd_consent_source = data.source or "Revogado via Painel Web"
        logger.warning(f"[LGPD] Consentimento REVOGADO para Cliente ID {client_id} em {now}.")

    db.commit()
    return {"message": "Status de consentimento LGPD atualizado com sucesso."}


@router.delete("/{client_id}")
async def delete_client(client_id: int, db: Session = Depends(get_db)):
    """
    Exclui um cliente e os seus eventos associados.
    """
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Cliente não encontrado.")

    db.delete(client)
    db.commit()
    logger.info(f"[Clients] Cliente ID {client_id} excluído.")
    return {"message": "Cliente excluído com sucesso."}