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


def test_license_document_exposes_content_disposition_via_cors(client: TestClient, db_session: Session):
    """Cross-origin license document fetches expose Content-Disposition so filenames resolve accurately."""
    owner = _make_user(db_session, "cors_lic_owner@test.com", UserRole.KITCHEN_OWNER, "CORS License Owner")
    _make_kitchen(db_session, owner, "CORS License Kitchen")
    db_session.commit()

    token = _login(client, owner.email)
    doc_b64 = "data:application/pdf;base64," + base64.b64encode(PDF_BYTES).decode("ascii")
    submit_resp = client.post(
        "/api/v1/kitchen/license/submit",
        json={
            "license_number": "13624011000888",
            "business_name": "CORS License Kitchen",
            "expiry_date": "2029-12-31",
            "document_base64": doc_b64,
            "filename": "kitchen_fssai.pdf",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert submit_resp.status_code in (200, 201), submit_resp.text
    doc_id = submit_resp.json()["documents"][0]["id"]

    resp = client.get(
        f"/api/v1/kitchen/license/document/{doc_id}",
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "https://kitchen-verse-pi.vercel.app",
        },
    )
    assert resp.status_code == 200, resp.text
    assert "content-disposition" in resp.headers
    assert "kitchen_fssai.pdf" in resp.headers["content-disposition"]
    expose = resp.headers.get("access-control-expose-headers", "").lower()
    assert "content-disposition" in expose


def test_menu_item_external_image_url_create_update_and_clear(client: TestClient, db_session: Session):
    """Kitchen owners can paste external http(s) URLs on create/edit, clear them, and unsafe schemes fail validation."""
    owner = _make_user(db_session, "menu_url_owner@test.com", UserRole.KITCHEN_OWNER, "Menu URL Owner")
    _make_kitchen(db_session, owner, "Menu URL Kitchen")
    db_session.commit()

    token = _login(client, owner.email)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create with pasted HTTPS URL
    ext_url_1 = "https://images.example.com/dishes/hyderabadi-biryani.jpg"
    create_resp = client.post(
        "/api/v1/kitchen/menu",
        json={
            "name": "Hyderabadi Dum Biryani",
            "category": "Biryani",
            "cuisine": "Indian",
            "price": 260.0,
            "is_veg": False,
            "is_available": True,
            "image_url": ext_url_1,
        },
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    item_id = created["id"]
    assert created["image_url"] == ext_url_1
    assert created["manual_image_url"] == ext_url_1

    # 2. Update with a second pasted HTTPS URL (must not keep stale manual_image_url)
    ext_url_2 = "https://cdn.example.org/biryani-v2.webp"
    upd_resp = client.put(
        f"/api/v1/kitchen/menu/{item_id}",
        json={"image_url": f"  {ext_url_2}  "},
        headers=headers,
    )
    assert upd_resp.status_code == 200, upd_resp.text
    updated = upd_resp.json()
    assert updated["image_url"] == ext_url_2
    assert updated["manual_image_url"] == ext_url_2

    # 3. Customer menu endpoint sees the external URL cleanly
    cust_resp = client.get("/api/v1/customer/menu")
    assert cust_resp.status_code == 200
    found = next((d for d in cust_resp.json() if d["id"] == item_id), None)
    assert found is not None
    assert found["image_url"] == ext_url_2

    # 4. Clearing image_url removes both image_url and manual_image_url
    clear_resp = client.put(
        f"/api/v1/kitchen/menu/{item_id}",
        json={"image_url": ""},
        headers=headers,
    )
    assert clear_resp.status_code == 200, clear_resp.text
    cleared = clear_resp.json()
    assert cleared["image_url"] is None
    assert cleared["manual_image_url"] is None

    # 5. Unsafe URL scheme rejected
    bad_resp = client.post(
        "/api/v1/kitchen/menu",
        json={
            "name": "Invalid Image Dish",
            "category": "Snacks",
            "cuisine": "Indian",
            "price": 99.0,
            "image_url": "javascript:alert(1)",
        },
        headers=headers,
    )
    assert bad_resp.status_code == 422, bad_resp.text


def test_ingredient_restock_updates_existing_row_without_duplication(client: TestClient, db_session: Session):
    """Restocking adds quantity to the existing ingredient row and creates a ledger entry without duplicating rows."""
    owner = _make_user(db_session, "restock_uniq@test.com", UserRole.KITCHEN_OWNER, "Restock Owner")
    _make_kitchen(db_session, owner, "Restock Kitchen")
    db_session.commit()

    token = _login(client, owner.email)
    headers = {"Authorization": f"Bearer {token}"}

    create_resp = client.post(
        "/api/v1/kitchen/ingredients",
        json={
            "name": "Green Cardamom",
            "unit": "kg",
            "initial_stock": 2.5,
            "minimum_stock_threshold": 0.5,
            "reorder_quantity": 2.0,
        },
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    ing_id = create_resp.json()["id"]

    restock_resp = client.post(
        "/api/v1/kitchen/inventory/restock",
        json={
            "ingredient_id": ing_id,
            "quantity": 3.5,
            "movement_type": "PURCHASE",
            "supplier_name": "Spice Bazaar",
            "total_price": 1400.0,
        },
        headers=headers,
    )
    assert restock_resp.status_code == 200, restock_resp.text
    assert restock_resp.json()["id"] == ing_id
    assert restock_resp.json()["current_stock"] == 6.0

    list_resp = client.get("/api/v1/kitchen/ingredients", headers=headers)
    assert list_resp.status_code == 200
    matching = [i for i in list_resp.json() if i["name"] == "Green Cardamom"]
    assert len(matching) == 1
    assert matching[0]["current_stock"] == 6.0


def test_long_external_image_url_google_unwrap_and_403_fallback(
    client: TestClient,
    db_session: Session,
    monkeypatch,
):
    """Long (>500 char) CDN URLs, Google imgres wrappers, and 403 hotlink-protected URLs persist cleanly."""
    from unittest.mock import MagicMock
    import httpx
    from backend.app.services import image_service

    owner = _make_user(db_session, "long_img_owner@test.com", UserRole.KITCHEN_OWNER, "Long URL Owner")
    kitchen = _make_kitchen(db_session, owner, "Long URL Kitchen")
    db_session.commit()

    token = _login(client, owner.email)
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Create menu item with >900-char CDN URL + Google imgres wrapper
    long_query = "&".join(f"param{i}=value_{'x' * 30}" for i in range(20))
    long_direct_url = f"https://cdn.example.com/dishes/royal-biryani.jpg?{long_query}"
    assert len(long_direct_url) > 800

    import urllib.parse
    google_imgres = f"https://www.google.com/imgres?imgurl={urllib.parse.quote(long_direct_url, safe='')}&tbnid=xyz123"

    create_resp = client.post(
        "/api/v1/kitchen/menu",
        json={
            "name": "Long URL Biryani",
            "category": "Biryani",
            "cuisine": "Indian",
            "price": 299.0,
            "image_url": f"  {google_imgres}  ",
        },
        headers=headers,
    )
    assert create_resp.status_code == 201, create_resp.text
    item_id = create_resp.json()["id"]
    assert create_resp.json()["image_url"] == long_direct_url
    assert create_resp.json()["manual_image_url"] == long_direct_url

    # 2. Upload Image URL endpoint with 403 Forbidden hotlink protection falls back to direct long HTTPS URL
    forbidden_resp = MagicMock()
    forbidden_resp.status_code = 403
    forbidden_resp.headers = {"Content-Type": "text/html"}

    monkeypatch.setattr(image_service, "validate_url_host", lambda url: "cdn.example.com")
    monkeypatch.setattr(httpx.Client, "get", lambda self, url, **kwargs: forbidden_resp)

    hotlink_long_url = f"https://protected.example.com/img/paneer.jpg?{long_query}"
    assert len(hotlink_long_url) > 800

    upload_resp = client.post(
        f"/api/v1/kitchen/menu/{item_id}/upload-image",
        json={"image_url": hotlink_long_url},
        headers=headers,
    )
    assert upload_resp.status_code == 200, upload_resp.text
    saved = upload_resp.json()
    assert saved["image_url"] == hotlink_long_url
    assert saved["manual_image_url"] == hotlink_long_url
    assert saved["image_source"] == "MANUAL"


def test_resend_verification_handles_smtp_failure_gracefully_and_supports_fallbacks(
    client: TestClient,
    db_session: Session,
    monkeypatch,
    caplog,
):
    """
    Blocked/failing SMTP must NEVER 500 on resend-verification; logs verification link,
    supports updating mistyped unverified email, direct fallback verification, and admin verify.
    """
    import logging
    from backend.app.core.email import email_service
    from backend.app.services.auth_service import _resend_cooldowns, _fallback_eligible_emails

    _resend_cooldowns.clear()
    _fallback_eligible_emails.clear()

    unverified = User(
        email="mistyped.cust@test.com",
        hashed_password=get_password_hash("TestPass123!"),
        full_name="Unverified Customer",
        role=UserRole.CUSTOMER,
        is_active=True,
        is_verified=False,
    )
    db_session.add(unverified)
    db_session.flush()
    db_session.add(CustomerProfile(user_id=unverified.id))

    unverified_admin_target = User(
        email="admin.verify.target@test.com",
        hashed_password=get_password_hash("TestPass123!"),
        full_name="Target Customer",
        role=UserRole.CUSTOMER,
        is_active=True,
        is_verified=False,
    )
    db_session.add(unverified_admin_target)
    admin = _make_user(db_session, "smtp_admin@test.com", UserRole.ADMIN, "SMTP Admin")
    db_session.commit()

    def failing_smtp_sync(email: str, verification_url: str):
        raise RuntimeError("SMTP port 587 blocked by firewall")

    monkeypatch.setattr(email_service, "send_verification_email_sync", failing_smtp_sync)

    # 1. Resend verification does NOT return 500 on SMTP failure and logs direct link
    with caplog.at_level(logging.WARNING):
        resend_resp = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": unverified.email},
        )
    assert resend_resp.status_code == 200, resend_resp.text
    payload = resend_resp.json()
    assert payload["status"] == "success"
    assert payload["email_delivered"] is False
    assert payload["delivery_status"] == "fallback"
    assert payload["fallback_allowed"] is True
    assert payload.get("verification_token")
    assert any("/verify-email?token=" in rec.message for rec in caplog.records)

    # 2. Authenticated unverified user updates mistyped email + uses direct fallback verify
    cust_token = _login(client, unverified.email)
    cust_headers = {"Authorization": f"Bearer {cust_token}"}
    upd_resp = client.post(
        "/api/v1/auth/update-unverified-email",
        json={"new_email": "corrected.cust@test.com"},
        headers=cust_headers,
    )
    assert upd_resp.status_code == 200, upd_resp.text
    assert upd_resp.json()["email"] == "corrected.cust@test.com"
    assert upd_resp.json()["fallback_allowed"] is True

    fb_resp = client.post("/api/v1/auth/verify-fallback", headers=cust_headers)
    assert fb_resp.status_code == 200, fb_resp.text
    db_session.refresh(unverified)
    assert unverified.email == "corrected.cust@test.com"
    assert unverified.is_verified is True

    # 3. Admin manual verification endpoint marks remaining unverified user verified
    admin_token = _login(client, admin.email)
    admin_verify_resp = client.post(
        f"/api/v1/admin/users/{unverified_admin_target.id}/verify-email",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert admin_verify_resp.status_code == 200, admin_verify_resp.text
    assert admin_verify_resp.json()["is_email_verified"] is True
    db_session.refresh(unverified_admin_target)
    assert unverified_admin_target.is_verified is True


def test_nearby_kitchens_geocodes_missing_coords_and_defaults_to_15km(
    client: TestClient,
    db_session: Session,
    monkeypatch,
):
    """
    Approved kitchens missing lat/lon auto-resolve & persist coordinates via Nominatim fallback
    and are included within the default >= 15 km radius when radius_km is omitted.
    """
    from unittest.mock import patch

    _GEOCODE_CACHE.clear()
    monkeypatch.setattr(
        GeocodingService,
        "_query_nominatim",
        staticmethod(lambda q, country_code="in": (18.0600, 79.5582) if "kazipet" in q.lower() else None),
    )

    owner = _make_user(db_session, "nearby_geo_owner@test.com", UserRole.KITCHEN_OWNER, "Nearby Geo Owner")
    kitchen = _make_kitchen(
        db_session,
        owner,
        name="Kazipet Heritage Kitchen",
        address="Main Bazar, Kazipet",
        city="Kazipet",
        state="Telangana",
        latitude=None,
        longitude=None,
    )
    db_session.commit()

    # Customer at ~10.2 km away (within >= 15km default radius, outside old 5km default)
    with patch("urllib.request.urlopen", side_effect=Exception("Offline OSRM test")):
        resp = client.get(
            "/api/v1/customer/kitchens",
            params={"latitude": 17.9689, "longitude": 79.5582},
        )
    assert resp.status_code == 200, resp.text
    kitchens = resp.json()
    matched = next((k for k in kitchens if k["id"] == kitchen.id), None)
    assert matched is not None, f"Expected geocoded kitchen within default 15km radius, got: {kitchens}"
    assert matched["latitude"] == 18.06
    assert matched["longitude"] == 79.5582
    assert matched["can_deliver"] is True
    assert matched["distance_km"] is not None and 5.0 < matched["distance_km"] <= 15.0

    db_session.refresh(kitchen)
    assert kitchen.latitude == 18.06
    assert kitchen.longitude == 79.5582
    _GEOCODE_CACHE.clear()


def test_active_promotions_seeded_and_accessible(client: TestClient, db_session: Session):
    """Customer active promotions endpoints return seeded WELCOME20, FEAST100, and BIRYANI15 coupons."""
    for path in ("/api/v1/customer/promotions", "/api/v1/customer/promotions/active"):
        resp = client.get(path)
        assert resp.status_code == 200, resp.text
        promos = resp.json()
        codes = {p["code"] for p in promos}
        assert {"WELCOME20", "FEAST100", "BIRYANI15"}.issubset(codes), f"Missing default promos in {codes}"
        for p in promos:
            assert p["is_active"] is True


def test_demo_showcase_seeder_idempotent_and_rbac_protected(
    client: TestClient,
    db_session: Session,
):
    """Showcase seeder creates 28 multi-status orders across 15 days idempotently; admin endpoint blocks non-admins."""
    from backend.scripts.seed_demo_showcase import seed_demo_showcase

    cust_non_admin = _make_user(db_session, "nonadmin.seed@test.com", UserRole.CUSTOMER, "Non Admin")
    db_session.commit()

    cust_token = _login(client, cust_non_admin.email)
    forbidden = client.post(
        "/api/v1/admin/demo/seed-showcase",
        headers={"Authorization": f"Bearer {cust_token}"},
    )
    assert forbidden.status_code == 403, forbidden.text

    first = seed_demo_showcase(
        db_session,
        customer_email="showcase.cust@test.com",
        kitchen_owner_email="showcase.owner@test.com",
        secondary_customer_email="showcase.cust2@test.com",
        tertiary_customer_email="showcase.cust3@test.com",
    )
    assert first["orders_created"] == 28
    assert first["orders_existing"] == 0
    assert first["menu_items_created"] == 5
    assert first["ingredients_created"] == 6
    assert first["reviews_created"] == 4

    # Verify statuses & real multi-day spread
    orders = (
        db_session.query(Order)
        .filter(Order.order_number.like("SHOWCASE-ORD-%"))
        .all()
    )
    assert len(orders) == 28
    statuses = {o.status for o in orders}
    assert {
        OrderStatus.ORDER_PLACED,
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    }.issubset(statuses)
    distinct_days = {o.created_at.date() for o in orders if o.created_at}
    assert len(distinct_days) >= 10

    # Re-running is strictly idempotent
    second = seed_demo_showcase(
        db_session,
        customer_email="showcase.cust@test.com",
        kitchen_owner_email="showcase.owner@test.com",
        secondary_customer_email="showcase.cust2@test.com",
        tertiary_customer_email="showcase.cust3@test.com",
    )
    assert second["orders_created"] == 0
    assert second["orders_existing"] == 28
    assert second["menu_items_created"] == 0
    assert second["ingredients_created"] == 0
    assert second["reviews_created"] == 0
