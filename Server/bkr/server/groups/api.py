# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging

from pydantic import MISSING
from sqlalchemy.orm.exc import NoResultFound

from bkr.server import config, identity, mail
from bkr.server.activities.repository import ActivityRepository
from bkr.server.app import app
from bkr.server.core.schemas import Page
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    admin_auth_required,
    auth_required,
    convert_internal_errors,
)
from bkr.server.groups.repository import GroupRepository
from bkr.server.groups.schemas import (
    AddGroupMemberRequest,
    AddGroupPermissionRequest,
    CreateGroupRequest,
    GroupListQuery,
    GroupListResponse,
    GroupPermissionQuery,
    GroupResponse,
    GroupSummaryResponse,
    GroupTypeaheadEntry,
    GroupTypeaheadQuery,
    GroupTypeaheadResponse,
    GroupUserQuery,
    GroupUserRequest,
    GroupUserResponse,
    PermissionTypeaheadEntry,
    PermissionTypeaheadResponse,
    UpdateGroupRequest,
)
from bkr.server.model import (
    Activity,
    Group,
    GroupMembershipType,
    Permission,
    SystemPool,
    User,
)
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)


def _to_user_response(user: User) -> GroupUserResponse:
    return GroupUserResponse(
        user_name=user.user_name,
        display_name=user.display_name,
        email_address=user.email_address,
        disabled=user.disabled,
        removed=str(user.removed) if user.removed else None,
    )


def _to_summary_response(group: Group) -> GroupSummaryResponse:
    return GroupSummaryResponse(
        id=group.group_id,
        group_name=group.group_name,
        display_name=group.display_name,
        description=group.description,
        membership_type=group.membership_type.value,
        ldap=group.membership_type == GroupMembershipType.ldap,
    )


def to_response(group: Group, user: User | None) -> GroupResponse:
    """Return the group as a response body, with the permissions of the user."""
    inverted = group.membership_type == GroupMembershipType.inverted
    members = [] if inverted else [assoc.user for assoc in group.user_group_assocs]
    excluded = [assoc.user for assoc in group.excluded_user_group_assocs] if inverted else []
    can_edit = user is not None and group.can_edit(user)
    can_view_password = can_edit or (user is not None and user in group.users)
    return GroupResponse(
        **_to_summary_response(group).model_dump(),
        created=str(group.created) if group.created else None,
        owners=[_to_user_response(owner) for owner in group.owners()],
        members=[_to_user_response(member) for member in members],
        excluded_users=[_to_user_response(member) for member in excluded],
        permissions=[permission.permission_name for permission in group.permissions],
        root_password=group.root_password if can_view_password else MISSING,
        can_edit=can_edit,
        can_edit_ldap=user is not None and group.can_edit_ldap(user),
        can_modify_membership=user is not None and group.can_modify_membership(user),
        can_modify_ownership=user is not None and group.can_modify_ownership(user),
        can_add_permission=user is not None and group.can_add_permission(user),
        can_view_rootpassword=can_view_password,
        can_delete=can_edit and not group.is_protected_group(),
    )


def to_list_response(
    page: Page[Group], query: GroupListQuery, user: User | None
) -> GroupListResponse:
    """Return the page as a response body."""
    entries = [to_response(group, user) for group in page.entries]
    return GroupListResponse.from_page(entries, page, query)


