"""
Idempotent Demo Showcase Seeder for KitchenVerse.

Populates realistic Hanamkonda / Warangal data without overwriting existing accounts or wiping data:
- Ensures `rohithkalli00@gmail.com` is verified (`is_verified=True`, `is_active=True`) with saved addresses.
- Ensures an APPROVED cloud kitchen (`KITS Gourmet Cloud Kitchen` / `b23it030@kitsw.ac.in` or owner if specified)
  with Hanamkonda coordinates, VERIFIED FSSAI license, menu items with valid HTTPS food URLs, ingredients,
  inventory, and recipes.
- Seeds default active promotional coupons (`WELCOME20`, `FEAST100`, `BIRYANI15`).
- Generates 28 deterministic realistic orders (`SHOWCASE-ORD-001` .. `SHOWCASE-ORD-028`) across the past
  14 days + today (`ORDER_PLACED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`) with payments and reviews.

Usage (CLI from repo root):
    python -m backend.scripts.seed_demo_showcase
"""

import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

# Suppress live SMTP/HTTP emails during seeding
os.environ.setdefault("EMAIL_PROVIDER", "console")

from backend.app.core.database import SessionLocal
from backend.app.core.security import get_password_hash
from backend.app.models.enums import (
    InventoryStatus,
    LicenseStatus,
    OrderStatus,
    PaymentStatus,
    UserRole,
)
from backend.app.models.inventory import Inventory
from backend.app.models.license import KitchenLicense
from backend.app.models.menu import Ingredient, MenuItem, MenuItemIngredient
from backend.app.models.order import Order, OrderItem, Payment, Review
from backend.app.models.user import Address, CustomerProfile, KitchenProfile, User
from backend.app.services.customer_service import CustomerService


DEMO_LOCATIONS = [
    {
        "label": "Home",
        "address_line1": "H.No 2-4-118, Nakkalagutta Main Rd",
        "city": "Hanamkonda",
        "state": "Telangana",
        "postal_code": "506001",
        "latitude": 17.9950,
        "longitude": 79.5550,
    },
    {
        "label": "Work",
        "address_line1": "Plot 14, Subedari Chowrastha",
        "city": "Hanamkonda",
        "state": "Telangana",
        "postal_code": "506001",
        "latitude": 17.9912,
        "longitude": 79.5498,
    },
    {
        "label": "Other",
        "address_line1": "Street 2, Sneha Nagar Colony",
        "city": "Sneha Nagar",
        "state": "Telangana",
        "postal_code": "506001",
        "latitude": 17.9921,
        "longitude": 79.5419,
    },
    {
        "label": "Campus",
        "address_line1": "Kazipet Main Bazar, Near Railway Gate",
        "city": "Kazipet",
        "state": "Telangana",
        "postal_code": "506003",
        "latitude": 17.9770,
        "longitude": 79.5140,
    },
    {
        "label": "College",
        "address_line1": "Vidyanagar Cross Road, Kakatiya University Rd",
        "city": "Hanamkonda",
        "state": "Telangana",
        "postal_code": "506009",
        "latitude": 18.0045,
        "longitude": 79.5612,
    },
    {
        "label": "Station",
        "address_line1": "MG Road, Near Warangal Railway Station",
        "city": "Warangal",
        "state": "Telangana",
        "postal_code": "506002",
        "latitude": 17.9689,
        "longitude": 79.5941,
    },
]


def _ensure_user(
    db: Session,
    email: str,
    full_name: str,
    role: UserRole,
    plain_password: str,
    phone_number: str = "+91 9876543210",
) -> tuple[User, bool]:
    clean_email = email.strip().lower()
    user = db.query(User).filter(User.email == clean_email).first()
    if user:
        changed = False
        if not user.is_verified:
            user.is_verified = True
            changed = True
        if not user.is_active:
            user.is_active = True
            changed = True
        if changed:
            db._allow_auth_service_update = True
            db.flush()
        return user, False

    user = User(
        id=str(uuid.uuid4()),
        email=clean_email,
        hashed_password=get_password_hash(plain_password),
        full_name=full_name,
        phone_number=phone_number,
        role=role,
        is_active=True,
        is_verified=True,
    )
    db.add(user)
    db.flush()
    return user, True


