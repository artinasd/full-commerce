"""Run against the isolated PostgreSQL-backed CI API, never a customer store."""

import asyncio
import os
from uuid import uuid4

import httpx

from app.core.cache import Cache


async def service_checks():
    if os.environ.get("E2E_DEMO") != "1":
        raise RuntimeError("Requires a disposable demo stack")
    async with httpx.AsyncClient(base_url=os.environ["API_URL"]) as client:
        response = await client.post(
            "/api/auth/register",
            json={
                "email": f"race{uuid4().hex}@example.com",
                "password": uuid4().hex,
            },
        )
        response.raise_for_status()
        token = response.json()["refresh_token"]
        results = await asyncio.gather(
            *(client.post("/api/auth/refresh", json={"refresh_token": token}) for _ in range(4))
        )
        assert sorted(item.status_code for item in results) == [200, 401, 401, 401]
        print("One winner for concurrent session rotation")

        # Each worker must see the same payment for one key. A distinct buyer intent
        # cannot reserve the final units again, even if it races the first transaction.
        auth = {"Authorization": "Bearer " + response.json()["access_token"]}
        products = (await client.get("/api/products")).json()
        plan = next(p for product in products for p in product["plans"] if 1 < p["stock"] <= 20)
        items = [{"plan_id": plan["id"], "quantity": plan["stock"]}]
        basket = {"items": items}
        quote = (await client.post("/api/cart/quote", json=basket)).json()
        if quote["shipping"]:
            basket["destination"] = quote["shipping"]["options"][0]["id"]
            quote = (await client.post("/api/cart/quote", json=basket)).json()
        method = "crypto" if "crypto" in quote["amounts"] else "rial"
        body = {**basket, "payment_method": method, "quote_id": quote["quote_id"],
                "expected_amount": quote["amounts"][method]}

        if quote["shipping"]:
            if str(basket.get("destination") or "").startswith("IR"):
                body["address"] = dict(
                    name="خریدار آزمایشی",
                    email="shop123@example.com",
                    phone="09123456789",
                    street="خیابان ولیعصر پلاک ۱۰",
                    city="تهران",
                    region="تهران",
                    postal="1476685461",
                )
            else:
                body["address"] = dict(name="Test Buyer", email="shop123@example.com", phone="+14155550111",
                                       street="123 Test Road", city="Example City", region="Test", postal="12345")

        async def submit(key):
            return await client.post("/api/cart/checkout", headers={**auth, "Idempotency-Key": key}, json=body)

        keys = [uuid4().hex, uuid4().hex]
        attempts = await asyncio.gather(*(submit(key) for key in keys for _ in range(2)))
        assert sorted(r.status_code for r in attempts) == [201, 201, 409, 409], [r.text for r in attempts]
        purchases = [r.json() for r in attempts if r.status_code == 201]
        assert len({r["payment"]["id"] for r in purchases}) == 1
        order = purchases[0]["order"]
        assert len(order["lines"]) == plan["stock"]
        cancelled = await client.post("/api/orders/" + order["id"] + "/cancel", headers=auth)
        cancelled.raise_for_status()
        assert all(line["status"] == "cancelled" for line in cancelled.json()["lines"])
        (await client.post("/api/cart/quote", json={"items": items})).raise_for_status()
        print("Concurrent carts created one payment and released all reserved units")

    if os.environ.get("REDIS_URL"):
        first, second = Cache(), Cache()
        await first.connect()
        await second.connect()
        try:
            assert first._redis is not None and second._redis is not None
            key = "ci:" + uuid4().hex
            assert await first.acquire_lock(key, "old", ttl=1)
            assert not await second.acquire_lock(key, "new")
            await asyncio.sleep(1.2)
            assert await second.acquire_lock(key, "new")
            assert not await first.compare_delete(key, "old")
            assert await second.renew_lock(key, "new")
            assert await second.compare_delete(key, "new")
            assert await first.incr(key, 5) == 1
            assert await second.incr(key, 5) == 2
            print("Shared lock takeover, stale release and shared counters passed")
        finally:
            await first.close()
            await second.close()


if __name__ == "__main__":
    asyncio.run(service_checks())
