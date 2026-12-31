# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
.. _bkr-task-delete:

bkr task-delete: Delete tasks to Beaker's task library
======================================================

.. program:: bkr task-delete

Synopsis
--------

:program:`bkr task-delete` [*options*] <task_name>...

Description
-----------

Deletes one or more task RPM packages to Beaker's task library. These tasks
will be no longer available for jobs queued with the Beaker scheduler.

Options
-------

Common :program:`bkr` options are described in the :ref:`Options
<common-options>` section of :manpage:`bkr(1)`.

Exit status
-----------

Non-zero on error, otherwise zero.

Examples
--------

Delete a particular task::

    bkr task-delete /distribution/beaker/dogfood

Notes
-----

This command is only available to Beaker administrators.

See also
--------

:manpage:`bkr(1)`
"""

import re
import sys
from urllib.parse import quote

import requests

from bkr.client import BeakerCommand, get_http_error_message


class Task_Delete(BeakerCommand):
    """
    Delete task from task library
    """

    enabled = True

    def options(self):
        self.parser.usage = "%%prog %s [options] <task_name>..." % self.normalized_name

    def run(self, *args, **kwargs):
        self.set_hub(**kwargs)
        requests_session = self.requests_session()
        failed = False
        for name in args:
            try:
                task_id = self.get_task_id(requests_session, name)
                if task_id is None:
                    failed = True
                    sys.stderr.write("No such task: %s\n" % name)
                    continue
                response = requests_session.patch("tasks/%s" % task_id, json={"disabled": True})
                response.raise_for_status()
                print("success: %s" % name)
            except requests.HTTPError as e:
                failed = True
                sys.stderr.write("Failed to delete %s: %s\n" % (name, get_http_error_message(e)))
        sys.exit(failed)

    def get_task_id(self, requests_session, name):
        """Return the id of the task with exactly this name, or None."""
        path = name.strip("/")
        if name != "/" + path:
            return None
        response = requests_session.get("tasks/%s" % quote(path), allow_redirects=False)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        match = re.search(r"/tasks/(\d+)$", response.headers.get("Location", ""))
        return match.group(1) if match else None
