from sqlalchemy import BigInteger, ForeignKey, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from ..database.base import Base


class VaultSnapshot(Base):
    __tablename__ = "vault_snapshots"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id"), primary_key=True)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
