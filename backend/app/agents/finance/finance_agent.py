"""
Smart Finance & Operations Manager Agent
-------------------------------------------
1. GoogleSheetsSync: logs user coin/earnings/withdrawal data; autonomously
   creates missing tabs/columns using the Sheets API (schema self-healing).
2. FinancialProcessor: converts coins -> PKR, generates a PDF invoice,
   optionally generates a voiceover confirmation (via a Voiceover API
   configured in the vault, e.g. ElevenLabs-compatible REST endpoint),
   and emails the invoice via the n8n email workflow.

Coin -> PKR conversion rate is configurable (not hardcoded business logic
buried in code) via app/core/config.py / environment variable
COIN_TO_PKR_RATE, defaulting to a placeholder the admin must set.
"""
import os
import io
import json
import httpx
from datetime import datetime
from typing import Optional

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from app.core.event_bus import bus
from app.core.key_vault import list_keys, decrypt_key

COIN_TO_PKR_RATE = float(os.getenv("COIN_TO_PKR_RATE", "0.5"))  # admin-configurable, NOT hardcoded business secret
REQUIRED_TABS = {
    "Users": ["user_id", "name", "email", "total_coins", "created_at"],
    "Earnings": ["log_id", "user_id", "coins_earned", "task_name", "timestamp"],
    "Withdrawals": ["request_id", "user_id", "coins_redeemed", "pkr_amount", "method", "status", "invoice_url", "timestamp"],
}


# ---------------------------------------------------------------------------
# Google Sheets Sync (self-healing schema)
# ---------------------------------------------------------------------------

def _get_sheets_service():
    records = list_keys("google_sheets")
    if not records:
        raise RuntimeError("No Google Sheets credential configured in vault (Credentials page).")
    creds_json = decrypt_key(records[0])  # admin pastes the full service-account JSON as the 'key value'
    info = json.loads(creds_json)
    creds = Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    return build("sheets", "v4", credentials=creds)


async def ensure_schema(spreadsheet_id: str) -> dict:
    """Autonomously creates any missing tabs/columns required for bookkeeping."""
    service = _get_sheets_service()
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    existing_tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}

    created = []
    for tab_name, columns in REQUIRED_TABS.items():
        if tab_name not in existing_tabs:
            service.spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
            ).execute()
            service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"{tab_name}!A1",
                valueInputOption="RAW",
                body={"values": [columns]},
            ).execute()
            created.append(tab_name)
            await bus.publish("Finance Agent", "schema_autofix", f"Created missing tab '{tab_name}' with headers")
        else:
            # verify header row has all required columns; append any missing ones
            header_range = f"{tab_name}!1:1"
            result = service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id, range=header_range
            ).execute()
            current_headers = result.get("values", [[]])[0] if result.get("values") else []
            missing_cols = [c for c in columns if c not in current_headers]
            if missing_cols:
                new_headers = current_headers + missing_cols
                service.spreadsheets().values().update(
                    spreadsheetId=spreadsheet_id,
                    range=header_range,
                    valueInputOption="RAW",
                    body={"values": [new_headers]},
                ).execute()
                await bus.publish(
                    "Finance Agent", "schema_autofix",
                    f"Added missing columns {missing_cols} to '{tab_name}'"
                )

    return {"existing_tabs": list(existing_tabs), "created_tabs": created}


async def log_withdrawal_request(spreadsheet_id: str, request_id: str, user_id: str,
                                  coins_redeemed: float, method: str) -> dict:
    await ensure_schema(spreadsheet_id)
    service = _get_sheets_service()
    pkr_amount = round(coins_redeemed * COIN_TO_PKR_RATE, 2)

    row = [request_id, user_id, coins_redeemed, pkr_amount, method, "pending", "", datetime.utcnow().isoformat()]
    service.spreadsheets().values().append(
        spreadsheetId=spreadsheet_id,
        range="Withdrawals!A:H",
        valueInputOption="RAW",
        insertDataOption="INSERT_ROWS",
        body={"values": [row]},
    ).execute()

    await bus.publish("Finance Agent", "logged", f"Withdrawal {request_id}: {coins_redeemed} coins -> PKR {pkr_amount}")
    return {"request_id": request_id, "pkr_amount": pkr_amount, "method": method}


# ---------------------------------------------------------------------------
# PDF Invoice generation
# ---------------------------------------------------------------------------

