# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import logging
import re
import urllib.parse
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import ldap
import ldap.filter
import passlib.context
from passlib.handlers.sha2_crypt import sha512_crypt
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Table,
    Unicode,
    UnicodeText,
    UniqueConstraint,
)
from sqlalchemy.ext.hybrid import hybrid_method, hybrid_property
from sqlalchemy.orm import DynamicMapped, Mapped, mapped_column, relationship, synonym, validates
from sqlalchemy.orm.exc import NoResultFound
from sqlalchemy.sql import and_, not_, or_, select

from bkr.common.helpers import ensure_str, ensure_text, utcnow
from bkr.server import identity
from bkr.server.bexceptions import BX, NoChangeException
from bkr.server.config import get
from bkr.server.database import query_with_lockmode, session
from bkr.server.util import (
    check_password_strength,
    convert_db_lookup_error,
    validate_email_address,
)

from .activity import Activity, ActivityMixin
from .base import AggregateRoot, DeclarativeMappedObject
from .config import ConfigItem, ConfigValueInt, ConfigValueString
from .types import GroupMembershipType

log = logging.getLogger(__name__)

group_permission_table = Table(
    "group_permission",
    DeclarativeMappedObject.metadata,
    Column(
        "group_id",
        Integer,
        ForeignKey("tg_group.group_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
    Column(
        "permission_id",
        Integer,
        ForeignKey("permission.permission_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
    mysql_engine="InnoDB",
)


class GroupActivity(Activity):
    __tablename__ = "group_activity"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, ForeignKey("activity.id"), primary_key=True)
    group_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tg_group.group_id"), nullable=False, index=True
    )
    object_id = synonym("group_id")
    object = relationship("Group", back_populates="activity")
    __mapper_args__ = {"polymorphic_identity": "group_activity"}

    def object_name(self):
        return "Group: %s" % self.object.display_name

    def __json__(self):
        result = super().__json__()
        result["group"] = self.object
        return result


class UserActivity(Activity):
    __tablename__ = "user_activity"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, ForeignKey("activity.id"), primary_key=True)
    object_id: Mapped[int] = mapped_column(
        "user_id", Integer, ForeignKey("tg_user.user_id"), nullable=False
    )
    object = relationship(
        "User", back_populates="user_activity", primaryjoin="UserActivity.object_id == User.user_id"
    )
    __mapper_args__ = {"polymorphic_identity": "user_activity"}

    def object_name(self):
        return "User: %s" % self.object.display_name

    def __json__(self):
        result = super().__json__()
        result["object"] = self.object
        return result


class SubmissionDelegate(DeclarativeMappedObject):
    """
    A simple N:N mapping between users and their submission delegates
    """

    __tablename__ = "submission_delegate"
    __table_args__ = (UniqueConstraint("user_id", "delegate_id"), {"mysql_engine": "InnoDB"})

    id: Mapped[int] = mapped_column(Integer, nullable=False, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tg_user.user_id", name="tg_user_id_fk1"), nullable=False
    )
    delegate_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("tg_user.user_id", name="tg_user_id_fk2"), nullable=False
    )


def is_crypt_hash(password: str) -> bool:
    """Return True if the password is a crypt(5) hash, for example `$6$salt$hash`."""
    return re.match(r"\$[0-9a-z]+(\$[^$]*)+\$[^$]+$", password) is not None


def crypt_password(password: str) -> str:
    """Return the SHA-512 crypt(5) hash of the password, or the password if it is a hash."""
    if is_crypt_hash(password):
        return password
    return sha512_crypt.using(rounds=5000).hash(password)


def _current_setting(name: str) -> int | str | None:
    item = session.scalars(select(ConfigItem).where(ConfigItem.name == name)).one()
    return item.current_value()


