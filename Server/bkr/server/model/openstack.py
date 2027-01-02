# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import uuid

from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.schema import ForeignKey
from sqlalchemy.types import Integer

from bkr.server.model.base import DeclarativeMappedObject

from .types import UUID


# TODO: unused since Beaker 30, drop the table in a later release
class OpenStackRegion(DeclarativeMappedObject):
    __tablename__ = "openstack_region"
    __table_args__ = {"mysql_engine": "InnoDB"}

    id: Mapped[int] = mapped_column(Integer, autoincrement=True, nullable=False, primary_key=True)
    lab_controller_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("lab_controller.id", name="openstack_region_lab_controller_id_fk"),
        nullable=False,
    )
    ipxe_image_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
