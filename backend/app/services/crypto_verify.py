from __future__ import annotations

import logging
import re
from decimal import Decimal
from typing import Any

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)
TRC20_USDT_CONTRACT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
TX_HASH_RE = re.compile(r"^[0-9a-fA-F]{64}$")


async def verify_trc20_usdt_tx(
    tx_hash: str,
    expected_address: str,
    min_amount_usdt: Decimal,
) -> dict[str, Any] | None:
    """Verify a confirmed TRC20 USDT transfer via TronGrid API when configured."""
    settings = get_settings()
    cleaned_hash = tx_hash.removeprefix("0x").strip()
    if not TX_HASH_RE.fullmatch(cleaned_hash) or not expected_address:
        return None
    headers = {"TRON-PRO-API-KEY": settings.trongrid_api_key} if settings.trongrid_api_key else {}
    url = f"https://api.trongrid.io/v1/transactions/{cleaned_hash}/events"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params={"only_confirmed": "true"}, headers=headers)
            if response.status_code != 200:
                return None
            data = response.json()
    except Exception:  # noqa: BLE001
        logger.exception("TronGrid verification failed")
        return None

    for event in data.get("data") or []:
        if event.get("event_name") != "Transfer":
            continue
        if event.get("contract_address") != TRC20_USDT_CONTRACT:
            continue
        if not event.get("confirmed", False):
            continue
        result = event.get("result") or {}
        if str(result.get("to", "")) != expected_address:
            continue
        raw_value = result.get("value")
        try:
            amount = Decimal(str(raw_value)) / Decimal(1_000_000)
        except Exception:  # noqa: BLE001
            continue
        if amount >= min_amount_usdt:
            return {"tx_hash": cleaned_hash, "network": "TRC20", "amount": str(amount)}
    return None


async def verify_ton_tx(
    expected_address: str,
    memo: str,
    min_amount_ton: Decimal,
) -> dict[str, Any] | None:
    """Verify an incoming TON transfer matching memo via TonCenter API."""
    settings = get_settings()
    if not expected_address or not memo:
        return None
    headers = {"X-API-Key": settings.toncenter_api_key} if settings.toncenter_api_key else {}
    url = "https://toncenter.com/api/v2/getTransactions"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(url, params={"address": expected_address, "limit": 20}, headers=headers)
            if response.status_code != 200:
                return None
            data = response.json()
    except Exception:  # noqa: BLE001
        logger.exception("TonCenter verification failed")
        return None

    for tx in data.get("result") or []:
        in_msg = tx.get("in_msg") or {}
        if str(in_msg.get("message", "")).strip() != memo.strip():
            continue
        try:
            amount = Decimal(str(in_msg.get("value", "0"))) / Decimal(1_000_000_000)
        except Exception:  # noqa: BLE001
            continue
        if amount >= min_amount_ton:
            tx_hash = (tx.get("transaction_id") or {}).get("hash", "")
            return {"tx_hash": tx_hash, "network": "TON", "amount": str(amount)}
    return None