class User(DeclarativeMappedObject, ActivityMixin):
    """
    Reasonably basic User definition.
    Probably would want additional attributes.
    """

    __tablename__ = "tg_user"
    __table_args__ = {"mysql_engine": "InnoDB"}
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    id = synonym("user_id")
    user_name: Mapped[str] = mapped_column(Unicode(255), unique=True, nullable=True)
    email_address: Mapped[str | None] = mapped_column(Unicode(255), index=True)
    display_name: Mapped[str | None] = mapped_column(Unicode(255))
    _password: Mapped[str | None] = mapped_column(
        "password", UnicodeText, nullable=True, default=None
    )
    _root_password: Mapped[str | None] = mapped_column(
        "root_password", String(255), nullable=True, default=None
    )
    rootpw_changed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    openstack_trust_id: Mapped[str | None] = mapped_column(Unicode(4000))
    use_old_job_page: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notify_job_completion: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_broken_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_system_loan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_group_membership: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_reservesys: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    removed: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)
    submission_delegates = relationship(
        "User",
        secondary=SubmissionDelegate.__table__,
        primaryjoin=user_id == SubmissionDelegate.user_id,
        secondaryjoin=user_id == SubmissionDelegate.delegate_id,
    )
    activity = relationship(Activity, back_populates="user")
    config_values_int = relationship(ConfigValueInt, back_populates="user")
    config_values_string = relationship(ConfigValueString, back_populates="user")
    user_activity = relationship(
        UserActivity, back_populates="object", primaryjoin=user_id == UserActivity.object_id
    )
    group_user_assocs = relationship(
        "UserGroup", back_populates="user", cascade="all, delete-orphan"
    )
    excluded_group_user_assocs = relationship(
        "ExcludedUserGroup", back_populates="user", cascade="all,delete-orphan"
    )
    sshpubkeys = relationship("SSHPubKey", back_populates="user")
    reservations = relationship(
        "Reservation", back_populates="user", order_by="Reservation.start_time.desc()"
    )
    system_access_policy_rules = relationship(
        "SystemAccessPolicyRule", back_populates="user", cascade="all, delete, delete-orphan"
    )
    notes = relationship("Note", back_populates="user")
    lab_controller = relationship("LabController", uselist=False, back_populates="user")
    jobs = relationship(
        "Job",
        back_populates="owner",
        primaryjoin="Job.owner_id == User.user_id",
    )
    tasks = relationship("Task", back_populates="uploader")

    activity_type = UserActivity
    system_pools = relationship("SystemPool", back_populates="owning_user")
    _unnormalized_username_pattern = re.compile(r"^\s|\s\s|\s$")

    @validates("user_name")
    def validate_user_name(self, key, value):
        if not value:
            raise ValueError("Username must not be empty")
        # Reject username values which would be normalized into a different
        # value according to the LDAP normalization rules [RFC4518]. For
        # sanity we always enforce this, even if LDAP is not being used.
        if self._unnormalized_username_pattern.search(value):
            raise ValueError("Username %r contains unnormalized whitespace")
        return value

    @validates("display_name")
    def validate_display_name(self, key, value):
        if not value:
            raise ValueError("Display name must not be empty")
        return value

    @validates("email_address")
    def validate_email_address(self, key, value):
        if not value:
            raise ValueError("Email address must not be empty")
        try:
            value = validate_email_address(value)
        except ValueError as e:
            raise ValueError("Invalid email address: %s" % e)
        return value

    def __json__(self):
        return {
            "user_name": self.user_name,
            "display_name": self.display_name,
            "email_address": self.email_address,
            "disabled": self.disabled,
            "removed": self.removed,
        }

    def to_json(self):
        """
        Get a full list of JSON representation data.
        """
        data = self.__json__()
        data["id"] = self.user_id
        if identity.current.user:
            data["can_edit"] = self.can_edit(identity.current.user)
            if data["can_edit"]:
                data["root_password"] = self._root_password
                data["root_password_changed"] = self.rootpw_changed
                data["ssh_public_keys"] = self.sshpubkeys
                data["submission_delegates"] = self.submission_delegates
                data["notify_job_completion"] = self.notify_job_completion
                data["notify_broken_system"] = self.notify_broken_system
                data["notify_system_loan"] = self.notify_system_loan
                data["notify_group_membership"] = self.notify_group_membership
                data["notify_reservesys"] = self.notify_reservesys
                data["openstack_trust_id"] = self.openstack_trust_id
            data["can_change_password"] = self.can_change_password(identity.current.user)
            data["can_edit_keystone_trust"] = self.can_edit_keystone_trust(identity.current.user)
        else:
            data["can_edit"] = False
            data["can_change_password"] = False
            data["can_edit_keystone_trust"] = False
        return data

    @property
    def permissions(self):
        perms = set()
        for g in self.groups:
            perms |= set(g.permissions)
        return perms

    # XXX I would rather do this as a setter on 'submission_delegates'
    # but don't think I can with non declarative
    def add_submission_delegate(self, delegate, service="WEBUI"):
        if delegate.is_delegate_for(self):
            raise NoChangeException("%s is already a submission delegate for %s" % (delegate, self))
        self.submission_delegates.append(delegate)
        self.record_activity(
            user=self,
            service=service,
            field="Submission delegate",
            action="Added",
            old=None,
            new=delegate.user_name,
        )

    def remove_submission_delegate(self, delegate, service="WEBUI"):
        self.submission_delegates.remove(delegate)
        self.record_activity(
            user=self,
            service=service,
            field="Submission delegate",
            action="Removed",
            old=delegate.user_name,
            new=None,
        )

    def is_delegate_for(self, user):
        """Return True if we can delegate jobs on behalf of user"""
        return (
            SubmissionDelegate.query.filter_by(
                delegate_id=self.user_id, user_id=user.user_id
            ).first()
            is not None
        )

    @property
    def href(self):
        """Returns a relative URL for this user's page."""
        return "/users/%s" % urllib.parse.quote(self.user_name.encode("utf8"))

    @classmethod
    def by_id(cls, id):
        """
        A class method that permits to search users
        based on their user_id attribute.
        """
        return cls.query.filter_by(user_id=id).first()

    @classmethod
    def by_user_name(cls, user_name):
        """
        A class method that permits to search users
        based on their user_name attribute.
        """
        # Try to look up the user via local DB first.
        user = cls.query.filter_by(user_name=user_name).first()
        # If user doesn't exist in DB check ldap if enabled.
        ldapenabled = get("identity.ldap.enabled", False)
        autocreate = get("identity.soldapprovider.autocreate", False)
        # Presence of '/' indicates a Kerberos service principal.
        if not user and ldapenabled and autocreate and "/" not in user_name:
            filter = ldap.filter.filter_format("(uid=%s)", [ensure_str(user_name)])
            ldapcon = ldap.initialize(get("identity.soldapprovider.uri"))
            objects = ldapcon.search_st(
                get("identity.soldapprovider.basedn", ""),
                ldap.SCOPE_SUBTREE,
                filter,
                timeout=get("identity.soldapprovider.timeout", 20),
            )
            # no match
            if len(objects) == 0:
                return None
            # need exact match
            if len(objects) > 1:
                return None
            attrs = objects[0][1]
            if "uid" not in attrs or "cn" not in attrs or "mail" not in attrs:
                log.debug("Missing attribute for this LDAP user %s ", user_name)
                return None
            # LDAP normalization rules means that we might have found a user
            # who doesn't actually match the username we were given.
            if attrs["uid"][0].decode("utf8") != user_name:
                log.debug("UserID attribute does not match this LDAP user %s ", user_name)
                return None
            user = User()
            user.user_name = attrs["uid"][0].decode("utf8")
            user.display_name = attrs["cn"][0].decode("utf8")
            user.email_address = attrs["mail"][0].decode("utf8")
            session.add(user)
            session.flush()
        return user

    @classmethod
    def list_by_name(cls, username, find_anywhere=False, find_ldap_users=True):
        ldap_users = []
        ldapenabled = get("identity.ldap.enabled", False)
        if ldapenabled and find_ldap_users is True:
            filter = ldap.filter.filter_format("(uid=%s*)", [ensure_str(username)])
            ldapcon = ldap.initialize(get("identity.soldapprovider.uri"))
            objects = ldapcon.search_st(
                get("identity.soldapprovider.basedn", ""),
                ldap.SCOPE_SUBTREE,
                filter,
                timeout=get("identity.soldapprovider.timeout", 20),
            )
            ldap_users = [
                (object[1]["uid"][0].decode("utf8"), object[1]["cn"][0].decode("utf8"))
                for object in objects
            ]
        if find_anywhere:
            f = User.user_name.like("%%%s%%" % username)
        else:
            f = User.user_name.like("%s%%" % username)
        # Don't return Removed Users
        # They may still be listed in ldap though.
        db_users = [
            (user.user_name, user.display_name)
            for user in cls.query.filter(f).filter(User.removed.is_(None))
        ]
        return list(set(db_users + ldap_users))

    def can_edit(self, user):
        """
        Is the given user permitted to change this user's details (except for
        their username)?
        """
        if user.is_admin():
            return True
        return user == self

    def can_rename(self, user):
        """
        Is the given user permitted to change this user's username?
        """
        # Users are not allowed to change their own usernames.
        return user.is_admin()

    def can_edit_keystone_trust(self, user):
        """
        Is the given user permitted to change this user's OpenStack Keystone trust?
        """
        return bool(get("openstack.identity_api_url")) and self.can_edit(user)

    _password_context = passlib.context.CryptContext(
        schemes=["pbkdf2_sha512", "hex_sha1"],
        # unsalted SHA1 was the scheme inherited from TurboGears 1.0,
        # this allows passwords to match against the old hashes but we will
        # replace it with a new hash on successful login
        deprecated=["hex_sha1"],
    )

    def _set_password(self, raw_password):
        self._password = ensure_text(self._password_context.hash(raw_password))

    def _get_password(self):
        return self._password

    password = property(_get_password, _set_password)

    def can_change_password(self, user):
        """
        Is the given user permitted to reset this user's password?
        """
        if get("identity.ldap.enabled", False):
            filter = ldap.filter.filter_format("(uid=%s)", [ensure_str(self.user_name)])
            ldapcon = ldap.initialize(get("identity.soldapprovider.uri"))
            objects = ldapcon.search_st(
                get("identity.soldapprovider.basedn", ""),
                ldap.SCOPE_SUBTREE,
                filter,
                timeout=get("identity.soldapprovider.timeout", 20),
            )
            if len(objects) != 0:
                # LDAP user. No chance of changing password.
                return False
        if user.is_admin():
            return True
        return user == self

    def check_password(self, raw_password):
        # Empty passwords are not accepted.
        if not raw_password:
            return False

        # If the account has a password set in Beaker, try verifying it.
        if self._password:
            verified, new_hash = self._password_context.verify_and_update(
                raw_password, self._password
            )
            if verified:
                if new_hash:
                    log.info("Upgrading obsolete password hash for user %s", self)
                    # replace obsolete hash with new one
                    self._password = new_hash
                return True
            return False

        # If LDAP is enabled, try an LDAP bind.
        ldapenabled = get("identity.ldap.enabled", False)
        # Presence of '/' indicates a Kerberos service principal.
        if ldapenabled and "/" not in self.user_name:
            filter = ldap.filter.filter_format("(uid=%s)", [ensure_str(self.user_name)])
            ldapcon = ldap.initialize(get("identity.soldapprovider.uri"))
            objects = ldapcon.search_st(
                get("identity.soldapprovider.basedn", ""),
                ldap.SCOPE_SUBTREE,
                filter,
                timeout=get("identity.soldapprovider.timeout", 20),
            )
            if len(objects) == 0:
                return False
            if len(objects) > 1:
                return False
            dn = objects[0][0]
            try:
                rc = ldapcon.simple_bind(dn, raw_password)
                ldapcon.result(rc)
                return True
            except ldap.INVALID_CREDENTIALS:
                return False

        return False

    def can_log_in(self):
        if self.disabled:
            log.warning("Login attempt from disabled account %s", self.user_name)
            return False
        if self.removed:
            log.warning("Login attempt from removed account %s", self.user_name)
            return False
        return True

    def _set_root_password(self, password):
        "Set the password to be used for root on provisioned systems, hashing if necessary"
        if password:
            if not is_crypt_hash(password):
                check_password_strength("root password", password)
            self._root_password = crypt_password(password)
            self.rootpw_changed = utcnow()
        else:
            self._root_password = None
            self.rootpw_changed = None

    def _get_root_password(self):
        if self._root_password:
            return self._root_password
        pw = _current_setting("root_password")
        if pw:
            return crypt_password(str(pw))
        return None

    root_password = property(_get_root_password, _set_root_password)

    def root_password_expiry(self, validity_days: int | None) -> datetime | None:
        """Return the time when the root password expires, or None if it never does."""
        if not self._root_password or not self.rootpw_changed or not validity_days:
            return None
        return self.rootpw_changed + timedelta(days=validity_days)

    def is_root_password_expired(self, validity_days: int | None) -> bool:
        """Return True if the user must change or clear the root password."""
        expiry = self.root_password_expiry(validity_days)
        return expiry is not None and expiry < utcnow()

    def __repr__(self):
        return self.user_name

    def is_admin(self):
        return any(
            assoc.group.group_name == "admin"
            and assoc.group.membership_type != GroupMembershipType.inverted
            for assoc in self.group_user_assocs
        )

    @hybrid_method
    def in_group(self, check_groups):
        my_groups = [group.group_name for group in self.groups]
        return any(my_g in my_groups for my_g in check_groups)

    @in_group.inplace.expression
    @classmethod
    def _in_group_expression(cls, check_groups):
        if check_groups.membership_type == GroupMembershipType.inverted:
            return not_(cls.excluded_group_user_assocs.any(ExcludedUserGroup.group == check_groups))
        return cls.group_user_assocs.any(UserGroup.group == check_groups)

    def has_permission(self, requested_permission):
        """Check if user has requested permission"""
        try:
            permission = Permission.by_name(requested_permission)
        except NoResultFound:
            permission = None
        return permission in self.permissions

    @property
    def groups(self):
        object_session = session.object_session(self)
        assert object_session is not None
        return object_session.query(Group).filter(Group.has_member(self)).all()


