# -*- coding: utf-8 -*-

# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import os
import shutil
import tempfile
import unittest
import xml.dom.minidom

from six.moves import StringIO

from bkr.client.commands.cmd_job_submit import Job_Submit, combine_attr

try:
    from unittest.mock import patch
except ImportError:
    from mock import patch


JOB_XML_TEMPLATE = """\
<job{attrs}>
    <whiteboard>{whiteboard}</whiteboard>
    <recipeSet priority="Normal">
        <recipe whiteboard="BaseOS">
            <distroRequires>
                <distro_name op="=" value="RHEL-9.0.0"/>
            </distroRequires>
            <hostRequires/>
            <task name="/distribution/reservesys" role="None"/>
        </recipe>
    </recipeSet>
</job>
"""


class CombineAttrTest(unittest.TestCase):

    def test_does_not_copy_missing_attr_into_fresh_element(self):
        src = xml.dom.minidom.parseString('<job group="my-group"/>').documentElement
        dst = xml.dom.minidom.Document().createElement('job')

        combine_attr(src, dst, 'retention_tag')
        self.assertFalse(dst.hasAttribute('retention_tag'))

        combine_attr(src, dst, 'group')
        self.assertEqual(dst.getAttribute('group'), 'my-group')

    def test_keeps_first_present_attr_and_falls_back_to_later_job(self):
        first = xml.dom.minidom.parseString('<job group="first-group"/>').documentElement
        second = xml.dom.minidom.parseString(
            '<job retention_tag="120days" group="second-group"/>'
        ).documentElement
        dst = xml.dom.minidom.Document().createElement('job')

        for src in (first, second):
            combine_attr(src, dst, 'retention_tag')
            combine_attr(src, dst, 'group')

        self.assertEqual(dst.getAttribute('retention_tag'), '120days')
        self.assertEqual(dst.getAttribute('group'), 'first-group')


class JobSubmitCombineTest(unittest.TestCase):

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix='bkr-job-submit-test-')
        self.addCleanup(shutil.rmtree, self.tmpdir)

    def _write_job(self, name, attrs='', whiteboard='example job xml'):
        path = os.path.join(self.tmpdir, name)
        with open(path, 'w') as f:
            f.write(JOB_XML_TEMPLATE.format(attrs=attrs, whiteboard=whiteboard))
        return path

    def _run_combine(self, paths):
        cmd = Job_Submit(parser=None)
        stdout = StringIO()
        stderr = StringIO()
        with patch.object(cmd, 'set_hub'), \
                patch('sys.stdout', stdout), \
                patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as cm:
                cmd.run(*paths, combine=True, xml=True, dryrun=True)
        self.assertFalse(cm.exception.code, stderr.getvalue())
        self.assertEqual(stderr.getvalue(), '')
        return xml.dom.minidom.parseString(stdout.getvalue()).documentElement

    def test_combine_preserves_group_attribute(self):
        a = self._write_job('a.xml', attrs=' retention_tag="120days" group="some-group-in-beaker"')
        b = self._write_job('b.xml', attrs=' retention_tag="120days" group="some-group-in-beaker"')

        combined = self._run_combine([a, b])

        self.assertEqual(combined.getAttribute('retention_tag'), '120days')
        self.assertEqual(combined.getAttribute('group'), 'some-group-in-beaker')
        self.assertEqual(len(combined.getElementsByTagName('recipeSet')), 2)

    def test_combine_keeps_first_group_when_multiple_differ(self):
        a = self._write_job('a.xml', attrs=' group="group-one"')
        b = self._write_job('b.xml', attrs=' group="group-two" retention_tag="active"')

        combined = self._run_combine([a, b])

        self.assertEqual(combined.getAttribute('group'), 'group-one')
        self.assertEqual(combined.getAttribute('retention_tag'), 'active')
        self.assertFalse(combined.hasAttribute('product'))
        self.assertFalse(combined.hasAttribute('user'))

    def test_combine_takes_group_from_later_job_when_first_omits_it(self):
        a = self._write_job('a.xml')
        b = self._write_job('b.xml', attrs=' group="later-group"')

        combined = self._run_combine([a, b])

        self.assertEqual(combined.getAttribute('group'), 'later-group')
        self.assertFalse(combined.hasAttribute('retention_tag'))
