# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
from urllib.parse import unquote

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.model import Activity, Group, GroupMembershipType, SystemPermission, User
from bkr.server.model.activity import VALUE_LENGTH


class GroupHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the group editing page.
    """

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.group = data_setup.create_group(owner=self.user)
            self.inverted_group = data_setup.create_group(
                owner=self.user, membership_type=GroupMembershipType.inverted
            )

    def test_get_group(self):
        response = requests.get(
            get_server_base() + "groups/%s" % self.group.group_name,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.group.id)
        self.assertEqual(json["group_name"], self.group.group_name)
        self.assertEqual(json["display_name"], self.group.display_name)

    def get_group_json(self, group, session=requests):
        response = session.get(
            get_server_base() + "groups/%s" % group.group_name,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response.json()

    def test_get_group_returns_all_fields(self):
        user = {
            "user_name": self.user.user_name,
            "display_name": self.user.display_name,
            "email_address": self.user.email_address,
            "disabled": False,
            "removed": None,
        }
        expected = {
            "id": self.group.id,
            "group_name": self.group.group_name,
            "display_name": self.group.display_name,
            "description": self.group.description,
            "membership_type": "normal",
            "ldap": False,
            "created": str(self.group.created),
            "owners": [user],
            "members": [user],
            "excluded_users": [],
            "permissions": [],
            "can_edit": False,
            "can_edit_ldap": False,
            "can_modify_membership": False,
            "can_modify_ownership": False,
            "can_add_permission": False,
            "can_view_rootpassword": False,
            "can_delete": False,
        }
        self.assertEqual(self.get_group_json(self.group), expected)

        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        expected.update(
            root_password=self.group.root_password,
            can_edit=True,
            can_modify_membership=True,
            can_modify_ownership=True,
            can_view_rootpassword=True,
            can_delete=True,
        )
        self.assertEqual(self.get_group_json(self.group, s), expected)

    def test_get_inverted_group_returns_excluded_users(self):
        with session.begin():
            user = data_setup.create_user()
            self.inverted_group.exclude_user(user)
        json = self.get_group_json(self.inverted_group)
        self.assertEqual(json["membership_type"], "inverted")
        self.assertEqual(json["members"], [])
        self.assertEqual([entry["user_name"] for entry in json["excluded_users"]], [user.user_name])

    def test_removed_time_of_members_has_a_timezone(self):
        with session.begin():
            user = data_setup.create_user()
            user.removed = datetime.datetime(2026, 1, 31, 12, 30, 5)
            self.group.add_member(user)
        json = self.get_group_json(self.group)
        self.assertIn("2026-01-31T12:30:05Z", [entry["removed"] for entry in json["members"]])

    def get_groups(self, **params):
        return requests.get(
            get_server_base() + "groups/", params=params, headers={"Accept": "application/json"}
        )

    def test_lists_groups_by_member_and_owner(self):
        for field in ["member", "owner"]:
            response = self.get_groups(
                q="%s.user_name:%s" % (field, self.user.user_name), sort_by="id", page_size=500
            )
            response.raise_for_status()
            names = [entry["group_name"] for entry in response.json()["entries"]]
            self.assertIn(self.group.group_name, names)

    def test_list_always_returns_page_and_page_size(self):
        response = self.get_groups(q="group_name:%s" % self.group.group_name)
        response.raise_for_status()
        json = response.json()
        self.assertEqual((json["count"], json["page"], json["page_size"]), (1, 1, 500))

    def test_rejects_invalid_list_parameters(self):
        for params in [{"sort_by": "color"}, {"order": "up"}, {"page": 0}, {"sortby": "id"}]:
            response = self.get_groups(**params)
            self.assertEqual(400, response.status_code, params)
            self.assertIn(next(iter(params)), response.text)

    def test_rejects_invalid_bodies(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        group_url = get_server_base() + "groups/%s" % self.group.group_name
        for send, url, data, field in [
            (post_json, get_server_base() + "groups/", {"display_name": "x"}, "group_name"),
            (post_json, get_server_base() + "groups/", {"group_name": "x"}, "display_name"),
            (patch_json, group_url, {"color": "red"}, "color"),
            (patch_json, group_url, {"membership_type": "secret"}, "membership_type"),
            (patch_json, group_url, {"display_name": 5}, "display_name"),
            (post_json, group_url + "/members/", {"is_owner": True}, "user_name"),
            (post_json, group_url + "/owners/", {"user": "x"}, "user_name"),
            (post_json, group_url + "/excluded-users/", {"user": "x"}, "user_name"),
        ]:
            response = send(url, session=s, data=data)
            self.assertEqual(400, response.status_code, data)
            self.assertIn(field, [error["field"] for error in response.json()["errors"]])

    def test_delete_without_name_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        for path, field in [
            ("members", "user_name"),
            ("owners", "user_name"),
            ("excluded-users", "user_name"),
            ("permissions", "permission_name"),
        ]:
            response = s.delete(get_server_base() + "groups/%s/%s/" % (self.group.group_name, path))
            self.assertEqual(400, response.status_code, path)
            self.assertEqual([field], [error["field"] for error in response.json()["errors"]])

    def test_create_new_group(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "FBZ",
                "display_name": "Group FBZ",
                "description": "Group FBZ description",
                "root_password": "blapppy7",
            },
        )
        response.raise_for_status()
        with session.begin():
            group = Group.by_name("FBZ")
            self.assertEqual(group.display_name, "Group FBZ")
            self.assertEqual(group.description, "Group FBZ description")
            self.assertTrue(group.has_owner(self.user))
            self.assertEqual(group.activity[-1].action, "Added")
            self.assertEqual(group.activity[-1].field_name, "Owner")
            self.assertEqual(group.activity[-1].new_value, self.user.user_name)
            self.assertEqual(group.activity[-1].service, "HTTP")
            self.assertEqual(group.activity[-2].action, "Added")
            self.assertEqual(group.activity[-2].field_name, "User")
            self.assertEqual(group.activity[-2].new_value, self.user.user_name)
            self.assertEqual(group.activity[-2].service, "HTTP")
            self.assertEqual(group.activity[-3].action, "Created")
            self.assertEqual(group.activity[-3].service, "HTTP")
            self.assertEqual("blapppy7", group.root_password)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1469345
    def test_create_group_invalid_group_name_throws_error(self):
        s = requests.Session()
        requests_login(s, user=self.user, password="password")

        # group name exceeds valid length
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "grouplongname" * 20,
                "display_name": "groupdisplayname",
                "description": "grouplongname description",
                "root_password": "blapppy7",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Group name must be not more than 255 characters long", response.text)

        # group name contains leading spaces
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "  containsspace",
                "display_name": "groupdisplayname",
                "description": "grouplongname description",
                "root_password": "blapppy7",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Group name must not contain leading or trailing whitespace", response.text)

        # group name contains forward slash
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "group/name",
                "display_name": "groupdisplayname",
                "description": "grouplongname description",
                "root_password": "blapppy7",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Group name cannot contain '/'", response.text)

    def test_create_ldap_group_with_old_format(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "my_ldap_group",
                "display_name": "My LDAP group",
                "ldap": True,
            },
        )
        response.raise_for_status()
        with session.begin():
            group = Group.by_name("my_ldap_group")
            self.assertEqual(group.membership_type, GroupMembershipType.ldap)
            self.assertEqual(group.users, [User.by_user_name("my_ldap_user")])
            # The LDAP group should have no owner.
            self.assertEqual(len(group.owners()), 0)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_create_ldap_group_with_new_format(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "another_my_ldap_group",
                "display_name": "Another My LDAP group",
                "membership_type": "ldap",
            },
        )
        response.raise_for_status()
        with session.begin():
            group = Group.by_name("another_my_ldap_group")
            self.assertEqual(group.membership_type, GroupMembershipType.ldap)
            self.assertEqual(group.users, [User.by_user_name("another_my_ldap_user")])
            # The LDAP group should have no owner.
            self.assertEqual(len(group.owners()), 0)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_create_inverted_group(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "groups/",
            session=s,
            data={
                "group_name": "my_inverse_group",
                "display_name": "My INVERSE group",
                "membership_type": "inverted",
            },
        )
        response.raise_for_status()
        with session.begin():
            group = Group.by_name("my_inverse_group")
            self.assertEqual(group.membership_type, GroupMembershipType.inverted)

    def test_update_group(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={
                "group_name": "newname",
                "display_name": "newdisplayname",
                "root_password": "$1$NaCl$O34mAzBXtER6obhoIodu8.",
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.group.group_name, "newname")
            self.assertEqual(self.group.display_name, "newdisplayname")
            self.assertEqual(self.group.root_password, "$1$NaCl$O34mAzBXtER6obhoIodu8.")

    def patch_group(self, group, data, user=None):
        s = requests.Session()
        requests_login(s, user=(user or self.user).user_name, password="password")
        return patch_json(get_server_base() + "groups/%s" % group.group_name, session=s, data=data)

    def test_weak_root_password_is_rejected(self):
        response = self.patch_group(self.group, {"root_password": "s3cr3t"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("The group root password is shorter than 8 characters", response.text)
        response = self.patch_group(self.group, {"root_password": "s3cr3tive"})
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "The group root password is easy to guess",
            response.text,
        )

    def test_set_plaintext_root_password(self):
        # no change should be recorded if the same password is supplied again
        for _ in range(2):
            response = self.patch_group(self.group, {"root_password": "gyfrinachol"})
            response.raise_for_status()
            with session.begin():
                session.refresh(self.group)
                self.assertEqual(self.group.root_password, "gyfrinachol")
                activities = [a for a in self.group.activity if a.field_name == "Root Password"]
                self.assertEqual(len(activities), 1)
                self.assertEqual(activities[0].action, "Changed")
                self.assertEqual(activities[0].old_value, "*****")
                self.assertEqual(activities[0].new_value, "*****")
                self.assertEqual(activities[0].service, "HTTP")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1020091
    def test_root_password_visibility(self):
        with session.begin():
            self.group.root_password = "gyfrinachol"
            member = data_setup.create_user(password="password")
            self.group.add_member(member)
            other_user = data_setup.create_user(password="password")
        for user, visible in [(member, True), (other_user, False)]:
            s = requests.Session()
            requests_login(s, user=user.user_name, password="password")
            response = s.get(
                get_server_base() + "groups/%s" % self.group.group_name,
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            self.assertEqual("gyfrinachol" in response.text, visible)

    def test_cannot_edit_unowned_group(self):
        with session.begin():
            member = data_setup.create_user(password="password")
            self.group.add_member(member)
        response = self.patch_group(self.group, {"display_name": "nope"}, user=member)
        self.assertEqual(response.status_code, 403)

    # https://bugzilla.redhat.com/show_bug.cgi?id=967799
    def test_edit_group_name_duplicate(self):
        response = self.patch_group(self.group, {"group_name": self.inverted_group.group_name})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(
            response.json()["detail"], "Group %s already exists" % self.inverted_group.group_name
        )

    def test_cannot_rename_protected_group(self):
        with session.begin():
            admin_user = data_setup.create_admin(password="password")
            admin_group = Group.by_name("admin")
        response = self.patch_group(admin_group, {"group_name": "FBZ-2-new"}, user=admin_user)
        self.assertEqual(response.status_code, 400)
        self.assertIn("Cannot rename protected group", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=960359
    def test_update_group_description(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"description": "newdescription"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.group.description, "newdescription")
            self.assertEqual(self.group.activity[-1].action, "Changed")
            self.assertEqual(self.group.activity[-1].field_name, "Description")
            self.assertEqual(self.group.activity[-1].new_value, "newdescription")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_update_a_group_to_LDAP_group_with_old_format(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name, session=s, data={"ldap": True}
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.group.membership_type, GroupMembershipType.ldap)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_update_a_group_to_LDAP_group_with_new_format(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"membership_type": "ldap"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.group.membership_type, GroupMembershipType.ldap)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_can_update_a_group_to_inverted_group(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"membership_type": "inverted"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.group.membership_type, GroupMembershipType.inverted)

    def test_cannot_update_admin_group_to_inverted_group(self):
        with session.begin():
            admin_user = data_setup.create_admin(password="password")
            admin_group = Group.by_name("admin")
        response = self.patch_group(admin_group, {"membership_type": "inverted"}, user=admin_user)
        assert response.status_code == 400
        assert (
            response.json()["detail"]
            == "Cannot change membership type of group 'admin' to inverted"
        )
        with session.begin():
            session.expire_all()
            assert admin_group.membership_type == GroupMembershipType.normal
            assert admin_user.is_admin()

    def test_cannot_update_group_with_empty_name_or_display_name(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"group_name": ""},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Group name cannot be empty", response.json()["detail"])
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"display_name": ""},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Group display name cannot be empty", response.json()["detail"])

    def test_cannot_update_group_with_leading_space_or_trailing_space(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"group_name": " new name "},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            "Group name must not contain leading or trailing whitespace", response.json()["detail"]
        )

        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"display_name": " new display name "},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual(
            "Group display name must not contain leading or trailing whitespace",
            response.json()["detail"],
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1263921
    def test_cannot_update_group_name_with_forward_slash(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = patch_json(
            get_server_base() + "groups/%s" % self.group.group_name,
            session=s,
            data={"group_name": "notanother/"},
        )
        self.assertEqual(400, response.status_code)
        self.assertEqual("Group name cannot contain '/'", response.json()["detail"])

    def test_unauthenticated_user_cannot_add_permission(self):
        with session.begin():
            permission = data_setup.create_permission()
        s = requests.Session()
        response = post_json(
            get_server_base() + "groups/%s/permissions/" % self.group.group_name,
            session=s,
            data={"permission_name": permission.permission_name},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Authenticated user required")

    def test_non_admin_cannot_add_permission(self):
        with session.begin():
            permission = data_setup.create_permission()
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/permissions/" % self.group.group_name,
            session=s,
            data={"permission_name": permission.permission_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("You are not a member of the admin group", response.text)

    def test_admin_can_add_permssion(self):
        with session.begin():
            permission = data_setup.create_permission()
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        response = post_json(
            get_server_base() + "groups/%s/permissions/" % self.group.group_name,
            session=s,
            data={"permission_name": permission.permission_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertCountEqual(self.group.permissions, [permission])
            self.assertEqual(self.group.activity[-1].field_name, "Permission")
            self.assertEqual(self.group.activity[-1].action, "Added")
            self.assertEqual(self.group.activity[-1].new_value, str(permission)[:VALUE_LENGTH])

    def test_adding_permission_to_nonexistent_group_raises_an_error(self):
        with session.begin():
            permission = data_setup.create_permission()
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        response = post_json(
            get_server_base() + "groups/nosuchgroup/permissions/",
            session=s,
            data={"permission_name": permission.permission_name},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Group nosuchgroup does not exist")

    def test_adding_nonexistent_permission_raises_an_error(self):
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        response = post_json(
            get_server_base() + "groups/%s/permissions/" % self.group.group_name,
            session=s,
            data={"permission_name": "nosuchpermission"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Permission 'nosuchpermission' does not exist")

    def test_unauthenticated_user_cannot_remove_permission(self):
        with session.begin():
            permission = data_setup.create_permission()
            self.group.permissions.append(permission)
        s = requests.Session()
        response = s.delete(
            get_server_base()
            + "groups/%s/permissions?permission_name=%s"
            % (self.group.group_name, permission.permission_name)
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Authenticated user required")

    def test_can_remove_permission(self):
        with session.begin():
            permission = data_setup.create_permission()
            self.group.permissions.append(permission)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(
            get_server_base()
            + "groups/%s/permissions?permission_name=%s"
            % (self.group.group_name, permission.permission_name)
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertNotIn(permission, self.group.permissions)
            session.refresh(permission)
            self.assertEqual(self.group.activity[-1].field_name, "Permission")
            self.assertEqual(self.group.activity[-1].action, "Removed")
            self.assertEqual(self.group.activity[-1].old_value, str(permission)[:VALUE_LENGTH])

    def test_non_group_owner_cannot_modify_membership(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/members/" % self.group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit membership", response.text)

    def test_cannot_add_member_to_ldap_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            ldap_group = data_setup.create_group(membership_type=GroupMembershipType.ldap)
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        response = post_json(
            get_server_base() + "groups/%s/members/" % ldap_group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit membership of group %s" % ldap_group.group_name, response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497881
    def test_cannot_add_deleted_account_as_member(self):
        with session.begin():
            deleted_user = data_setup.create_user()
            deleted_user.removed = utcnow()
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "groups/%s/members/" % self.group.group_name,
            session=s,
            data={"user_name": deleted_user.user_name},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "Cannot add deleted user %s to group" % deleted_user.user_name,
        )

    def test_can_add_member(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/members/" % self.group.group_name,
            session=s,
            data={"user_name": user.user_name, "is_owner": True},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIn(user, self.group.users)
            self.assertTrue(self.group.has_owner(user))
            self.assertEqual(self.group.activity[-1].user, self.user)
            self.assertEqual(self.group.activity[-1].field_name, "Owner")
            self.assertEqual(self.group.activity[-1].action, "Added")
            self.assertEqual(self.group.activity[-1].new_value, str(user))
            self.assertEqual(self.group.activity[-2].user, self.user)
            self.assertEqual(self.group.activity[-2].field_name, "User")
            self.assertEqual(self.group.activity[-2].action, "Added")
            self.assertEqual(self.group.activity[-2].new_value, str(user))

    def test_can_remove_member(self):
        with session.begin():
            user = data_setup.create_user()
            self.group.add_member(user)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(
            get_server_base()
            + "groups/%s/members/?user_name=%s" % (self.group.group_name, user.user_name)
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertNotIn(user, self.group.users)
            self.assertEqual(self.group.activity[-1].user, self.user)
            self.assertEqual(self.group.activity[-1].field_name, "User")
            self.assertEqual(self.group.activity[-1].action, "Removed")
            self.assertEqual(self.group.activity[-1].old_value, str(user))

    def test_cannot_modify_ownership_on_unowned_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/owners/" % self.group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit ownership", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_cannot_modify_ownership_of_a_LDAP_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            ldap_group = data_setup.create_group(membership_type=GroupMembershipType.ldap)
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        response = post_json(
            get_server_base() + "groups/%s/owners/" % ldap_group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot edit ownership", response.text)

    def test_can_grant_ownership_to_group_member(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.group.add_member(user)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/owners/" % self.group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(self.group.has_owner(user))
            self.assertEqual(self.group.activity[-1].user, self.user)
            self.assertEqual(self.group.activity[-1].field_name, "Owner")
            self.assertEqual(self.group.activity[-1].action, "Added")
            self.assertEqual(self.group.activity[-1].new_value, str(user))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1308625
    def test_can_grant_ownership_to_additional_users_on_inverted_groups(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(
                owner=user, membership_type=GroupMembershipType.inverted
            )
            user2 = data_setup.create_user()
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        # add user2 to the group owners list
        response = post_json(
            get_server_base() + "groups/%s/owners/" % group.group_name,
            session=s,
            data={"user_name": user2.user_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(group.has_owner(user2))

    def test_can_grant_ownership_to_non_group_member(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/owners/" % self.group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIn(user, self.group.users)
            self.assertTrue(self.group.has_owner(user))
            self.assertEqual(self.group.activity[-1].user, self.user)
            self.assertEqual(self.group.activity[-1].field_name, "Owner")
            self.assertEqual(self.group.activity[-1].action, "Added")
            self.assertEqual(self.group.activity[-1].new_value, str(user))
            self.assertEqual(self.group.activity[-2].user, self.user)
            self.assertEqual(self.group.activity[-2].field_name, "User")
            self.assertEqual(self.group.activity[-2].action, "Added")
            self.assertEqual(self.group.activity[-2].new_value, str(user))

    def test_can_revoke_ownership(self):
        with session.begin():
            user = data_setup.create_user()
            self.group.add_member(user, is_owner=True)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(
            get_server_base()
            + "groups/%s/owners/?user_name=%s" % (self.group.group_name, user.user_name)
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertFalse(self.group.has_owner(user))
            self.assertIn(user, self.group.users)
            self.assertEqual(self.group.activity[-1].user, self.user)
            self.assertEqual(self.group.activity[-1].field_name, "Owner")
            self.assertEqual(self.group.activity[-1].action, "Removed")
            self.assertEqual(self.group.activity[-1].old_value, str(user))

    def test_cannot_remove_the_only_owner(self):
        """
        User without admin permission cannot remove the only owner of a group.
        """
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(owner=user)
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = s.delete(
            get_server_base()
            + "groups/%s/owners/?user_name=%s" % (group.group_name, user.user_name)
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot remove the only owner", response.text)

    def test_can_remove_the_only_owner_by_admin(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group = data_setup.create_group(owner=user)
        s = requests.Session()
        requests_login(s, user=data_setup.ADMIN_USER, password=data_setup.ADMIN_PASSWORD)
        s.delete(
            get_server_base()
            + "groups/%s/owners/?user_name=%s" % (group.group_name, user.user_name)
        )
        with session.begin():
            session.refresh(group)
            self.assertFalse(group.has_owner(user))
            self.assertEqual(group.owners(), [])

    def test_delete_group(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(get_server_base() + "groups/%s" % self.group.group_name)
        response.raise_for_status()
        with session.begin():
            self.assertEqual(0, Group.query.filter_by(group_id=self.group.group_id).count())
            self.assertEqual(
                1,
                Activity.query.filter(Activity.field_name == "Group")
                .filter(Activity.action == "Removed")
                .filter(Activity.old_value == self.group.display_name)
                .count(),
                "Expected to find activity record for group removal",
            )

    def test_regular_member_cannot_delete_group(self):
        with session.begin():
            member = data_setup.create_user(password="unprivileged")
            self.group.add_member(member)
        s = requests.Session()
        requests_login(s, user=member.user_name, password="unprivileged")
        response = s.delete(get_server_base() + "groups/%s" % self.group.group_name)
        self.assertEqual(response.status_code, 403)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1102617
    def test_cannot_delete_protected_group(self):
        # 'admin' group is created by beaker-init, it always exists
        s = requests.Session()
        requests_login(s)
        response = s.delete(get_server_base() + "groups/admin")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Group 'admin' is predefined and cannot be deleted"
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=968843
    def test_cannot_delete_group_which_has_submitted_jobs(self):
        with session.begin():
            data_setup.create_job(owner=self.user, group=self.group)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(get_server_base() + "groups/%s" % self.group.group_name)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Cannot delete a group which has associated jobs"
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1085703
    # https://bugzilla.redhat.com/show_bug.cgi?id=1132730
    def test_deleting_group_with_access_policy_references(self):
        """
        When deleting a group which is granted permissions in a system access
        policy, the access policy rules should be removed.
        """
        with session.begin():
            group = data_setup.create_group(group_name="LNP")
            system = data_setup.create_system(shared=False)
            system.custom_access_policy.add_rule(
                group=group, permission=SystemPermission.edit_system
            )
            # There will be two rules, one is the default "everyone view".
            self.assertEqual(len(system.custom_access_policy.rules), 2)
        s = requests.Session()
        requests_login(s)
        response = s.delete(get_server_base() + "groups/%s" % group.group_name)
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(system.custom_access_policy.rules), 1)
            self.assertEqual(system.activity[0].field_name, "Access Policy Rule")
            self.assertEqual(system.activity[0].action, "Removed")
            self.assertEqual(system.activity[0].old_value, "Group:LNP:edit_system")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1199368
    def test_deleting_group_with_pool(self):
        """
        When deleting a group which owns a system pool, the pool should
        become owned by the user doing the deletion.
        """
        with session.begin():
            user = data_setup.create_user(password="testing")
            group = data_setup.create_group(owner=user)
            pool = data_setup.create_system_pool(owning_group=group)
        s = requests.Session()
        requests_login(s)
        response = s.delete(get_server_base() + "groups/%s" % group.group_name)
        response.raise_for_status()
        with session.begin():
            session.refresh(pool)
            self.assertIsNone(pool.owning_group)
            self.assertEqual(pool.owning_user.user_name, data_setup.ADMIN_USER)
            self.assertEqual(pool.activity[-1].action, "Changed")
            self.assertEqual(pool.activity[-1].field_name, "Owner")
            self.assertEqual(pool.activity[-1].old_value, group.group_name)
            self.assertEqual(pool.activity[-1].new_value, data_setup.ADMIN_USER)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_cannnot_exclude_user_from_a_normal_group(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/excluded-users/" % self.group.group_name,
            session=s,
            data={"user_name": self.user.user_name},
        )
        self.assertEqual(response.status_code, 404)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_cannnot_exclude_user_who_is_the_only_owner(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/excluded-users/" % self.inverted_group.group_name,
            session=s,
            data={"user_name": self.user.user_name},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot exclude user %s" % self.user, response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_can_exclude_user(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.assertIn(user, self.inverted_group.users)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = post_json(
            get_server_base() + "groups/%s/excluded-users/" % self.inverted_group.group_name,
            session=s,
            data={"user_name": user.user_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertNotIn(user, self.inverted_group.users)
            self.assertEqual(self.inverted_group.activity[-1].user, self.user)
            self.assertEqual(self.inverted_group.activity[-1].field_name, "User")
            self.assertEqual(self.inverted_group.activity[-1].action, "Excluded")
            self.assertEqual(self.inverted_group.activity[-1].new_value, str(user))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1220610
    def test_can_readd_user(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.inverted_group.exclude_user(user)
            url = "groups/%s/excluded-users/?user_name=%s" % (
                self.inverted_group.group_name,
                user.user_name,
            )
        with session.begin():
            session.expire_all()
            self.assertNotIn(user, self.inverted_group.users)
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        response = s.delete(get_server_base() + url)
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIn(user, self.inverted_group.users)
            self.assertEqual(self.inverted_group.activity[-1].user, self.user)
            self.assertEqual(self.inverted_group.activity[-1].field_name, "User")
            self.assertEqual(self.inverted_group.activity[-1].action, "Re-added")
            self.assertEqual(self.inverted_group.activity[-1].old_value, str(user))


# There are no callers of the group XMLRPC methods left in Beaker itself, but
# we still support the XMLRPC methods for older client versions and other
# people's scripts, etc.


class GroupRedirectHTTPTest(DatabaseTestCase):
    """
    Old group URLs which redirect to the current ones.
    """

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
            self.group = data_setup.create_group(owner=self.user)

    def check_redirect(self, path, expected, **kwargs):
        response = kwargs.pop("session", requests).get(
            get_server_base() + path, allow_redirects=False, **kwargs
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(unquote(response.headers["Location"]), get_server_base() + expected)

    def test_groups_mine_redirects_to_search(self):
        s = requests.Session()
        requests_login(s, user=self.user.user_name, password="password")
        self.check_redirect(
            "groups/mine", "groups/?q=member.user_name:%s" % self.user.user_name, session=s
        )

    def test_visit_edit_page_with_group_id_or_name(self):
        expected = "groups/%s" % self.group.group_name
        self.check_redirect("groups/edit", expected, params={"group_id": self.group.group_id})
        self.check_redirect("groups/edit", expected, params={"group_name": self.group.group_name})
