"""
FastAPI Main Application Entrypoint.
KitchenVerse Backend.
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.app.core.config import settings
from backend.app.api.api_v1 import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Register running asyncio event loop for thread-safe WebSocket broadcasts
    import asyncio
    from backend.app.websockets.connection_manager import ws_manager
    ws_manager.set_event_loop(asyncio.get_running_loop())

    # Startup operations: ensure database schema is initialized
    from backend.app.core.database import Base, engine, SessionLocal, ensure_schema_compatibility
    import backend.app.models
    Base.metadata.create_all(bind=engine)
    ensure_schema_compatibility(engine)

    # Idempotent Admin Account Bootstrap
    from backend.app.models.user import User
    from backend.app.models.enums import UserRole
    from backend.app.core.security import get_password_hash
    import uuid

    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.role == UserRole.ADMIN).first()
        if not admin:
            is_prod = str(settings.APP_ENV).lower() == "production"
            admin_email = os.getenv("ADMIN_EMAIL")
            admin_password = os.getenv("ADMIN_PASSWORD")

            if is_prod:
                # In production, NEVER use insecure default passwords or accounts
                if not admin_email or not admin_password:
                    import logging
                    logging.getLogger("uvicorn.error").warning(
                        "Production admin bootstrap skipped: ADMIN_EMAIL and ADMIN_PASSWORD must be explicitly configured via environment variables."
                    )
                elif len(admin_password) < 8:
                    import logging
                    logging.getLogger("uvicorn.error").warning(
                        "Production admin bootstrap skipped: ADMIN_PASSWORD must be at least 8 characters."
                    )
                else:
                    admin_user = User(
                        id=str(uuid.uuid4()),
                        email=admin_email.strip().lower(),
                        hashed_password=get_password_hash(admin_password),
                        full_name=os.getenv("ADMIN_NAME", "Platform Administrator"),
                        phone_number=os.getenv("ADMIN_PHONE", "+919999999999"),
                        role=UserRole.ADMIN,
                        is_active=True,
                        is_verified=True,
                    )
                    db.add(admin_user)
                    db.commit()
            else:
                # Development and testing mode fallback only
                dev_email = admin_email or "admin@cloudkitchen.com"
                dev_password = admin_password or "AdminPass123!"
                admin_user = User(
                    id=str(uuid.uuid4()),
                    email=dev_email,
                    hashed_password=get_password_hash(dev_password),
                    full_name="Development Administrator",
                    phone_number="+919999999999",
                    role=UserRole.ADMIN,
                    is_active=True,
                    is_verified=True,
                )
                db.add(admin_user)
                db.commit()

        from backend.app.services.customer_service import CustomerService
        CustomerService.ensure_default_promotions(db, only_if_empty=False)
    except Exception:
        db.rollback()
    finally:
        db.close()

    yield
    # Shutdown cleanup


app = FastAPI(
    title=settings.APP_NAME,
    description="Multi-tenant Cloud Kitchen management and customer ordering platform with real-time operations and ML demand forecasting.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# CORS Middleware (credentials=True required for secure HttpOnly cookie session auth)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.middleware("http")
async def browser_admin_redirect_middleware(request, call_next):
    """
    If a web browser directly requests an /admin UI page on the backend port
    (e.g. http://localhost:8000/admin/notifications with Accept: text/html),
    redirect the browser to the Frontend Admin Portal (http://localhost:3000/admin/notifications).
    API calls (Accept: application/json, fetch, or XHR) continue directly to the backend.
    """
    path = request.url.path
    if path == "/admin" or path.startswith("/admin/"):
        accept = request.headers.get("accept", "")
        if "text/html" in accept and "application/json" not in accept:
            from fastapi.responses import RedirectResponse
            frontend_url = settings.FRONTEND_URL.rstrip("/")
            target_url = f"{frontend_url}{path}"
            if request.url.query:
                target_url += f"?{request.url.query}"
            return RedirectResponse(url=target_url, status_code=307)

    return await call_next(request)

# Mount API routers (both /api/v1 and /api for compatibility)
app.include_router(api_router, prefix="/api/v1")
app.include_router(api_router, prefix="/api")

# Static files for uploaded/generated images (with durable DB fallback for ephemeral Render disks)
import os
from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from backend.app.core.database import get_db

uploads_dir = os.path.join(os.getcwd(), "data", "uploads")
os.makedirs(uploads_dir, exist_ok=True)


@app.get("/uploads/{file_path:path}", include_in_schema=False)
def serve_uploaded_asset(file_path: str, db: Session = Depends(get_db)):
    """Serve uploaded menu images from local disk, falling back to PostgreSQL StoredAsset if disk was reset."""
    rel_key = (file_path or "").replace("\\", "/").lstrip("/")
    if not rel_key or ".." in rel_key.split("/"):
        raise HTTPException(status_code=404, detail="File not found")

    abs_uploads = os.path.abspath(uploads_dir)
    target_path = os.path.abspath(os.path.join(abs_uploads, rel_key))
    if not target_path.startswith(abs_uploads + os.sep) and target_path != abs_uploads:
        raise HTTPException(status_code=404, detail="File not found")

    if os.path.isfile(target_path):
        return FileResponse(target_path)

    from backend.app.services.asset_service import get_stored_asset
    asset = get_stored_asset(db, rel_key)
    if asset and asset.data:
        try:
            os.makedirs(os.path.dirname(target_path), exist_ok=True)
            with open(target_path, "wb") as f:
                f.write(asset.data)
        except Exception:
            pass
        return Response(
            content=asset.data,
            media_type=asset.mime_type,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    raise HTTPException(status_code=404, detail="File not found")


app.mount("/uploads", StaticFiles(directory=uploads_dir), name="uploads")

from backend.app.api.routes.admin import router as admin_router
app.include_router(admin_router)

from backend.app.api.routes.websockets import router as ws_router
app.include_router(ws_router)


@app.get("/")
def read_root():
    return {
        "platform": settings.APP_NAME,
        "message": f"Welcome to {settings.APP_NAME} API",
        "environment": settings.APP_ENV,
        "api_docs": "/docs",
        "api_v1": "/api/v1"
    }


from backend.app.api.routes.health import check_health
from backend.app.core.database import get_db
from sqlalchemy.orm import Session
from fastapi import Depends

@app.get("/health", tags=["Health"])
def root_health_alias(db: Session = Depends(get_db)):
    """Lightweight root health alias for load balancers and container probes."""
    return check_health(db)
