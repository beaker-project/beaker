# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
from datetime import UTC, datetime

from flask import request
from pydantic import MISSING

from bkr.server import config, dynamic_virt, identity
from bkr.server.app import app
from bkr.server.bexceptions import NoChangeException
from bkr.server.core.schemas import Page
from bkr.server.core.users import to_user_response
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    UnsupportedMediaType415,
    admin_auth_required,
    auth_required,
    convert_internal_errors,
)
from bkr.server.model import Job, SSHPubKey, System, SystemPool, SystemStatus, User
from bkr.server.user import _disable, _remove, _unremove
from bkr.server.users import service as users
from bkr.server.users.repository import UserRepository
from bkr.server.users.schemas import (
    AddSubmissionDelegateRequest,
    CreateKeystoneTrustRequest,
    CreateUserRequest,
    CurrentUserResponse,
    KeystoneTrustResponse,
    SSHPublicKeyResponse,
    SubmissionDelegateQuery,
    UpdateUserRequest,
    UserDetailsResponse,
    UserListQuery,
    UserListResponse,
    UserTypeaheadEntry,
    UserTypeaheadQuery,
    UserTypeaheadResponse,
)
from bkr.server.util import absolute_url

log = logging.getLogger(__name__)


def _to_ssh_key_response(key: SSHPubKey) -> SSHPublicKeyResponse:
    return SSHPublicKeyResponse(id=key.id, keytype=key.keytype, pubkey=key.pubkey, ident=key.ident)


def _to_utc(time: datetime | None) -> datetime | None:
    return time and time.replace(microsecond=0, tzinfo=UTC)


def _get_private_fields(user: User) -> dict[str, object]:
    return {
        "root_password": user._root_password,
        "root_password_changed": _to_utc(user.rootpw_changed),
        "root_password_expiry": _to_utc(users.get_root_password_expiry(session, user)),
        "ssh_public_keys": [_to_ssh_key_response(key) for key in user.sshpubkeys],
        "submission_delegates": [
            to_user_response(delegate) for delegate in user.submission_delegates
        ],
        "notify_job_completion": user.notify_job_completion,
        "notify_broken_system": user.notify_broken_system,
        "notify_system_loan": user.notify_system_loan,
        "notify_group_membership": user.notify_group_membership,
        "notify_reservesys": user.notify_reservesys,
        "openstack_trust_id": user.openstack_trust_id,
    }


def _get_details(user: User, viewer: User) -> dict[str, object]:
    can_edit = user.can_edit(viewer)
    return {
        **dict(to_user_response(user)),
        "id": user.user_id,
        "can_edit": can_edit,
        "can_change_password": user.can_change_password(viewer),
        "can_edit_keystone_trust": user.can_edit_keystone_trust(viewer),
        **(_get_private_fields(user) if can_edit else {}),
        "job_count": Job.query.filter(~Job.is_finished()).filter(Job.owner == user).count(),
        "reservation_count": System.query.filter(System.user == user).count(),
        "loan_count": System.query.filter(System.status != SystemStatus.removed)
        .filter(System.loaned == user)
        .count(),
        "owned_system_count": System.query.filter(System.status != SystemStatus.removed)
        .filter(System.owner == user)
        .count(),
        "owned_pool_count": SystemPool.query.filter(SystemPool.owning_user == user).count(),
        # Intentionally not counting membership in inverted groups because everyone
        # is always in those
        "group_membership_count": len(user.group_user_assocs),
    }


def to_details_response(user: User, viewer: User) -> UserDetailsResponse:
    """Return the user as a response body, with the permissions of the viewer."""
    return UserDetailsResponse.model_validate(_get_details(user, viewer))


def to_list_response(page: Page[User], query: UserListQuery) -> UserListResponse:
    """Return the page as a response body."""
    return UserListResponse.from_page(
        [to_user_response(user) for user in page.entries], page, query
    )


@app.route("/users/", methods=["GET"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=UserListResponse, errors=(401,)))
def get_users(query: UserListQuery) -> UserListResponse:
    """
    Returns a pageable JSON collection of all users accounts in Beaker.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the user.
    ``user_name``
        The user's username.
    ``display_name``
        Full display name of the user.
    ``email_address``
        The user's email address.
    ``disabled``
        A boolean field which is true if the user has been temporarily disabled
        by the Beaker administrator (preventing them from logging in or running
        jobs).
    ``removed``
        Timestamp when the user account was deleted, or null for a user account
        which has not been deleted.
    """
    return to_list_response(UserRepository(session).list(query), query)


