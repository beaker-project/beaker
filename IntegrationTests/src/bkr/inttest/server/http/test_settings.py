# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from datetime import datetime, timedelta

import requests

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login, post_json
from bkr.server.model import ConfigItem, User, session


def rfc3339(value):
    return value.strftime('%Y-%m-%dT%H:%M:%SZ')


class SettingsHTTPTest(DatabaseTestCase):

    def setUp(self):
        self.now = datetime.utcnow().replace(microsecond=0)
        self.url = get_server_base() + 'settings'
        with session.begin():
            self.user = data_setup.create_user(password=u'notadmin')
            self.name = self.create_item(value=u'old')
            self.number = self.create_item(value=1, numeric=True)
            self.readonly = self.create_item(value=u'fixed', readonly=True)
        self.s = requests.Session()
        self.s.headers['Accept'] = 'application/json'

    def create_item(self, value, numeric=False, readonly=False):
        name = data_setup.unique_name(u'setting%s')
        item = ConfigItem(name=name, description=u'About %s' % name,
                          numeric=numeric, readonly=readonly)
        session.add(item)
        self.add_value(item, value, self.now - timedelta(days=1))
        return name

    def add_value(self, item, value, valid_from):
        config_value = item.value_class(
            item, value, User.by_user_name(data_setup.ADMIN_USER), valid_from)
        session.add(config_value)
        session.flush()
        return config_value.id

    def schedule(self, name, value):
        with session.begin():
            return self.add_value(ConfigItem.by_name(name), value,
                                  self.now + timedelta(days=1))

    def values_url(self, name):
        return '%s/%s/values' % (self.url, name)

    def set_value(self, name, **data):
        return post_json(self.values_url(name), session=self.s, data=data)

    def assert_values(self, name, expected):
        with session.begin():
            session.expire_all()
            item = ConfigItem.by_name(name)
            self.assertEqual(expected, [
                value.value for value in
                item.values().order_by(item.value_class.id)])

    def test_lists_settings(self):
        login(self.s)
        response = self.s.get(self.url, params={'page_size': 500})
        response.raise_for_status()
        entries = dict((entry['name'], entry)
                       for entry in response.json()['entries'])
        self.assertIn('root_password', entries)
        self.assertEqual('old', entries[self.name]['current_value'])

    def test_filters_settings_by_query(self):
        login(self.s)
        response = self.s.get(self.url, params={'q': 'name:%s' % self.name})
        response.raise_for_status()
        self.assertEqual([self.name],
                         [entry['name'] for entry in response.json()['entries']])

    def test_gets_one_setting(self):
        login(self.s)
        response = self.s.get(self.url + '/' + self.number)
        response.raise_for_status()
        self.assertEqual({'name': self.number,
                          'description': 'About %s' % self.number,
                          'numeric': True, 'readonly': False,
                          'current_value': 1, 'next_value': None},
                         response.json())

    def test_shows_next_value(self):
        id = self.schedule(self.name, u'soon')
        login(self.s)
        response = self.s.get(self.url + '/' + self.name)
        response.raise_for_status()
        self.assertEqual('old', response.json()['current_value'])
        self.assertEqual(id, response.json()['next_value']['id'])
        self.assertEqual('soon', response.json()['next_value']['value'])

    def test_unknown_setting_is_not_found(self):
        login(self.s)
        self.assertEqual(404, self.s.get(self.url + '/nosuch').status_code)
        self.assertEqual(404, self.s.get(self.values_url('nosuch')).status_code)
        self.assertEqual(404, self.set_value('nosuch', value=u'x').status_code)
        self.assertEqual(404, self.s.delete(
            self.values_url('nosuch') + '/1').status_code)
        self.assertEqual(404, self.s.get(
            self.values_url(self.name) + '/0').status_code)

    def test_lists_values_newest_first(self):
        self.schedule(self.name, u'soon')
        login(self.s)
        response = self.s.get(self.values_url(self.name))
        response.raise_for_status()
        entries = response.json()['entries']
        self.assertEqual(['soon', 'old'], [entry['value'] for entry in entries])
        self.assertEqual(rfc3339(self.now + timedelta(days=1)),
                         entries[0]['valid_from_at'])
        self.assertEqual(data_setup.ADMIN_USER, entries[0]['user'])

    def test_sets_value_immediately(self):
        login(self.s)
        response = self.set_value(self.name, value=u'nov\xe1')
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(u'nov\xe1', response.json()['value'])
        self.assertEqual(data_setup.ADMIN_USER, response.json()['user'])
        self.assertEqual('%s/%s' % (self.values_url(self.name),
                                    response.json()['id']),
                         response.headers['Location'])
        self.assertEqual(response.json(),
                         self.s.get(response.headers['Location']).json())
        self.assert_values(self.name, [u'old', u'nov\xe1'])
        response = self.s.get(self.url + '/' + self.name)
        self.assertEqual(u'nov\xe1', response.json()['current_value'])

    def test_sets_numeric_value(self):
        login(self.s)
        response = self.set_value(self.number, value=30)
        self.assertEqual(201, response.status_code, response.text)
        self.assert_values(self.number, [1, 30])

    def test_schedules_value(self):
        login(self.s)
        valid_from = rfc3339(self.now + timedelta(days=2))
        response = self.set_value(self.name, value=u'later',
                                  valid_from_at=valid_from)
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(valid_from, response.json()['valid_from_at'])
        response = self.s.get(self.url + '/' + self.name)
        self.assertEqual('old', response.json()['current_value'])
        self.assertEqual('later', response.json()['next_value']['value'])

    def test_converts_scheduled_time_to_utc(self):
        login(self.s)
        for sent, expected in [(u'2099-01-01T01:30:00+02:00', '2098-12-31T23:30:00Z'),
                               (u'2099-01-01T01:30:00-02:30', '2099-01-01T04:00:00Z'),
                               (u'2099-01-01T01:30:00.123Z', '2099-01-01T01:30:00Z')]:
            response = self.set_value(self.name, value=u'x', valid_from_at=sent)
            self.assertEqual(201, response.status_code, response.text)
            self.assertEqual(expected, response.json()['valid_from_at'])

    def test_clears_value_and_keeps_history(self):
        login(self.s)
        response = self.set_value(self.name, value=None)
        self.assertEqual(201, response.status_code, response.text)
        self.assert_values(self.name, [u'old', None])
        response = self.s.get(self.url + '/' + self.name)
        self.assertEqual(None, response.json()['current_value'])

    def test_rejects_invalid_values(self):
        login(self.s)
        past = rfc3339(self.now - timedelta(days=1))
        for data in [{'valid_from_at': past},
                     {'value': 5},
                     {'value': u'x' * 65536},
                     {'value': u'x', 'valid_from_at': past},
                     {'value': u'x', 'valid_from_at': u'tomorrow'},
                     {'value': u'x', 'valid_from_at': u''},
                     {'value': u'x', 'valid_from_at': u'2099-01-01 00:00:00'},
                     {'value': u'x', 'valid_from_at': u'2099-01-01T00:00:00'},
                     {'value': u'x', 'valid_from_at': u'2099-02-30T00:00:00Z'},
                     {'value': u'x', 'valid_from_at': u'9999-12-31T23:59:59-01:00'},
                     {'value': u'x', 'valid_from_at': 5}]:
            response = self.set_value(self.name, **data)
            self.assertEqual(400, response.status_code, response.text)
        self.assert_values(self.name, [u'old'])

    def test_rejects_invalid_numeric_values(self):
        login(self.s)
        for value in [u'5', True, 1.5, 2 ** 31]:
            response = self.set_value(self.number, value=value)
            self.assertEqual(400, response.status_code, response.text)
        self.assert_values(self.number, [1])

    def test_cannot_change_readonly_setting(self):
        id = self.schedule(self.readonly, u'soon')
        login(self.s)
        response = self.set_value(self.readonly, value=u'changed')
        self.assertEqual(400, response.status_code)
        self.assertEqual('Setting %s is read-only' % self.readonly,
                         response.text)
        response = self.s.delete('%s/%s' % (self.values_url(self.readonly), id))
        self.assertEqual(400, response.status_code)
        self.assert_values(self.readonly, [u'fixed', u'soon'])

    def test_deletes_scheduled_value(self):
        id = self.schedule(self.name, u'soon')
        login(self.s)
        response = self.s.delete('%s/%s' % (self.values_url(self.name), id))
        self.assertEqual(204, response.status_code)
        self.assert_values(self.name, [u'old'])

    def test_cannot_delete_value_in_effect(self):
        login(self.s)
        entries = self.s.get(self.values_url(self.name)).json()['entries']
        response = self.s.delete('%s/%s' % (self.values_url(self.name),
                                            entries[0]['id']))
        self.assertEqual(400, response.status_code)
        self.assert_values(self.name, [u'old'])

    def test_cannot_delete_value_of_another_setting(self):
        id = self.schedule(self.name, u'soon')
        with session.begin():
            other = self.create_item(value=u'other')
        login(self.s)
        response = self.s.delete('%s/%s' % (self.values_url(other), id))
        self.assertEqual(404, response.status_code)
        self.assert_values(self.name, [u'old', u'soon'])

    def assert_no_access(self, status_code):
        id = self.schedule(self.name, u'soon')
        url = self.values_url(self.name)
        for response in [self.s.get(self.url),
                         self.s.get(self.url + '/' + self.name),
                         self.s.get(url),
                         self.s.get('%s/%s' % (url, id)),
                         self.set_value(self.name, value=u'denied'),
                         self.s.delete('%s/%s' % (url, id))]:
            self.assertEqual(status_code, response.status_code)
        self.assert_values(self.name, [u'old', u'soon'])

    def test_anonymous_has_no_access(self):
        self.assert_no_access(401)

    def test_non_admin_has_no_access(self):
        login(self.s, user=self.user.user_name, password=u'notadmin')
        self.assert_no_access(403)
