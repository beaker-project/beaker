# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy import Boolean, ForeignKey, Integer, Unicode, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from bkr.server.core.errors import InvalidError

from .base import AggregateRoot, DeclarativeMappedObject


class BeakerTag(DeclarativeMappedObject):
    __tablename__ = "beaker_tag"
    __table_args__ = (UniqueConstraint("tag", "type"), {"mysql_engine": "InnoDB"})
    id: Mapped[int] = mapped_column(Integer, primary_key=True, nullable=False)
    tag: Mapped[str] = mapped_column(Unicode(20), nullable=False)
    type: Mapped[str] = mapped_column(Unicode(40), nullable=False)
    __mapper_args__ = {"polymorphic_on": type, "polymorphic_identity": "tag"}


class RetentionTag(AggregateRoot, BeakerTag):
    __tablename__ = "retention_tag"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("beaker_tag.id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
    )
    expire_in_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    needs_product: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    __mapper_args__ = {"polymorphic_identity": "retention_tag"}
    jobs = relationship("Job", back_populates="retention_tag")

    @validates("expire_in_days")
    def validate_expire_in_days(self, key: str, days: int) -> int:
        if days < 0:
            raise InvalidError("A retention tag cannot expire in %s days" % days)
        return days

    def requires_product(self):
        return self.needs_product

    def rename(self, tag: str) -> None:
        """Change the name."""
        self.tag = tag

    def set_expire_in_days(self, days: int) -> None:
        """Change after how many days a job with this tag expires."""
        self.expire_in_days = days

    def set_needs_product(self, needs_product: bool) -> None:
        """Change if a job with this tag needs a product."""
        self.needs_product = needs_product

    def __repr__(self):
        return "%s(tag=%r, needs_product=%r, expire_in_days=%r)" % (
            self.__class__.__name__,
            self.tag,
            self.needs_product,
            self.expire_in_days,
        )

    def __str__(self):
        return self.tag

    def __json__(self):
        return {
            "tag": self.tag,
            "needs_product": self.needs_product,
        }


class DefaultRetentionTag(AggregateRoot, DeclarativeMappedObject):
    """The only row points to the tag which is used for jobs without a retention tag."""

    __tablename__ = "default_retention_tag"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    retention_tag_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("retention_tag.id"), nullable=False
    )
    retention_tag: Mapped[RetentionTag] = relationship(RetentionTag)

    def __init__(self, retention_tag: RetentionTag) -> None:
        self._require_no_product(retention_tag)
        super().__init__()
        self.id = 1
        self.retention_tag = retention_tag

    @staticmethod
    def _require_no_product(retention_tag: RetentionTag) -> None:
        if retention_tag.requires_product():
            raise InvalidError(
                "Retention tag %s requires a product, so it cannot be the default" % retention_tag
            )

    def change(self, retention_tag: RetentionTag) -> None:
        """Use another tag as the default."""
        self._require_no_product(retention_tag)
        self.retention_tag = retention_tag