class Group(AggregateRoot, DeclarativeMappedObject, ActivityMixin):
    """
    A group definition that records changes to the group
    """

    if TYPE_CHECKING:
        dyn_owners: DynamicMapped[User]

    __tablename__ = "tg_group"
    __table_args__ = {"mysql_engine": "InnoDB"}

    group_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    id = synonym("group_id")
    group_name: Mapped[str] = mapped_column(Unicode(255), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(Unicode(255))
    description: Mapped[str | None] = mapped_column(Unicode(4000))
    _root_password: Mapped[str | None] = mapped_column(
        "root_password", String(255), nullable=True, default=None
    )
    membership_type: Mapped[GroupMembershipType] = mapped_column(
        GroupMembershipType.db_type(),
        nullable=False,
        default=GroupMembershipType.normal,
        index=True,
    )
    created: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)
    activity = relationship(GroupActivity, back_populates="object", cascade="all, delete-orphan")
    permissions = relationship(
        "Permission", back_populates="groups", secondary=group_permission_table
    )
    user_group_assocs = relationship(
        "UserGroup", back_populates="group", cascade="all, delete-orphan"
    )
    excluded_user_group_assocs = relationship(
        "ExcludedUserGroup", back_populates="group", cascade="all, delete-orphan"
    )
    system_access_policy_rules = relationship(
        "SystemAccessPolicyRule", back_populates="group", cascade="all, delete, delete-orphan"
    )
    jobs = relationship("Job", back_populates="group")
    system_pools = relationship("SystemPool", back_populates="owning_group")

    activity_type = GroupActivity

    @classmethod
    def by_name(cls, name, lockmode=False):
        if lockmode:
            return query_with_lockmode(cls.query, lockmode).filter(cls.group_name == name).one()
        return cls.query.filter_by(group_name=name).one()

    @classmethod
    def by_id(cls, id):
        with convert_db_lookup_error("No group with ID: %s" % id):
            return cls.query.filter_by(group_id=id).one()

    def __str__(self):
        return self.group_name

    def __repr__(self):
        return "Group(group_name=%r, display_name=%r)" % (self.group_name, self.display_name)

    def __json__(self):
        data = {
            "id": self.group_id,
            "group_name": self.group_name,
            "display_name": self.display_name,
            "description": self.description,
            "membership_type": self.membership_type,
        }
        # for backwards compatibility only:
        if self.membership_type == GroupMembershipType.ldap:
            data["ldap"] = True
        else:
            data["ldap"] = False
        return data

    def to_json(self):
        """
        Get a full list of JSON representation data.
        """
        data = self.__json__()
        data.update(
            {
                "created": self.created,
                "owners": list(self.owners()),
                "permissions": [permission.permission_name for permission in self.permissions],
            }
        )
        if self.membership_type == GroupMembershipType.inverted:
            data["members"] = []
            data["excluded_users"] = [euga.user for euga in self.excluded_user_group_assocs]
        else:
            data["members"] = [uga.user for uga in self.user_group_assocs]
            data["excluded_users"] = []
        if identity.current.user:
            user = identity.current.user
            data["can_edit"] = self.can_edit(user)
            if self.can_edit(user) or user in self.users:
                data["root_password"] = self.root_password
            data["can_edit_ldap"] = self.can_edit_ldap(user)
            data["can_modify_membership"] = self.can_modify_membership(user)
            data["can_modify_ownership"] = self.can_modify_ownership(user)
            data["can_add_permission"] = self.can_add_permission(user)
            data["can_view_rootpassword"] = user in self.users or self.can_edit(user)
            data["can_delete"] = self.can_edit(user) and not self.is_protected_group()
        else:
            data["can_edit"] = False
            data["can_edit_ldap"] = False
            data["can_modify_membership"] = False
            data["can_modify_ownership"] = False
            data["can_add_permission"] = False
            data["can_view_rootpassword"] = False
            data["can_delete"] = False
        return data

    @classmethod
    def list_by_name(cls, name, find_anywhere=False):
        """
        A class method that can be used to search groups
        based on the group_name
        """
        if find_anywhere:
            q = cls.query.filter(Group.group_name.like("%%%s%%" % name))
        else:
            q = cls.query.filter(Group.group_name.like("%s%%" % name))
        return q

    @property
    def root_password(self):
        """
        returns password
        """
        return self._root_password

    @root_password.setter
    def root_password(self, password):
        """Set group job password

        Set the root password to be used by group jobs.

        """
        if password:
            check_password_strength("group root password", password)
            self._root_password = password
        else:
            self._root_password = None

    @property
    def href(self):
        """Returns a relative URL for this group's page."""
        return "/groups/%s" % urllib.parse.quote(self.group_name.encode("utf8"), "")

    def owners(self):
        return [uga.user for uga in self.user_group_assocs if uga.is_owner]

    def has_owner(self, user):
        return any(uga.user == user for uga in self.user_group_assocs if uga.is_owner)

    def can_edit(self, user):
        return self.has_owner(user) or user.is_admin()

    def can_remove_member(self, user, member_id):
        if user.is_admin():
            if self.group_name == "admin" and len(self.users) == 1:
                return False
        else:
            group_owners = self.owners()
            if len(group_owners) == 1 and group_owners[0].user_id == int(member_id):
                return False
        return True

    can_exclude_member = can_remove_member

    @classmethod
    def can_create_ldap(self, user):
        return user.is_admin() and get("identity.ldap.enabled", False)

    def can_edit_ldap(self, user):
        return user.is_admin() and get("identity.ldap.enabled", False)

    def can_add_permission(self, user):
        return user.is_admin()

    def is_protected_group(self):
        """Some group names are predefined by Beaker and cannot be modified"""
        return self.group_name in ("admin", "lab_controller")

    def set_root_password(self, user, service, password):
        if self.root_password != password:
            self.root_password = password
            self.record_activity(
                user=user, service=service, field="Root Password", old="*****", new="*****"
            )

    def set_name(self, user, service, group_name):
        """
        Set a group's name and record any change as group activity
        """
        old_group_name = self.group_name
        if group_name != old_group_name:
            if self.is_protected_group():
                raise BX("Cannot rename protected group %r as %r" % (old_group_name, group_name))
            self.group_name = group_name
            self.record_activity(
                user=user, service=service, field="Name", old=old_group_name, new=group_name
            )

    def set_display_name(self, user, service, display_name):
        """
        Set a group's display name and record any change as group activity
        """
        old_display_name = self.display_name
        if display_name != old_display_name:
            self.display_name = display_name
            self.record_activity(
                user=user,
                service=service,
                field="Display Name",
                old=old_display_name,
                new=display_name,
            )

    def set_description(self, user, service, description):
        """
        Set a group's description and record any change as group activity
        """
        old_description = self.description
        if description != old_description:
            self.description = description
            self.record_activity(
                user=user,
                service=service,
                field="Description",
                old=old_description,
                new=description,
            )

    def set_membership_type(self, membership_type):
        if self.group_name == "admin" and membership_type == GroupMembershipType.inverted:
            raise BX("Cannot change membership type of group 'admin' to inverted")
        self.membership_type = membership_type

    def can_modify_membership(self, user):
        return self.membership_type != GroupMembershipType.ldap and self.can_edit(user)

    can_modify_ownership = can_modify_membership

    def add_member(self, user, is_owner=False, service="HTTP", agent=None):
        self.user_group_assocs.append(UserGroup(user=user, is_owner=is_owner))
        self.record_activity(
            user=agent, service=service, action="Added", field="User", old=None, new=str(user)
        )
        if is_owner:
            self.record_activity(
                user=agent, service=service, action="Added", field="Owner", old=None, new=str(user)
            )

    def remove_member(self, user, service="HTTP", agent=None):
        (assoc,) = [a for a in self.user_group_assocs if a.user == user]
        self.user_group_assocs.remove(assoc)
        user.group_user_assocs.remove(assoc)
        self.record_activity(
            user=agent, service=service, action="Removed", field="User", old=str(user), new=None
        )

    def grant_ownership(self, user, service="HTTP", agent=None):
        if any(assc.user == user for assc in self.user_group_assocs):
            (assoc,) = [a for a in self.user_group_assocs if a.user == user]
            assoc.is_owner = True
            self.record_activity(
                user=agent, service=service, action="Added", field="Owner", old=None, new=str(user)
            )
        else:
            self.add_member(user, is_owner=True, service=service, agent=agent)

    def revoke_ownership(self, user, service="HTTP", agent=None):
        (assoc,) = [a for a in self.user_group_assocs if a.user == user]
        assoc.is_owner = False
        self.record_activity(
            user=agent,
            service=service,
            field="Owner",
            action="Removed",
            old=user.user_name,
            new=None,
        )

    def exclude_user(self, user, service="HTTP", agent=None):
        if not self.membership_type == GroupMembershipType.inverted:
            raise RuntimeError("Cannot exclude users from normal groups")
        if self.has_owner(user):
            self.revoke_ownership(user)
        self.excluded_user_group_assocs.append(ExcludedUserGroup(user=user))
        self.record_activity(
            user=agent, service=service, field="User", action="Excluded", old=None, new=str(user)
        )

    def readd_user(self, user, service="HTTP", agent=None):
        if not self.membership_type == GroupMembershipType.inverted:
            raise RuntimeError("Cannot re-add users to normal groups")
        (assoc,) = [euga for euga in self.excluded_user_group_assocs if euga.user == user]
        self.excluded_user_group_assocs.remove(assoc)
        self.record_activity(
            user=agent, service=service, action="Re-added", field="User", old=str(user), new=None
        )

    def refresh_ldap_members(self, ldapcon=None):
        """Refresh the group from LDAP and record changes as group activity"""
        assert self.membership_type == GroupMembershipType.ldap
        assert get("identity.ldap.enabled", False)
        if ldapcon is None:
            ldapcon = ldap.initialize(get("identity.soldapprovider.uri"))
        log.debug("Refreshing LDAP group %s" % self.group_name)
        existing = set(self.users)
        refreshed = set(self._ldap_members(ldapcon))
        added_members = refreshed.difference(existing)
        removed_members = existing.difference(refreshed)
        for user in removed_members:
            log.debug("Removing %r from %r", user, self)
            self.remove_member(user, service="LDAP")
        for user in added_members:
            log.debug("Adding %r to %r", user, self)
            self.add_member(user, service="LDAP")

    def _ldap_members(self, ldapcon):
        # Supports only RFC2307 style, with group members listed by username in
        # the memberUid attribute.
        filter = ldap.filter.filter_format("(&(cn=%s)(objectClass=posixGroup))", [self.group_name])
        result = ldapcon.search_st(
            get("identity.soldapprovider.basedn", ""),
            ldap.SCOPE_SUBTREE,
            filter,
            timeout=get("identity.soldapprovider.timeout", 20),
        )
        if not result:
            log.warning("LDAP group %s not found in LDAP directory", self.group_name)
            return []
        _dn, attrs = result[0]  # should never be more than one result
        users = []
        for username in attrs.get("memberUid", []):
            log.debug("LDAP group %s has member %s", self.group_name, username)
            user = User.by_user_name(username.decode("utf8"))
            if user is not None:
                users.append(user)
        return users

    @validates("group_name", "display_name")
    def validate_name(self, key, name):
        text = "name" if key == "group_name" else "display name"
        if not name:
            raise ValueError("Group %s cannot be empty" % text)
        if name != name.strip():
            raise ValueError("Group %s must not contain leading or trailing whitespace" % text)
        if len(name) > 255:
            raise ValueError("Group %s must be not more than 255 characters long" % text)
        if "/" in name and key == "group_name":
            raise ValueError("Group name cannot contain '/'")
        return name

    @hybrid_method
    def has_member(self, user):
        return (
            self.membership_type != GroupMembershipType.inverted
            and any(user.id == assoc.user.id for assoc in self.user_group_assocs)
        ) or (
            self.membership_type == GroupMembershipType.inverted
            and not any(user.id == assoc.user.id for assoc in self.excluded_user_group_assocs)
        )

    @has_member.inplace.expression
    @classmethod
    def _has_member_expression(cls, user):
        return or_(
            and_(
                cls.membership_type != GroupMembershipType.inverted,
                cls.user_group_assocs.any(UserGroup.user == user),
            ),
            and_(
                cls.membership_type == GroupMembershipType.inverted,
                not_(cls.excluded_user_group_assocs.any(ExcludedUserGroup.user == user)),
            ),
        )

    @hybrid_property
    def dyn_users(self):
        object_session = session.object_session(self)
        assert object_session is not None
        return object_session.query(User).filter(User.in_group(self))

    @dyn_users.expression
    def dyn_users(cls):
        # To satisfy the groups grid which supports filtering by group members, we
        # need to create a customized any() method to handle the dynamic relationship
        # with UserGroup and ExcludedUserGroup tables.
        class GroupDynamicUsers:
            def any(self, clause):
                return or_(
                    and_(
                        Group.membership_type != GroupMembershipType.inverted,
                        select(UserGroup.user_id)
                        .join(UserGroup.user)
                        .where(UserGroup.group_id == Group.group_id, clause)
                        .exists(),
                    ),
                    and_(
                        Group.membership_type == GroupMembershipType.inverted,
                        not_(
                            select(ExcludedUserGroup.user_id)
                            .join(ExcludedUserGroup.user)
                            .where(ExcludedUserGroup.group_id == Group.group_id, clause)
                            .exists()
                        ),
                    ),
                )

        return GroupDynamicUsers()

    @property
    def users(self):
        return self.dyn_users.all()


