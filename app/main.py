import os
import logging
from pathlib import Path
from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, Depends
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

BASE_DIR = Path(__file__).resolve().parent.parent
env_path = BASE_DIR / ".env"
load_dotenv(dotenv_path=env_path, override=False)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("uvicorn")

from app.config.settings import settings
from app.controllers import client_controller, event_controller
from app.views import dashboard_view
from app.database.session import engine, SessionLocal, get_db
from app.database.base import Base
from app.models.message_log_model import MessageLog
from app.models.user_model import User
from app.utils.security import hash_password, verify_password
from app.services.scheduler_service import start_scheduler

Base.metadata.create_all(bind=engine)

# Migração leve para colunas LGPD na tabela clients existente
with engine.begin() as conn:
    conn.execute(text("ALTER TABLE clients ADD COLUMN IF NOT EXISTS lgpd_consent BOOLEAN NOT NULL DEFAULT FALSE"))
    conn.execute(text("ALTER TABLE clients ADD COLUMN IF NOT EXISTS lgpd_consent_at TIMESTAMP"))
    conn.execute(text("ALTER TABLE clients ADD COLUMN IF NOT EXISTS lgpd_consent_source VARCHAR"))
    conn.execute(text("ALTER TABLE clients ADD COLUMN IF NOT EXISTS lgpd_revoked_at TIMESTAMP"))

# Garante a existência do usuário administrador inicial com senha criptografada (bcrypt)
def seed_initial_admin():
    db = SessionLocal()
    try:
        existing_user = db.query(User).filter(User.username == settings.ADMIN_USER).first()
        if not existing_user:
            admin_user = User(
                username=settings.ADMIN_USER,
                password_hash=hash_password(settings.ADMIN_PASSWORD),
                is_active=True
            )
            db.add(admin_user)
            db.commit()
            logger.info(f"[Auth] Usuário administrador '{settings.ADMIN_USER}' criado no banco com senha em hash (bcrypt).")
    except Exception as e:
        db.rollback()
        logger.error(f"[Auth] Erro ao inicializar usuário administrador: {str(e)}")
    finally:
        db.close()

seed_initial_admin()

app = FastAPI(
    title="Delícias da Eli - Gestão de Eventos e Clientes",
    description="Sistema de gestão de clientes e automação de lembretes via WhatsApp e IA",
    version="1.0.0"
)

templates_dir = BASE_DIR / "app" / "views" / "templates"
if not templates_dir.exists():
    templates_dir = BASE_DIR / "app" / "templates"
templates = Jinja2Templates(directory=str(templates_dir))


@app.middleware("http")
async def auth_guard_middleware(request: Request, call_next):
    public_paths = ("/login", "/logout", "/static", "/favicon.ico")
    path = request.url.path

    if path.startswith(public_paths):
        return await call_next(request)

    if not request.session.get("authenticated"):
        return RedirectResponse(url="/login", status_code=302)

    return await call_next(request)


app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

static_dir = BASE_DIR / "app" / "views" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

app.include_router(client_controller.router)
app.include_router(event_controller.router)
app.include_router(dashboard_view.router)


@app.on_event("startup")
async def startup_event():
    logger.info("=== INICIALIZANDO DELÍCIAS DA ELI API ===")
    try:
        start_scheduler()
    except Exception as e:
        logger.error(f"Erro ao iniciar o agendador automático: {str(e)}")


@app.get("/")
async def root(request: Request):
    if request.session.get("authenticated"):
        return RedirectResponse(url="/dashboard", status_code=302)
    return RedirectResponse(url="/login", status_code=302)


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    if request.session.get("authenticated"):
        return RedirectResponse(url="/dashboard", status_code=302)
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.username == username.strip(), User.is_active == True).first()

    if user and verify_password(password, user.password_hash):
        request.session["authenticated"] = True
        request.session["user"] = user.username
        request.session["user_id"] = user.id
        logger.info(f"[Auth] Login bem-sucedido para '{user.username}'.")
        return RedirectResponse(url="/dashboard", status_code=302)

    logger.warning(f"[Auth] Tentativa de login inválida para '{username}'.")
    return templates.TemplateResponse(
        request,
        "login.html",
        {"error": "Usuário ou senha incorretos. Verifique seus dados e tente novamente."},
        status_code=401,
    )


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=302)