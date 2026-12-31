from fastapi import APIRouter, Depends, HTTPException, Request

from app.api import (
    admin,
    admin_blog,
    admin_ops,
    admin_reviews,
    admin_support,
    auth,
    blog,
    campaigns,
    carriers,
    cart,
    catalog,
    compare,
    courses,
    digital,
    discovery,
    experience,
    grocery,
    growth,
    imports,
    industry,
    locations,
    merchandising,
    merchant,
    operations,
    orders,
    payments,
    people,
    photos,
    rates,
    retention,
    reviews,
    shipments,
    storefront,
    support,
)
from app.core.config import get_settings


async def require_module(request: Request) -> None:
    store = get_settings().store
    if request.headers.get("x-store-profile", store.id) != store.id:
        raise HTTPException(409, "Store profile mismatch")
    route = request.url.path.removeprefix("/api/").strip("/").split("/")
    group, action = route[0], route[-1]
    if group == "admin" and len(route) > 1:
        group = route[1]
    flag = {
        "referral": "referrals", "promos": "promotions", "reviews": "reviews",
        "blog": "blog", "posts": "blog", "categories": "blog",
        "support": "ai", "tickets": "ai", "compare": "ai", "bundles": "ai", "rates": "ai",
    }.get(group)
    if group == "products" and len(route) >= 3:
        flag = {"reviews": "reviews", "stock-alert": "stockAlerts", "landing": "ai"}.get(route[2])
    if group == "orders" and len(route) == 3:
        flag = {"renew": "renewals", "auto-renew": "renewals", "otp": "otp"}.get(action)
    if group == "auth" and "telegram" in action:
        flag = "telegram"
    if group == "auth" and ("mobile" in route or "migrate-mobile" in route):
        flag = "sms"
    if group == "auth" and action == "google" and not store.classic:
        raise HTTPException(404, "Not found")
    if flag in {"otp","renewals"} and "account" not in store.commerce.fulfillments:
        raise HTTPException(404,"Not found")
    if flag and flag not in store.features:
        raise HTTPException(404, "Not found")
    if (group == "wallet" or action == "auto-renew") and "wallet" not in store.providers:
        raise HTTPException(404, "Not found")


api_router = APIRouter(prefix="/api", dependencies=[Depends(require_module)])


@api_router.get("/store")
async def public_store() -> dict:
    return get_settings().store.model_dump(mode="json")


api_router.include_router(locations.router)
api_router.include_router(carriers.router)
api_router.include_router(people.router)
api_router.include_router(merchant.router)
api_router.include_router(operations.router)
api_router.include_router(shipments.router)
api_router.include_router(storefront.router)
api_router.include_router(storefront.url_router)
api_router.include_router(campaigns.router)
api_router.include_router(experience.router)
api_router.include_router(retention.router)
api_router.include_router(cart.router)
api_router.include_router(grocery.router)
api_router.include_router(courses.router)
api_router.include_router(auth.router)
api_router.include_router(catalog.router)
api_router.include_router(discovery.router)
api_router.include_router(digital.router)
api_router.include_router(merchandising.router)
api_router.include_router(growth.router)
api_router.include_router(imports.router)
api_router.include_router(industry.router)
api_router.include_router(reviews.router)
api_router.include_router(compare.router)
api_router.include_router(rates.router)
api_router.include_router(blog.router)
api_router.include_router(orders.router)
api_router.include_router(payments.router)
api_router.include_router(photos.router)
api_router.include_router(support.router)
api_router.include_router(admin.router)
api_router.include_router(admin_blog.router)
api_router.include_router(admin_reviews.router)
api_router.include_router(admin_support.router)
api_router.include_router(admin_ops.router)
