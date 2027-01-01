# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.devices.repository import DeviceRepository
from bkr.server.devices.schemas import DeviceListQuery, DeviceListResponse, DeviceResponse
from bkr.server.model import Device


def _to_response(device: Device) -> DeviceResponse:
    return DeviceResponse(
        id=device.id,
        description=device.description,
        device_class=device.device_class.device_class,
        bus=device.bus,
        driver=device.driver,
        vendor_id=device.vendor_id,
        device_id=device.device_id,
        subsys_vendor_id=device.subsys_vendor_id,
        subsys_device_id=device.subsys_device_id,
        fw_version=device.fw_version,
    )


def to_list_response(page: Page[Device], query: DeviceListQuery) -> DeviceListResponse:
    """Return the page as a response body."""
    return DeviceListResponse.from_page(
        [_to_response(device) for device in page.entries], page, query
    )


@app.route("/hardware-devices", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=DeviceListResponse))
def get_devices(query: DeviceListQuery) -> DeviceListResponse:
    return to_list_response(DeviceRepository(session).list(query), query)
