"""Exercise the additive migration on the last pre-cart schema."""

import sqlite3
from pathlib import Path

from alembic.config import Config

from alembic import command
from app.core.config import get_settings


def test_preserve_legacy_units_and_unknown_terms(tmp_path, monkeypatch):
    file = tmp_path / "historical.db"
    monkeypatch.setattr(get_settings(), "database_url", "sqlite+aiosqlite:///" + file.as_posix())
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    command.upgrade(config, "f6a7b8c9d0e1")
    with sqlite3.connect(file) as db:
        db.execute("""INSERT INTO plans
            (id,product_id,name,duration_days,price_irr,price_usdt,is_active,sort_order)
            VALUES ('plan','product','Current terms',90,9000,9.00,1,0)""")
        db.execute("""INSERT INTO orders
            (id,user_id,plan_id,inventory_item_id,status,payment_method,currency,amount_irr,
             amount_usdt,created_at,discount_irr,auto_renew)
            VALUES ('old','buyer','plan','original-vault-id','delivered','crypto','USDT',
                    4400,4.55,'2025-01-01',100,0)""")
        db.execute("""INSERT INTO orders
            (id,user_id,plan_id,status,payment_method,currency,amount_irr,amount_usdt,created_at,
             discount_irr,auto_renew,product_label,plan_label,duration_days)
            VALUES ('new','buyer','plan','cancelled','rial','IRR',7755,0,'2026-01-01',0,0,
                    'Product','Original terms',45)""")
    command.upgrade(config, "head")
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT count(*) FROM shipments").fetchone() == (0,)
        assert db.execute("SELECT DISTINCT tax,freight,restocked FROM order_lines").fetchall() == [(0, 0, 0)]
        assert db.execute("SELECT id,sku,fulfillment FROM plans").fetchone() == ("plan", "plan", "account")
        assert db.execute("""SELECT order_id,plan_name,duration_days,amount,currency,inventory_item_id,status
            FROM order_lines ORDER BY order_id""").fetchall() == [
            ("new", "Original terms", 45, 7755, "IRR", None, "cancelled"),
            ("old", None, None, 455, "USDT", "original-vault-id", "delivered"),
        ]
        assert db.execute("SELECT count(*) FROM orders WHERE is_cart").fetchone() == (0,)
    command.downgrade(config, "f6a7b8c9d0e1")
    with sqlite3.connect(file) as db:
        assert db.execute("SELECT inventory_item_id FROM orders WHERE id='old'").fetchone() == ("original-vault-id",)
        assert db.execute("SELECT count(*) FROM orders").fetchone() == (2,)
