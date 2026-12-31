"""Materialize isolated Persian development profiles from reviewed starter manifests."""

import json
import re
from pathlib import Path

from app.core.store import Store, profiles_root
from app.services.shipping import Rules

SOURCE = Path(__file__).resolve().parents[2] / "frontend" / "stores"


def presets() -> dict:
    return json.loads((SOURCE / "industry-presets.json").read_text(encoding="utf-8"))


def materialize(key: str, profile: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", profile):
        raise ValueError("Invalid profile ID")
    preset = presets().get(key)
    if not preset:
        raise ValueError("Unknown industry preset")
    reference = json.loads((SOURCE / "retail" / "store.json").read_text(encoding="utf-8"))
    name = preset["name"]
    industries = preset["industries"]
    fulfillments = preset["fulfillments"]
    reference.update(
        name=name, headline=preset["headline"], description=preset["description"],
        theme=preset.get("theme", "mehr"), accent=preset.get("accent", reference["accent"]),
        url=f"https://{profile}.example", contact=f"shop@{profile}.example",
        features=preset.get("features", ["reviews", "stockAlerts", "storefront"]),
        providers=["rial", *(["cod"] if preset.get("cod") else [])],
        commerce=dict(
            industries=industries, fulfillments=fulfillments, max_cart_units=preset.get("max_cart_units", 30),
            comparison=preset.get("comparison", "physical" in fulfillments),
            variants=preset.get("variants", "physical" in fulfillments),
        ),
    )
    Store(id=profile, **reference)
    category, label = preset["category"]
    attributes = [[*definition[:5], category, definition[5]] for definition in preset.get("attributes", [])]
    catalog = []
    for data in preset["catalog"]:
        product = {
            "brand": name, "features": [], "accent": reference["accent"], "categories": [category],
            "featured": True, **data,
        }
        product["plans"] = [
            {"fulfillment": fulfillments[0], "duration_days": 0 if fulfillments[0] in {"physical", "license"} else 365,
             "sku": f"{product['slug'].upper()}-{index}", **variant}
            for index, variant in enumerate(product["plans"], 1)
        ]
        catalog.append(product)
    files = {
        "store.json": reference,
        "catalog.json": catalog,
        "merchandising.json": dict(brands={name: profile}, categories=[[category, label, None], *preset.get("subcategories", [])],
                                  attributes=attributes, featured_label=preset.get("collection", "پیشنهاد فروشگاه")),
    }
    if preset.get("photos"):
        files["photos.json"] = preset["photos"]
    if "physical" in fulfillments:
        policy = json.loads((SOURCE / "retail" / "shipping.json").read_text(encoding="utf-8"))
        if "grocery" in industries:
            policy["guest"] = False
            policy["methods"] = [method for method in policy["methods"] if method["kind"] in {"pickup", "scheduled"}]
            for method in policy["methods"]:
                method["min_order_irr"] = 500_000
            policy["methods"][0]["schedule"]["same_day_cutoff_hour"] = 14
        if "furniture" in industries:
            policy["methods"] = [dict(id="bulky", name="تحویل حجمی", kind="standard", pricing_mode="volumetric",
                                      base_irr=2_500_000, per_weight_step_irr=80_000,
                                      included_weight_g=5000, weight_step_g=1000, estimate_min_days=2,
                                      estimate_max_days=7, cod_allowed=False),
                                 *[method for method in policy["methods"] if method["kind"] in {"scheduled", "pickup"}]]
            for method in policy["methods"]:
                if method["kind"] == "scheduled":
                    method["schedule"]["horizon_days"] = 28
        Rules.model_validate(policy)
        files["shipping.json"] = policy
    output = profiles_root() / profile
    output.mkdir(exist_ok=False)
    for name, data in files.items():
        (output / name).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output
