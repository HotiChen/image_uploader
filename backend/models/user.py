from datetime import datetime
from sqlalchemy import String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[str | None] = mapped_column(String, unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )
    # Phase 4: JWT auth fields (nullable for backward compat with local mode)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    password_salt: Mapped[str | None] = mapped_column(String, nullable=True)