@app.route("/users/+typeahead")
@api.validate(resp=ApiResponse(HTTP_200=UserTypeaheadResponse))
def users_typeahead(query: UserTypeaheadQuery) -> UserTypeaheadResponse:
    if query.q is not MISSING:
        ldap = len(query.q) >= 3  # be nice to the LDAP server
        users = User.list_by_name(query.q, find_anywhere=False, find_ldap_users=ldap)
    else:
        # not sure if this is wise, the response may be several hundred KB...
        users = User.query.filter(User.removed.is_(None)).with_entities(
            User.user_name, User.display_name
        )
    return UserTypeaheadResponse(
        data=[
            UserTypeaheadEntry(user_name=user_name, display_name=display_name, tokens=[user_name])
            for user_name, display_name in users
        ]
    )


@app.route("/users/", methods=["POST"])
@admin_auth_required
@api.validate(resp=ApiResponse(HTTP_201=UserDetailsResponse, errors=(401, 403, 409, 415)))
def create_user(json: CreateUserRequest):
    """
    Creates a new user account in Beaker.
    """
    with convert_internal_errors():
        new_user_name = json.user_name.strip()
        if User.by_user_name(new_user_name) is not None:
            raise Conflict409("User %s already exists" % new_user_name)
        user = User(
            user_name=new_user_name,
            display_name=json.display_name.strip(),
            email_address=json.email_address.strip(),
        )
        UserRepository(session).add(user)
    response = to_details_response(user, identity.current.user)
    return response, 201, {"Location": absolute_url(user.href)}


@app.route("/users/+self", methods=["GET"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=CurrentUserResponse, errors=(401,)))
def get_self() -> CurrentUserResponse:
    """
    Returns details about the currently authenticated user account.
    """
    user = identity.current.user
    details = _get_details(user, user)
    if user.is_admin():
        details["is_admin"] = True
    proxied_by_user = identity.current.proxied_by_user
    if proxied_by_user is not None:
        details["proxied_by_user"] = to_details_response(proxied_by_user, user)
    return CurrentUserResponse.model_validate(details)


def get_user_by_name(username):
    user = User.by_user_name(username)
    if user is None:
        raise NotFound404("User %s does not exist" % username)
    return user


# Note that usernames can contain /, for example Kerberos service principals,
# so we have to use a path match in our route patterns
@app.route("/users/<path:username>", methods=["GET"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=UserDetailsResponse, errors=(401, 404)))
def get_user(username: str) -> UserDetailsResponse:
    """
    Returns details about a Beaker user account.

    :param username: The user's username.
    """
    return to_details_response(get_user_by_name(username), identity.current.user)


