"""
Database-backed Asset Persistence Helper.
Keeps uploaded files durable across ephemeral filesystem restarts.
"""
import logging
from typing import Optional
from sqlalchemy.orm import Session
from backend.app.models.asset import StoredAsset

logger = logging.getLogger(__name__)


def normalize_storage_key(key: str) -> str:
    return (key or "").replace("\\", "/").lstrip("/")


def save_stored_asset(
    db: Optional[Session],
    storage_key: str,
    data: bytes,
    mime_type: str,
    original_filename: str,
    file_hash: Optional[str] = None,
) -> Optional[StoredAsset]:
    """Persist or update binary asset bytes in the database."""
    if db is None or not data:
        return None

    clean_key = normalize_storage_key(storage_key)
    if not clean_key:
        return None

    try:
        existing = db.query(StoredAsset).filter(StoredAsset.storage_key == clean_key).first()
        if existing:
            existing.data = data
            existing.mime_type = mime_type
            existing.original_filename = original_filename
            existing.file_size = len(data)
            existing.file_hash = file_hash
            db.flush()
            return existing

        asset = StoredAsset(
            storage_key=clean_key,
            original_filename=original_filename,
            mime_type=mime_type,
            file_size=len(data),
            file_hash=file_hash,
            data=data,
        )
        db.add(asset)
        db.flush()
        return asset
    except Exception as exc:
        logger.warning("Failed persisting stored asset '%s': %s", clean_key, exc)
        return None


def get_stored_asset(
    db: Session,
    storage_key: str,
    file_hash: Optional[str] = None,
) -> Optional[StoredAsset]:
    """Retrieve a stored asset by storage_key, with optional file_hash fallback."""
    clean_key = normalize_storage_key(storage_key)
    if clean_key:
        asset = db.query(StoredAsset).filter(StoredAsset.storage_key == clean_key).first()
        if asset:
            return asset
    if file_hash:
        return db.query(StoredAsset).filter(StoredAsset.file_hash == file_hash).first()
    return None

