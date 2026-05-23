from datetime import datetime
from sqlalchemy import String, DateTime, Text, UniqueConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class ServiceToken(Base):
    __tablename__ = "service_tokens"
    __table_args__ = (UniqueConstraint("user_id", "service"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    service: Mapped[str] = mapped_column(String, nullable=False)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_expiry: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    extra_data: Mapped[str | None] = mapped_column(Text, nullable=True)
