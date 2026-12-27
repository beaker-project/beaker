# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""Temporary Kerberos server for testing Kerberos login."""

import os
import shutil
import subprocess

from bkr.server import config

REALM = 'BEAKER.TEST'
PORT = 18888
DIRECTORY = os.path.abspath('test-krb5')

KRB5_CONF = """
[libdefaults]
  default_realm = %(realm)s
  dns_lookup_kdc = false
  dns_lookup_realm = false
  rdns = false
[realms]
  %(realm)s = {
    kdc = 127.0.0.1:%(port)s
  }
"""

KDC_CONF = """
[realms]
  %(realm)s = {
    database_name = %(directory)s/principal
    key_stash_file = %(directory)s/stash
    acl_file = %(directory)s/acl
    kdc_listen = 127.0.0.1:%(port)s
    kdc_tcp_listen = 127.0.0.1:%(port)s
  }
"""


def find(program):
    for directory in os.environ.get('PATH', '').split(':') + ['/usr/sbin']:
        path = os.path.join(directory, program)
        if os.access(path, os.X_OK):
            return path
    return None


def is_installed():
    return find('krb5kdc') is not None


def _write_config(name, template):
    path = os.path.join(DIRECTORY, name)
    with open(path, 'w') as f:
        f.write(template % {
            'realm': REALM, 'port': PORT, 'directory': DIRECTORY})
    return path


def _run(*args):
    with open(os.devnull, 'w') as devnull:
        subprocess.check_call(args, stdout=devnull, stderr=devnull)


def add_principal(principal, keytab=None):
    keytab = keytab or os.path.join(DIRECTORY, principal.replace('/', '_') + '.keytab')
    _run(find('kadmin.local'), '-q', 'addprinc -randkey %s' % principal)
    _run(find('kadmin.local'), '-q', 'ktadd -k %s %s' % (keytab, principal))
    return keytab


def setup():
    cleanup()
    os.mkdir(DIRECTORY)
    os.environ['KRB5_CONFIG'] = _write_config('krb5.conf', KRB5_CONF)
    os.environ['KRB5_KDC_PROFILE'] = _write_config('kdc.conf', KDC_CONF)
    _run(find('kdb5_util'), 'create', '-s', '-P', 'testing', '-r', REALM)
    add_principal(config.get('identity.krb_auth_principal'),
                  keytab=config.get('identity.krb_auth_keytab'))


def cleanup():
    shutil.rmtree(DIRECTORY, ignore_errors=True)