@app.route("/groups/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=GroupListResponse))
def get_groups(query: GroupListQuery) -> GroupListResponse:
    """
    Returns a pageable JSON collection of Beaker groups.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the group.
    ``group_name``
        Symbolic name of the group.
    ``display_name``
        Human-friendly display name of the group.
    ``created``
        Timestamp at which the group was created.
    """
    page = GroupRepository(session).list(query)
    return to_list_response(page, query, identity.current.user)


@app.route("/groups/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_201=GroupSummaryResponse, errors=(401, 409, 415)))
def create_group(json: CreateGroupRequest):
    """
    Creates a new user group in Beaker. The request must be
    :mimetype:`application/json`.

    :jsonparam string group_name: Symbolic name for the group.
    :jsonparam string display_name: Human-friendly display name for the group.
    :jsonparam string description: Description of the group.
    :jsonparam string root_password: Optional root password for group jobs.
      If this is not set, group jobs will use the root password preferences of
      the job submitter.
    :jsonparam string membership_type: Specifies how group membership is populated.
      Possible values are:

      * normal: Group is initially empty, members are explicitly added and removed by
        group owner.
      * ldap: Membership is populated from the LDAP group with the same group name.
      * inverted: Group contains all Beaker users *except* users who have been explicitly
        excluded by the group owner.

    :status 201: The group was successfully created.
    """
    user = identity.current.user
    # for backwards compatibility
    membership_type = GroupMembershipType("ldap" if json.ldap else json.membership_type)
    if membership_type == GroupMembershipType.ldap:
        if not config.get("identity.ldap.enabled", False):
            raise BadRequest400("LDAP is not enabled")
        if not user.is_admin():
            raise BadRequest400("Only admins can create LDAP groups")
    try:
        Group.by_name(json.group_name)
    except NoResultFound:
        pass
    else:
        raise Conflict409("Group already exists: %s" % json.group_name)
    with convert_internal_errors():
        group = Group.lazy_create(group_name=json.group_name)
        group.display_name = json.display_name
        group.description = json.description
        group.root_password = json.root_password
        GroupRepository(session).add(group)
        group.record_activity(user=user, service="HTTP", field="Group", action="Created")
        group.membership_type = membership_type
        if group.membership_type == GroupMembershipType.ldap:
            group.refresh_ldap_members()
        else:  # LDAP groups don't have any owners
            group.add_member(user, is_owner=True, agent=identity.current.user)
    return _to_summary_response(group), 201, {"Location": absolute_url(group.href)}


def get_group_by_name(group_name, lockmode=False):
    """Get group by name, reporting HTTP 404 if the group is not found"""
    try:
        return Group.by_name(group_name, lockmode)
    except NoResultFound:
        raise NotFound404("Group %s does not exist" % group_name)


@app.route("/groups/<group_name>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=GroupResponse, errors=(404,)))
def get_group(group_name: str):
    """
    Provides detailed information about a group in JSON format.

    :param group_name: Group's name.
    """
    group = get_group_by_name(group_name)
    return to_response(group, identity.current.user)


@app.route("/groups/<group_name>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=GroupResponse, errors=(401, 403, 404, 409, 415)))
def update_group(group_name: str, json: UpdateGroupRequest):
    """
    Updates attributes of an existing group. The request body must be a JSON
    object containing one or more of the following keys.

    :jsonparam string group_name: New name for the group.
    :jsonparam string display_name: Display name of the group.
    :jsonparam string description: Description of the group.
    :jsonparam string root_password: Optional password. Can be an empty string.
      If empty, group jobs will use the root password preferences of the job submitter.
    :jsonparam string membership_type: New membership type for the group.
      See `POST /groups/` for more information.

    :status 200: Group was updated.
    :status 400: Invalid data was given.
    """
    group = get_group_by_name(group_name)
    if not group.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit group")
    with convert_internal_errors():
        user = identity.current.user
        headers = {}
        if json.group_name is not MISSING and json.group_name != group.group_name:
            if Group.query.filter(Group.group_name == json.group_name).count():
                raise Conflict409("Group %s already exists" % json.group_name)
            group.set_name(user, "HTTP", json.group_name)
            headers["Location"] = absolute_url(group.href)
        if json.display_name is not MISSING and json.display_name != group.display_name:
            group.set_display_name(user, "HTTP", json.display_name)
        if json.description is not MISSING and json.description != group.description:
            group.set_description(user, "HTTP", json.description)
        if json.root_password is not MISSING and json.root_password != group.root_password:
            group.set_root_password(user, "HTTP", json.root_password)
        # for backwards compatibility
        membership_type = "ldap" if json.ldap else json.membership_type
        if membership_type is not MISSING:
            new_type = GroupMembershipType(membership_type)
            if new_type == GroupMembershipType.ldap and not group.can_edit_ldap(user):
                raise BadRequest400("Cannot edit LDAP group %s" % group)
            if new_type != group.membership_type:
                group.set_membership_type(new_type)
    return to_response(group, user), 200, headers


@app.route("/groups/<group_name>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_group(group_name: str):
    """
    Deletes a group.

    :status 204: Group was successfully deleted.
    :status 400: Group cannot be deleted because it is a predefined group, or
      because it has associated jobs.
    """
    group = get_group_by_name(group_name)
    if not group.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit group")
    if group.is_protected_group():
        raise BadRequest400("Group '%s' is predefined and cannot be deleted" % group.group_name)
    if group.jobs:
        raise BadRequest400("Cannot delete a group which has associated jobs")
    # Record the access policy rules that will be removed
    for rule in group.system_access_policy_rules:
        rule.record_deletion()
    # For any system pool owned by this group, unset owning_group
    # and set owning_user to the user deleting this group
    pools = SystemPool.query.filter_by(owning_group=group)
    for pool in pools:
        pool.change_owner(user=identity.current.user, service="HTTP")
    GroupRepository(session).remove(group)
    activity = Activity(identity.current.user, "HTTP", "Removed", "Group", group.display_name)
    ActivityRepository(session).add(activity)
    return "", 204


def _get_user_by_username(user_name):
    user = User.by_user_name(user_name)
    if not user:
        raise NotFound404("User %s does not exist" % user_name)
    return user


@app.route("/groups/<group_name>/members/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409, 415)))
def add_group_membership(group_name: str, json: AddGroupMemberRequest):
    """
    Add a user to a group.

    :param group_name: Group's name.
    :jsonparam string user_name: User's username.
    :jsonparam boolean is_owner: If true, the given user will become one of the
      group owners.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_membership(identity.current.user):
        raise Forbidden403("Cannot edit membership of group %s" % group_name)
    user = _get_user_by_username(json.user_name)
    if user.removed:
        raise BadRequest400("Cannot add deleted user %s to group" % user.user_name)
    if user not in group.users:
        group.add_member(user, is_owner=json.is_owner, agent=identity.current.user)
        mail.group_membership_notify(user, group, agent=u, action="Added")
    else:
        raise Conflict409("User %s is already a member of group %s" % (user.user_name, group_name))
    return "", 204


@app.route("/groups/<group_name>/members/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def remove_group_membership(group_name: str, query: GroupUserQuery):
    """
    Remove a user from a group. If the user has the group ownership, it will be
    revoked.

    :param group_name: Group's name.
    :jsonparam string user_name: User's username.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_membership(identity.current.user):
        raise Forbidden403("Cannot edit membership of group %s" % group_name)
    user = _get_user_by_username(query.user_name)
    if not group.can_remove_member(u, user.id):
        raise Forbidden403("Cannot remove user %s from group %s" % (user, group_name))
    if user in group.users:
        group.remove_member(user, agent=identity.current.user)
        mail.group_membership_notify(user, group, agent=identity.current.user, action="Removed")
    else:
        raise Conflict409("User %s is not a member of group %s" % (user.user_name, group_name))
    return "", 204


@app.route("/groups/<group_name>/excluded-users/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409, 415)))
def exclude_user(group_name: str, json: GroupUserRequest):
    """
    Exclude a user from an inverted group. Then the user will not have the group
    membership.

    :param group_name: Group's name.
    :jsonparam string user_name: User's username.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_membership(identity.current.user):
        raise Forbidden403("Cannot edit membership of group %s" % group_name)
    if group.membership_type == GroupMembershipType.normal:
        raise NotFound404("Normal group %s do not have excluded users" % group_name)
    user = _get_user_by_username(json.user_name)
    if user in group.users:
        if not group.can_exclude_member(u, user.id):
            raise Forbidden403("Cannot exclude user %s from group %s" % (user, group_name))
        with convert_internal_errors():
            group.exclude_user(user, agent=identity.current.user)
    else:
        raise Conflict409(
            "User %s is already excluded from group %s" % (user.user_name, group_name)
        )
    return "", 204


@app.route("/groups/<group_name>/excluded-users/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def readd_user(group_name: str, query: GroupUserQuery):
    """
    Re-add a user who has been excluded from the group.

    :param group_name: Group's name.
    :queryparam string user_name: User's username.

    """
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_membership(identity.current.user):
        raise Forbidden403("Cannot edit membership of group %s" % group_name)
    user = _get_user_by_username(query.user_name)
    if user not in group.users:
        with convert_internal_errors():
            group.readd_user(user, agent=identity.current.user)
    else:
        raise Conflict409("User %s is not excluded from group %s" % (user.user_name, group_name))
    return "", 204


@app.route("/groups/<group_name>/owners/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409, 415)))
def grant_ownership(group_name: str, json: GroupUserRequest):
    """
    Grant group ownership to a user. The user can either be the group member or
    not. If the user is not the group member, it will be added first.

    :param group_name: Group's name.
    :jsonparam string user_name: User's username.

    """
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_ownership(identity.current.user):
        raise Forbidden403("Cannot edit ownership of group %s" % group_name)
    user = _get_user_by_username(json.user_name)
    if not group.has_owner(user):
        group.grant_ownership(user, agent=identity.current.user)
    else:
        raise Conflict409("User %s is already an owner of group %s" % (user.user_name, group_name))
    return "", 204


@app.route("/groups/<group_name>/owners/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def revoke_ownership(group_name: str, query: GroupUserQuery):
    """

    Revoke group ownership from an existing group user.

    :param group_name: Group's name.
    :queryparam user_name: User's username.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_modify_ownership(identity.current.user):
        raise Forbidden403("Cannot edit ownership of group %s" % group_name)
    user = _get_user_by_username(query.user_name)
    if user not in group.users:
        raise BadRequest400("User is not a member of group %s" % group_name)
    if group.has_owner(user):
        if len(group.owners()) == 1 and not u.is_admin():
            raise Forbidden403("Cannot remove the only owner")
        group.revoke_ownership(user, agent=identity.current.user)
    else:
        raise Conflict409("User %s is not an owner of group %s" % (user.user_name, group_name))
    return "", 204


def _get_permission_by_name(permission_name):
    try:
        return Permission.by_name(permission_name)
    except NoResultFound:
        # Needs to return 400 as the resource exists but the given parameter is bad.
        raise BadRequest400("Permission '%s' does not exist" % permission_name)


@app.route("/groups/<group_name>/permissions/", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_permission(group_name: str, json: AddGroupPermissionRequest):
    """
    Add a permission to a group.

    :param group_name: Group's name.
    :jsonparam permission_name: Permission's name.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    permission = _get_permission_by_name(json.permission_name)
    if permission not in group.permissions:
        group.permissions.append(permission)
        group.record_activity(
            user=u,
            service="HTTP",
            action="Added",
            field="Permission",
            old=None,
            new=str(permission),
        )
    return "", 204


@app.route("/groups/<group_name>/permissions/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def remove_permission(group_name: str, query: GroupPermissionQuery):
    """
    Remove a permission from a group.

    :param group_name: Group's name.
    :queryparam permission_name: Permission's name.

    """
    u = identity.current.user
    group = get_group_by_name(group_name, lockmode="update")
    if not group.can_edit(u):
        raise Forbidden403("Cannot edit group %s" % group_name)
    permission = _get_permission_by_name(query.permission_name)
    if permission in group.permissions:
        group.permissions.remove(permission)
        group.record_activity(
            user=u,
            service="HTTP",
            action="Removed",
            field="Permission",
            old=str(permission),
            new=None,
        )
    else:
        raise Conflict409(
            "Group %s does not have permission %s" % (group_name, query.permission_name)
        )
    return "", 204


@app.route("/groups/+typeahead")
@api.validate(resp=ApiResponse(HTTP_200=GroupTypeaheadResponse))
def groups_typeahead(query: GroupTypeaheadQuery):
    if query.q is not MISSING:
        groups = Group.list_by_name(query.q, find_anywhere=False)
    else:
        groups = Group.query
    return GroupTypeaheadResponse(
        data=[
            GroupTypeaheadEntry(
                group_name=group.group_name,
                display_name=group.display_name,
                tokens=[group.group_name],
            )
            for group in groups.with_entities(Group.group_name, Group.display_name)
        ]
    )


@app.route("/permissions/+typeahead")
@api.validate(resp=ApiResponse(HTTP_200=PermissionTypeaheadResponse))
def permissions_typeahead(query: GroupTypeaheadQuery):
    if query.q is not MISSING:
        permissions = Permission.by_name(query.q, anywhere=True)
    else:
        permissions = Permission.query.all()
    return PermissionTypeaheadResponse(
        data=[
            PermissionTypeaheadEntry(
                permission_name=permission.permission_name, tokens=[permission.permission_name]
            )
            for permission in permissions
        ]
    )
