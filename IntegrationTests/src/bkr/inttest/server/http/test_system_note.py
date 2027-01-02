# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.assertions import assert_datetime_within
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.database import session
from bkr.server.model import Note, SystemPermission


class SystemNoteHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for system notes.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="owner")
            self.system = data_setup.create_system(owner=self.owner)

    def test_add_note(self):
        note_text = "sometimes it breaks"
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="owner")
        response = post_json(
            get_server_base() + "systems/%s/notes/" % self.system.fqdn,
            session=s,
            data={"text": note_text},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.system.notes[0].user, self.owner)
            self.assertEqual(self.system.notes[0].text, note_text)
            assert_datetime_within(
                self.system.notes[0].created,
                reference=utcnow(),
                tolerance=datetime.timedelta(seconds=10),
            )

    def test_empty_notes_are_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="owner")
        response = post_json(
            get_server_base() + "systems/%s/notes/" % self.system.fqdn, session=s, data={"text": ""}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Note text cannot be empty")

    def test_get_note(self):
        with session.begin():
            note_text = "sometimes it works"
            self.system.notes.append(Note(text=note_text, user=self.owner))
            session.flush()
            note_id = self.system.notes[0].id
        response = requests.get(
            get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id)
        )
        response.raise_for_status()
        self.assertEqual(response.json()["id"], note_id)
        self.assertEqual(response.json()["text"], note_text)
        self.assertEqual(response.json()["user"]["user_name"], self.owner.user_name)

    def test_mark_note_as_deleted(self):
        # Notes never get actually deleted, they just get marked as "deleted"
        # which hides them by default in the UI. "Obsoleted" would be a better
        # word but "deleted" is what we have.
        with session.begin():
            note_text = "some obsolete info"
            self.system.notes.append(Note(text=note_text, user=self.owner))
            session.flush()
            note_id = self.system.notes[0].id
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="owner")
        response = patch_json(
            get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id),
            session=s,
            data={"deleted": "now"},
        )
        response.raise_for_status()
        self.assertEqual(response.json()["id"], note_id)
        assert_datetime_within(
            datetime.datetime.strptime(response.json()["deleted"], "%Y-%m-%d %H:%M:%S"),
            reference=utcnow(),
            tolerance=datetime.timedelta(seconds=10),
        )
        with session.begin():
            session.refresh(self.system.notes[0])
            assert_datetime_within(
                self.system.notes[0].deleted,
                reference=utcnow(),
                tolerance=datetime.timedelta(seconds=10),
            )

    def test_user_with_edit_permission_can_add_note(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.edit_system, user=user
            )
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = post_json(
            get_server_base() + "systems/%s/notes/" % self.system.fqdn,
            session=s,
            data={"text": "asdf"},
        )
        response.raise_for_status()

    def test_user_with_edit_permission_can_delete_note(self):
        with session.begin():
            self.system.notes.append(Note(text="asdf", user=self.owner))
            session.flush()
            note_id = self.system.notes[0].id
            user = data_setup.create_user(password="password")
            self.system.custom_access_policy.add_rule(
                permission=SystemPermission.edit_system, user=user
            )
        s = requests.Session()
        requests_login(s, user=user.user_name, password="password")
        response = patch_json(
            get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id),
            session=s,
            data={"deleted": "now"},
        )
        response.raise_for_status()

    def test_unprivileged_user_cannot_add_note(self):
        with session.begin():
            unprivileged = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=unprivileged.user_name, password="password")
        response = post_json(
            get_server_base() + "systems/%s/notes/" % self.system.fqdn,
            session=s,
            data={"text": "asdf"},
        )
        self.assertEqual(response.status_code, 403)

    def test_unprivileged_user_cannot_delete_note(self):
        with session.begin():
            self.system.notes.append(Note(text="asdf", user=self.owner))
            session.flush()
            note_id = self.system.notes[0].id
            unprivileged = data_setup.create_user(password="password")
        s = requests.Session()
        requests_login(s, user=unprivileged.user_name, password="password")
        response = patch_json(
            get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id),
            session=s,
            data={"deleted": "now"},
        )
        self.assertEqual(response.status_code, 403)

    def test_anonymous_cannot_add_note(self):
        response = post_json(
            get_server_base() + "systems/%s/notes/" % self.system.fqdn, data={"text": "asdf"}
        )
        self.assertEqual(response.status_code, 401)

    def test_anonymous_cannot_delete_note(self):
        with session.begin():
            self.system.notes.append(Note(text="asdf", user=self.owner))
            session.flush()
            note_id = self.system.notes[0].id
        response = patch_json(
            get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id),
            data={"deleted": "now"},
        )
        self.assertEqual(response.status_code, 401)

    def login(self):
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="owner")
        return s

    def add_to_database(self, system):
        with session.begin():
            note = Note(text="asdf", user=self.owner)
            system.notes.append(note)
            session.flush()
            return note.id

    def test_returns_the_added_note(self):
        url = get_server_base() + "systems/%s/notes/" % self.system.fqdn
        response = post_json(url, session=self.login(), data={"text": "**bold** \u2603"})
        self.assertEqual(200, response.status_code)
        note = response.json()
        self.assertEqual({"id", "user", "created", "deleted", "text"}, set(note))
        self.assertEqual("**bold** \u2603", note["text"])
        self.assertEqual(self.owner.user_name, note["user"]["user_name"])
        self.assertIsNone(note["deleted"])
        saved = requests.get(url + str(note["id"])).json()
        self.assertEqual(dict(note, created=None), dict(saved, created=None))
        with session.begin():
            session.refresh(self.system)
            activity = self.system.activity[0]
            self.assertEqual(
                ("HTTP", "Added", "Note", "**bold** \u2603"),
                (activity.service, activity.action, activity.field_name, activity.new_value),
            )

    def test_note_without_a_user(self):
        note_id = self.add_to_database(self.system)
        with session.begin():
            self.system.notes[0].user = None
        url = get_server_base() + "systems/%s/notes/%s" % (self.system.fqdn, note_id)
        self.assertIsNone(requests.get(url).json()["user"])

    def test_rejects_bad_values(self):
        note_id = self.add_to_database(self.system)
        url = get_server_base() + "systems/%s/notes/" % self.system.fqdn
        s = self.login()
        for data in ({"text": None}, {"text": ""}):
            self.assertEqual(400, post_json(url, session=s, data=data).status_code, data)
        for deleted in ("2026-01-01", None):
            response = patch_json(url + str(note_id), session=s, data={"deleted": deleted})
            self.assertEqual(400, response.status_code, deleted)
        self.assertIsNone(requests.get(url + str(note_id)).json()["deleted"])

    def test_rejects_a_body_which_is_not_json(self):
        note_id = self.add_to_database(self.system)
        url = get_server_base() + "systems/%s/notes/" % self.system.fqdn
        s = self.login()
        self.assertEqual(415, s.post(url, data={"text": "x"}).status_code)
        self.assertEqual(415, s.patch(url + str(note_id), data={"deleted": "now"}).status_code)

    def test_unknown_notes_and_systems(self):
        with session.begin():
            other = data_setup.create_system(owner=self.owner)
        note_id = self.add_to_database(other)
        s = self.login()
        for path in (
            "%s/notes/%s" % (self.system.fqdn, note_id),
            "%s/notes/0" % self.system.fqdn,
            "%s/notes/x" % self.system.fqdn,
            "notexist.invalid/notes/%s" % note_id,
        ):
            url = get_server_base() + "systems/" + path
            self.assertEqual(404, s.get(url).status_code, path)
            response = patch_json(url, session=s, data={"deleted": "now"})
            self.assertEqual(404, response.status_code, path)
        url = get_server_base() + "systems/notexist.invalid/notes/"
        self.assertEqual(404, post_json(url, session=s, data={"text": "x"}).status_code)