def seed_demo_showcase(
    db: Session,
    customer_email: str = "rohithkalli00@gmail.com",
    kitchen_owner_email: str = "b23it030@kitsw.ac.in",
    secondary_customer_email: str = "rohithkalli743@gmail.com",
    tertiary_customer_email: str = "demo.patron@kitchenverse.in",
    default_password: str = "DemoPass123!",
) -> Dict[str, Any]:
    """
    Idempotently seed KitchenVerse demo showcase entities into the supplied SQLAlchemy session.
    Safe to re-run repeatedly in PostgreSQL or SQLite without duplicating records.
    """
    now = datetime.now(timezone.utc)
    summary: Dict[str, Any] = {
        "customer_email": customer_email.strip().lower(),
        "kitchen_owner_email": kitchen_owner_email.strip().lower(),
        "promotions_seeded": [],
        "orders_created": 0,
        "orders_existing": 0,
        "menu_items_created": 0,
        "ingredients_created": 0,
        "reviews_created": 0,
    }

    # 1. Seed default active promotional coupons
    created_promos = CustomerService.ensure_default_promotions(db, only_if_empty=False)
    summary["promotions_seeded"] = [p.code for p in created_promos]

    # 2. Ensure primary showcase user (`rohithkalli00@gmail.com`) is active & verified
    primary_user, _ = _ensure_user(
        db,
        email=customer_email,
        full_name="Rohith Kalli",
        role=UserRole.CUSTOMER,
        plain_password=default_password,
        phone_number="+91 9123456780",
    )

    if primary_user.role == UserRole.CUSTOMER and not primary_user.customer_profile:
        db.add(CustomerProfile(user_id=primary_user.id, dietary_preferences="Non-Vegetarian"))
        db.flush()

    # Secondary & tertiary customers for realistic multi-customer geographic demand coverage
    cust2, _ = _ensure_user(
        db,
        email=secondary_customer_email,
        full_name="Rohith Kalli Secondary",
        role=UserRole.CUSTOMER,
        plain_password=default_password,
        phone_number="+91 9123456789",
    )
    if not cust2.customer_profile:
        db.add(CustomerProfile(user_id=cust2.id, dietary_preferences="Vegetarian"))
        db.flush()

    cust3, _ = _ensure_user(
        db,
        email=tertiary_customer_email,
        full_name="Ananya Sharma",
        role=UserRole.CUSTOMER,
        plain_password=default_password,
        phone_number="+91 9848011223",
    )
    if not cust3.customer_profile:
        db.add(CustomerProfile(user_id=cust3.id, dietary_preferences="Vegetarian"))
        db.flush()

    # Ensure primary customer has Hanamkonda/Warangal addresses with coordinates
    customer_for_orders = primary_user if primary_user.role == UserRole.CUSTOMER else cust2
    existing_addrs = db.query(Address).filter(Address.user_id == customer_for_orders.id).all()
    if not existing_addrs:
        for idx, loc in enumerate(DEMO_LOCATIONS[:3]):
            db.add(
                Address(
                    id=str(uuid.uuid4()),
                    user_id=customer_for_orders.id,
                    label=loc["label"],
                    address_line1=loc["address_line1"],
                    city=loc["city"],
                    state=loc["state"],
                    postal_code=loc["postal_code"],
                    latitude=loc["latitude"],
                    longitude=loc["longitude"],
                    is_default=(idx == 0),
                )
            )
        db.flush()

    # 3. Ensure APPROVED demo cloud kitchen (attach to primary user if KITCHEN_OWNER, else kitchen_owner_email)
    if primary_user.role == UserRole.KITCHEN_OWNER:
        owner_user = primary_user
    else:
        owner_user, _ = _ensure_user(
            db,
            email=kitchen_owner_email,
            full_name="Rohith Kalli (Kitchen Owner)",
            role=UserRole.KITCHEN_OWNER,
            plain_password=default_password,
            phone_number="+91 9876543210",
        )

    kitchen = db.query(KitchenProfile).filter(KitchenProfile.user_id == owner_user.id).first()
    if not kitchen:
        kitchen = KitchenProfile(
            id=str(uuid.uuid4()),
            user_id=owner_user.id,
            kitchen_name="Hanamkonda Royal Kitchen",
            description="Authentic Hyderabadi Dum Biryani, Artisanal Curries, and Fresh Cloud Meals.",
            address="Subedari Main Road, Nakkalagutta",
            city="Hanamkonda",
            state="Telangana",
            postal_code="506001",
            phone="+91 9876543210",
            operating_hours="10:00 AM - 11:00 PM",
            latitude=17.9950,
            longitude=79.5550,
            cuisine="Indian, Biryani, Curries",
            is_open=True,
            is_approved=True,
            approval_status="APPROVED",
            rating=4.8,
            rating_count=24,
        )
        db.add(kitchen)
        db.flush()
    else:
        kitchen.is_approved = True
        kitchen.approval_status = "APPROVED"
        kitchen.is_open = True
        if kitchen.latitude is None or kitchen.longitude is None:
            kitchen.latitude = 17.9950
            kitchen.longitude = 79.5550
        if not kitchen.city:
            kitchen.city = "Hanamkonda"
        if not kitchen.state:
            kitchen.state = "Telangana"
        db.flush()

    summary["kitchen_id"] = kitchen.id
    summary["kitchen_name"] = kitchen.kitchen_name

    # Ensure VERIFIED FSSAI license so customer checkout always succeeds
    lic = db.query(KitchenLicense).filter(KitchenLicense.kitchen_id == kitchen.id).first()
    if not lic:
        lic = KitchenLicense(
            id=str(uuid.uuid4()),
            kitchen_id=kitchen.id,
            license_number="13624011000456",
            raw_license_number="13624011000456",
            business_name=kitchen.kitchen_name,
            issue_date=now - timedelta(days=90),
            expiry_date=now + timedelta(days=365),
            status=LicenseStatus.VERIFIED,
            verification_source="DEMO_SHOWCASE",
            verified_at=now,
        )
        db.add(lic)
        db.flush()
    elif lic.status != LicenseStatus.VERIFIED:
        lic.status = LicenseStatus.VERIFIED
        lic.expiry_date = now + timedelta(days=365)
        db.flush()

    # 4. Ingredients & Inventory
    ingredient_specs = [
        ("Basmati Rice", "kg", 65.0, 12.0, 30.0, 110.0),
        ("Fresh Paneer", "kg", 32.0, 6.0, 15.0, 380.0),
        ("Chicken Breast", "kg", 40.0, 8.0, 20.0, 290.0),
        ("Biryani Spices & Saffron", "kg", 14.0, 3.0, 8.0, 650.0),
        ("Pure Cooking Ghee", "l", 22.0, 4.0, 10.0, 540.0),
        ("Assam Masala Tea Leaves", "kg", 10.0, 2.0, 5.0, 420.0),
    ]
    ing_by_name: Dict[str, Ingredient] = {}
    for name, unit, stock, min_thresh, reorder_qty, cost in ingredient_specs:
        existing_ing = (
            db.query(Ingredient)
            .filter(Ingredient.kitchen_id == kitchen.id, Ingredient.name == name)
            .first()
        )
        if not existing_ing:
            existing_ing = Ingredient(
                id=str(uuid.uuid4()),
                kitchen_id=kitchen.id,
                name=name,
                unit=unit,
                current_stock=stock,
                minimum_stock_threshold=min_thresh,
                reorder_quantity=reorder_qty,
                unit_cost=cost,
            )
            db.add(existing_ing)
            db.flush()
            db.add(
                Inventory(
                    id=str(uuid.uuid4()),
                    kitchen_id=kitchen.id,
                    ingredient_id=existing_ing.id,
                    quantity=stock,
                    unit=unit,
                    status=InventoryStatus.AVAILABLE,
                )
            )
            summary["ingredients_created"] += 1
        ing_by_name[name] = existing_ing

    # 5. Menu Items with valid external HTTPS image URLs & recipes
    menu_specs = [
        {
            "name": "Hyderabadi Chicken Dum Biryani",
            "category": "Biryani",
            "cuisine": "Indian",
            "price": 290.0,
            "is_veg": False,
            "description": "Slow-cooked saffron basmati rice layered with marinated chicken & caramelized onions.",
            "image_url": "https://images.unsplash.com/photo-1563379091339-03b21ab4a4f8?auto=format&fit=crop&w=800&q=80",
            "recipe": [("Basmati Rice", 0.28), ("Chicken Breast", 0.25), ("Biryani Spices & Saffron", 0.03), ("Pure Cooking Ghee", 0.04)],
        },
        {
            "name": "Special Paneer Tikka Biryani",
            "category": "Biryani",
            "cuisine": "Indian",
            "price": 260.0,
            "is_veg": True,
            "description": "Char-grilled paneer cubes folded into fragrant saffron dum rice.",
            "image_url": "https://images.unsplash.com/photo-1589302168068-964664d93dc0?auto=format&fit=crop&w=800&q=80",
            "recipe": [("Basmati Rice", 0.26), ("Fresh Paneer", 0.20), ("Biryani Spices & Saffron", 0.03), ("Pure Cooking Ghee", 0.04)],
        },
        {
            "name": "Paneer Butter Masala Bowl",
            "category": "Rice Bowl",
            "cuisine": "Indian",
            "price": 220.0,
            "is_veg": True,
            "description": "Creamy tomato makhani gravy with soft malai paneer served with jeera rice.",
            "image_url": "https://images.unsplash.com/photo-1631452180519-c014fe946bc7?auto=format&fit=crop&w=800&q=80",
            "recipe": [("Fresh Paneer", 0.22), ("Basmati Rice", 0.20), ("Pure Cooking Ghee", 0.03)],
        },
        {
            "name": "Tandoori Chicken Feast Platter",
            "category": "Starters",
            "cuisine": "Indian",
            "price": 320.0,
            "is_veg": False,
            "description": "Smoky yogurt-spiced chicken tikka served with mint chutney.",
            "image_url": "https://images.unsplash.com/photo-1599487488170-d11ec9c172f0?auto=format&fit=crop&w=800&q=80",
            "recipe": [("Chicken Breast", 0.30), ("Biryani Spices & Saffron", 0.02), ("Pure Cooking Ghee", 0.02)],
        },
        {
            "name": "Masala Spiced Irani Chai",
            "category": "Beverages",
            "cuisine": "Indian",
            "price": 65.0,
            "is_veg": True,
            "description": "Freshly brewed cardamom & ginger Irani-style chai.",
            "image_url": "https://images.unsplash.com/photo-1571934811356-5cc061b6821f?auto=format&fit=crop&w=800&q=80",
            "recipe": [("Assam Masala Tea Leaves", 0.02)],
        },
    ]

    menu_items: List[MenuItem] = []
    for spec in menu_specs:
        item = (
            db.query(MenuItem)
            .filter(MenuItem.kitchen_id == kitchen.id, MenuItem.name == spec["name"])
            .first()
        )
        if not item:
            item = MenuItem(
                id=str(uuid.uuid4()),
                kitchen_id=kitchen.id,
                name=spec["name"],
                category=spec["category"],
                cuisine=spec["cuisine"],
                price=spec["price"],
                is_veg=spec["is_veg"],
                is_available=True,
                description=spec["description"],
                image_url=spec["image_url"],
                manual_image_url=spec["image_url"],
                image_source="MANUAL",
            )
            db.add(item)
            db.flush()
            summary["menu_items_created"] += 1
        elif not item.image_url and not item.manual_image_url:
            item.image_url = spec["image_url"]
            item.manual_image_url = spec["image_url"]
            item.image_source = "MANUAL"
            db.flush()

        for ing_name, req_qty in spec["recipe"]:
            ing = ing_by_name.get(ing_name)
            if ing:
                link = (
                    db.query(MenuItemIngredient)
                    .filter(
                        MenuItemIngredient.menu_item_id == item.id,
                        MenuItemIngredient.ingredient_id == ing.id,
                    )
                    .first()
                )
                if not link:
                    db.add(
                        MenuItemIngredient(
                            id=str(uuid.uuid4()),
                            menu_item_id=item.id,
                            ingredient_id=ing.id,
                            quantity_required=req_qty,
                            unit=ing.unit,
                        )
                    )
        menu_items.append(item)

    db.flush()

    # 6. Generate 28 realistic orders over past 14 days + today (`is_test=False`)
    customers_pool = [customer_for_orders, cust2, cust3]
    order_specs: List[Dict[str, Any]] = []

    # 22 historical DELIVERED orders across days -14 .. -1
    for idx in range(1, 23):
        days_ago = ((idx - 1) % 14) + 1
        hour_offset = 11 + ((idx * 3) % 10)
        order_specs.append({
            "num": f"SHOWCASE-ORD-{idx:03d}",
            "customer": customers_pool[(idx - 1) % len(customers_pool)],
            "status": OrderStatus.DELIVERED,
            "payment_status": PaymentStatus.SUCCESS,
            "created_at": now - timedelta(days=days_ago, hours=(now.hour - hour_offset)),
            "loc": DEMO_LOCATIONS[(idx - 1) % len(DEMO_LOCATIONS)],
            "item_indices": [(idx - 1) % len(menu_items), idx % len(menu_items)],
            "quantities": [1 + (idx % 2), 1],
            "promo_code": "WELCOME20" if idx % 5 == 0 else None,
        })

    # 6 active orders from today for live Customer Tracking & Kitchen Queue demo
    today_statuses = [
        OrderStatus.ORDER_PLACED,
        OrderStatus.ORDER_PLACED,
        OrderStatus.PREPARING,
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.OUT_FOR_DELIVERY,
    ]
    for offset, st in enumerate(today_statuses, start=23):
        cust = customer_for_orders if offset % 2 == 1 else customers_pool[offset % len(customers_pool)]
        order_specs.append({
            "num": f"SHOWCASE-ORD-{offset:03d}",
            "customer": cust,
            "status": st,
            "payment_status": PaymentStatus.SUCCESS if st != OrderStatus.ORDER_PLACED else PaymentStatus.PENDING,
            "created_at": now - timedelta(minutes=(offset - 22) * 18),
            "loc": DEMO_LOCATIONS[(offset - 1) % len(DEMO_LOCATIONS)],
            "item_indices": [(offset - 1) % len(menu_items), (offset + 1) % len(menu_items)],
            "quantities": [2, 1],
            "promo_code": None,
        })

    created_delivered_orders: List[Order] = []
    for spec in order_specs:
        existing_ord = db.query(Order).filter(Order.order_number == spec["num"]).first()
        if existing_ord:
            summary["orders_existing"] += 1
            continue

        loc = spec["loc"]
        subtotal = 0.0
        order_id = str(uuid.uuid4())
        line_items: List[OrderItem] = []
        for pos, m_idx in enumerate(spec["item_indices"]):
            dish = menu_items[m_idx]
            qty = spec["quantities"][pos]
            line_sub = round(dish.price * qty, 2)
            subtotal += line_sub
            line_items.append(
                OrderItem(
                    id=str(uuid.uuid4()),
                    order_id=order_id,
                    menu_item_id=dish.id,
                    item_name=dish.name,
                    unit_price=dish.price,
                    quantity=qty,
                    subtotal=line_sub,
                )
            )

        discount = round(subtotal * 0.2, 2) if spec["promo_code"] == "WELCOME20" else 0.0
        tax = round((subtotal - discount) * 0.05, 2)
        delivery_fee = 29.0
        total_amount = round(subtotal - discount + tax + delivery_fee, 2)
        addr_text = f"{loc['address_line1']}, {loc['city']}, {loc['state']} {loc['postal_code']}"

        order = Order(
            id=order_id,
            order_number=spec["num"],
            customer_id=spec["customer"].id,
            kitchen_id=kitchen.id,
            delivery_address_text=addr_text,
            delivery_address_snapshot=json.dumps(loc),
            delivery_latitude=loc["latitude"],
            delivery_longitude=loc["longitude"],
            status=spec["status"],
            subtotal=subtotal,
            tax=tax,
            delivery_fee=delivery_fee,
            delivery_distance_km=2.4,
            discount_amount=discount,
            promotion_code=spec["promo_code"],
            is_test=False,
            total_amount=total_amount,
            payment_status=spec["payment_status"],
            created_at=spec["created_at"],
            updated_at=spec["created_at"],
        )
        db.add(order)
        for li in line_items:
            db.add(li)
        db.add(
            Payment(
                id=str(uuid.uuid4()),
                order_id=order_id,
                payment_provider="UPI" if spec["payment_status"] == PaymentStatus.SUCCESS else "CASH",
                transaction_reference=f"SHOWCASE-TXN-{spec['num']}",
                amount=total_amount,
                currency="INR",
                status=spec["payment_status"],
                created_at=spec["created_at"],
            )
        )
        summary["orders_created"] += 1
        if spec["status"] == OrderStatus.DELIVERED:
            created_delivered_orders.append(order)

    db.flush()

    # 7. Seed realistic customer reviews on delivered showcase orders
    review_comments = [
        "Authentic Hyderabadi Dum Biryani, piping hot and generous portions!",
        "Paneer Butter Masala tasted super fresh and reached in 25 minutes.",
        "Best cloud kitchen in Hanamkonda — great packaging and spice balance.",
        "Tandoori platter and Irani chai made our evening!",
    ]
    for idx, ord_obj in enumerate(created_delivered_orders[:4]):
        existing_rev = db.query(Review).filter(Review.order_id == ord_obj.id).first()
        if not existing_rev:
            db.add(
                Review(
                    id=str(uuid.uuid4()),
                    order_id=ord_obj.id,
                    customer_id=ord_obj.customer_id,
                    kitchen_id=kitchen.id,
                    rating=5 if idx % 2 == 0 else 4,
                    comment=review_comments[idx],
                )
            )
            summary["reviews_created"] += 1

    db.commit()
    return summary


def main() -> int:
    db = SessionLocal()
    try:
        result = seed_demo_showcase(db)
        print(json.dumps(result, indent=2))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
