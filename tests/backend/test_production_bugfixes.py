"""
Regression tests for production fixes:
1. Authenticated license document streaming + StoredAsset DB fallback when ephemeral disk wipes files.
2. Menu image /uploads/{path} StoredAsset DB fallback when disk file is removed.
3. Per-kitchen, case-insensitive ingredient uniqueness (create & rename, plus cross-kitchen isolation).
4. OpenStreetMap Nominatim geocoding fallback for /api/v1/ml/demand-center when lat/lon are missing.
"""

import base64
import io
import json
import os
from pathlib import Path
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.security import get_password_hash
from backend.app.models.enums import OrderStatus, PaymentStatus, UserRole
from backend.app.models.order import Order
from backend.app.models.user import CustomerProfile, KitchenProfile, User
from backend.app.models.menu import MenuItem
from backend.app.services.fssai_service import SECURE_LICENSES_DIR
from backend.app.services.geocoding_service import GeocodingService, _GEOCODE_CACHE
from backend.app.services.image_service import UPLOADS_DIR


PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n"
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00"
    b"\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _make_user(db: Session, email: str, role: UserRole, full_name: str = "Test User") -> User:
    user = User(
        email=email,
        hashed_password=get_password_hash("TestPass123!"),
        full_name=full_name,
        role=role,
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.flush()
    return user


def _make_kitchen(
    db: Session,
    user: User,
    name: str = "Bugfix Kitchen",
    address: str = "12 Main Rd",
    city: str = "Warangal",
    state: str = "Telangana",
    latitude: float | None = 17.9689,
    longitude: float | None = 79.5941,
) -> KitchenProfile:
    kitchen = KitchenProfile(
        user_id=user.id,
        kitchen_name=name,
        address=address,
        city=city,
        state=state,
        postal_code="506001",
        latitude=latitude,
        longitude=longitude,
        is_open=True,
        is_approved=True,
    )
    db.add(kitchen)
    db.flush()
    return kitchen


def _login(client: TestClient, email: str) -> str:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": "TestPass123!"})
    assert resp.status_code == 200, resp.text
    return resp.json().get("access_token", "")


def test_license_document_auth_and_stored_asset_fallback(client: TestClient, db_session: Session):
    """Unauthenticated requests must 401; owner & admin receive document from StoredAsset even if disk file vanishes."""
    owner1 = _make_user(db_session, "lic_owner1@test.com", UserRole.KITCHEN_OWNER, "License Owner 1")
    _make_kitchen(db_session, owner1, "License Test Kitchen")

    owner2 = _make_user(db_session, "lic_owner2@test.com", UserRole.KITCHEN_OWNER, "License Owner 2")
    _make_kitchen(db_session, owner2, "Other Kitchen")

    admin = _make_user(db_session, "lic_admin@test.com", UserRole.ADMIN, "License Admin")
    db_session.commit()

    owner_token = _login(client, owner1.email)
    doc_b64 = "data:application/pdf;base64," + base64.b64encode(PDF_BYTES).decode("ascii")
    submit_resp = client.post(
        "/api/v1/kitchen/license/submit",
        json={
            "license_number": "13624011000999",
            "business_name": "License Test Kitchen",
            "expiry_date": "2029-12-31",
            "document_base64": doc_b64,
            "filename": "fssai_cert.pdf",
        },
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert submit_resp.status_code in (200, 201), submit_resp.text
    lic_data = submit_resp.json()
    docs = lic_data.get("documents") or []
    assert len(docs) >= 1, f"Expected uploaded license document, got: {lic_data}"
    doc_id = docs[0]["id"]

    # Simulate Render ephemeral filesystem wipe: remove saved license files from disk
    secure_dir = Path(SECURE_LICENSES_DIR)
    if secure_dir.exists():
        for file_path in secure_dir.glob("*"):
            if file_path.is_file():
                try:
                    os.remove(file_path)
                except OSError:
                    pass

    # Clear session cookies & test unauthenticated rejection
    client.cookies.clear()
    unauth_resp = client.get(f"/api/v1/kitchen/license/document/{doc_id}")
    assert unauth_resp.status_code in (401, 403), unauth_resp.text

    # Unrelated kitchen owner must receive 403
    owner2_token = _login(client, owner2.email)
    forbidden_resp = client.get(
        f"/api/v1/kitchen/license/document/{doc_id}",
        headers={"Authorization": f"Bearer {owner2_token}"},
    )
    assert forbidden_resp.status_code == 403, forbidden_resp.text

    # Owning kitchen owner receives PDF bytes from StoredAsset fallback
    owner_resp = client.get(
        f"/api/v1/kitchen/license/document/{doc_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_resp.status_code == 200, owner_resp.text
    assert owner_resp.content == PDF_BYTES
    assert "application/pdf" in owner_resp.headers.get("content-type", "")

    # Admin receives PDF bytes from StoredAsset fallback
    admin_token = _login(client, admin.email)
    admin_resp = client.get(
        f"/api/v1/kitchen/license/document/{doc_id}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_resp.status_code == 200, admin_resp.text
    assert admin_resp.content == PDF_BYTES


def test_menu_image_stored_asset_fallback_when_disk_wiped(client: TestClient, db_session: Session):
    """Uploaded menu image must still serve 200 via StoredAsset fallback even after disk removal."""
    owner = _make_user(db_session, "img_fallback_owner@test.com", UserRole.KITCHEN_OWNER, "Image Fallback Owner")
    kitchen = _make_kitchen(db_session, owner, "Image Fallback Kitchen")
    item = MenuItem(
        kitchen_id=kitchen.id,
        name="Fallback Biryani",
        description="Aromatic biryani dish",
        category="Rice Bowl",
        cuisine="Indian",
        price=220.0,
        is_available=True,
        is_veg=False,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)

    token = _login(client, owner.email)
    upload_resp = client.post(
        f"/api/v1/kitchen/menu/{item.id}/upload-image",
        files={"file": ("biryani.png", io.BytesIO(PNG_BYTES), "image/png")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert upload_resp.status_code == 200, upload_resp.text
    image_url = upload_resp.json()["manual_image_url"]
    assert image_url.startswith("/uploads/menu_images/")

    rel_path = image_url[len("/uploads/"):]
    disk_file = Path(UPLOADS_DIR) / rel_path
    if disk_file.exists():
        os.remove(disk_file)
    assert not disk_file.exists()

    client.cookies.clear()
    serve_resp = client.get(image_url)
    assert serve_resp.status_code == 200, serve_resp.text
    assert serve_resp.content == PNG_BYTES


def test_ingredient_per_kitchen_case_insensitive_uniqueness(client: TestClient, db_session: Session):
    """Same kitchen blocks case/whitespace duplicates on create & rename; other kitchens are unaffected."""
    owner1 = _make_user(db_session, "ing_uniq1@test.com", UserRole.KITCHEN_OWNER, "Ing Owner 1")
    _make_kitchen(db_session, owner1, "Ingredient Kitchen 1")
    owner2 = _make_user(db_session, "ing_uniq2@test.com", UserRole.KITCHEN_OWNER, "Ing Owner 2")
    _make_kitchen(db_session, owner2, "Ingredient Kitchen 2")
    db_session.commit()

    token1 = _login(client, owner1.email)
    headers1 = {"Authorization": f"Bearer {token1}"}

    r1 = client.post(
        "/api/v1/kitchen/ingredients",
        json={
            "name": "Green Chilli",
            "unit": "kg",
            "initial_stock": 5.0,
            "minimum_stock_threshold": 1.0,
            "reorder_quantity": 5.0,
        },
        headers=headers1,
    )
    assert r1.status_code == 201, r1.text

    for dup_variant in ("green chilli", "  GREEN CHILLI  ", "Green  Chilli".replace("  ", " ")):
        dup_resp = client.post(
            "/api/v1/kitchen/ingredients",
            json={
                "name": dup_variant,
                "unit": "kg",
                "initial_stock": 2.0,
                "minimum_stock_threshold": 0.5,
                "reorder_quantity": 2.0,
            },
            headers=headers1,
        )
        assert dup_resp.status_code in (400, 409), f"Expected duplicate rejection for {dup_variant!r}, got {dup_resp.status_code}"
        assert "already exists" in dup_resp.json().get("detail", "").lower()

    # Create another distinct ingredient then attempt rename conflict
    r2 = client.post(
        "/api/v1/kitchen/ingredients",
        json={
            "name": "Red Chilli",
            "unit": "kg",
            "initial_stock": 3.0,
            "minimum_stock_threshold": 1.0,
            "reorder_quantity": 3.0,
        },
        headers=headers1,
    )
    assert r2.status_code == 201, r2.text
    red_id = r2.json()["id"]

    rename_conflict = client.put(
        f"/api/v1/kitchen/ingredients/{red_id}",
        json={"name": "  green chilli "},
        headers=headers1,
    )
    assert rename_conflict.status_code in (400, 409), rename_conflict.text

    # Second kitchen CAN independently create "Green Chilli"
    token2 = _login(client, owner2.email)
    r_other = client.post(
        "/api/v1/kitchen/ingredients",
        json={
            "name": "Green Chilli",
            "unit": "kg",
            "initial_stock": 4.0,
            "minimum_stock_threshold": 1.0,
            "reorder_quantity": 4.0,
        },
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert r_other.status_code == 201, r_other.text


def test_demand_center_nominatim_geocoding_fallback(
    client: TestClient,
    db_session: Session,
    monkeypatch,
):
    """Demand Center resolves missing kitchen & order delivery coords via Nominatim fallback and persists them."""
    _GEOCODE_CACHE.clear()

    def fake_nominatim(query: str, country_code: str = "in"):
        q = query.lower()
        if "hanamkonda" in q or "subedari" in q:
            return (18.0005, 79.5582)
        if "sneha nagar" in q or "street 2" in q:
            return (17.9921, 79.5419)
        return None

    monkeypatch.setattr(GeocodingService, "_query_nominatim", staticmethod(fake_nominatim))

    admin = _make_user(db_session, "geo_admin@test.com", UserRole.ADMIN, "Geo Admin")
    owner = _make_user(db_session, "geo_owner@test.com", UserRole.KITCHEN_OWNER, "Geo Owner")
    cust = _make_user(db_session, "geo_cust@test.com", UserRole.CUSTOMER, "Geo Customer")
    db_session.add(CustomerProfile(user_id=cust.id))

    kitchen = _make_kitchen(
        db_session,
        owner,
        name="Hanamkonda Spice Hub",
        address="Subedari Road",
        city="Hanamkonda",
        state="Telangana",
        latitude=None,
        longitude=None,
    )
    order = Order(
        order_number="ORD-GEO-990011",
        customer_id=cust.id,
        kitchen_id=kitchen.id,
        status=OrderStatus.DELIVERED,
        subtotal=320.0,
        tax=16.0,
        delivery_fee=25.0,
        total_amount=361.0,
        payment_status=PaymentStatus.SUCCESS,
        delivery_latitude=None,
        delivery_longitude=None,
        delivery_address_snapshot=json.dumps({
            "address_line1": "Street 2, Sneha Nagar",
            "city": "Sneha Nagar",
            "state": "Telangana",
            "postal_code": "506001",
        }),
        is_test=False,
    )
    db_session.add(order)
    db_session.commit()

    admin_token = _login(client, admin.email)
    resp = client.get(
        "/api/v1/ml/demand-center",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    matched_kitchens = [k for k in payload.get("cloudkitchen_kitchens", []) if k.get("id") == kitchen.id]
    assert len(matched_kitchens) == 1, f"Kitchen missing from demand center response: {payload}"
    assert matched_kitchens[0]["latitude"] == 18.0005
    assert matched_kitchens[0]["longitude"] == 79.5582

    demand_areas = payload.get("demand_areas", [])
    assert any(
        abs(area["latitude"] - 17.9921) < 0.01 and abs(area["longitude"] - 79.5419) < 0.01
        for area in demand_areas
    ), f"Expected Sneha Nagar demand cluster in response: {demand_areas}"

    db_session.refresh(kitchen)
    db_session.refresh(order)
    assert kitchen.latitude == 18.0005
    assert kitchen.longitude == 79.5582
    assert order.delivery_latitude == 17.9921
    assert order.delivery_longitude == 79.5419
    _GEOCODE_CACHE.clear()
