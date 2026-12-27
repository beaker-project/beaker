# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import base64
import os
import shutil
import tempfile
import unittest

import gssapi
import requests
from six import assertRaisesRegex
from six.moves import xmlrpc_client

from bkr.common.hub import HubProxy
from bkr.inttest import data_setup, get_server_base, kdc
from bkr.inttest.client import run_client
from bkr.inttest.server.requests_utils import post_json
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server import config
from bkr.server.database import session

FLAGS = (gssapi.RequirementFlag.out_of_sequence_detection |
         gssapi.RequirementFlag.replay_detection)
OLD_CLIENT_FLAGS = (FLAGS | gssapi.RequirementFlag.mutual_authentication |
                    gssapi.RequirementFlag.dce_style)


@unittest.skipUnless(kdc.is_installed(), 'krb5-server is not installed')
class KerberosLoginTest(XmlRpcTestCase):

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user()
            self.user_name = self.user.user_name
        self.keytab = kdc.add_principal(self.user_name)
        self.rest_url = get_server_base() + 'auth/login_krbv'

    def make_token(self, flags=FLAGS, service=None):
        directory = tempfile.mkdtemp(prefix='beaker-tests-ccache-')
        self.addCleanup(shutil.rmtree, directory)
        credentials = gssapi.Credentials(
            name=gssapi.Name(self.user_name, gssapi.NameType.kerberos_principal),
            store={'client_keytab': self.keytab,
                   'ccache': os.path.join(directory, 'ccache')},
            usage='initiate')
        service = service or config.get('identity.krb_auth_principal')
        return gssapi.raw.init_sec_context(
            gssapi.Name(service), credentials, flags=flags).token

    def encode(self, token):
        return base64.b64encode(token).decode('ascii')

    def hub(self, principal=None, keytab=None, **kwargs):
        return HubProxy(conf=None, HUB_URL=get_server_base().rstrip('/'),
                        AUTH_METHOD='krbv', KRB_REALM=kdc.REALM,
                        KRB_PRINCIPAL=principal or self.user_name,
                        KRB_KEYTAB=keytab or self.keytab, **kwargs)

    def assert_rejected(self, token, message):
        with assertRaisesRegex(self, xmlrpc_client.Fault, message):
            self.get_server().auth.login_krbv(self.encode(token))
        response = post_json(self.rest_url,
                             data={'krb_request': self.encode(token)})
        self.assertEqual(401, response.status_code)
        self.assertIn(message, response.text)
        self.assertEqual('deleted', response.cookies['beaker_auth_token'])

    def test_client_can_log_in(self):
        self.assertEqual(self.user_name,
                         self.hub().auth.who_am_i()['username'])

    def test_host_principal_can_log_in(self):
        name = data_setup.unique_name(u'host/lab%s.example.invalid')
        with session.begin():
            data_setup.create_user(user_name=name)
        hub = self.hub(principal=name, keytab=kdc.add_principal(name))
        self.assertEqual(name, hub.auth.who_am_i()['username'])

    def test_bkr_command_can_log_in(self):
        with tempfile.NamedTemporaryFile(mode='w') as client_config:
            client_config.write('\n'.join([
                'HUB_URL = "%s"' % get_server_base().rstrip('/'),
                'AUTH_METHOD = "krbv"',
                'KRB_REALM = "%s"' % kdc.REALM,
                'KRB_PRINCIPAL = "%s"' % self.user_name,
                'KRB_KEYTAB = "%s"' % self.keytab]))
            client_config.flush()
            out = run_client(['bkr', 'whoami'], config=client_config)
        self.assertIn(self.user_name, out)

    def test_client_can_log_in_as_proxy_user(self):
        with session.begin():
            group = data_setup.create_group(permissions=[u'proxy_auth'])
            group.add_member(self.user)
            proxied = data_setup.create_user().user_name
        who_am_i = self.hub(PROXY_USER=proxied).auth.who_am_i()
        self.assertEqual(proxied, who_am_i['username'])
        self.assertEqual(self.user_name, who_am_i['proxied_by_username'])

    def test_cannot_log_in_as_proxy_user_without_permission(self):
        with session.begin():
            proxied = data_setup.create_user().user_name
        with assertRaisesRegex(self, xmlrpc_client.Fault,
                               'does not have proxy_auth permission'):
            self.hub(PROXY_USER=proxied)

    def test_can_log_in_over_rest(self):
        s = requests.Session()
        response = post_json(self.rest_url, session=s,
                             data={'krb_request': self.encode(self.make_token())})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual({'username': self.user_name}, response.json())
        response = s.get(get_server_base() + 'users/+self')
        self.assertEqual(self.user_name, response.json()['user_name'])

    def test_disabled_user_cannot_log_in(self):
        with session.begin():
            self.user.disabled = True
        with assertRaisesRegex(self, xmlrpc_client.Fault, 'Invalid username'):
            self.hub()

    def test_unknown_user_cannot_log_in(self):
        name = data_setup.unique_name(u'nobody%s')
        with assertRaisesRegex(self, xmlrpc_client.Fault, 'Invalid username'):
            self.hub(principal=name, keytab=kdc.add_principal(name))

    def test_replayed_request_is_rejected(self):
        token = self.make_token()
        self.get_server().auth.login_krbv(self.encode(token))
        self.assert_rejected(token, 'replay')

    def test_modified_request_is_rejected(self):
        token = self.make_token()
        self.assert_rejected(token[:-5] + b'xxxxx', 'Kerberos login failed')

    def test_request_for_another_service_is_rejected(self):
        kdc.add_principal('HTTP/other.example.invalid')
        token = self.make_token(
            service='HTTP/other.example.invalid@%s' % kdc.REALM)
        self.assert_rejected(token, 'Kerberos login failed')

    def test_incomplete_request_is_rejected(self):
        self.assert_rejected(b'', 'Kerberos request is empty')
        self.assert_rejected(b'garbage', 'Kerberos login failed')
        response = post_json(self.rest_url, data={'krb_request': u'*'})
        self.assertEqual(401, response.status_code)
        response = post_json(self.rest_url, data={'proxy_user': u'x'})
        self.assertEqual(401, response.status_code)

    def test_old_client_is_told_to_upgrade(self):
        token = self.make_token(flags=OLD_CLIENT_FLAGS)
        with assertRaisesRegex(self, xmlrpc_client.Fault, 'upgrade the client'):
            self.get_server().auth.login_krbv(self.encode(token))
