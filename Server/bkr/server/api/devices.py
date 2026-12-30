# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from flask import jsonify
from sqlalchemy.orm import contains_eager

from bkr.server.app import app
from bkr.server.flask_util import json_collection
from bkr.server.model import Device, DeviceClass


def _serialize_device(device):
    return {
        "id": device.id,
        "description": device.description,
        "class": device.device_class.device_class,
        "bus": device.bus,
        "driver": device.driver,
        "vendor_id": device.vendor_id,
        "device_id": device.device_id,
        "subsys_vendor_id": device.subsys_vendor_id,
        "subsys_device_id": device.subsys_device_id,
        "fw_version": device.fw_version,
    }


def list_devices():
    query = (
        Device.query.join(Device.device_class)
        .options(contains_eager(Device.device_class))
        .order_by(Device.description, Device.id)
    )
    result = json_collection(
        query,
        columns={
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
        },
    )
    result["entries"] = [_serialize_device(device) for device in result["entries"]]
    return result


@app.route("/hardware-devices", methods=["GET"])
def get_devices():
    return jsonify(list_devices())
