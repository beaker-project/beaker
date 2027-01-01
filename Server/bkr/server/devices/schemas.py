# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Literal

from pydantic import ConfigDict, Field

from bkr.server.core.schemas import ListQuery, ListResponse, ResponseModel


class DeviceResponse(ResponseModel):
    model_config = ConfigDict(
        validate_by_name=True, validate_by_alias=True, serialize_by_alias=True
    )

    id: int
    description: str | None
    device_class: str = Field(validation_alias="class", serialization_alias="class")
    bus: str | None
    driver: str | None
    vendor_id: str | None
    device_id: str | None
    subsys_vendor_id: str | None
    subsys_device_id: str | None
    fw_version: str | None


DeviceListQuery = ListQuery[
    Literal[
        "id",
        "description",
        "class",
        "bus",
        "driver",
        "vendor_id",
        "device_id",
        "subsys_vendor_id",
        "subsys_device_id",
        "fw_version",
    ]
]
DeviceListResponse = ListResponse[DeviceResponse]
