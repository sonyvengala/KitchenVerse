"""
Persistent Binary Asset Model.
Stores uploaded menu images and secure FSSAI license documents in PostgreSQL/SQLite
so ephemeral container restarts (such as Render free/starter instances) never lose files.
"""
from datetime import datetime, timezone
import uuid
from sqlalchemy import Column, String, Integer, LargeBinary, DateTime
from backend.app.core.database import Base


def utc_now():
    return datetime.now(timezone.utc)


class StoredAsset(Base):
    __tablename__ = "stored_assets"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    storage_key = Column(String(255), unique=True, nullable=False, index=True)
    original_filename = Column(String(255), nullable=False)
    mime_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    file_hash = Column(String(64), nullable=True, index=True)
    data = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)

