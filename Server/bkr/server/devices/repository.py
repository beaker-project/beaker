# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from sqlalchemy.orm import contains_eager
from sqlalchemy.sql import select

from bkr.server.core.paging import paginate
from bkr.server.core.repository import Repository
from bkr.server.core.schemas import ListQuery, Page
from bkr.server.model import Device, DeviceClass

_COLUMNS = {
    "id": Device.id,
    "description": Device.description,
    "class": DeviceClass.device_class,
    "bus": Device.bus,
    "driver": Device.driver,
    "vendor_id": Device.vendor_id,
    "device_id": Device.device_id,
    "subsys_vendor_id": Device.subsys_vendor_id,
    "subsys_device_id": Device.subsys_device_id,
    "fw_version": Device.fw_version,
}


class DeviceRepository(Repository[Device]):
    model = Device

    def list(self, query: ListQuery) -> Page[Device]:
        """Return one page of devices, sorted by their description."""
        return paginate(
            self.session,
            select(Device).join(Device.device_class).options(contains_eager(Device.device_class)),
            _COLUMNS,
            query,
            lambda row: row[0],
            default_order=[Device.description, Device.id],
        )
