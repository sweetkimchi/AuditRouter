"""Stripe export gate. Ingestion + the live viewer are free; downloads unlock
on payment (users see value first — PRD §6c). Stripe Checkout (hosted) for the
first paid action; usage metering (GB indexed + tokens) is the next step.
"""
from __future__ import annotations

from fastapi import HTTPException

from ..config import settings


def is_paid(matter) -> bool:
    return bool(matter.paid or settings.dev_bypass_payment)


def checkout_url(matter) -> str:
    if not settings.stripe_secret_key:
        raise HTTPException(
            503,
            "Stripe is not configured. Set STRIPE_SECRET_KEY/STRIPE_PRICE_ID, "
            "or AUDITROUTER_DEV_BYPASS_PAYMENT=1 for local development.",
        )
    try:
        import stripe
    except ImportError:
        raise HTTPException(503, "stripe package not installed: pip install 'auditrouter[stripe]'")

    stripe.api_key = settings.stripe_secret_key
    session = stripe.checkout.Session.create(
        mode="payment",
        line_items=[{"price": settings.stripe_price_id, "quantity": 1}],
        success_url=f"{settings.public_base_url}/matters/{matter.id}/summary?paid=1",
        cancel_url=f"{settings.public_base_url}/matters/{matter.id}/summary",
        client_reference_id=matter.id,
        metadata={"matter_id": matter.id},
    )
    return session.url


def handle_webhook(payload: bytes, signature: str | None, db) -> dict:
    if not settings.stripe_webhook_secret:
        raise HTTPException(503, "STRIPE_WEBHOOK_SECRET not configured")
    import stripe

    try:
        event = stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)
    except Exception:
        raise HTTPException(400, "invalid webhook signature")

    if event["type"] == "checkout.session.completed":
        matter_id = event["data"]["object"].get("metadata", {}).get("matter_id")
        if matter_id:
            from ..models import Matter

            matter = db.get(Matter, matter_id)
            if matter:
                matter.paid = True
                db.commit()
    return {"received": True}
