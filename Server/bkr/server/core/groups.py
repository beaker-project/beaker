# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from bkr.server.core.schemas import GroupSummaryResponse
from bkr.server.model import Group, GroupMembershipType


def to_group_summary_response(group: Group) -> GroupSummaryResponse:
    """Return the public fields of the group as a response body."""
    return GroupSummaryResponse(
        id=group.group_id,
        group_name=group.group_name,
        display_name=group.display_name,
        description=group.description,
        membership_type=group.membership_type.value,
        ldap=group.membership_type == GroupMembershipType.ldap,
    )
