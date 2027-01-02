# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime
from unittest import SkipTest

import requests
from passlib.handlers.sha2_crypt import sha512_crypt

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import (
    patch_json,
    post_json,
    put_json,
)
from bkr.server import config
from bkr.server.model import SSHPubKey, SystemPermission, SystemStatus, TaskStatus, User, session


class UserHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for users.
    """

    def test_get_user(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = s.get(
            get_server_base() + "users/%s" % user.user_name, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["user_name"], user.user_name)

    def test_get_user_of_somebody_else_hides_private_fields(self):
        with session.begin():
            user = data_setup.create_user(display_name="Bilbo Baggins")
            data_setup.create_user(user_name="nosyneighbour", password="password")
        s = requests.Session()
        requests_login(s, user="nosyneighbour", password="password")
        response = s.get(
            get_server_base() + "users/%s" % user.user_name, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(
            response.json(),
            {
                "id": user.user_id,
                "user_name": user.user_name,
                "display_name": "Bilbo Baggins",
                "email_address": user.email_address,
                "disabled": False,
                "removed": None,
                "can_edit": False,
                "can_change_password": False,
                "can_edit_keystone_trust": False,
                "job_count": 0,
                "reservation_count": 0,
                "loan_count": 0,
                "owned_system_count": 0,
                "owned_pool_count": 0,
                "group_membership_count": 0,
            },
        )

    def test_get_own_user_has_private_fields(self):
        with session.begin():
            delegate = data_setup.create_user()
            user = data_setup.create_user(password="password")
            user.submission_delegates[:] = [delegate]
            user.sshpubkeys.append(SSHPubKey("ssh-rsa", "abc", "me@example.com"))
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = s.get(get_server_base() + "users/+self", headers={"Accept": "application/json"})
        response.raise_for_status()
        body = response.json()
        self.assertEqual(
            body["ssh_public_keys"],
            [
                {
                    "id": user.sshpubkeys[0].id,
                    "keytype": "ssh-rsa",
                    "pubkey": "abc",
                    "ident": "me@example.com",
                }
            ],
        )
        self.assertEqual(
            [entry["user_name"] for entry in body["submission_delegates"]], [delegate.user_name]
        )
        self.assertIsNone(body["root_password"])
        self.assertIsNone(body["root_password_changed"])
        self.assertIsNone(body["root_password_expiry"])
        self.assertIsNone(body["openstack_trust_id"])
        self.assertIs(body["notify_job_completion"], True)

    def test_anonymous_cannot_get_users(self):
        for path in ("users/", "users/admin", "users/+self"):
            response = requests.get(
                get_server_base() + path, headers={"Accept": "application/json"}
            )
            self.assertEqual(response.status_code, 401, path)

    def test_list_users(self):
        with session.begin():
            prefix = data_setup.unique_name("listeduser%s")
            for suffix in ("b", "a", "c"):
                data_setup.create_user(user_name=prefix + suffix)
            User.by_user_name(prefix + "c").disabled = True
        s = requests.Session()
        requests_login(s)

        def list_names(**params):
            response = s.get(
                get_server_base() + "users/",
                params=params,
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            return [entry["user_name"] for entry in response.json()["entries"]]

        names = [prefix + suffix for suffix in "abc"]
        q = "user_name:%s*" % prefix
        self.assertEqual(list_names(q=q), names)
        self.assertEqual(list_names(q=q, sort_by="user_name", order="desc"), names[::-1])
        self.assertEqual(list_names(q=q, page_size=1, page=2), names[1:2])
        self.assertEqual(list_names(q=q + " disabled:true"), names[2:])

    def test_invalid_requests_are_rejected(self):
        s = requests.Session()
        requests_login(s)
        users_url = get_server_base() + "users/"
        user_url = users_url + data_setup.ADMIN_USER
        for response, field in (
            (post_json(users_url, session=s, data={"user_name": "x"}), "display_name"),
            (patch_json(user_url, session=s, data={"nickname": "x"}), "nickname"),
            (patch_json(user_url, session=s, data={"disabled": "yes"}), "disabled"),
            (patch_json(user_url, session=s, data={"removed": "tomorrow"}), "removed"),
            (s.delete(user_url + "/submission-delegates/"), "user_name"),
            (
                s.get(
                    users_url,
                    params={"sort_by": "password"},
                    headers={"Accept": "application/json"},
                ),
                "sort_by",
            ),
        ):
            self.assertEqual(response.status_code, 400, response.text)
            self.assertIn(field, response.json()["errors"][0]["field"])

    def test_times_have_a_timezone(self):
        with session.begin():
            user = data_setup.create_user()
            user.root_password = "D6BeK7Cq9a4M"
            user.rootpw_changed = user.removed = datetime.datetime(2026, 1, 31, 12, 30, 5)
        s = requests.Session()
        requests_login(s)
        response = s.get(
            get_server_base() + "users/%s" % user.user_name, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["removed"], "2026-01-31T12:30:05Z")
        self.assertEqual(response.json()["root_password_changed"], "2026-01-31T12:30:05Z")

    def test_regular_user_cannot_change_other_users(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            other_user = data_setup.create_user()
            other_user.sshpubkeys.append(SSHPubKey("ssh-rsa", "abc", "me@example.com"))
        key_id = other_user.sshpubkeys[0].id
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        url = get_server_base() + "users/%s" % other_user.user_name
        new_user = {"user_name": "x", "display_name": "x", "email_address": "x@example.com"}
        for response in (
            post_json(get_server_base() + "users/", session=s, data=new_user),
            patch_json(url, session=s, data={"display_name": "x"}),
            patch_json(url, session=s, data={"password": "x"}),
            s.post(url + "/ssh-public-keys/", headers={"Content-Type": "text/plain"}, data="a b c"),
            s.delete(url + "/ssh-public-keys/%s" % key_id),
            post_json(
                url + "/submission-delegates/", session=s, data={"user_name": user.user_name}
            ),
            s.delete(url + "/submission-delegates/", params={"user_name": user.user_name}),
            s.delete(url + "/keystone-trust"),
        ):
            self.assertEqual(response.status_code, 403, response.request.url)

    def test_cannot_remove_own_account(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % data_setup.ADMIN_USER,
            session=s,
            data={"removed": "now"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "You cannot remove yourself")

    def test_cannot_delete_missing_key_or_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            other_user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        url = get_server_base() + "users/%s" % user.user_name
        response = s.delete(url + "/ssh-public-keys/0")
        self.assertEqual(response.status_code, 404)
        response = s.delete(
            url + "/submission-delegates/", params={"user_name": other_user.user_name}
        )
        self.assertEqual(response.status_code, 409)
        response = s.delete(url + "/submission-delegates/", params={"user_name": "nobodyatall"})
        self.assertEqual(response.status_code, 404)

    def test_get_self(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = s.get(get_server_base() + "users/+self", headers={"Accept": "application/json"})
        response.raise_for_status()
        self.assertEqual(response.json()["user_name"], user.user_name)
        self.assertEqual(response.json()["email_address"], user.email_address)
        self.assertNotIn("is_admin", response.json())

    def test_get_self_for_admin(self):
        s = requests.Session()
        requests_login(s)
        response = s.get(get_server_base() + "users/+self", headers={"Accept": "application/json"})
        response.raise_for_status()
        self.assertIs(response.json()["is_admin"], True)

    def test_get_self_for_proxied_user(self):
        with session.begin():
            group = data_setup.create_group(permissions=["proxy_auth"])
            proxying_user = data_setup.create_user(password="password")
            group.add_member(proxying_user)
            proxied_user = data_setup.create_user()
        s = requests.Session()
        response = s.post(
            get_server_base() + "auth/login_password",
            json={
                "username": proxying_user.user_name,
                "password": "password",
                "proxy_user": proxied_user.user_name,
            },
        )
        response.raise_for_status()
        response = s.get(get_server_base() + "users/+self", headers={"Accept": "application/json"})
        response.raise_for_status()
        self.assertEqual(response.json()["user_name"], proxied_user.user_name)
        self.assertEqual(response.json()["email_address"], proxied_user.email_address)
        self.assertEqual(response.json()["proxied_by_user"]["user_name"], proxying_user.user_name)

    def test_create_user(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": "fbaggins",
                "display_name": "Frodo Baggins",
                "email_address": "frodo@theshire.co.nz",
            },
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            user = User.by_user_name("fbaggins")
            self.assertEqual(response.json()["id"], user.user_id)
            self.assertEqual(response.json()["user_name"], "fbaggins")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1337812
    def test_does_not_create_user_with_empty_display_name(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": "fbagginsone",
                "display_name": "",
                "email_address": "rodo@theshire.co.nz",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Display name must not be empty")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1337812
    def test_does_not_create_user_with_empty_email_address(self):
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": "fbagginsone",
                "display_name": "Frodo Baggins pne",
                "email_address": "",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Email address must not be empty", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=997830
    def test_whitespace_only_values_are_not_accepted(self):
        # Whitespace-only values also count as empty, because we strip
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": " \t\v",
                "display_name": "Bilbo Baggins",
                "email_address": "bilbo@theshire.co.nz",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Username must not be empty")
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": "bbaggins",
                "display_name": " \t\v",
                "email_address": "bilbo@theshire.co.nz",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Display name must not be empty")
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={
                "user_name": "bbaggins",
                "display_name": "Bilbo Baggins",
                "email_address": " \t\v",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Email address must not be empty")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1086505
    def test_non_ascii_username_and_display_name(self):
        user_name = "ломоносов"
        display_name = "Михаил Ломоносов"
        email = "lomonosov@example.ru"
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/",
            session=s,
            data={"user_name": user_name, "display_name": display_name, "email_address": email},
        )
        response.raise_for_status()

        # Test that search works as well
        response = s.get(
            get_server_base() + "users/",
            params={"q": "user_name:%s" % user_name},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["entries"][0]["user_name"], user_name)

        # Test that typeahead works as well
        response = s.get(
            get_server_base() + "users/+typeahead",
            params={"q": user_name[:4]},
            headers={"Accept": "application/json"},
        )
        self.assertEqual(response.json()["data"][0]["user_name"], user_name)

    def test_rename_user(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            session=s,
            data={"user_name": "sgamgee"},
        )
        response.raise_for_status()
        self.assertEqual(response.headers["Location"], get_server_base() + "users/sgamgee")
        self.assertEqual(response.json()["user_name"], "sgamgee")
        with session.begin():
            session.expire_all()
            self.assertEqual(user.user_name, "sgamgee")

    def test_renaming_user_to_existing_username_gives_409(self):
        with session.begin():
            user = data_setup.create_user()
            other_user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            session=s,
            data={"user_name": other_user.user_name},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "User %s already exists" % other_user.user_name)

    def test_regular_users_cannot_rename_themselves(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            session=s,
            data={"user_name": "gandalf"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertIn("Cannot rename user", response.text)

    def test_update_display_name(self):
        with session.begin():
            user = data_setup.create_user(display_name="Frodo Baggins")
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"display_name": "Frodo Gamgee"},
            session=s,
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(user.display_name, "Frodo Gamgee")

    def test_update_email_address(self):
        with session.begin():
            user = data_setup.create_user(email_address="frodo@theshire.co.nz")
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"email_address": "frodo@mordor.com"},
            session=s,
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(user.email_address, "frodo@mordor.com")

    def test_invalid_email_address(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)

        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"email_address": "asdf"},
            session=s,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid email address", response.text)

        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"email_address": ""}, session=s
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Email address must not be empty", response.text)

    def test_set_password(self):
        with session.begin():
            user = data_setup.create_user()
            user.password = "frodo"
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"password": "bilbo"}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(user.check_password("bilbo"))

    def test_set_root_password(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"root_password": "D6BeK7Cq9a4M"},
            session=s,
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIsNotNone(user._root_password)

    def test_set_plaintext_and_hashed_root_password(self):
        clear_password = "gyfrinachol"
        hashed_password = sha512_crypt.using(rounds=5000).hash(clear_password)
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        for root_password in (clear_password, hashed_password):
            response = patch_json(
                get_server_base() + "users/%s" % user.user_name,
                data={"root_password": root_password},
                session=s,
            )
            response.raise_for_status()
            with session.begin():
                session.expire_all()
                new_hash = user.root_password
                self.assertNotEqual(new_hash, clear_password)
                self.assertTrue(sha512_crypt.verify(clear_password, new_hash))
        self.assertEqual(new_hash, hashed_password)

    def test_weak_root_password_is_rejected(self):
        with session.begin():
            user = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"root_password": "s3cr3t"},
            session=s,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("The root password is shorter than 8 characters", response.text)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name,
            data={"root_password": "s3cr3tive"},
            session=s,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn(
            "The root password is easy to guess",
            response.text,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1136748
    # https://bugzilla.redhat.com/show_bug.cgi?id=996165
    def test_set_notifications_off(self):
        flags = [
            "notify_job_completion",
            "notify_broken_system",
            "notify_system_loan",
            "notify_group_membership",
            "notify_reservesys",
        ]
        with session.begin():
            user = data_setup.create_user(password="password")
            for flag in flags:
                setattr(user, flag, True)
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        for flag in flags:
            response = patch_json(
                get_server_base() + "users/%s" % user.user_name, data={flag: False}, session=s
            )
            response.raise_for_status()
            with session.begin():
                session.expire_all()
                self.assertFalse(getattr(user, flag), flag)

    def test_clear_root_password(self):
        with session.begin():
            user = data_setup.create_user()
            user.root_password = "D6BeK7Cq9a4M"
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"root_password": ""}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIsNone(user._root_password)

    def test_add_ssh_public_key(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data="ssh-rsa abc dummypassword@example.invalid",
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(user.sshpubkeys), 1)
            self.assertEqual(user.sshpubkeys[0].keytype, "ssh-rsa")
            self.assertEqual(user.sshpubkeys[0].pubkey, "abc")
            self.assertEqual(user.sshpubkeys[0].ident, "dummypassword@example.invalid")

    def test_add_ecdsa_ssh_public_key(self):
        # ecdsa-sha2-nistp521 is longer than the old 16-char keytype column,
        # which made the INSERT fail with an internal server error
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data="ecdsa-sha2-nistp521 AAAAE21zZHNhLXNoYTItbzlzdHAzMjE frodo@theshire.co.nz",
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(user.sshpubkeys), 1)
            self.assertEqual(user.sshpubkeys[0].keytype, "ecdsa-sha2-nistp521")
            self.assertEqual(user.sshpubkeys[0].ident, "frodo@theshire.co.nz")

    def test_add_ssh_public_key_with_long_comment(self):
        # longer than the old 63-char ident column
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        ident = (
            "this is a very long comment which exceeds the old sixty-three character column limit"
        )
        response = s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data="ssh-rsa abc %s" % ident,
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(user.sshpubkeys), 1)
            self.assertEqual(user.sshpubkeys[0].ident, ident)

    def post_ssh_public_key(self, user, key):
        s = requests.Session()
        requests_login(s)
        return s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data=key,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=830475
    def test_ssh_key_trailing_whitespace_is_stripped(self):
        with session.begin():
            user = data_setup.create_user()
        response = self.post_ssh_public_key(user, "ssh-rsa AAAAw00t me@example.com  \n\n")
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(user.sshpubkeys[-1].ident, "me@example.com")

    # https://bugzilla.redhat.com/show_bug.cgi?id=830475
    def test_multiple_ssh_keys_not_accepted(self):
        with session.begin():
            user = data_setup.create_user()
        response = self.post_ssh_public_key(
            user, "ssh-rsa AAAAw00t me@example.com\nssh-rsa AAAAlol another key"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "SSH public keys may not contain newlines")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1175584
    def test_duplicate_ssh_key_not_accepted(self):
        with session.begin():
            user = data_setup.create_user()
            user.sshpubkeys.append(SSHPubKey("ssh-rsa", "uniquekey", "domain@example.com"))
        response = self.post_ssh_public_key(user, "ssh-rsa uniquekey different_domain@xample.com")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Duplicate SSH public key")

    # https://bugzilla.redhat.com/show_bug.cgi?id=830475
    def test_invalid_ssh_key_not_accepted(self):
        with session.begin():
            user = data_setup.create_user()
        response = self.post_ssh_public_key(user, "gibberish")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Invalid SSH public key")

    def test_does_not_add_ssh_public_key_with_too_long_fields(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data="%s abc dummypassword@example.invalid" % ("x" * 256),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "SSH public key type is too long")
        response = s.post(
            get_server_base() + "users/%s/ssh-public-keys/" % user.user_name,
            headers={"Content-Type": "text/plain"},
            data="ssh-rsa abc %s" % ("x" * 256),
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "SSH public key identity is too long")
        response = self.post_ssh_public_key(user, "ssh-rsa %s me@example.com" % ("x" * 16385))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "SSH public key is too long")

    def test_add_ssh_public_key_with_the_maximum_length(self):
        with session.begin():
            user = data_setup.create_user()
        response = self.post_ssh_public_key(user, "ssh-rsa %s me@example.com" % ("x" * 16384))
        response.raise_for_status()
        self.assertEqual(len(response.json()["pubkey"]), 16384)

    def test_delete_ssh_public_key(self):
        with session.begin():
            user = data_setup.create_user()
            user.sshpubkeys.append(
                SSHPubKey(keytype="ssh-rsa", pubkey="abc", ident="asdf@example.invalid")
            )
        s = requests.Session()
        requests_login(s)
        response = s.delete(
            get_server_base()
            + "users/%s/ssh-public-keys/%s" % (user.user_name, user.sshpubkeys[0].id)
        )
        self.assertEqual(response.status_code, 204)
        with session.begin():
            session.expire_all()
            self.assertEqual(len(user.sshpubkeys), 0)

    def test_add_submission_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            other_user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/%s/submission-delegates/" % user.user_name,
            session=s,
            data={"user_name": other_user.user_name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertCountEqual(user.submission_delegates, [other_user])

    def test_adding_invalid_delegate(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/%s/submission-delegates/" % user.user_name,
            session=s,
            data={"user_name": "randuseriosgfsy89238"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"], "Submission delegate randuseriosgfsy89238 does not exist"
        )

    def test_adding_duplicate_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            other_user = data_setup.create_user()
            user.submission_delegates[:] = [other_user]
        s = requests.Session()
        requests_login(s)
        response = post_json(
            get_server_base() + "users/%s/submission-delegates/" % user.user_name,
            session=s,
            data={"user_name": other_user.user_name},
        )
        self.assertEqual(response.status_code, 409)
        with session.begin():
            session.expire_all()
            self.assertEqual(user.submission_delegates, [other_user])

    def test_remove_submission_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            other_user = data_setup.create_user()
            user.add_submission_delegate(other_user, service="testdata")
        s = requests.Session()
        requests_login(s)
        response = s.delete(
            get_server_base() + "users/%s/submission-delegates/" % user.user_name,
            params={"user_name": other_user.user_name},
        )
        self.assertEqual(response.status_code, 204)
        with session.begin():
            session.expire_all()
            self.assertEqual(len(user.submission_delegates), 0)

    def test_disable_user(self):
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"disabled": True}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(user.disabled)

    def test_reenable_user(self):
        with session.begin():
            user = data_setup.create_user()
            user.disabled = True
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"disabled": False}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertFalse(user.disabled)

    def test_remove_account(self):
        with session.begin():
            user = data_setup.create_user()
            job = data_setup.create_job(owner=user)
            data_setup.mark_job_running(job)
            owned_system = data_setup.create_system(owner=user)
            loaned_system = data_setup.create_system()
            loaned_system.loaned = user
            reserved_system = data_setup.create_system(status=SystemStatus.manual)
            reserved_system.reserve_manually(service="testdata", user=user)
            reserved_system.custom_access_policy.add_rule(SystemPermission.reserve, user=user)
            owned_pool = data_setup.create_system_pool(owning_user=user)
            group = data_setup.create_group(owner=user)
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"removed": "now"}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIsNotNone(user.removed)
            # running jobs should be cancelled
            job.update_status()
            self.assertEqual(job.status, TaskStatus.cancelled)
            self.assertIn(
                "User %s removed" % user.user_name,
                job.recipesets[0].recipes[0].tasks[0].results[0].log,
            )
            # reservations should be released
            self.assertIsNone(reserved_system.user)
            # loans should be returned
            self.assertIsNone(loaned_system.loaned)
            # access policy rules should be removed
            self.assertEqual(
                [],
                [rule for rule in reserved_system.custom_access_policy.rules if rule.user == user],
            )
            self.assertEqual(reserved_system.activity[0].field_name, "Access Policy Rule")
            self.assertEqual(reserved_system.activity[0].action, "Removed")
            self.assertEqual(
                reserved_system.activity[0].old_value, "User:%s:reserve" % user.user_name
            )
            # systems owned by the user should be transferred to the caller
            self.assertEqual(owned_system.owner.user_name, data_setup.ADMIN_USER)
            self.assertEqual(owned_system.activity[0].field_name, "Owner")
            self.assertEqual(owned_system.activity[0].action, "Changed")
            self.assertEqual(owned_system.activity[0].old_value, user.user_name)
            self.assertEqual(owned_system.activity[0].new_value, data_setup.ADMIN_USER)
            # pools owned by the user should be transferred to the caller
            self.assertEqual(owned_pool.owner.user_name, data_setup.ADMIN_USER)
            self.assertEqual(owned_pool.activity[0].field_name, "Owner")
            self.assertEqual(owned_pool.activity[0].action, "Changed")
            self.assertEqual(owned_pool.activity[0].old_value, user.user_name)
            self.assertEqual(owned_pool.activity[0].new_value, data_setup.ADMIN_USER)
            # group membership/ownership should be removed
            self.assertNotIn(group, user.groups)
            self.assertNotIn(user, group.users)
            self.assertFalse(group.has_owner(user))
            self.assertEqual(group.activity[-1].field_name, "User")
            self.assertEqual(group.activity[-1].action, "Removed")
            self.assertEqual(group.activity[-1].old_value, user.user_name)

    def test_user_resource_counts_are_accurate_when_removing(self):
        with session.begin():
            user = data_setup.create_user()
            job = data_setup.create_job(owner=user)
            data_setup.mark_job_running(job)
            data_setup.create_system(owner=user)
            loaned_system = data_setup.create_system()
            loaned_system.loaned = user
            data_setup.create_system_pool(owning_user=user)
            data_setup.create_group(owner=user)
        s = requests.Session()
        requests_login(s)
        response = s.get(
            get_server_base() + "users/%s" % user.user_name, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["job_count"], 1)
        self.assertEqual(response.json()["reservation_count"], 1)
        self.assertEqual(response.json()["loan_count"], 1)
        self.assertEqual(response.json()["owned_system_count"], 1)
        self.assertEqual(response.json()["owned_pool_count"], 1)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"removed": "now"}, session=s
        )
        response.raise_for_status()
        # The bug was that the counts in the PATCH response would still show
        # their old values, because the queries for producing the counts were
        # being run before all the removals were flushed to the database.
        # Note that job_count stays as 1, because the job has been cancelled
        # but it will still be running until the next iteration of beakerd's
        # update_dirty_jobs.
        self.assertEqual(response.json()["job_count"], 1)
        self.assertEqual(response.json()["reservation_count"], 0)
        self.assertEqual(response.json()["loan_count"], 0)
        self.assertEqual(response.json()["owned_system_count"], 0)
        self.assertEqual(response.json()["owned_pool_count"], 0)

    def test_unremove_account(self):
        with session.begin():
            user = data_setup.create_user()
            user.removed = utcnow()
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "users/%s" % user.user_name, data={"removed": None}, session=s
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertIsNone(user.removed)
            self.assertFalse(user.disabled)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1100519
    def test_cannot_create_keystone_trust_if_openstack_is_disabled(self):
        if config.get("openstack.identity_api_url"):
            raise SkipTest("OpenStack integration is enabled")
        with session.begin():
            user = data_setup.create_user()
        s = requests.Session()
        requests_login(s)
        response = put_json(
            get_server_base() + "users/%s/keystone-trust" % user.user_name,
            session=s,
            data={
                "openstack_username": "dummyuser",
                "openstack_password": "dummypassword",
                "openstack_project_name": "dummyproject",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("OpenStack Integration is not enabled", response.text)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1557847
    def test_can_delete_keystone_trust_if_openstack_session_is_invalid(self):
        # Create a user with an invalid trust id. The bug was caused during the
        # construction of the DynamicVirt instance, which failed due to an
        # authentication problem. The user can always update their credentials,
        # so expect in case Beaker can not create a keystone session that the
        # trust has been deleted or invalidated somehow by other means.
        user_password = "givemeoneopenstack"
        with session.begin():
            user = data_setup.create_user(password=user_password)
            user.openstack_trust_id = "openstackisgreatwhenyoudonthavetouseit"
        sess = requests.Session()
        requests_login(sess, user, user_password)
        response = sess.delete(get_server_base() + "users/%s/keystone-trust" % user.user_name)
        self.assertEqual("", response.text)
        self.assertEqual(response.status_code, 204)
        with session.begin():
            session.expire_all()
            self.assertIsNone(user.openstack_trust_id)
