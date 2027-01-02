# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import re

from pydantic import MISSING
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import utcnow
from bkr.server import identity
from bkr.server.activities.repository import ActivityRepository
from bkr.server.api.system_actions import _edit_access_policy_rules, _get_system_by_FQDN
from bkr.server.app import app
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.core.access_policies import to_access_policy_response
from bkr.server.core.groups import to_group_summary_response
from bkr.server.core.schemas import (
    AccessPolicyResponse,
    AccessPolicyRuleQuery,
    AddAccessPolicyRuleRequest,
    Page,
    SaveAccessPolicyRequest,
)
from bkr.server.core.users import to_user_response
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    auth_required,
    convert_internal_errors,
)
from bkr.server.model import (
    Activity,
    Group,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemPermission,
    SystemPool,
    User,
)
from bkr.server.pools.repository import SystemPoolRepository
from bkr.server.pools.schemas import (
    AddPoolSystemRequest,
    CreatePoolRequest,
    PoolListQuery,
    PoolListResponse,
    PoolOwnerRequest,
    PoolOwningGroupRequest,
    PoolResponse,
    PoolSystemQuery,
    PoolTypeaheadEntry,
    PoolTypeaheadQuery,
    PoolTypeaheadResponse,
    UpdatePoolRequest,
)
from bkr.server.util import absolute_url


def to_response(pool: SystemPool, user: User | None) -> PoolResponse:
    """Return the pool as a response body, with the permissions of the user."""
    owner = None
    if pool.owning_user:
        owner = to_user_response(pool.owning_user)
    elif pool.owning_group:
        owner = to_group_summary_response(pool.owning_group)
    return PoolResponse(
        id=pool.id,
        name=pool.name,
        description=pool.description,
        owner=owner,
        access_policy=to_access_policy_response(pool.access_policy),
        systems=[
            system.fqdn
            if (system.visible_to_user(user) if user else system.visible_to_anonymous)
            else "<restricted>"
            for system in pool.systems
        ],
        can_edit=user is not None and pool.can_edit(user),
        can_edit_policy=user is not None and pool.can_edit_policy(user),
    )


def to_list_response(
    page: Page[SystemPool], query: PoolListQuery, user: User | None
) -> PoolListResponse:
    """Return the page as a response body."""
    entries = [to_response(pool, user) for pool in page.entries]
    return PoolListResponse.from_page(entries, page, query)