@app.route("/users/<path:username>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=UserDetailsResponse, errors=(401, 403, 404, 409, 415)))
def update_user(username: str, json: UpdateUserRequest):
    """
    Updates a Beaker user account.

    :param username: The user's username.
    :jsonparam string user_name: New username. If the username is changed, the
      response will include a Location header referring to the new URL for newly
      renamed user resource.
    :jsonparam string display_name: New display name.
    :jsonparam string email_address: New email address.
    :jsonparam string password: New password. Only valid when Beaker is not
      using external authentication for this account.
    :jsonparam string root_password: Root password to be set on systems
      provisioned by Beaker.
    :jsonparam boolean notify_job_completion: True if the user receives
      notifications upon the completion of an owned job.
    :jsonparam boolean notify_broken_system: True if the user receives
      notifications upon a system being automatically marked broken.
    :jsonparam boolean notify_system_loan: True if the user receives
      notifications when their systems are loaned or loans are returned.
    :jsonparam boolean notify_group_membership: True if the user receives
      notifications of modifications to the groups the user belongs to.
    :jsonparam boolean notify_reservesys: True if the user receives
      notifications upon reservesys being ready.
    :jsonparam boolean disabled: Whether the user should be temporarily
      disabled. Disabled users cannot log in or submit jobs, and any running jobs
      are cancelled when their account is disabled.
    :jsonparam string removed: Pass the string 'now' to remove a user account.
      Pass null to un-remove a removed user account.
    """
    user = get_user_by_name(username)
    headers = {}
    if json.password is not MISSING and json.password is not None:
        if not user.can_change_password(identity.current.user):
            raise Forbidden403("Cannot change password for user %s" % user)
        with convert_internal_errors():
            user.password = json.password
    if json.model_fields_set - {"password"}:
        if not user.can_edit(identity.current.user):
            raise Forbidden403("Cannot edit user %s" % user)
        with convert_internal_errors():
            if json.user_name is not MISSING:
                new_user_name = json.user_name.strip()
                if user.user_name != new_user_name:
                    if not user.can_rename(identity.current.user):
                        raise Forbidden403("Cannot rename user %s to %s" % (user, new_user_name))
                    if User.by_user_name(new_user_name) is not None:
                        raise Conflict409("User %s already exists" % new_user_name)
                    user.user_name = new_user_name
                    headers["Location"] = absolute_url(user.href)
            if json.display_name is not MISSING:
                user.display_name = json.display_name.strip()
            if json.email_address is not MISSING:
                user.email_address = json.email_address.strip()
            if json.root_password is not MISSING and user.root_password != json.root_password:
                user.root_password = json.root_password
            if json.notify_job_completion is not MISSING:
                user.notify_job_completion = json.notify_job_completion
            if json.notify_broken_system is not MISSING:
                user.notify_broken_system = json.notify_broken_system
            if json.notify_system_loan is not MISSING:
                user.notify_system_loan = json.notify_system_loan
            if json.notify_group_membership is not MISSING:
                user.notify_group_membership = json.notify_group_membership
            if json.notify_reservesys is not MISSING:
                user.notify_reservesys = json.notify_reservesys
            if json.disabled is not MISSING:
                user.disabled = json.disabled
                if user.disabled:
                    _disable(user, method="HTTP")
            if json.removed == "now":
                _remove(user, method="HTTP")
            elif json.removed is None:
                _unremove(user)
    session.flush()
    return to_details_response(user, identity.current.user), 200, headers


@app.route("/users/<path:username>/ssh-public-keys/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SSHPublicKeyResponse, errors=(401, 403, 404, 415)))
def add_ssh_public_key(username: str) -> SSHPublicKeyResponse:
    """
    Adds a new SSH public key for the given user account.

    Accepts mimetype:`text/plain` request bodies containing the SSH public key
    in the conventional OpenSSH format: <keytype> <key> <ident>.

    :param username: The user's username.
    """
    user = get_user_by_name(username)
    if not user.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit user %s" % user)
    if request.mimetype != "text/plain":
        raise UnsupportedMediaType415("Request content type must be text/plain")
    with convert_internal_errors():
        keytext = request.get_data(as_text=True).strip()
        if "\n" in keytext:
            raise ValueError("SSH public keys may not contain newlines")
        elements = keytext.split(None, 2)
        if len(elements) != 3:
            raise ValueError("Invalid SSH public key")
        # 0 - key type; 1 - key; 2 - identity
        if elements[1] in [ssh_key.pubkey for ssh_key in user.sshpubkeys]:
            raise ValueError("Duplicate SSH public key")
        if len(elements[0]) > SSHPubKey.MAX_LENGTH:
            raise ValueError("SSH public key type is too long")
        if len(elements[1]) > SSHPubKey.MAX_PUBKEY_LENGTH:
            raise ValueError("SSH public key is too long")
        if len(elements[2]) > SSHPubKey.MAX_LENGTH:
            raise ValueError("SSH public key identity is too long")
        key = SSHPubKey(*elements)
        user.sshpubkeys.append(key)
        session.flush()  # to populate id
    return _to_ssh_key_response(key)


@app.route("/users/<path:username>/ssh-public-keys/<int:id>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_ssh_public_key(username: str, id: int):
    """
    Deletes a public SSH public key belonging to the given user account.

    :param username: The user's username.
    :param id: Database id of the SSH public key to be deleted.
    """
    user = get_user_by_name(username)
    if not user.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit user %s" % user)
    matching_keys = [k for k in user.sshpubkeys if k.id == id]
    if not matching_keys:
        raise NotFound404("SSH public key id %s does not belong to user %s" % (id, user))
    key = matching_keys[0]
    user.sshpubkeys.remove(key)
    return "", 204


@app.route("/users/<path:username>/submission-delegates/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_201", errors=(401, 403, 404, 409, 415)))
def add_submission_delegate(username: str, json: AddSubmissionDelegateRequest):
    """
    Adds a submission delegate for a user account. Submission delegates are
    other users who are allowed to submit jobs on behalf of this user.

    :param username: The user's username.
    :jsonparam string user_name: The submission delegate's username.
    """
    user = get_user_by_name(username)
    if not user.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit user %s" % user)
    submission_delegate = User.by_user_name(json.user_name)
    if submission_delegate is None:
        raise BadRequest400("Submission delegate %s does not exist" % json.user_name)
    try:
        user.add_submission_delegate(submission_delegate, service="HTTP")
    except NoChangeException as e:
        raise Conflict409(str(e))
    return "", 201


@app.route("/users/<path:username>/submission-delegates/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 409)))
def delete_submission_delegate(username: str, query: SubmissionDelegateQuery):
    """
    Deletes a submission delegate for a user account.

    :param username: The user's username.
    :query string user_name: The submission delegate's username.
    """
    user = get_user_by_name(username)
    if not user.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit user %s" % user)
    submission_delegate = User.by_user_name(query.user_name)
    if submission_delegate is None:
        raise NotFound404("Submission delegate %s does not exist" % query.user_name)
    if not submission_delegate.is_delegate_for(user):
        raise Conflict409(
            "User %s is not a submission delegate for %s" % (submission_delegate, user)
        )
    user.remove_submission_delegate(submission_delegate)
    return "", 204


@app.route("/users/+self/keystone-trust", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=KeystoneTrustResponse, errors=(401, 403, 415)))
def create_keystone_trust_for_self(json: CreateKeystoneTrustRequest) -> KeystoneTrustResponse:
    """
    Creates a Keystone trust between the Beaker Keystone account and the
    currently authenticated user. This allows the Beaker Keystone account to
    represent the delegated authority of this user when creating virtual
    machines on OpenStack.

    :jsonparam string openstack_username: OpenStack username.
    :jsonparam string openstack_password: OpenStack password.
    :jsonparam string openstack_project_name: OpenStack project name.
    :jsonparam string openstack_project_domain_name: OpenStack project domain name.
        Optional parameter. [Default: "Default"].
    :jsonparam string openstack_user_domain_name: OpenStack user domain name.
        Optional parameter. [Default: "Default"].
    :status 200: Keystone trust created.
    :status 400: Invalid data was given/OpenStack is not enabled.
    :status 403: Cannot edit Keystone trust.
    """
    return _create_keystone_trust(identity.current.user, json)


@app.route("/users/<path:username>/keystone-trust", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=KeystoneTrustResponse, errors=(401, 403, 404, 415)))
def create_keystone_trust(username: str, json: CreateKeystoneTrustRequest) -> KeystoneTrustResponse:
    """
    Creates a Keystone trust between the Beaker Keystone account and this user.
    This allows the Beaker Keystone account to represent the delegated
    authority of this user when creating virtual machines on OpenStack.

    :param username: The user's username.
    :jsonparam string openstack_username: OpenStack username.
    :jsonparam string openstack_password: OpenStack password.
    :jsonparam string openstack_project_name: OpenStack project name.
    :jsonparam string openstack_project_domain_name: OpenStack project domain name.
        Optional parameter. [Default value: "Default"].
    :jsonparam string openstack_user_domain_name: OpenStack user domain name.
        Optional parameter. [Default value: "Default"].
    :status 200: Keystone trust created.
    :status 400: Invalid data was given/OpenStack is not enabled.
    :status 403: Cannot edit Keystone trust.

    """
    user = get_user_by_name(username)
    return _create_keystone_trust(user, json)


def _create_keystone_trust(user: User, json: CreateKeystoneTrustRequest) -> KeystoneTrustResponse:
    if not config.get("openstack.identity_api_url"):
        raise BadRequest400("OpenStack Integration is not enabled")
    if not user.can_edit_keystone_trust(identity.current.user):
        raise Forbidden403("Cannot edit Keystone trust of user %s" % user.user_name)

    try:
        trust_id = dynamic_virt.create_keystone_trust(
            trustor_username=json.openstack_username,
            trustor_password=json.openstack_password,
            trustor_project_name=json.openstack_project_name,
            trustor_user_domain_name=json.openstack_user_domain_name,
            trustor_project_domain_name=json.openstack_project_domain_name,
        )
    except ValueError as err:
        raise BadRequest400(
            "Could not authenticate with OpenStack using your credentials: %s" % str(err)
        )
    user.openstack_trust_id = trust_id
    user.record_activity(
        user=identity.current.user, service="HTTP", field="OpenStack Trust ID", action="Changed"
    )
    return KeystoneTrustResponse(openstack_trust_id=trust_id)


@app.route("/users/<path:username>/keystone-trust", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_keystone_trust(username: str):
    """
    Deletes the Keystone trust for a user account.

    :param username: The user's username.
    """
    user = get_user_by_name(username)

    if not user.can_edit(identity.current.user):
        raise Forbidden403("Cannot edit Keystone trust of user %s" % username)
    if not user.openstack_trust_id:
        raise BadRequest400("No Keystone trust created by user %s" % username)
    try:
        manager = dynamic_virt.VirtManager(user)
        manager.delete_keystone_trust()
    except ValueError as e:
        # If we can't create a VirtManager we presume that the trust has been
        # invalidated by different means.
        log.debug(str(e))
    except RuntimeError as e:
        # Sanity check failed. Because OpenStack is not configured.
        log.debug(str(e))
    old_trust_id = user.openstack_trust_id
    user.openstack_trust_id = None
    user.record_activity(
        user=identity.current.user,
        service="HTTP",
        field="OpenStack Trust ID",
        action="Deleted",
        old=old_trust_id,
    )
    return "", 204
