# app/integrations/providers.py
"""
Real external integration adapters for SendGrid (Email), Twilio (SMS), and Google Gemini (AI).
Honesty rule: Never simulate external delivery when credentials are missing.
If an adapter lacks credentials, return status='unconfigured' with a clear message.
"""
from typing import Optional
import logging

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


async def send_email(
    to_email: str,
    subject: str,
    body: str,
    *,
    api_key: Optional[str] = None,
    from_email: Optional[str] = None,
    from_name: Optional[str] = None,
) -> dict:
    key = api_key or settings.SENDGRID_API_KEY
    sender = from_email or settings.SENDGRID_FROM_EMAIL
    sender_name = from_name or settings.SENDGRID_FROM_NAME or "CareOps"

    if not key or not sender:
        return {
            "sent": False,
            "status": "unconfigured",
            "detail": "Email integration not configured. Set SENDGRID_API_KEY and SENDGRID_FROM_EMAIL (or configure in Settings).",
        }

    payload = {
        "personalizations": [{"to": [{"email": to_email}]}],
        "from": {"email": sender, "name": sender_name},
        "subject": subject,
        "content": [{"type": "text/plain", "value": body}],
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.sendgrid.com/v3/mail/send",
                json=payload,
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            )
        if 200 <= resp.status_code < 300:
            return {"sent": True, "status": "sent", "detail": f"Email sent to {to_email} via SendGrid"}
        logger.warning(f"SendGrid error {resp.status_code}: {resp.text[:200]}")
        return {
            "sent": False,
            "status": "failed",
            "detail": f"SendGrid returned HTTP {resp.status_code}",
        }
    except Exception as exc:
        logger.error(f"SendGrid request failed: {type(exc).__name__}")
        return {"sent": False, "status": "failed", "detail": f"Email dispatch error: {type(exc).__name__}"}


async def send_sms(
    to_phone: str,
    body: str,
    *,
    account_sid: Optional[str] = None,
    auth_token: Optional[str] = None,
    from_phone: Optional[str] = None,
) -> dict:
    sid = account_sid or settings.TWILIO_ACCOUNT_SID
    token = auth_token or settings.TWILIO_AUTH_TOKEN
    sender = from_phone or settings.TWILIO_PHONE_NUMBER

    if not sid or not token or not sender:
        return {
            "sent": False,
            "status": "unconfigured",
            "detail": "SMS integration not configured. Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_PHONE_NUMBER.",
        }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                data={"From": sender, "To": to_phone, "Body": body},
                auth=(sid, token),
            )
        if 200 <= resp.status_code < 300:
            return {"sent": True, "status": "sent", "detail": f"SMS sent to {to_phone} via Twilio"}
        logger.warning(f"Twilio error {resp.status_code}: {resp.text[:200]}")
        return {
            "sent": False,
            "status": "failed",
            "detail": f"Twilio returned HTTP {resp.status_code}",
        }
    except Exception as exc:
        logger.error(f"Twilio request failed: {type(exc).__name__}")
        return {"sent": False, "status": "failed", "detail": f"SMS dispatch error: {type(exc).__name__}"}


async def generate_ai_reply_suggestion(
    contact_name: str,
    conversation_history: list[dict],
    workspace_name: str,
    api_key: Optional[str] = None,
) -> dict:
    """
    Generate a reply suggestion using Google Gemini REST API when GEMINI_API_KEY is configured.
    If not configured, returns a clearly labeled contextual template suggestion (never pretending it came from Gemini).
    """
    key = api_key or settings.GEMINI_API_KEY
    last_inbound = next(
        (m.get("content", "") for m in reversed(conversation_history) if m.get("direction") == "inbound"),
        "",
    )

    if key:
        transcript = "\n".join(
            f"{'Customer' if m.get('direction') == 'inbound' else 'Business'}: {m.get('content', '')}"
            for m in conversation_history[-10:]
        )
        prompt = (
            f"You are a concise, warm, professional customer operations assistant for '{workspace_name}'. "
            f"Draft a single helpful reply to {contact_name}. Do not invent prices or confirm unavailable slots.\n\n"
            f"Conversation:\n{transcript}\n\nReply:"
        )
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent"
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    url,
                    params={"key": key},
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
            if resp.status_code == 200:
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
                if text:
                    return {
                        "suggestion": text,
                        "source": "gemini",
                        "model": settings.GEMINI_MODEL,
                        "configured": True,
                    }
            logger.warning(f"Gemini API returned HTTP {resp.status_code}")
        except Exception as exc:
            logger.error(f"Gemini API call failed: {type(exc).__name__}")

    # Deterministic, context-aware fallback clearly marked as template-based
    lower = last_inbound.lower()
    if any(k in lower for k in ["reschedule", "move", "change time", "another time"]):
        suggestion = (
            f"Hi {contact_name}, I'd be happy to help reschedule your appointment. "
            f"What day and time works best for you? I'll check our availability right away."
        )
    elif any(k in lower for k in ["cancel"]):
        suggestion = (
            f"Hi {contact_name}, thank you for letting us know. I can help cancel or move your booking—"
            f"would you like to pick a different date instead?"
        )
    elif any(k in lower for k in ["parking", "address", "location", "where", "directions"]):
        suggestion = (
            f"Hi {contact_name}, thanks for asking! Our team is happy to share directions and arrival details "
            f"before your visit. Let us know if you need anything else."
        )
    elif any(k in lower for k in ["form", "intake", "paperwork", "questionnaire"]):
        suggestion = (
            f"Hi {contact_name}, thanks for checking on your form! Please let us know if you need a fresh link "
            f"sent to your email or run into any questions while filling it out."
        )
    elif any(k in lower for k in ["price", "cost", "fee", "how much"]):
        suggestion = (
            f"Hi {contact_name}, thanks for reaching out to {workspace_name}! I'd be glad to walk you through "
            f"our service options and pricing—which service are you most interested in?"
        )
    else:
        suggestion = (
            f"Hi {contact_name}, thanks for reaching out to {workspace_name}! "
            f"I'd be happy to help with that. Could you share a bit more detail so I can get you taken care of?"
        )

    return {
        "suggestion": suggestion,
        "source": "template",
        "model": None,
        "configured": bool(key),
        "note": "Template suggestion used because GEMINI_API_KEY is not configured." if not key else "Template fallback used after Gemini request error.",
    }
