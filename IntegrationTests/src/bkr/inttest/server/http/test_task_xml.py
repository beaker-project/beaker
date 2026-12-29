
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import lxml.etree
import requests
import six

from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.database import session


class TaskXmlHTTPTest(DatabaseTestCase):

    def get(self, **params):
        return requests.get(get_server_base() + 'to_xml', params=params,
                            allow_redirects=False)

    def test_exports_job_and_its_parts(self):
        with session.begin():
            job = data_setup.create_completed_job()
            recipeset = job.recipesets[0]
            recipe = recipeset.recipes[0]
            tasks = [job, recipeset, recipe, recipe.tasks[0]]
        for task in tasks:
            response = self.get(taskid=task.t_id)
            response.raise_for_status()
            self.assertEqual(response.headers['Content-Type'], 'text/xml; charset=utf-8')
            self.assertEqual(response.headers['Content-Disposition'],
                             'attachment; filename=%s.xml' % task.t_id)
            with session.begin():
                session.expire_all()
                self.assertEqual(
                    lxml.etree.tostring(task.to_xml(), pretty_print=True, encoding='utf8'),
                    response.content)

    def test_shows_xml_as_plain_text(self):
        with session.begin():
            job = data_setup.create_job()
        response = self.get(taskid=job.t_id, to_screen='true')
        response.raise_for_status()
        self.assertEqual(response.headers['Content-Type'], 'text/plain; charset=utf-8')
        self.assertNotIn('Content-Disposition', response.headers)

    def test_invalid_task(self):
        for taskid in ('J:0', 'X:1', 'nonsense', ''):
            response = self.get(taskid=taskid)
            if six.PY3:
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.text, 'Invalid Task: %s' % taskid)
            else:
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers['Location'], get_server_base())
