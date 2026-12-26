
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import socket
import unittest

from bkr.server import config, metrics


class MetricsTest(unittest.TestCase):

    def setUp(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.sock.close)
        self.sock.bind(('127.0.0.1', 0))
        self.sock.settimeout(10)
        config.update({'carbon.address': self.sock.getsockname()})
        self.addCleanup(config.update, {'carbon.address': None})
        self.addCleanup(setattr, metrics, '_carbon', metrics._carbon)
        metrics._carbon = None

    def received(self):
        return self.sock.recv(1024).decode('ascii').rsplit(' ', 1)[0]

    def test_measure(self):
        metrics.measure('gauges.dirty_jobs', 5)
        self.assertEqual(self.received(), 'beaker.gauges.dirty_jobs 5')

    def test_measure_rejects_non_numbers(self):
        self.assertRaises(TypeError, metrics.measure, 'gauges.dirty_jobs', '5')

    def test_increment(self):
        metrics.increment('counters.suspicious_aborts')
        self.assertEqual(self.received(), 'beaker.counters.suspicious_aborts 1')