def generate_invoice_pdf(request_id: str, user_name: str, coins: float, pkr_amount: float,
                          method: str, output_path: str) -> str:
    c = canvas.Canvas(output_path, pagesize=A4)
    width, height = A4

    c.setFont("Helvetica-Bold", 18)
    c.drawString(20 * mm, height - 30 * mm, "Earn Daily")
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, height - 37 * mm, "Earn today, secure tomorrow")

    c.setFont("Helvetica-Bold", 14)
    c.drawString(20 * mm, height - 55 * mm, "Withdrawal Invoice")

    c.setFont("Helvetica", 11)
    lines = [
        f"Invoice / Request ID: {request_id}",
        f"Date: {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
        f"User: {user_name}",
        f"Coins Redeemed: {coins}",
        f"Conversion Rate: 1 coin = PKR {COIN_TO_PKR_RATE}",
        f"Amount Payable: PKR {pkr_amount}",
        f"Payout Method: {method}",
        f"Status: Processed",
    ]
    y = height - 70 * mm
    for line in lines:
        c.drawString(20 * mm, y, line)
        y -= 8 * mm

    c.setFont("Helvetica-Oblique", 9)
    c.drawString(20 * mm, 20 * mm, "This is a system-generated invoice from the Earn Daily platform.")
    c.save()
    return output_path


# ---------------------------------------------------------------------------
# Voiceover confirmation
# ---------------------------------------------------------------------------

async def generate_voice_confirmation(text: str, output_path: str) -> Optional[str]:
    records = list_keys("voiceover")
    if not records:
        await bus.publish("Finance Agent", "voiceover_skipped", "No voiceover API key configured", level="warn")
        return None
    api_key = decrypt_key(records[0])

    # Generic ElevenLabs-compatible REST call; swap endpoint/voice_id via env if using another provider.
    voice_id = os.getenv("VOICEOVER_VOICE_ID", "21m00Tcm4TlvDq8ikWAM")
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
    headers = {"xi-api-key": api_key, "Content-Type": "application/json"}
    payload = {"text": text, "model_id": "eleven_multilingual_v2"}

    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code != 200:
            await bus.publish("Finance Agent", "voiceover_error", resp.text[:200], level="error")
            return None
        with open(output_path, "wb") as f:
            f.write(resp.content)
    return output_path


# ---------------------------------------------------------------------------
# Full processing pipeline
# ---------------------------------------------------------------------------

async def process_withdrawal(spreadsheet_id: str, request_id: str, user_id: str, user_name: str,
                              user_email: str, coins_redeemed: float, method: str,
                              n8n_email_webhook_url: Optional[str] = None) -> dict:
    await bus.publish("Finance Agent", "processing", f"Request {request_id} for user {user_id}")

    log_result = await log_withdrawal_request(spreadsheet_id, request_id, user_id, coins_redeemed, method)
    pkr_amount = log_result["pkr_amount"]

    os.makedirs("/data/invoices", exist_ok=True)
    invoice_path = f"/data/invoices/{request_id}.pdf"
    generate_invoice_pdf(request_id, user_name, coins_redeemed, pkr_amount, method, invoice_path)
    await bus.publish("Finance Agent", "invoice_generated", invoice_path)

    voice_path = f"/data/invoices/{request_id}.mp3"
    confirmation_text = (
        f"Your Earn Daily withdrawal request {request_id} has been processed. "
        f"{pkr_amount} Pakistani rupees will be sent to your {method} account."
    )
    voice_result = await generate_voice_confirmation(confirmation_text, voice_path)

    email_result = None
    if n8n_email_webhook_url:
        async with httpx.AsyncClient(timeout=30.0) as client:
            try:
                # invoice + voice file paths are passed as references; n8n reads
                # from the shared /data volume mounted into both containers.
                resp = await client.post(n8n_email_webhook_url, json={
                    "to": user_email,
                    "subject": f"Your Earn Daily Invoice - {request_id}",
                    "invoice_path": invoice_path,
                    "voice_path": voice_result,
                    "pkr_amount": pkr_amount,
                    "method": method,
                })
                email_result = resp.status_code
                await bus.publish("Finance Agent", "email_dispatched", f"Status {resp.status_code}")
            except Exception as e:
                await bus.publish("Finance Agent", "error", f"Email dispatch failed: {e}", level="error")

    await bus.publish("Finance Agent", "completed", f"Request {request_id} fully processed")
    return {
        "request_id": request_id,
        "pkr_amount": pkr_amount,
        "invoice_path": invoice_path,
        "voice_path": voice_result,
        "email_dispatch_status": email_result,
    }
