# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pydantic import MISSING, Field

from bkr.server.core.schemas import RequestModel


class UpdateJobRequest(RequestModel):
    whiteboard: str | None | MISSING = Field(default=MISSING, max_length=4096)
    retention_tag: str | MISSING = MISSING
    product: str | None | MISSING = MISSING
    cc: list[str] | str | MISSING = MISSING
