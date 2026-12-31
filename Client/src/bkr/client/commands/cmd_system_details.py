# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
bkr system-details: Show details of a Beaker system in JSON
============================================================

.. program:: bkr system-details

Synopsis
--------

:program:`bkr system-details` [*options*] <fqdn>

Description
-----------

Prints the details of the given system to stdout in JSON format.

Options
-------

.. option:: --format json

   Display results in JSON format. This is the default and the only format.

Common :program:`bkr` options are described in the :ref:`Options
<common-options>` section of :manpage:`bkr(1)`.

Exit status
-----------

Non-zero on error, otherwise zero.

Examples
--------

Display details of a particular system::

    bkr system-details system1.example.invalid

See also
--------

:manpage:`bkr-system-list(1)`, :manpage:`bkr(1)`
"""

from urllib import parse

from bkr.client import BeakerCommand


class System_Details(BeakerCommand):
    """
    Show details of a system in JSON
    """

    enabled = True

    def options(self):
        self.parser.usage = "%%prog %s [options] <fqdn>" % self.normalized_name
        self.parser.add_option(
            "--format",
            type="choice",
            choices=["json"],
            default="json",
            help="Display results in FORMAT: json [default: %default]",
        )

    def run(self, *args, **kwargs):
        if len(args) != 1:
            self.parser.error("Exactly one system fqdn must be given")
        fqdn = args[0]
        system_url = "systems/%s/" % parse.quote(fqdn, "")

        # This will log us in using XML-RPC
        self.set_hub(**kwargs)

        session = self.requests_session()
        response = session.get(system_url)
        response.raise_for_status()
        print(response.text)
