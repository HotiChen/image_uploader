from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class DuplicateGroup(Base):
    __tablename__ = "duplicate_groups"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    detected_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), nullable=False
    )


class DuplicateMember(Base):
    __tablename__ = "duplicate_members"

    group_id: Mapped[str] = mapped_column(
        String, ForeignKey("duplicate_groups.id"), primary_key=True
    )
    photo_id: Mapped[str] = mapped_column(
        String, ForeignKey("photos.id"), primary_key=True
    )