@app.route("/pools/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PoolListResponse))
def get_pools(query: PoolListQuery) -> PoolListResponse:
    """
    Returns a pageable JSON collection of system pools in Beaker.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the pool.
    ``name``
        Name of the pool.
    ``owner.user_name``
        Username of the pool owner (if the pool is owned by a user rather than
        by a group).
    ``owner.group_name``
        Name of the pool's owning group (if the pool is owned by a group rather
        than by a user).
    """
    page = SystemPoolRepository(session).list(query)
    return to_list_response(page, query, identity.current.user)


_typeahead_split_pattern = re.compile(r"[-\s]+")


@app.route("/pools/+typeahead")
@api.validate(resp=ApiResponse(HTTP_200=PoolTypeaheadResponse))
def pools_typeahead(query: PoolTypeaheadQuery) -> PoolTypeaheadResponse:
    pools = SystemPool.query
    if query.q is not MISSING:
        pools = pools.filter(SystemPool.name.like("%%%s%%" % query.q))
    return PoolTypeaheadResponse(
        data=[
            PoolTypeaheadEntry(
                name=pool.name, tokens=_typeahead_split_pattern.split(pool.name.strip())
            )
            for pool in pools.with_entities(SystemPool.name)
        ]
    )


def get_pool_by_name(pool_name, lockmode=False):
    """Get system pool by name, reporting HTTP 404 if the system pool is not found"""
    try:
        return SystemPool.by_name(pool_name, lockmode)
    except NoResultFound:
        raise NotFound404("System pool %s does not exist" % pool_name)


@app.route("/pools/<pool_name>/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PoolResponse, errors=(404,)))
def get_pool(pool_name: str) -> PoolResponse:
    """
    Provides detailed information about a system pool in JSON format.

    :param pool_name: System pool's name.
    """
    return to_response(get_pool_by_name(pool_name), identity.current.user)


def _get_owner(owner: PoolOwnerRequest) -> User | Group:
    if isinstance(owner, PoolOwningGroupRequest):
        try:
            return Group.by_name(owner.group_name)
        except NoResultFound:
            raise BadRequest400("No such group %r" % owner.group_name)
    user = User.by_user_name(owner.user_name)
    if user is None:
        raise BadRequest400("No such user %s" % owner.user_name)
    if user.removed:
        raise BadRequest400("System pool cannot be owned by deleted user %s" % user.user_name)
    return user


@app.route("/pools/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_201=PoolResponse, errors=(401, 409, 415)))
def create_pool(json: CreatePoolRequest):
    """
    Creates a new system pool in Beaker. The request must be
    :mimetype:`application/json`.

    :jsonparam string name: Name for the system pool.
    :jsonparam string description: Description of the system pool.
    :jsonparam object owner: JSON object containing a ``user_name`` key or
      ``group_name`` key identifying the owner for the system pool.

    :status 201: The system pool was successfully created.
    """
    u = identity.current.user
    with convert_internal_errors():
        if SystemPool.query.filter(SystemPool.name == json.name).count() != 0:
            raise Conflict409("System pool with name '%s' already exists" % json.name)
        pool = SystemPool(name=json.name, description=json.description)
        owner = _get_owner(json.owner) if json.owner else u
        if isinstance(owner, User):
            pool.owning_user = owner
        else:
            pool.owning_group = owner
        # new systems pool are visible to everybody by default
        pool.access_policy = SystemAccessPolicy()
        SystemPoolRepository(session).add(pool)
        pool.access_policy.add_rule(SystemPermission.view, everybody=True)
        pool.record_activity(user=u, service="HTTP", action="Created", field="Pool", new=str(pool))
    return to_response(pool, u), 201, {"Location": absolute_url(pool.href)}


@app.route("/pools/<pool_name>/", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=PoolResponse, errors=(401, 403, 404, 409, 415)))
def update_pool(pool_name: str, json: UpdatePoolRequest):
    """
    Updates attributes of an existing system pool. The request body must be a JSON
    object containing one or more of the following keys.

    :param pool_name: System pool's name.
    :jsonparam string name: New name for the system pool.
    :jsonparam string description: Description of the system pool.
    :jsonparam object owner: JSON object containing a ``user_name`` key or
      ``group_name`` key identifying the new owner for the system pool.
    :status 200: System pool was updated.
    :status 400: Invalid data was given.
    """
    pool = get_pool_by_name(pool_name)
    if not pool.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit system pool")

    # helper for recording activity below
    def record_activity(field, old, new, action="Changed"):
        pool.record_activity(
            user=identity.current.user, service="HTTP", action=action, field=field, old=old, new=new
        )

    with convert_internal_errors():
        headers = {}
        if json.name is not MISSING and json.name != pool.name:
            if SystemPool.query.filter(SystemPool.name == json.name).count():
                raise Conflict409("System pool %s already exists" % json.name)
            record_activity("Name", pool.name, json.name)
            pool.name = json.name
            headers["Location"] = absolute_url(pool.href)
        if json.description is not MISSING and json.description != pool.description:
            record_activity("Description", pool.description, json.description)
            pool.description = json.description
        if json.owner is not MISSING:
            new_owner = _get_owner(json.owner)
            if isinstance(new_owner, User):
                pool.change_owner(user=new_owner)
            else:
                pool.change_owner(group=new_owner)
    return to_response(pool, identity.current.user), 200, headers


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/pools/<pool_name>/", methods=["POST"])
def update_system_pool_post(pool_name):
    return update_pool(pool_name)


@app.route("/pools/<pool_name>/systems/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_system_to_pool(pool_name: str, json: AddPoolSystemRequest):
    """
    Add a system to a system pool

    :param pool_name: System pool's name.
    :jsonparam fqdn: System's fully-qualified domain name.

    """
    u = identity.current.user
    pool = get_pool_by_name(pool_name, lockmode="update")
    try:
        system = System.by_fqdn(json.fqdn, u)
    except DatabaseLookupError:
        raise BadRequest400("System '%s' does not exist" % json.fqdn)
    if pool not in system.pools:
        if pool.can_edit(u) and system.can_edit(u):
            system.record_activity(
                user=u, service="HTTP", action="Added", field="Pool", old=None, new=str(pool)
            )
            system.pools.append(pool)
            system.date_modified = utcnow()
            pool.record_activity(
                user=u, service="HTTP", action="Added", field="System", old=None, new=str(system)
            )
        else:
            if not pool.can_edit(u):
                raise Forbidden403(
                    "You do not have permission to add systems to pool %s" % pool.name
                )
            if not system.can_edit(u):
                raise Forbidden403("You do not have permission to modify system %s" % system.fqdn)

    return "", 204


@app.route("/pools/<pool_name>/systems/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def remove_system_from_pool(pool_name: str, query: PoolSystemQuery):
    """
    Remove a system from a system pool

    :param pool_name: System pool's name.
    :queryparam fqdn: System's fully-qualified domain name

    """
    system = _get_system_by_FQDN(query.fqdn)
    u = identity.current.user
    pool = get_pool_by_name(pool_name, lockmode="update")
    if pool in system.pools:
        if pool.can_edit(u) or system.can_edit(u):
            if system.active_access_policy == pool.access_policy:
                system.active_access_policy = system.custom_access_policy
                system.record_activity(
                    user=u,
                    service="HTTP",
                    field="Active Access Policy",
                    action="Changed",
                    old=pool.access_policy,
                    new=system.custom_access_policy,
                )
            system.pools.remove(pool)
            system.record_activity(
                user=u, service="HTTP", action="Removed", field="Pool", old=str(pool), new=None
            )
            system.date_modified = utcnow()
            pool.record_activity(
                user=u, service="HTTP", action="Removed", field="System", old=str(system), new=None
            )
        else:
            raise Forbidden403(
                "You do not have permission to modify system %s"
                "or remove systems from pool %s" % (system.fqdn, pool.name)
            )
    else:
        raise BadRequest400("System %s is not in pool %s" % (system.fqdn, pool.name))
    return "", 204


@app.route("/pools/<pool_name>/access-policy/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=AccessPolicyResponse, errors=(404,)))
def get_access_policy(pool_name: str) -> AccessPolicyResponse:
    """
    Get access policy for pool

    :param pool_name: System pool's name.
    """
    return to_access_policy_response(get_pool_by_name(pool_name).access_policy)


@app.route("/pools/<pool_name>/access-policy/", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=AccessPolicyResponse, errors=(401, 403, 404, 415)))
def save_access_policy(pool_name: str, json: SaveAccessPolicyRequest) -> AccessPolicyResponse:
    """
    Updates the access policy for a system pool.

    :param pool_name: System pool's name.
    :jsonparam array rules: List of rules to include in the new policy. This
      replaces all existing rules in the policy. Each rule is a JSON object
      with ``user``, ``group``, and ``everybody`` keys.
    """
    pool = get_pool_by_name(pool_name)
    if not pool.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system pool policy")
    _edit_access_policy_rules(pool, pool.access_policy, [rule.model_dump() for rule in json.rules])
    return to_access_policy_response(pool.access_policy)


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/pools/<pool_name>/access-policy/", methods=["POST"])
def save_access_policy_post(pool_name):
    return save_access_policy(pool_name)


@app.route("/pools/<pool_name>/access-policy/rules/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_access_policy_rule(pool_name: str, json: AddAccessPolicyRuleRequest):
    """
    Adds a new rule to the access policy for a system pool. Each rule in the policy
    grants a permission to a single user, a group of users, or to everybody.

    See :ref:`system-access-policies-api` for a description of the expected JSON parameters.

    :param pool_name: System pool's name.
    """
    pool = get_pool_by_name(pool_name)
    if not pool.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system pool policy")
    policy = pool.access_policy
    user = None
    group = None
    if json.user:
        user = User.by_user_name(json.user)
        if not user:
            raise BadRequest400("User '%s' does not exist" % json.user)
        if user.removed:
            raise BadRequest400("Cannot add deleted user %s to access policy" % user.user_name)
    if json.group:
        try:
            group = Group.by_name(json.group)
        except NoResultFound:
            raise BadRequest400("Group '%s' does not exist" % json.group)
    new_rule = policy.add_rule(
        user=user,
        group=group,
        everybody=json.everybody,
        permission=SystemPermission(json.permission),
    )
    pool.record_activity(
        user=identity.current.user,
        service="HTTP",
        field="Access Policy Rule",
        action="Added",
        new=repr(new_rule),
    )
    return "", 204


@app.route("/pools/<pool_name>/access-policy/rules/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_access_policy_rules(pool_name: str, query: AccessPolicyRuleQuery):
    """
    Deletes one or more matching rules from a system pool's access policy.

    See :ref:`system-access-policies-api` for description of the expected query parameters

    :param pool_name: System pool's name.

    """
    pool = get_pool_by_name(pool_name)
    if not pool.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system policy")

    policy = pool.access_policy
    rules = SystemAccessPolicyRule.query.filter(
        SystemAccessPolicyRule.policy == policy,
        SystemAccessPolicyRule.permission.in_([SystemPermission(p) for p in query.permission]),
    )
    if query.user is not MISSING:
        rules = rules.join(SystemAccessPolicyRule.user).filter(User.user_name.in_(query.user))
    elif query.group is not MISSING:
        rules = rules.join(SystemAccessPolicyRule.group).filter(Group.group_name.in_(query.group))
    else:
        rules = rules.filter(SystemAccessPolicyRule.everybody)
    for rule in rules:
        rule.record_deletion(service="HTTP")
        policy.rules.remove(rule)
    return "", 204


@app.route("/pools/<pool_name>/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_pool(pool_name: str):
    """
    Deletes a system pool

    :param pool_name: System pool's name

    """
    pool = get_pool_by_name(pool_name, lockmode="update")
    u = identity.current.user
    if not pool.can_edit(u):
        raise Forbidden403("Cannot delete pool %s" % pool_name)

    systems = System.query.filter(System.pools.contains(pool))
    System.record_bulk_activity(
        systems,
        user=identity.current.user,
        service="HTTP",
        action="Removed",
        field="Pool",
        old=str(pool),
        new=None,
    )
    # Since we are deleting the pool, we will have to change the active
    # access policy for all systems using the pool's policy to their
    # custom policy
    systems = System.query.filter(System.active_access_policy == pool.access_policy)
    for system in systems:
        system.active_access_policy = system.custom_access_policy
    System.record_bulk_activity(
        systems,
        user=identity.current.user,
        service="HTTP",
        field="Active Access Policy",
        action="Changed",
        old="Pool policy: %s" % pool_name,
        new="Custom access policy",
    )
    SystemPoolRepository(session).remove(pool)
    activity = Activity(u, "HTTP", "Deleted", "Pool", pool_name)
    ActivityRepository(session).add(activity)
    return "", 204
