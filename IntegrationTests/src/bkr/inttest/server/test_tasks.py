# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import lxml.etree

from bkr.inttest import DatabaseTestCase, data_setup
from bkr.server.core.errors import InvalidError
from bkr.server.database import session
from bkr.server.jobs.service import submit_job
from bkr.server.jobs.xml import parse_job_xml


class TestTasks(DatabaseTestCase):
    def setUp(self):
        session.begin()

        self.task = data_setup.create_task(name="/fake/task/here")
        distro_tree = data_setup.create_distro_tree()
        self.user = data_setup.create_user()
        self.xmljob = lxml.etree.fromstring(
            """
            <job>
                <whiteboard>job with fake task</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="%s" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="%s" role="STANDALONE">
                            <params/>
                        </task>
                    </recipe>
                </recipeSet>
            </job>
            """
            % (distro_tree.distro.name, self.task.name)
        )
        session.flush()

    def tearDown(self):
        session.rollback()

    def test_enable_task(self):
        self.task.valid = True
        session.flush()
        submit_job(session, parse_job_xml(self.xmljob), self.user)

    def test_disable_task(self):
        self.task.valid = False
        session.flush()
        self.assertRaises(
            InvalidError, lambda: submit_job(session, parse_job_xml(self.xmljob), self.user)
        )
