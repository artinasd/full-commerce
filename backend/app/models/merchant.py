from sqlalchemy import JSON, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class MerchantConfig(Base):
    __tablename__ = "merchant_config"

    profile: Mapped[str] = mapped_column(String(48), primary_key=True)
    logo_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    revision: Mapped[int]
    settings: Mapped[dict] = mapped_column(JSON)