class UserGroup(DeclarativeMappedObject):
    __tablename__ = "user_group"
    __table_args__ = {"mysql_engine": "InnoDB"}
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("tg_user.user_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    user = relationship(User, back_populates="group_user_assocs")
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("tg_group.group_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    group = relationship(Group, back_populates="user_group_assocs", lazy="joined", innerjoin=True)
    is_owner: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ExcludedUserGroup(DeclarativeMappedObject):
    __tablename__ = "excluded_user_group"
    __table_args__ = {"mysql_engine": "InnoDB"}
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("tg_user.user_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    user = relationship(User, back_populates="excluded_group_user_assocs")
    group_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("tg_group.group_id", onupdate="CASCADE", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )
    group = relationship(Group, back_populates="excluded_user_group_assocs")


class Permission(DeclarativeMappedObject):
    """
    A relationship that determines what each Group can do
    """

    __tablename__ = "permission"
    __table_args__ = {"mysql_engine": "InnoDB"}
    permission_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    permission_name: Mapped[str | None] = mapped_column(Unicode(16), unique=True)
    description: Mapped[str | None] = mapped_column(Unicode(255))
    groups = relationship(Group, back_populates="permissions", secondary=group_permission_table)

    @classmethod
    def by_id(cls, id):
        return cls.query.filter_by(permission_id=id).one()

    @classmethod
    def by_name(cls, permission_name, anywhere=False):
        if anywhere:
            return cls.query.filter(cls.permission_name.like("%%%s%%" % permission_name)).all()
        return cls.query.filter(cls.permission_name == permission_name).one()

    def __init__(self, permission_name):
        super().__init__()
        self.permission_name = permission_name

    def __str__(self):
        return self.permission_name


class SSHPubKey(DeclarativeMappedObject):
    MAX_LENGTH = 255

    __tablename__ = "sshpubkey"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, autoincrement=True, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("tg_user.user_id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    user = relationship(User, back_populates="sshpubkeys")
    keytype: Mapped[str] = mapped_column(Unicode(MAX_LENGTH), nullable=False)
    pubkey: Mapped[str] = mapped_column(UnicodeText, nullable=False)
    ident: Mapped[str] = mapped_column(Unicode(MAX_LENGTH), nullable=False)

    def __init__(self, keytype, pubkey, ident):
        super().__init__()
        self.keytype = keytype
        self.pubkey = pubkey
        self.ident = ident

    def __repr__(self):
        return "%s %s %s" % (self.keytype, self.pubkey, self.ident)

    def __json__(self):
        return {
            "id": self.id,
            "keytype": self.keytype,
            "pubkey": self.pubkey,
            "ident": self.ident,
        }
