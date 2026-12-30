# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import unittest

import six

from bkr.common.helpers import SensitiveUnicode
from bkr.labcontroller.provision import CommandQueuePoller, build_power_env


class TestBuildPowerEnv(unittest.TestCase):
    def test_build_power_env(self):
        t_command = {
            "power": {
                "address": u"192.168.1.1",
                "id": u"42",
                "user": u"root",
                "passwd": SensitiveUnicode(u"toor"),
            },
            "action": u"reboot",
        }

        expected = {
            "power_address": "192.168.1.1",
            "power_id": "42",
            "power_user": "root",
            "power_pass": "toor",
            "power_mode": "reboot",
        }

        actual = build_power_env(t_command)

        for key, value in six.iteritems(expected):
            self.assertEqual(expected[key], actual[key])

    def test_build_power_env_with_missing_fields(self):
        t_command = {
            "power": {"address": u"192.168.1.1", "passwd": SensitiveUnicode(u"toor")},
            "action": u"reboot",
        }

        expected = {
            "power_address": "192.168.1.1",
            "power_id": "",
            "power_user": "",
            "power_pass": "toor",
            "power_mode": "reboot",
        }

        actual = build_power_env(t_command)

        for key, value in six.iteritems(expected):
            self.assertEqual(expected[key], actual[key])

    def test_build_power_env_with_none_values(self):
        t_command = {
            "power": {
                "address": u"/var/run/docker.sock",
                "id": u"beaker-machine-1",
                "user": None,
                "passwd": None,
            },
            "action": u"interrupt",
        }

        actual = build_power_env(t_command)

        self.assertEqual(actual["power_user"], "")
        self.assertEqual(actual["power_pass"], "")
        self.assertEqual(actual["power_address"], "/var/run/docker.sock")
        self.assertEqual(actual["power_id"], "beaker-machine-1")
        self.assertEqual(actual["power_mode"], "interrupt")
        for key, value in six.iteritems(actual):
            self.assertIsInstance(value, str,
                                 "env[%r] is %r, expected str" % (key, value))


class FakeHub(object):

    def __init__(self):
        self.labcontrollers = self
        self.aborted = []
        self.while_asking = lambda: None

    def get_running_command_ids(self):
        ids = [1, 2]
        self.while_asking()
        return ids

    def get_queued_command_details(self):
        commands = [{'id': 1, 'fqdn': 'one.example.com'},
                    {'id': 2, 'fqdn': 'two.example.com'}]
        self.while_asking()
        return commands

    def mark_command_aborted(self, id, message):
        self.aborted.append(id)


class TestOrphanedCommands(unittest.TestCase):

    def setUp(self):
        self.hub = FakeHub()
        self.poller = CommandQueuePoller.__new__(CommandQueuePoller)
        self.poller.hub = self.hub

    def test_unknown_command_is_aborted(self):
        self.poller.commands = {1: {}}
        self.poller.clear_orphaned_commands()
        self.assertEqual(self.hub.aborted, [2])

    def test_command_finished_while_asking_is_not_aborted(self):
        self.poller.commands = {1: {}, 2: {}}
        self.hub.while_asking = lambda: self.poller.commands.pop(2)
        self.poller.clear_orphaned_commands()
        self.assertEqual(self.hub.aborted, [])

    def test_command_started_while_asking_is_not_aborted(self):
        self.poller.commands = {1: {}}
        self.hub.while_asking = lambda: self.poller.commands.update({2: {}})
        self.poller.clear_orphaned_commands()
        self.assertEqual(self.hub.aborted, [])


class TestQueuedCommands(unittest.TestCase):

    def setUp(self):
        self.hub = FakeHub()
        self.hub.get_running_command_ids = lambda: []
        self.spawned = []
        self.poller = CommandQueuePoller.__new__(CommandQueuePoller)
        self.poller.hub = self.hub
        self.poller.greenlets = {}
        self.poller.spawn_handler = self.spawn_handler

    def spawn_handler(self, command, predecessors):
        self.spawned.append(command['id'])

    def test_new_command_is_started(self):
        self.poller.commands = {1: {'fqdn': 'one.example.com'}}
        self.poller.poll()
        self.assertEqual(self.spawned, [2])

    def test_command_finished_while_asking_is_not_started_again(self):
        self.poller.commands = {1: {'fqdn': 'one.example.com'},
                                2: {'fqdn': 'two.example.com'}}
        self.hub.while_asking = lambda: self.poller.commands.pop(2)
        self.poller.poll()
        self.assertEqual(self.spawned, [])
