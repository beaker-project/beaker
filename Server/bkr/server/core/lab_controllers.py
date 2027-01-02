# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC

from bkr.server.core.schemas import LabControllerResponse
from bkr.server.model import LabController


def to_lab_controller_response(lab_controller: LabController) -> LabControllerResponse:
    """Return the lab controller with its user as a response body."""
    removed = lab_controller.removed
    return LabControllerResponse(
        id=lab_controller.id,
        fqdn=lab_controller.fqdn,
        disabled=bool(lab_controller.disabled),
        is_removed=removed is not None,
        removed=removed.replace(tzinfo=UTC) if removed else None,
        user_name=lab_controller.user.user_name,
        email_address=lab_controller.user.email_address,
        display_name=lab_controller.user.display_name,
    )
