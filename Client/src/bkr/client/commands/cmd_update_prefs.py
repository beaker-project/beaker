# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
bkr update-prefs: Update user preferences
============================================================

.. program:: bkr update-prefs

Synopsis
--------

| :program:`bkr update-prefs` [*options*]
|       [:option:`--email` <email_address> ...]

Description
-----------

Update user preferences

Options
-------

.. option:: --email <email_address>

   Update user's email address

Common :program:`bkr` options are described in the :ref:`Options
<common-options>` section of :manpage:`bkr(1)`.

Exit status
-----------

Non-zero on error, otherwise zero.

Examples
--------

Update user's email address

    bkr update-prefs --email=foobar@example.com

See also
--------

:manpage:`bkr(1)`
"""

import sys
from urllib.parse import quote

from bkr.client import BeakerCommand


class Update_Prefs(BeakerCommand):
    """
    Update user preferences
    """

    enabled = True

    def options(self):
        self.parser.usage = "%%prog %s [options]" % self.normalized_name
        self.parser.add_option(
            "--email",
            help="New email address for user",
        )

    def run(self, *args, **kwargs):
        email_address = kwargs.pop("email", None)
        if not email_address:
            self.parser.error("Please specify at least one user preferences option")

        self.set_hub(**kwargs)
        requests_session = self.requests_session()
        response = requests_session.get("users/+self", headers={"Accept": "application/json"})
        response.raise_for_status()
        user = response.json()
        if user["email_address"] == email_address:
            sys.stderr.write("Email address not changed: new address is same as before\n")
            sys.exit(1)
        response = requests_session.patch(
            "users/%s" % quote(user["user_name"]), json={"email_address": email_address}
        )
        response.raise_for_status()
