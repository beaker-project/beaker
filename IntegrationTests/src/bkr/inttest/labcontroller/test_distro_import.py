
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import sys
import os
import subprocess
import json
import pkg_resources
from copy import deepcopy
from bkr.common.helpers import ensure_text
from bkr.inttest import Process
from bkr.inttest.labcontroller import LabControllerTestCase
from bkr.server.model import OSMajor
from bkr.server.database import session

import urllib.parse


_current_dir = os.path.dirname(__file__)
_compose_test_dir = pkg_resources.resource_filename('bkr.inttest.labcontroller', 'compose_layout')
_git_root_dir = os.path.join(_current_dir, '..', '..', '..', '..', '..')

_source_command = os.path.join(_git_root_dir,
        'LabController/src/bkr/labcontroller/distro_import.py')

if os.path.exists(_source_command):
    # Looks like we are in a source checkout
    _command = _source_command
else:
    _command = '/usr/bin/beaker-import'

class TreeImportError(Exception):

    def __init__(self, command, status, stderr_output):
        Exception.__init__(self, 'Distro import failed: %r '
                           'with exit status %s:\n%s' % (command, status, stderr_output))
        self.status = status
        self.stderr_output = stderr_output

class DistroImportTest(LabControllerTestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.distro_server = Process('http_server.py', [sys.executable,
                    pkg_resources.resource_filename('bkr.inttest', 'http_server.py'),
                    '--base',  _compose_test_dir],
                listen_port=19998)
        cls.distro_server.start()
        cls.distro_url = 'http://localhost:19998/'

    @classmethod
    def tearDownClass(cls):
        cls.distro_server.stop()

    def setUp(self):
        self.x86_64_rhel5 = {'osmajor': 'RedHatEnterpriseLinuxServer5',
                            'tree_build_time': '1352937955.19',
                            'name': 'RHEL5.9-Server-20121114.2',
                            'kernel_options_post': None,
                            'tags': ['RHEL-5.9-Server-RC-1.0'],
                            'repos': [{'path': 'VT',
                                        'type': 'addon',
                                        'repoid': 'VT'},
                                      {'path': 'Server',
                                       'type': 'addon',
                                       'repoid': 'Server'},
                                      {'path': 'Cluster',
                                       'type': 'addon',
                                       'repoid': 'Cluster'},
                                      {'path': 'ClusterStorage',
                                       'type': 'addon',
                                       'repoid': 'ClusterStorage'},
                                      {'path': '../debug',
                                       'type': 'debug',
                                       'repoid': 'debuginfo'}],
                            'variant': '',
                            'kernel_options': None,
                            'arches': [],
                            'urls': ['http://localhost:19998/RHEL5-Server/x86_64/os/'],
                            'images': [{'path': 'images/pxeboot/vmlinuz',
                                         'type': 'kernel'},
                                        {'path': 'images/pxeboot/initrd.img',
                                         'type': 'initrd'}],
                            'arch': 'x86_64',
                            'osminor': '9',
                            'ks_meta': None}

        self.i386_rhel5 = {'osmajor': 'RedHatEnterpriseLinuxServer5',
                          'name': 'RHEL5.9-Server-20121114.2',
                          'tree_build_time': '1352936114.36',
                          'kernel_options_post': None,
                          'tags': ['RHEL-5.9-Server-RC-1.0'],
                          'repos': [{'path': 'VT',
                                      'type': 'addon',
                                      'repoid': 'VT'},
                                     {'path': 'Server',
                                      'type': 'addon',
                                      'repoid': 'Server'},
                                     {'path': 'Cluster',
                                      'type': 'addon',
                                      'repoid': 'Cluster'},
                                     {'path': 'ClusterStorage',
                                      'type': 'addon',
                                      'repoid': 'ClusterStorage'},
                                     {'path': '../debug',
                                      'type': 'debug',
                                      'repoid': 'debuginfo'}],
                          'variant': '',
                          'kernel_options': None,
                          'arches': [],
                          'urls': ['http://localhost:19998/RHEL5-Server/i386/os/'],
                          'images': [{'path': 'images/pxeboot/vmlinuz',
                                       'type': 'kernel'},
                                      {'path': 'images/pxeboot/initrd.img',
                                       'type': 'initrd'}],
                          'arch': 'i386',
                          'osminor': '9',
                          'ks_meta': None}

        self.x86_64_rhel6 = {'osmajor': 'RedHatEnterpriseLinux6',
                            'name': 'RHEL6.4-20130130.0',
                            'tree_build_time' : '1285193176.460470',
                            'osminor': '0',
                            'tags': [],
                            'kernel_options_post': None,
                            'repos': [{'path': 'Server',
                                        'type': 'variant',
                                        'repoid': 'Server'},
                                       {'path': 'ResilientStorage',
                                        'type': 'addon',
                                        'repoid': 'ResilientStorage'},
                                       {'path': 'HighAvailability',
                                        'type': 'addon',
                                        'repoid': 'HighAvailability'},
                                       {'path': 'ScalableFileSystem',
                                        'type': 'addon',
                                        'repoid': 'ScalableFileSystem'},
                                       {'path': 'LoadBalancer',
                                        'type': 'addon',
                                        'repoid': 'LoadBalancer'},
                                       {'path': '../debug',
                                        'type': 'debug',
                                        'repoid': 'debuginfo'},
                                       {'path': '../../optional/x86_64/debug',
                                        'type': 'debug',
                                        'repoid': 'optional-debuginfo'},
                                       {'path': '../../optional/x86_64/os',
                                        'type': 'optional',
                                        'repoid': 'optional'}],
                            'variant': 'Server',
                            'kernel_options': None,
                            'images': [{'path': 'images/pxeboot/vmlinuz',
                                         'type': 'kernel'},
                                        {'path': 'images/pxeboot/initrd.img',
                                         'type': 'initrd'}],
                            'arches': [],
                            'urls': ['http://localhost:19998/RHEL6-Server/x86_64/os/'],
                            'arch': 'x86_64',
                            'ks_meta': None}

        self.x86_64_rhel66_server_nosap = {
            'name': 'RHEL-6.6-20140731.1',
            'osmajor': 'RedHatEnterpriseLinux6',
            'osminor': '6',
            'variant': 'Server',
            'tree_build_time' : '1411608781',
            'tags': ['Beta-1.1'],
            'repos': [
                {'path': 'Server', 'type': 'variant', 'repoid': 'Server'},
                {'path': 'HighAvailability', 'type': 'addon', 'repoid': 'HighAvailability'},
                {'path': 'LoadBalancer', 'type': 'addon', 'repoid': 'LoadBalancer'},
                {'path': 'ResilientStorage', 'type': 'addon', 'repoid': 'ResilientStorage'},
                {'path': 'ScalableFileSystem', 'type': 'addon', 'repoid': 'ScalableFileSystem'},
                {'path': '../../../Server/optional/x86_64/os', 'type': 'optional', 'repoid': 'Server-optional'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arch': 'x86_64',
            'arches': [],
            'urls': ['http://localhost:19998/RHEL-6.6-incomplete/Server/x86_64/os/'],
            'ks_meta': None,
            'kernel_options': None,
            'kernel_options_post': None,
        }

        self.i386_rhel6 = {'osmajor': 'RedHatEnterpriseLinux6',
                          'name': 'RHEL6.4-20130130.0',
                          'tree_build_time': '1285191262.134687',
                          'kernel_options_post': None,
                          'tags': [],
                          'repos': [{'path': 'Server', 'type': 'variant',
                                      'repoid': 'Server'},
                                     {'path': 'ResilientStorage',
                                      'type': 'addon',
                                      'repoid': 'ResilientStorage'},
                                     {'path': 'HighAvailability',
                                      'type': 'addon',
                                      'repoid': 'HighAvailability'},
                                     {'path': 'LoadBalancer',
                                      'type': 'addon',
                                      'repoid': 'LoadBalancer'},
                                     {'path': '../debug', 'type': 'debug',
                                      'repoid': 'debuginfo'},
                                     {'path': '../../optional/i386/debug',
                                      'type': 'debug',
                                      'repoid': 'optional-debuginfo'},
                                     {'path': '../../optional/i386/os',
                                      'type': 'optional', 'repoid': 'optional'}],
                          'variant': 'Server',
                          'kernel_options': None,
                          'arches': [],
                          'urls': ['http://localhost:19998/RHEL6-Server/i386/os/'],
                          'images': [{'path': 'images/pxeboot/vmlinuz',
                                       'type': 'kernel'},
                                      {'path': 'images/pxeboot/initrd.img',
                                       'type': 'initrd'}],
                          'arch': 'i386',
                          'osminor': '0',
                          'ks_meta': None}

        # Anything that was rolled on or before 20130606 should be considred legacy
        # The last release with this legacy style .treeinfo was Alpha-3
        self.x86_64_rhel7_alpha3_compose = {'arch': 'x86_64',
                                    'arches': [],
                                    'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                                                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
                                    'kernel_options': None,
                                    'kernel_options_post': None,
                                    'ks_meta': None,
                                    'name': 'RHEL-7.0-20120711.2',
                                    'osmajor': 'RedHatEnterpriseLinux7',
                                    'osminor': '0',
                                    'repos': [{'path': '', 'repoid': 'distro', 'type': 'distro'},
                                               {'path': 'addons/ScalableFileSystem',
                                                'repoid': 'ScalableFileSystem',
                                                'type': 'addon'},
                                               {'path': '../../../Workstation-optional/x86_64/os',
                                                'repoid': 'Workstation-optional',
                                                'type': 'optional'},
                                               {'path': '../../../Workstation-optional/x86_64/debuginfo/tree',
                                                'repoid': 'Workstation-optional-debuginfo',
                                                'type': 'debug'},
                                               {'path': '../../../Workstation/x86_64/os',
                                                'repoid': 'Workstation',
                                                'type': 'variant'},
                                               {'path': '../../../Workstation/x86_64/debuginfo/tree',
                                                'repoid': 'Workstation-debuginfo',
                                                'type': 'debug'}],
                                    'tags': [],
                                    'tree_build_time': '1342048152.161907',
                                    'urls': ['http://localhost:19998/RHEL7Alpha3/Workstation/x86_64/os/',
                                              'nfs://fake.example.com:/nfes/RHEL7Alpha3/Workstation/x86_64/os/',
                                              'nfs+iso://fake.example.com:/nfes/RHEL7Alpha3/Workstation/x86_64/isometric/'],
                                    'variant': 'Workstation'}

        self.s390x_rhel7_alpha3_compose= {'arch': 's390x',
                                   'arches': [],
                                   'images': [{'path': 'images/kernel.img', 'type': 'kernel'},
                                               {'path': 'images/initrd.img', 'type': 'initrd'}],
                                   'kernel_options': None,
                                   'kernel_options_post': None,
                                   'ks_meta': None,
                                   'name': 'RHEL-7.0-20120711.2',
                                   'osmajor': 'RedHatEnterpriseLinux7',
                                   'osminor': '0',
                                   'repos': [{'path': '', 'repoid': 'distro', 'type': 'distro'},
                                              {'path': '../../../Server-optional/s390x/os',
                                               'repoid': 'Server-optional',
                                               'type': 'optional'},
                                              {'path': '../../../Server-optional/s390x/debuginfo/tree',
                                               'repoid': 'Server-optional-debuginfo',
                                               'type': 'debug'},
                                              {'path': '../../../Server/s390x/os',
                                               'repoid': 'Server',
                                               'type': 'variant'},
                                              {'path': '../../../Server/s390x/debuginfo/tree',
                                               'repoid': 'Server-debuginfo',
                                               'type': 'debug'}],
                                   'tags': [],
                                   'tree_build_time': '1342048144.836192',
                                   'urls': ['http://localhost:19998/RHEL7Alpha3/Server/s390x/os/',
                                             'nfs://fake.example.com:/nfes/RHEL7Alpha3/Server/s390x/os/',
                                             'nfs+iso://fake.example.com:/nfes/RHEL7Alpha3/Server/s390x/isobar/'],
                                   'variant': 'Server'}

        self.ppc64_rhel7_alpha3_compose = { 'arch': 'ppc64',
                                     'arches': [],
                                     'images': [{'path': 'ppc/ppc64/vmlinuz', 'type': 'kernel'},
                                                 {'path': 'ppc/ppc64/initrd.img', 'type': 'initrd'}],
                                     'kernel_options': None,
                                     'kernel_options_post': None,
                                     'ks_meta': None,
                                     'name': 'RHEL-7.0-20120711.2',
                                     'osmajor': 'RedHatEnterpriseLinux7',
                                     'osminor': '0',
                                     'repos': [{'path': '', 'repoid': 'distro', 'type': 'distro'},
                                                {'path': '../../../Server-optional/ppc64/os',
                                                 'repoid': 'Server-optional',
                                                 'type': 'optional'},
                                                {'path': '../../../Server-optional/ppc64/debuginfo/tree',
                                                 'repoid': 'Server-optional-debuginfo',
                                                 'type': 'debug'},
                                                {'path': '../../../Server/ppc64/os',
                                                 'repoid': 'Server',
                                                 'type': 'variant'},
                                                {'path': '../../../Server/ppc64/debuginfo/tree',
                                                 'repoid': 'Server-debuginfo',
                                                 'type': 'debug'}],
                                     'tags': [],
                                     'tree_build_time': '1342048133.432813',
                                     'urls': ['http://localhost:19998/RHEL7Alpha3/Server/ppc64/os/',
                                               'nfs://fake.example.com:/nfes/RHEL7Alpha3/Server/ppc64/os/',
                                               'nfs+iso://fake.example.com:/nfes/RHEL7Alpha3/Server/ppc64/isore/'],
                                     'variant': 'Server'}

        self.x86_64_rhel7_client_compose = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': '../../../Client-optional/x86_64/os',
                        'repoid': 'Client-optional',
                        'type': 'optional'},
                       {'path': '../../../Client-optional/x86_64/debug/tree',
                        'repoid': 'Client-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../Client/x86_64/os',
                        'repoid': 'Client',
                        'type': 'variant'},
                       {'path': '../../../Client/x86_64/debug/tree',
                        'repoid': 'Client-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519626',
            'urls': ['http://localhost:19998/RHEL7/Client/x86_64/os/'],
            'variant': 'Client'}

        self.ppc64_rhel7_server_compose = {
            'arch': 'ppc64',
            'arches': [],
            'images': [{'path': 'ppc/ppc64/vmlinuz', 'type': 'kernel'},
                        {'path': 'ppc/ppc64/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': '../../../Server-optional/ppc64/os',
                        'repoid': 'Server-optional',
                        'type': 'optional'},
                       {'path': '../../../Server-optional/ppc64/debug/tree',
                        'repoid': 'Server-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../Server/ppc64/os',
                        'repoid': 'Server',
                        'type': 'variant'},
                       {'path': '../../../Server/ppc64/debug/tree',
                        'repoid': 'Server-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519647',
            'urls': ['http://localhost:19998/RHEL7/Server/ppc64/os/'],
            'variant': 'Server'}

        self.s390x_rhel7_server_compose = {
            'arch': 's390x',
            'arches': [],
            'images': [{'path': 'images/kernel.img', 'type': 'kernel'},
                        {'path': 'images/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': '../../../Server-optional/s390x/os',
                        'repoid': 'Server-optional',
                        'type': 'optional'},
                       {'path': '../../../Server-optional/s390x/debug/tree',
                        'repoid': 'Server-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../Server/s390x/os',
                        'repoid': 'Server',
                        'type': 'variant'},
                       {'path': '../../../Server/s390x/debug/tree',
                        'repoid': 'Server-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519659',
            'urls': ['http://localhost:19998/RHEL7/Server/s390x/os/'],
            'variant': 'Server'}

        self.x86_64_rhel7_computenode_compose = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': '../../../ComputeNode-optional/x86_64/os',
                        'repoid': 'ComputeNode-optional',
                        'type': 'optional'},
                       {'path': '../../../ComputeNode-optional/x86_64/debug/tree',
                        'repoid': 'ComputeNode-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../ComputeNode/x86_64/os',
                        'repoid': 'ComputeNode',
                        'type': 'variant'},
                       {'path': '../../../ComputeNode/x86_64/debug/tree',
                        'repoid': 'ComputeNode-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519636',
            'urls': ['http://localhost:19998/RHEL7/ComputeNode/x86_64/os/'],
            'variant': 'ComputeNode'}

        self.x86_64_rhel7_workstation_compose = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': '../../../Workstation-optional/x86_64/os',
                        'repoid': 'Workstation-optional',
                        'type': 'optional'},
                       {'path': '../../../Workstation-optional/x86_64/debug/tree',
                        'repoid': 'Workstation-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../Workstation/x86_64/os',
                        'repoid': 'Workstation',
                        'type': 'variant'},
                       {'path': '../../../Workstation/x86_64/debug/tree',
                        'repoid': 'Workstation-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519674',
            'urls': ['http://localhost:19998/RHEL7/Workstation/x86_64/os/'],
            'variant': 'Workstation'}

        self.x86_64_rhel7_server_compose = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-7.0-20130930.n.0',
            'osmajor': 'RedHatEnterpriseLinux7',
            'osminor': '0',
            'repos': [{'path': 'addons/HighAvailability',
                        'repoid': 'HighAvailability',
                        'type': 'addon'},
                       {'path': 'addons/LoadBalancer',
                        'repoid': 'LoadBalancer',
                        'type': 'addon'},
                       {'path': 'addons/ResilientStorage',
                        'repoid': 'ResilientStorage',
                        'type': 'addon'},
                       {'path': '../../../Server-optional/x86_64/os',
                        'repoid': 'Server-optional',
                        'type': 'optional'},
                       {'path': '../../../Server-optional/x86_64/debug/tree',
                        'repoid': 'Server-optional-debuginfo',
                        'type': 'debug'},
                       {'path': '../../../Server/x86_64/os',
                        'repoid': 'Server',
                        'type': 'variant'},
                       {'path': '../../../Server/x86_64/debug/tree',
                        'repoid': 'Server-debuginfo',
                        'type': 'debug'}],
            'tags': [],
            'tree_build_time': '1380519663',
            'urls': ['http://localhost:19998/RHEL7/Server/x86_64/os/'],
            'variant': 'Server'}

        # separate expected tree data are maintained for import from .treeinfo
        # and .composeinfo, since Fedora's composeingo has debuginfo information
        # but, .treeinfo doesn't. See the sample files in compose_layout/ for examples

        self.x86_64_f17 = {'osmajor': 'Fedora17',
                           'name': 'Fedora-17',
                           'tree_build_time': '1337720130.41',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [{'path': '../../../Everything/x86_64/os',
                                       'repoid': 'Fedora-Everything',
                                       'type': 'fedora'},
                                      {'path': '../debug', 'type': 'debug',
                                       'repoid': 'Fedora-debuginfo'}],
                           'variant': 'Fedora',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-17/GOLD/Fedora/x86_64/os/'],
                           'arch': 'x86_64',
                           'ks_meta': None}

        self.i386_f17 = {'osmajor': 'Fedora17',
                         'name': 'Fedora-17',
                         'tree_build_time': '1337720321.88',
                         'osminor': '0',
                         'tags': [],
                         'kernel_options_post': None,
                         'repos': [{'path': '../../../Everything/i386/os',
                                     'repoid': 'Fedora-Everything',
                                     'type': 'fedora'},
                                    {'path': '../debug', 'type': 'debug',
                                     'repoid': 'Fedora-debuginfo'}],
                         'variant': 'Fedora',
                         'kernel_options': None,
                         'images': [{'path': 'images/pxeboot/vmlinuz',
                                      'type': 'kernel'},
                                     {'path': 'images/pxeboot/initrd.img',
                                      'type': 'initrd'}],
                         'arches': [],
                         'urls': ['http://localhost:19998/F-17/GOLD/Fedora/i386/os/'],
                         'arch': 'i386',
                         'ks_meta': None}

        self.x86_64_f17_compose = {'osmajor': 'Fedora17',
                                   'name': 'Fedora-17',
                                   'tree_build_time': '1337720130.41',
                                   'osminor': '0',
                                   'tags': [],
                                   'kernel_options_post': None,
                                   'repos': [{'path': '../../../Everything/x86_64/os',
                                               'repoid': 'Fedora-Everything',
                                               'type': 'fedora'},
                                              {'path': '../../x86_64/debug', 'type': 'debug',
                                             'repoid': 'Fedora-debuginfo'}],
                                   'variant': 'Fedora',
                                   'kernel_options': None,
                                   'images': [{'path': 'images/pxeboot/vmlinuz',
                                                'type': 'kernel'},
                                               {'path': 'images/pxeboot/initrd.img',
                                                'type': 'initrd'}],
                                   'arches': [],
                                   'urls': ['http://localhost:19998/F-17/GOLD/Fedora/x86_64/os/'],
                                   'arch': 'x86_64',
                                   'ks_meta': None}


        self.i386_f17_compose = {'osmajor': 'Fedora17',
                                 'name': 'Fedora-17',
                                 'tree_build_time': '1337720321.88',
                                 'osminor': '0',
                                 'tags': [],
                                 'kernel_options_post': None,
                                 'repos': [{'path': '../../../Everything/i386/os',
                                             'repoid': 'Fedora-Everything',
                                             'type': 'fedora'},
                                            {'path': '../../i386/debug', 'type': 'debug',
                                             'repoid': 'Fedora-debuginfo'}],
                                 'variant': 'Fedora',
                                 'kernel_options': None,
                                 'images': [{'path': 'images/pxeboot/vmlinuz',
                                              'type': 'kernel'},
                                             {'path': 'images/pxeboot/initrd.img',
                                              'type': 'initrd'}],
                                 'arches': [],
                                 'urls': ['http://localhost:19998/F-17/GOLD/Fedora/i386/os/'],
                                 'arch': 'i386',
                                 'ks_meta': None}


        self.x86_64_f18 = {'osmajor': 'Fedora18',
                           'name': 'Fedora-18',
                           'tree_build_time': '1357761579.49',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [{'path': '../../../Everything/x86_64/os',
                                       'repoid': 'Fedora-Everything',
                                       'type': 'fedora'},
                                      {'path': '../debug', 'type': 'debug',
                                       'repoid': 'Fedora-debuginfo'}],
                           'variant': 'Fedora',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-18/GOLD/Fedora/x86_64/os/'],
                           'arch': 'x86_64',
                           'ks_meta': None}

        self.i386_f18 = {'osmajor': 'Fedora18',
                         'name': 'Fedora-18',
                         'tree_build_time': '1357759821.15',
                         'osminor': '0',
                         'tags': [],
                         'kernel_options_post': None,
                         'repos': [{'path': '../../../Everything/i386/os',
                                     'repoid': 'Fedora-Everything',
                                     'type': 'fedora'},
                                    {'path': '../debug', 'type': 'debug',
                                     'repoid': 'Fedora-debuginfo'}],
                         'variant': 'Fedora',
                         'kernel_options': None,
                         'images': [{'path': 'images/pxeboot/vmlinuz',
                                      'type': 'kernel'},
                                     {'path': 'images/pxeboot/initrd.img',
                                      'type': 'initrd'}],
                         'arches': [],
                         'urls': ['http://localhost:19998/F-18/GOLD/Fedora/i386/os/',
                                   'nfs://fake.example.com:/nfs/F-18/GOLD/Fedora/i386/os/',
                                   'nfs+iso://fake.example.com:/nfs/F-18/GOLD/Fedora/i386/iso/'],
                         'arch': 'i386',
                         'ks_meta': None}


        self.x86_64_f18_compose = {'osmajor': 'Fedora18',
                                   'name': 'Fedora-18',
                                   'tree_build_time': '1357761579.49',
                                   'osminor': '0',
                                   'tags': [],
                                   'kernel_options_post': None,
                                   'repos': [{'path': '../../../Everything/x86_64/os',
                                               'repoid': 'Fedora-Everything',
                                               'type': 'fedora'},
                                              {'path': '../../x86_64/debug', 'type': 'debug',
                                               'repoid': 'Fedora-debuginfo'}],
                                   'variant': 'Fedora',
                                   'kernel_options': None,
                                   'images': [{'path': 'images/pxeboot/vmlinuz',
                                                'type': 'kernel'},
                                               {'path': 'images/pxeboot/initrd.img',
                                                'type': 'initrd'}],
                                   'arches': [],
                                   'urls': ['http://localhost:19998/F-18/GOLD/Fedora/x86_64/os/'],
                                   'arch': 'x86_64',
                                   'ks_meta': None}


        self.i386_f18_compose = {'osmajor': 'Fedora18',
                                 'name': 'Fedora-18',
                                 'tree_build_time': '1357759821.15',
                                 'osminor': '0',
                                 'tags': [],
                                 'kernel_options_post': None,
                                 'repos': [{'path': '../../../Everything/i386/os',
                                             'repoid': 'Fedora-Everything',
                                             'type': 'fedora'},
                                            {'path': '../../i386/debug', 'type': 'debug',
                                             'repoid': 'Fedora-debuginfo'}],
                                 'variant': 'Fedora',
                                 'kernel_options': None,
                                 'images': [{'path': 'images/pxeboot/vmlinuz',
                                              'type': 'kernel'},
                                             {'path': 'images/pxeboot/initrd.img',
                                              'type': 'initrd'}],
                                 'arches': [],
                                 'urls': ['http://localhost:19998/F-18/GOLD/Fedora/i386/os/'],
                                 'arch': 'i386',
                                 'ks_meta': None}

        self.i386_fedora_rawhide = {'osmajor': 'Fedorarawhide',
                                    'name': 'Fedora-rawhide-20130905',
                                    'tree_build_time': '1378389545.99',
                                    'osminor': '0',
                                    'tags': [],
                                    'kernel_options_post': None,
                                    'repos': [{'path': '.', 'type': 'variant',
                                                'repoid': 'Fedora'},
                                               {'path': '../../i386/debug', 'type': 'debug',
                                                'repoid': 'Fedora-debuginfo'}],
                                    'variant': 'Fedora',
                                    'kernel_options': None,
                                    'images': [{'path': 'images/pxeboot/vmlinuz',
                                                 'type': 'kernel'},
                                                {'path': 'images/pxeboot/initrd.img',
                                                 'type': 'initrd'}],
                                    'arches': [],
                                    'urls': ['http://localhost:19998/Fedora-rawhide/i386/os/'],
                                    'arch': 'i386',
                                    'ks_meta': None}

        self.x86_64_fedora_rawhide = {'osmajor': 'Fedorarawhide',
                                    'name': 'Fedora-rawhide-20130905',
                                    'tree_build_time': '1378389431.7',
                                    'osminor': '0',
                                    'tags': [],
                                    'kernel_options_post': None,
                                    'repos': [{'path': '.', 'type': 'variant',
                                                'repoid': 'Fedora'},
                                               {'path': '../../x86_64/debug', 'type': 'debug',
                                                'repoid': 'Fedora-debuginfo'}],
                                    'variant': 'Fedora',
                                    'kernel_options': None,
                                    'images': [{'path': 'images/pxeboot/vmlinuz',
                                                 'type': 'kernel'},
                                                {'path': 'images/pxeboot/initrd.img',
                                                 'type': 'initrd'}],
                                    'arches': [],
                                    'urls': ['http://localhost:19998/Fedora-rawhide/x86_64/os/'],
                                    'arch': 'x86_64',
                                    'ks_meta': None}

        self.armhfp_fedora_rawhide = {'osmajor': 'Fedorarawhide',
                                      'name': 'Fedora-rawhide-20130905',
                                      'tree_build_time': '1378390877.19',
                                      'osminor': '0',
                                      'tags': [],
                                      'kernel_options_post': None,
                                      'repos': [{'path': '.', 'type': 'variant',
                                                'repoid': 'Fedora'},
                                                 {'path': '../../armhfp/debug', 'type': 'debug',
                                                  'repoid': 'Fedora-debuginfo'}],
                                      'variant': 'Fedora',
                                    'kernel_options': None,
                                      'images': [{'path': 'images/pxeboot/vmlinuz',
                                                   'type': 'kernel'},
                                                  {'path': 'images/pxeboot/initrd.img',
                                                   'type': 'initrd'},
                                                  {'path': 'images/pxeboot/uImage',
                                                   'type': 'uimage'},
                                                  {'path': 'images/pxeboot/uInitrd',
                                                   'type': 'uinitrd'},],
                                      'arches': [],
                                      'urls': ['http://localhost:19998/Fedora-rawhide/armhfp/os/'],
                                      'arch': 'armhfp',
                                      'ks_meta': None}

        self.x86_64_rhel6_naked =  {'arch': 'x86_64',
                                    'arches': ['x86_64'],
                                    'images': [{'path': '/RHEL-6-Server-RHEV/6.4/6.4.1.1/vmlinuz0',
                                                 'type': 'kernel'},
                                                {'path': '/RHEL-6-Server-RHEV/6.4/6.4.1.1/initrd0.img',
                                                 'type': 'initrd'}],
                                    'kernel_options': None,
                                    'kernel_options_post': None,
                                    'ks_meta': None,
                                    'name': 'RHEVH-6.4-20130318.1',
                                    'osmajor': 'RHEVH6',
                                    'osminor': '4',
                                    'repos': [],
                                    'tags': [],
                                    'tree_build_time': 1366007531.817827,
                                    'urls': ['http://localhost:19998/RHEL-6-Server-RHEV/6.4/6.4.1.1/'],
                                    'variant': 'Server'}

        self.x86_64_centos5 = {
            'osmajor': 'CentOS5',
            'osminor': '10',
            'name': 'CentOS-5.10',
            'variant': '',
            'tree_build_time': '1381776735.2',
            'tags': [],
            'repos': [
                {'path': '.', 'repoid': 'distro', 'type': 'distro'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/centos/5.10/os/x86_64/'],
            'arch': 'x86_64',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }
        self.i386_centos5 = {
            'osmajor': 'CentOS5',
            'osminor': '10',
            'name': 'CentOS-5.10',
            'variant': '',
            'tree_build_time': '1381777520.0',
            'tags': [],
            'repos': [
                {'path': '.', 'repoid': 'distro', 'type': 'distro'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/centos/5.10/os/i386/'],
            'arch': 'i386',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }

        self.x86_64_centos6 = {
            'osmajor': 'CentOS6',
            'osminor': '5',
            'name': 'CentOS-6.5',
            'variant': '',
            'tree_build_time': '1385726532.68',
            'tags': [],
            'repos': [
                {'path': '.', 'repoid': 'distro', 'type': 'distro'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/centos/6.5/os/x86_64/'],
            'arch': 'x86_64',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }
        self.i386_centos6 = {
            'osmajor': 'CentOS6',
            'osminor': '5',
            'name': 'CentOS-6.5',
            'variant': '',
            'tree_build_time': '1385726461.69',
            'tags': [],
            'repos': [
                {'path': '.', 'repoid': 'distro', 'type': 'distro'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/centos/6.5/os/i386/'],
            'arch': 'i386',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }

        self.x86_64_centos7 = {
            'osmajor': 'CentOS7',
            'osminor': '0',
            'name': 'CentOS-7',
            'variant': '',
            'tree_build_time': '1404489568.06',
            'tags': [],
            'repos': [
                {'path': '.', 'repoid': 'distro', 'type': 'distro'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/centos/7.0.1406/os/x86_64/'],
            'arch': 'x86_64',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }

        self.rhs2 = {
            'osmajor': 'RedHatStorage2',
            'osminor': '0',
            'name': 'RHS-2.0-20120621.2',
            'variant': 'RHS',
            'tree_build_time': '1340281615.186246',
            'tags': [],
            'repos': [
                {'path': 'RHS', 'repoid': 'RHS', 'type': 'variant'},
                {'path': '../debug', 'repoid': 'debuginfo', 'type': 'debug'},
            ],
            'images': [
                {'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'},
            ],
            'arches': [],
            'urls': ['http://localhost:19998/RHS-2.0/x86_64/os/'],
            'arch': 'x86_64',
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
        }

        self.x86_64_f21 = {'osmajor': 'Fedora-Server21',
                           'name': 'Fedora-Server-21',
                           'tree_build_time': '1417653911.68',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [
                               {'path': '.',
                                'type': 'variant',
                                'repoid': 'Fedora'},
                               {'path': '../../../Everything/x86_64/os',
                                'repoid': 'Fedora-Everything',
                                'type': 'fedora'},
                               {'path': '../../x86_64/debug', 'type': 'debug',
                                'repoid': 'Server-debuginfo'}],
                           'variant': 'Server',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-21/Server/x86_64/os/'],
                           'arch': 'x86_64',
                           'ks_meta': None}

        self.i386_f21 = {'osmajor': 'Fedora-Server21',
                         'name': 'Fedora-Server-21',
                         'tree_build_time': '1417650931.44',
                         'osminor': '0',
                         'tags': [],
                         'kernel_options_post': None,
                         'repos': [
                             {'path': '.',
                              'type': 'variant',
                              'repoid': 'Fedora'},
                             {'path': '../../../Everything/i386/os',
                              'repoid': 'Fedora-Everything',
                              'type': 'fedora'},
                             {'path': '../../i386/debug', 'type': 'debug',
                              'repoid': 'Server-debuginfo'}],
                         'variant': 'Server',
                         'kernel_options': None,
                         'images': [{'path': 'images/pxeboot/vmlinuz',
                                      'type': 'kernel'},
                                     {'path': 'images/pxeboot/initrd.img',
                                      'type': 'initrd'}],
                         'arches': [],
                         'urls': ['http://localhost:19998/F-21/Server/i386/os/'],
                         'arch': 'i386',
                         'ks_meta': None}

        self.armhfp_f21 = {'osmajor': 'Fedora-Server21',
                           'name': 'Fedora-Server-21',
                           'tree_build_time': '1417645512.96',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [
                               {'path': '.',
                                'type': 'variant',
                                'repoid': 'Fedora'},
                               {'path': '../../../Everything/armhfp/os',
                                'repoid': 'Fedora-Everything',
                                'type': 'fedora'},
                               {'path': '../../armhfp/debug',
                                'type': 'debug',
                                'repoid': 'Server-debuginfo'}],
                           'variant': 'Server',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'},
                                       {'path': 'images/pxeboot/uImage',
                                        'type': 'uimage'},
                                       {'path': 'images/pxeboot/uInitrd',
                                        'type': 'uinitrd'},
                                       {'path': 'images/pxeboot/vmlinuz-lpae',
                                        'type': 'kernel',
                                        'kernel_type': 'lpae'},
                                       {'path': 'images/pxeboot/uImage-lpae',
                                        'type': 'uimage',
                                        'kernel_type': 'lpae'},
                                       {'path': 'images/pxeboot/initrd-lpae.img',
                                        'type': 'initrd',
                                        'kernel_type': 'lpae'},
                                       {'path': 'images/pxeboot/uInitrd-lpae',
                                        'type': 'uinitrd',
                                        'kernel_type': 'lpae'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-21/Server/armhfp/os/'],
                           'arch': 'armhfp',
                           'ks_meta': None}

        self.x86_64_f25 = {'osmajor': 'Fedora25',
                           'name': 'Fedora-25',
                           'tree_build_time': '1479239952',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [
                               {'path': '.',
                                'type': 'variant',
                                'repoid': 'Fedora'},
                               {'path': '../../../Everything/x86_64/os',
                                'repoid': 'Fedora-Everything',
                                'type': 'fedora'},
                               {'path': '../debug', 'type': 'debug',
                                'repoid': 'Fedora-debuginfo'}],
                           'variant': 'Server',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-25/Server/x86_64/os/'],
                           'arch': 'x86_64',
                           'ks_meta': None}

        self.i386_f25 = {'osmajor': 'Fedora25',
                         'name': 'Fedora-25',
                         'tree_build_time': '1479239942',
                         'osminor': '0',
                         'tags': [],
                         'kernel_options_post': None,
                         'repos': [
                             {'path': '.',
                              'type': 'variant',
                              'repoid': 'Fedora'},
                             {'path': '../../../Everything/i386/os',
                              'repoid': 'Fedora-Everything',
                              'type': 'fedora'},
                             {'path': '../debug', 'type': 'debug',
                              'repoid': 'Fedora-debuginfo'}],
                         'variant': 'Server',
                         'kernel_options': None,
                         'images': [{'path': 'images/pxeboot/vmlinuz',
                                      'type': 'kernel'},
                                     {'path': 'images/pxeboot/initrd.img',
                                      'type': 'initrd'}],
                         'arches': [],
                         'urls': ['http://localhost:19998/F-25/Server/i386/os/'],
                         'arch': 'i386',
                         'ks_meta': None}

        self.armhfp_f25 = {'osmajor': 'Fedora25',
                           'name': 'Fedora-25',
                           'tree_build_time': '1479239938',
                           'osminor': '0',
                           'tags': [],
                           'kernel_options_post': None,
                           'repos': [
                               {'path': '.',
                                'type': 'variant',
                                'repoid': 'Fedora'},
                               {'path': '../../../Everything/armhfp/os',
                                'repoid': 'Fedora-Everything',
                                'type': 'fedora'},
                               {'path': '../debug',
                                'type': 'debug',
                                'repoid': 'Fedora-debuginfo'}],
                           'variant': 'Server',
                           'kernel_options': None,
                           'images': [{'path': 'images/pxeboot/vmlinuz',
                                        'type': 'kernel'},
                                       {'path': 'images/pxeboot/initrd.img',
                                        'type': 'initrd'}],
                           'arches': [],
                           'urls': ['http://localhost:19998/F-25/Server/armhfp/os/'],
                           'arch': 'armhfp',
                           'ks_meta': None}

        self.x86_64_rhel8 = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-8.0-20180531.2',
            'osmajor': 'RedHatEnterpriseLinux8',
            'osminor': '0',
            'repos': [
                {'path': '../../../BaseOS/x86_64/os',
                 'repoid': 'BaseOS',
                 'type': 'variant'},
                {'path': '../../../BaseOS/x86_64/debug/tree',
                 'repoid': 'BaseOS-debuginfo',
                 'type': 'debug'},
                {'path': '../../../../8.0-AppStream-Alpha/AppStream/x86_64/os',
                 'repoid': 'AppStream',
                 'type': 'variant'},
                {'path': '../../../../8.0-AppStream-Alpha/AppStream/x86_64/debug/tree',
                 'repoid': 'AppStream-debuginfo',
                 'type': 'debug'},
            ],
            'tags': ['Alpha-1.2'],
            'tree_build_time': '1523757763',
            'urls': ['http://localhost:19998/RHEL8Alpha/RHT/8.0-Alpha/BaseOS/x86_64/os/'],
            'variant': 'BaseOS',
        }

        self.x86_64_rhel8_unified_partner_compose = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-8.0-20180531.2',
            'osmajor': 'RedHatEnterpriseLinux8',
            'osminor': '0',
            'repos': [
                {'path': '../../../AppStream/x86_64/os',
                 'repoid': 'AppStream',
                 'type': 'variant'},
                {'path': '../../../AppStream/x86_64/debug/tree',
                 'repoid': 'AppStream-debuginfo',
                 'type': 'debug'},
                {'path': '../../../BaseOS/x86_64/os',
                 'repoid': 'BaseOS',
                 'type': 'variant'},
                {'path': '../../../BaseOS/x86_64/debug/tree',
                 'repoid': 'BaseOS-debuginfo',
                 'type': 'debug'},
            ],
            'tags': ['Alpha-1.2'],
            'tree_build_time': '1523757763',
            'urls': ['http://localhost:19998/RHEL8Alpha/Unified/RHEL-8.0-20180531.2/compose/BaseOS/x86_64/os/'],
            'variant': 'BaseOS',
        }

        self.x86_64_rhel8_partner = {
            'arch': 'x86_64',
            'arches': [],
            'images': [{'path': 'images/pxeboot/vmlinuz', 'type': 'kernel'},
                        {'path': 'images/pxeboot/initrd.img', 'type': 'initrd'}],
            'kernel_options': None,
            'kernel_options_post': None,
            'ks_meta': None,
            'name': 'RHEL-8.0-20180531.2',
            'osmajor': 'RedHatEnterpriseLinux8',
            'osminor': '0',
            'repos': [
                {'path': '../../../BaseOS/x86_64/os',
                 'repoid': 'BaseOS',
                 'type': 'variant'},
                {'path': '../../../BaseOS/x86_64/debug/tree',
                 'repoid': 'BaseOS-debuginfo',
                 'type': 'debug'},
                {'path': '../../../../../AppStream-8.0-20180531.0/compose/AppStream/x86_64/os',
                 'repoid': 'AppStream',
                 'type': 'variant'},
                {'path': '../../../../../AppStream-8.0-20180531.0/compose/AppStream/x86_64/debug/tree',
                 'repoid': 'AppStream-debuginfo',
                 'type': 'debug'},
            ],
            'tags': ['Alpha-1.2'],
            'tree_build_time': '1523757763',
            'urls': ['http://localhost:19998/RHEL8Alpha/Partners/RHEL-8.0-20180531.2/compose/BaseOS/x86_64/os/'],
            'variant': 'BaseOS',
        }

        self.x86_64_rhvh43 = {
            "arch": "x86_64",
            "arches": [],
            "images": [
                {
                    "path": "images/pxeboot/vmlinuz",
                    "type": "kernel"
                },
                {
                    "path": "images/pxeboot/initrd.img",
                    "type": "initrd"
                }
            ],
            "kernel_options": " inst.stage2={}".format(urllib.parse.urljoin(
                self.distro_url, 'RHVH4/RHVH-4.3-20200323.0/compose/RHVH/x86_64/os')),
            "kernel_options_post": None,
            "ks_meta": " autopart_type=thinp liveimg=Packages/redhat-virtualization-host-image-update-1.0.0-1.noarch.rpm ks_keyword=inst.ks",
            "name": "RHVH-4.3-20200323.0",
            "osmajor": "RHVH4",
            "osminor": "3",
            "repos": [
                {
                    "path": "../../../RHVH/x86_64/os",
                    "repoid": "RHVH",
                    "type": "variant"
                },
                {
                    "path": "../../../RHVH/x86_64/debug/tree",
                    "repoid": "RHVH-debuginfo",
                    "type": "debug"
                }
            ],
            "tags": [
                "RC-20200323.0"
            ],
            "tree_build_time": "1584961599",
            "urls": [
                "{}".format(urllib.parse.urljoin(self.distro_url, 'RHVH4/RHVH-4.3-20200323.0/compose/RHVH/x86_64/os/'))
            ],
            "variant": "RHVH"
        }

    def _run_import(self, import_args):
        p = subprocess.Popen(import_args,
                             stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE,
                             env=dict(list(os.environ.items()) + [('PYTHONUNBUFFERED', '1')]))
        stdout, stderr = p.communicate()
        stderr = ensure_text(stderr, errors='replace')
        if p.returncode:
            raise TreeImportError(import_args, p.returncode, stderr)
        json_trees = stdout.splitlines()
        trees = [json.loads(t) for t in json_trees]
        return trees, stderr

    def dry_run_import_trees(self, additional_import_args):
        trees, stderr = self._run_import(
                [sys.executable, _command, '--debug', '--json', '--dry-run']
                + additional_import_args)
        print(stderr)
        # check logging is working correctly
        self.assertIn('Dry Run only', stderr)
        self.assertIn('Attempting to import: ', stderr)
        # return dumped JSON tree info
        return trees

    def import_trees(self, additional_import_args):
        trees, stderr = self._run_import(
                [sys.executable, _command, '--debug', '--json']
                + additional_import_args)
        # check logging is working correctly
        self.assertIn('Attempting to import: ', stderr)
        # return dumped JSON tree info
        return trees

    def test_invalid_arch(self):
        rhel7_trees = self.dry_run_import_trees(['--arch', 'i386', '--arch', 'x86_64',
            '%sRHEL7Alpha3/' % self.distro_url])
        self.assertEqual(len(rhel7_trees), 4)

        f18_trees = self.dry_run_import_trees(['--arch', 'CISC', '--arch', 'x86_64',
            '%sF-18/GOLD/Fedora' % self.distro_url])
        self.assertEqual(len(f18_trees), 1)

        rhel6_trees = self.dry_run_import_trees(['--arch', 'AVR', '--arch', 'x86_64',
            '%sRHEL6-Server/' % self.distro_url])
        self.assertEqual(len(rhel6_trees), 1)

        rhel5_trees = self.dry_run_import_trees(['--arch', 'RISC', '--arch', 'x86_64',
            '%sRHEL5-Server/' % self.distro_url])
        self.assertEqual(len(rhel5_trees), 1)

    def test_rhel6_naked_import(self):
        trees = self.dry_run_import_trees(['%sRHEL-6-Server-RHEV/6.4/6.4.1.1/' % \
            self.distro_url, "--name", "RHEVH-6.4-20130318.1", "--family", \
            "RHEVH", "--variant", "Server", "--version", "6.4", "--kernel", \
            "/RHEL-6-Server-RHEV/6.4/6.4.1.1/vmlinuz0", "--initrd", \
            "/RHEL-6-Server-RHEV/6.4/6.4.1.1/initrd0.img", "--arch", "x86_64"])
        self.assertEqual(len(trees), 1)
        tree = trees[0]
        # Naked imports return the current time
        tree['tree_build_time'] = 1366007531.817827
        self.assertEqual(tree, self.x86_64_rhel6_naked)

    def test_rhel5_tree_import_compose(self):
        trees = self.dry_run_import_trees(['%sRHEL5-Server/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_rhel5, self.x86_64_rhel5])

    def test_rhel6_tree_import_compose(self):
        trees = self.dry_run_import_trees(['%sRHEL6-Server/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_rhel6, self.x86_64_rhel6])

    def test_rhel5_tree_import_tree(self):
        trees = self.dry_run_import_trees(['%sRHEL5-Server/i386/os/'
            % self.distro_url])
        self.assertEqual(len(trees), 1)
        tree = trees.pop()
        # See https://bugzilla.redhat.com/show_bug.cgi?id=910243
        # The following is actually a bug, but current behaviour
        # if there is no 'name' in .treeinfo's [general] section
        self.i386_rhel5['name'] = 'RedHatEnterpriseLinuxServer-5.9'
        self.assertEqual(tree, self.i386_rhel5)

    def test_rhel5_tree_import_tree_with_iso(self):
        trees = self.dry_run_import_trees(['%sRHEL5-Server/i386/os/'
            % self.distro_url, 'nfs://fake.example.com:/nfs/RHEL5-Server/i386/os/'])
        self.assertEqual(len(trees), 1)
        tree = trees.pop()
        # See https://bugzilla.redhat.com/show_bug.cgi?id=910243
        # The following is actually a bug, but current behaviour
        # if there is no 'name' in .treeinfo's [general] section
        self.i386_rhel5['name'] = 'RedHatEnterpriseLinuxServer-5.9'
        self.i386_rhel5['urls']. \
            extend(['nfs://fake.example.com:/nfs/RHEL5-Server/i386/os/',
                'nfs+iso://fake.example.com:/nfs/RHEL5-Server/i386/iso/'])
        self.assertEqual(tree, self.i386_rhel5)

    def test_rhel6_import_tree_with_iso(self):
        trees = self.dry_run_import_trees(['%sRHEL6-Server/x86_64/os/'
            % self.distro_url,
            'nfs://invalid.example.com/RHEL6-Server/x86_64/os/'])
        self.assertEqual(len(trees), 1)
        tree = trees.pop()
        # See https://bugzilla.redhat.com/show_bug.cgi?id=910243
        # The following is actually a bug, but current behaviour
        # if there is no 'name' in .treeinfo's [general] section
        self.x86_64_rhel6['name'] = 'RedHatEnterpriseLinux-6.0'
        self.x86_64_rhel6['urls'].extend(
            ['nfs://invalid.example.com/RHEL6-Server/x86_64/os/',
            'nfs+iso://invalid.example.com/RHEL6-Server/x86_64/iso/'])
        self.assertEqual(tree, self.x86_64_rhel6)

    def test_rhel6_tree_import_tree(self):
        trees = self.dry_run_import_trees(['%sRHEL6-Server/x86_64/os/'
            % self.distro_url])
        self.assertEqual(len(trees), 1)
        tree = trees.pop()
        # See https://bugzilla.redhat.com/show_bug.cgi?id=910243
        # The following is actually a bug, but current behaviour
        # if there is no 'name' in .treeinfo's [general] section
        self.x86_64_rhel6['name'] = 'RedHatEnterpriseLinux-6.0'
        self.assertEqual(tree, self.x86_64_rhel6)

    def test_rhel7_tree_import_compose(self):
        trees = self.dry_run_import_trees(['%sRHEL7/'% self.distro_url])
        self.assertTrue(len(trees) == 6)
        self.assertItemsEqual(trees, [self.x86_64_rhel7_server_compose,
            self.x86_64_rhel7_client_compose, self.ppc64_rhel7_server_compose,
            self.s390x_rhel7_server_compose,
            self.x86_64_rhel7_computenode_compose,
            self.x86_64_rhel7_workstation_compose])

    def test_rhel7_alpha3_tree_import_compose_with_iso(self):
        trees = self.dry_run_import_trees(['%sRHEL7Alpha3/'% self.distro_url,
            'nfs://fake.example.com:/nfes/RHEL7Alpha3/'])

        self.assertEqual(len(trees), 6)
        for tree in trees:
            if tree['arch'] == 'x86_64':
                x86_64_tree = tree
            if tree['arch'] == 's390x':
                s390x_tree = tree
            if tree['arch'] == 'ppc64':
                ppc64_tree = tree

        self.assertEqual(x86_64_tree, self.x86_64_rhel7_alpha3_compose)
        self.assertEqual(s390x_tree, self.s390x_rhel7_alpha3_compose)
        self.assertEqual(ppc64_tree, self.ppc64_rhel7_alpha3_compose)

    def test_f17_tree_import_i386(self):

        trees = self.dry_run_import_trees(['%sF-17/GOLD/Fedora/i386/os'
                                    % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_f17])

    def test_f17_tree_import_x86_64(self):

        trees = self.dry_run_import_trees(['%sF-17/GOLD/Fedora/x86_64/os'
                                    % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_f17])

    def test_f17_tree_import_compose(self):

        trees = self.dry_run_import_trees(['%sF-17/GOLD/Fedora/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_f17_compose, self.x86_64_f17_compose])

    def test_f18_tree_import_i386_with_iso(self):

        trees = self.dry_run_import_trees(
            ['%sF-18/GOLD/Fedora/i386/os' % self.distro_url,
            'nfs://fake.example.com:/nfs/F-18/GOLD/Fedora/i386/os'])
        self.assertItemsEqual(trees, [self.i386_f18])

    def test_f18_tree_import_x86_64(self):

        trees = self.dry_run_import_trees(['%sF-18/GOLD/Fedora/x86_64/os'
            % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_f18])

    def test_f18_tree_import_compose(self):

        trees = self.dry_run_import_trees(['%sF-18/GOLD/Fedora/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_f18_compose, self.x86_64_f18_compose])

    def test_f21_server_tree_import_compose(self):

        trees = self.dry_run_import_trees(['%sF-21/Server/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_f21, self.x86_64_f21, self.armhfp_f21])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1412487
    def test_f25_tree_import_compose(self):
        trees = self.dry_run_import_trees(['%sF-25/' % self.distro_url])
        self.assertIn(self.i386_f25, trees)
        self.assertIn(self.x86_64_f25, trees)
        self.assertIn(self.armhfp_f25, trees)
        # There will also be Cloud, Workstation, and Everything trees
        # which we are not asserting here.

    def _rawhide_treeinfo(self, compose_tree):
        # "derive" the expected treeinfo data from the
        # composeinfo data
        compose_tree['name'] = 'Fedora-rawhide'
        compose_tree['variant'] = ''
        for repo in compose_tree['repos']:
            if repo['type'] == 'debug':
                repo['path'] = '../debug'

        return compose_tree

    def test_fedora_rawhide_tree_import_i386(self):

        trees = self.dry_run_import_trees(['%sFedora-rawhide/i386/os'
                                           % self.distro_url])
        expected_tree = self._rawhide_treeinfo(
            compose_tree = deepcopy(self.i386_fedora_rawhide))
        self.assertItemsEqual(trees, [expected_tree])

    def test_fedora_rawhide_tree_import_x86_64(self):

        trees = self.dry_run_import_trees(['%sFedora-rawhide/x86_64/os'
                                           % self.distro_url])
        expected_tree = self._rawhide_treeinfo(
            compose_tree = deepcopy(self.x86_64_fedora_rawhide))
        self.assertItemsEqual(trees, [expected_tree])

    def test_fedora_rawhide_tree_import_armhfp(self):

        trees = self.dry_run_import_trees(['%sFedora-rawhide/armhfp/os'
                                           % self.distro_url])
        expected_tree = self._rawhide_treeinfo(
            compose_tree = deepcopy(self.armhfp_fedora_rawhide))
        self.assertItemsEqual(trees, [expected_tree])

    def test_fedora_rawhide_import_compose(self):

        trees = self.dry_run_import_trees(['%sFedora-rawhide/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_fedora_rawhide,
                self.x86_64_fedora_rawhide, self.armhfp_fedora_rawhide])

    def test_centos5_tree_import_i386(self):
        trees = self.dry_run_import_trees(['%scentos/5.10/os/i386' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_centos5])

    def test_centos5_tree_import_x86_64(self):
        trees = self.dry_run_import_trees(['%scentos/5.10/os/x86_64' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_centos5])

    def test_centos6_tree_import_i386(self):
        trees = self.dry_run_import_trees(['%scentos/6.5/os/i386' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_centos6])

    def test_centos6_tree_import_x86_64(self):
        trees = self.dry_run_import_trees(['%scentos/6.5/os/x86_64' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_centos6])

    def test_centos7_tree_import_x86_64(self):
        trees = self.dry_run_import_trees(['%scentos/7.0.1406/os/x86_64' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_centos7])

    def test_rhs2_compose_import(self):
        trees = self.dry_run_import_trees(['%sRHS-2.0' % self.distro_url])
        self.assertItemsEqual(trees, [self.rhs2])

    def test_rhs2_tree_import(self):
        trees = self.dry_run_import_trees(['%sRHS-2.0/x86_64/os' % self.distro_url])
        # See https://bugzilla.redhat.com/show_bug.cgi?id=910243
        # The following is actually a bug, but current behaviour
        # if there is no 'name' in .treeinfo's [general] section
        self.rhs2['name'] = 'RedHatStorage-2.0'
        self.assertItemsEqual(trees, [self.rhs2])

    def test_selective_compose_import(self):
        trees = self.dry_run_import_trees(['--arch', 'i386',
            '%sRHEL6-Server/' % self.distro_url])
        self.assertItemsEqual(trees, [self.i386_rhel6])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1140995
    def test_incomplete_compose(self):
        # We are importing a compose that is only selectively synced. Only
        # x86_64 Server should be imported, and missing add-on repos (SAP and
        # SAPHANA) should be skipped.
        trees = self.dry_run_import_trees(['%sRHEL-6.6-incomplete' % self.distro_url,
                '--ignore-missing-tree-compose'])
        self.assertItemsEqual(trees, [self.x86_64_rhel66_server_nosap])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1140999
    def test_tags_from_composeinfo(self):
        # At least some RHEL6.6 composes have a label in .composeinfo but not
        # .treeinfo (whether intentionally or not).
        trees = self.dry_run_import_trees(['%sRHEL-6.6-incomplete' % self.distro_url,
                '--ignore-missing-tree-compose'])
        self.assertEqual(trees[0]['tags'], ['Beta-1.1'])

    #https://bugzilla.redhat.com/show_bug.cgi?id=907242
    def test_cannot_import_osmajor_existing_alias(self):
        trees = self.import_trees(['%sRHEL6-Server/' % self.distro_url])
        self.assertEqual(len(trees), 2) # Expecting two trees

        # set an alias
        myalias = 'RHEL6'
        with session.begin():
            distro1 = OSMajor.by_name('RedHatEnterpriseLinux6')
            distro1.alias = myalias
            self.assertTrue(distro1.alias is myalias)

        # import the same tree with osmajor same as myalias
        # beaker-import constructs the osmajor from family name and version
        # so, we just supply RHEL (and the osmajor will be RHEL6)
        try:
            trees = self.import_trees(['--family', 'RHEL',
                                        '%sRHEL6-Server/' % self.distro_url])
            self.fail('Must fail or die')
        except TreeImportError as e:
            self.assertTrue('Cannot import distro as RHEL6: '
                         'it is configured as an alias for RedHatEnterpriseLinux6' in
                         e.stderr_output, e.stderr_output)

    def test_rhel8_import(self):
        trees = self.dry_run_import_trees(['%sRHEL8Alpha/RHT/8.0-Alpha/' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_rhel8])

    def test_preserve_install_options(self):
        trees = self.dry_run_import_trees([
            '--preserve-install-options',
            '%sRHEL8Alpha/RHT/8.0-Alpha/' % self.distro_url])
        for key in ('kernel_options', 'kernel_options_post', 'ks_meta'):
            del self.x86_64_rhel8[key]
        # Verify that we do not have any of our Install Option values in the dictionary
        self.assertItemsEqual(trees, [self.x86_64_rhel8])

    def test_preserve_install_options_with_install_opt_fail(self):
        # import the tree with --preserve-install-options and one of --kopt,
        # --kopts-post, or --ks-meta. This should fail.
        for opt_name, key_name in (
             ('--kopts', 'kernel_options'),
             ('--kopts-post', 'kernel_options_post'),
             ('--ks-meta', 'ks_meta')
        ):
            try:
                self.dry_run_import_trees([
                    '--preserve-install-options',
                    opt_name, 'a_kernel_option'
                    '%sRHEL8Alpha/RHT/8.0-Alpha/' % self.distro_url])
                self.fail('Must fail or die')
            except TreeImportError as e:
                self.assertIn('--preserve-install-options can not be used with any of: '
                              '--kopt, --kopts-post, or --ks-meta',
                              e.stderr_output, msg=e.stderr_output)

    def test_rhel8_unified_partner_import(self):
        trees = self.dry_run_import_trees(['%sRHEL8Alpha/Unified/RHEL-8.0-20180531.2/compose' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_rhel8_unified_partner_compose])

    def test_rhel8_partner_import(self):
        trees = self.dry_run_import_trees(['%sRHEL8Alpha/Partners/RHEL-8.0-20180531.2/compose' % self.distro_url])
        self.assertItemsEqual(trees, [self.x86_64_rhel8_partner])

    def test_rhvh43_import(self):
        trees = self.dry_run_import_trees(['{}'.format(urllib.parse.urljoin(self.distro_url,
                                                                        'RHVH4/RHVH-4.3-20200323.0/compose'))])
        self.assertItemsEqual(trees, [self.x86_64_rhvh43])
