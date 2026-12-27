# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, patch_json, post_json
from bkr.server.model import RetentionTag, session


class RetentionTagsHTTPTest(DatabaseTestCase):

    def setUp(self):
        self.tag = data_setup.unique_name(u'tag%s')
        with session.begin():
            session.add(RetentionTag(tag=self.tag, expire_in_days=7))
            self.user = data_setup.create_user(password=u'notadmin')
            self.original_default = RetentionTag.get_default().tag
        self.addCleanup(self.restore_default)
        self.url = get_server_base() + 'retention-tags'
        self.s = requests.Session()

    def restore_default(self):
        with session.begin():
            session.expire_all()
            RetentionTag.by_tag(self.original_default).default = True

    def login_as_user(self):
        login(self.s, user=self.user.user_name, password=u'notadmin')

    def get_from_db(self, tag):
        session.expire_all()
        return RetentionTag.by_tag(tag)

    def test_lists_retention_tags(self):
        response = self.s.get(self.url, params={'page_size': 500})
        response.raise_for_status()
        tags = [entry['tag'] for entry in response.json()['entries']]
        self.assertIn(self.tag, tags)
        self.assertIn('scratch', tags)

    def test_filters_retention_tags_by_query(self):
        response = self.s.get(self.url, params={'q': 'tag:%s' % self.tag})
        response.raise_for_status()
        self.assertEqual([self.tag],
                         [entry['tag'] for entry in response.json()['entries']])

    def test_filters_default_retention_tag(self):
        response = self.s.get(self.url, params={'q': 'default:true'})
        response.raise_for_status()
        self.assertEqual([self.original_default],
                         [entry['tag'] for entry in response.json()['entries']])

    def test_gets_one_retention_tag(self):
        response = self.s.get(self.url + '/' + self.tag)
        response.raise_for_status()
        self.assertEqual({'tag': self.tag, 'default': False,
                          'expire_in_days': 7, 'needs_product': False},
                         response.json())

    def test_unknown_retention_tag_is_not_found(self):
        self.assertEqual(404, self.s.get(self.url + '/nosuchtag').status_code)

    def test_creates_retention_tag(self):
        login(self.s)
        tag = data_setup.unique_name(u'new%s')
        response = post_json(self.url, session=self.s, data={'tag': tag})
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual({'tag': tag, 'default': False,
                          'expire_in_days': 0, 'needs_product': False},
                         response.json())
        self.assertEqual(self.url + '/' + tag, response.headers['Location'])
        with session.begin():
            self.assertFalse(self.get_from_db(tag).default)

    def test_creates_default_retention_tag(self):
        login(self.s)
        tag = data_setup.unique_name(u'new%s')
        response = post_json(self.url, session=self.s,
                             data={'tag': tag, 'default': True,
                                   'expire_in_days': 90, 'needs_product': True})
        self.assertEqual(201, response.status_code, response.text)
        with session.begin():
            created = self.get_from_db(tag)
            self.assertEqual(90, created.expire_in_days)
            self.assertTrue(created.needs_product)
            self.assertEqual(created, RetentionTag.get_default())

    def test_cannot_create_duplicate_retention_tag(self):
        login(self.s)
        response = post_json(self.url, session=self.s, data={'tag': self.tag})
        self.assertEqual(400, response.status_code)
        self.assertEqual('Retention tag %s already exists' % self.tag,
                         response.text)

    def test_cannot_create_retention_tag_with_invalid_values(self):
        login(self.s)
        for data in [{'default': False},
                     {'tag': u''},
                     {'tag': u'bad name'},
                     {'tag': u'x' * 21},
                     {'tag': u'invalid', 'expire_in_days': -1},
                     {'tag': u'invalid', 'expire_in_days': 2 ** 31},
                     {'tag': u'invalid', 'expire_in_days': u'7'},
                     {'tag': u'invalid', 'expire_in_days': True},
                     {'tag': u'invalid', 'default': 1},
                     {'tag': u'invalid', 'needs_product': u'yes'}]:
            response = post_json(self.url, session=self.s, data=data)
            self.assertEqual(400, response.status_code, data)
        with session.begin():
            self.assertEqual(
                0, RetentionTag.query.filter_by(tag=u'invalid').count())

    def test_updates_retention_tag(self):
        login(self.s)
        new_tag = data_setup.unique_name(u'renamed%s')
        response = patch_json(self.url + '/' + self.tag, session=self.s,
                              data={'tag': new_tag, 'expire_in_days': 14,
                                    'needs_product': True})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({'tag': new_tag, 'default': False,
                          'expire_in_days': 14, 'needs_product': True},
                         response.json())
        with session.begin():
            updated = self.get_from_db(new_tag)
            self.assertEqual(14, updated.expire_in_days)
            self.assertTrue(updated.needs_product)

    def test_can_change_case_of_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + '/' + self.tag, session=self.s,
                              data={'tag': self.tag.upper()})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(self.tag.upper(), response.json()['tag'])

    def test_cannot_rename_onto_existing_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + '/' + self.tag, session=self.s,
                              data={'tag': u'scratch'})
        self.assertEqual(400, response.status_code)
        self.assertEqual('Retention tag scratch already exists', response.text)

    def test_changes_default_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + '/' + self.tag, session=self.s,
                              data={'default': True})
        self.assertEqual(200, response.status_code, response.text)
        self.assertTrue(response.json()['default'])
        with session.begin():
            self.assertFalse(self.get_from_db(self.original_default).default)
            self.assertEqual(self.tag, RetentionTag.get_default().tag)

    def test_cannot_unset_default_retention_tag(self):
        login(self.s)
        response = patch_json(self.url + '/' + self.original_default,
                              session=self.s, data={'default': False})
        self.assertEqual(400, response.status_code)
        with session.begin():
            self.assertTrue(self.get_from_db(self.original_default).default)

    def test_deletes_retention_tag(self):
        login(self.s)
        response = self.s.delete(self.url + '/' + self.tag)
        self.assertEqual(204, response.status_code)
        with session.begin():
            self.assertEqual(0, RetentionTag.query.filter_by(tag=self.tag).count())

    def test_cannot_delete_default_retention_tag(self):
        login(self.s)
        response = self.s.delete(self.url + '/' + self.original_default)
        self.assertEqual(400, response.status_code)
        self.assertEqual('Retention tag %s is the default' % self.original_default,
                         response.text)

    def test_cannot_delete_used_retention_tag(self):
        with session.begin():
            data_setup.create_job(retention_tag=self.tag)
        login(self.s)
        response = self.s.delete(self.url + '/' + self.tag)
        self.assertEqual(400, response.status_code)
        self.assertEqual('Retention tag %s is used by jobs' % self.tag,
                         response.text)

    def assert_cannot_write(self, status_code):
        url = self.url + '/' + self.tag
        self.assertEqual(status_code, post_json(
            self.url, session=self.s, data={'tag': u'denied'}).status_code)
        self.assertEqual(status_code, patch_json(
            url, session=self.s, data={'expire_in_days': 1}).status_code)
        self.assertEqual(status_code, self.s.delete(url).status_code)
        with session.begin():
            self.assertEqual(7, self.get_from_db(self.tag).expire_in_days)

    def test_anonymous_cannot_write(self):
        self.assert_cannot_write(401)

    def test_non_admin_cannot_write(self):
        self.login_as_user()
        self.assert_cannot_write(403)
