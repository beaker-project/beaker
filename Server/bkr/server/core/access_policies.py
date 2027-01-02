# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Iterable

from bkr.server.core.schemas import (
    AccessPermissionResponse,
    AccessPolicyResponse,
    AccessPolicyRuleResponse,
)
from bkr.server.model import SystemAccessPolicy, SystemAccessPolicyRule, SystemPermission


def _to_rule_response(rule: SystemAccessPolicyRule) -> AccessPolicyRuleResponse:
    return AccessPolicyRuleResponse(
        id=rule.id,
        user=rule.user.user_name if rule.user else None,
        group=rule.group.group_name if rule.group else None,
        everybody=rule.everybody,
        permission=rule.permission.value,
    )


def to_access_policy_response(policy: SystemAccessPolicy) -> AccessPolicyResponse:
    """Return the access policy with its rules as a response body."""
    return to_filtered_access_policy_response(policy, policy.rules)


def to_filtered_access_policy_response(
    policy: SystemAccessPolicy | None, rules: Iterable[SystemAccessPolicyRule]
) -> AccessPolicyResponse:
    """Return the access policy with only the given rules as a response body."""
    return AccessPolicyResponse(
        id=policy.id if policy else None,
        rules=[_to_rule_response(rule) for rule in rules],
        possible_permissions=[
            AccessPermissionResponse(value=permission.value, label=permission.label)
            for permission in SystemPermission
        ],
    )
