# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

"""
bkr system-history-list: Export history of activity for the given system
========================================================================

.. program:: bkr system-history-list

Synopsis
--------

| :program:`bkr system-history-list` [*options*] <fqdn>
|       [:option:`--pretty`]
|       [:option:`--since` <date>]



Description
-----------

JSON history of activity for a given system is printed to stdout.

.. versionadded:: 27

Options
-------

.. option:: --since <date>

    If the since option is given, all history entries between that
    timestamp and the present are returned. By default, history entries
    from the past 24 hours are returned. Date has to be defined in
    UTC format YYYY-MM-DD.

.. option:: --pretty

   Pretty-print results in JSON (with indentation and line breaks,
   suitable for human consumption).

Common :program:`bkr` options are described in the :ref:`Options
<common-options>` section of :manpage:`bkr(1)`.

Exit status
-----------

Non-zero on error, otherwise zero.

Examples
--------

Display history of a system in JSON format from the past 24 hours:

    bkr system-history-list system1.example.invalid

Display history of a system in JSON format started from 2019-06-25:

    bkr system-history-list system1.example.invalid --since 2019-06-25

See also
--------

:manpage:`bkr(1)`
"""

import json
from datetime import datetime, timedelta
from urllib.parse import quote

from bkr.client import BeakerCommand
from bkr.common.helpers import utcnow

PAGE_SIZE = 500


class System_History_List(BeakerCommand):
    """
    Export JSON history of activity of a system
    """

    enabled = True

    def check_valid_date(self, since):
        try:
            valid_since = datetime.strptime(since, "%Y-%m-%d")
        except ValueError:
            self.parser.error("Incorrect date format, should be YYYY-MM-DD")
        return valid_since

    def options(self):
        self.parser.usage = "%%prog %s <options> " % self.normalized_name
        self.parser.add_option(
            "--since",
            action="store",
            type="string",
            dest="since",
            help="Start date defined in following format YYYY-MM-DD",
        )
        self.parser.add_option(
            "--pretty",
            default=False,
            action="store_true",
            help="Pretty print the JSON output",
        )

    def run(self, *args, **kwargs):
        if len(args) != 1:
            self.parser.error("Exactly one system FQDN must be given")
        fqdn = args[0]
        since = kwargs.pop("since", None)
        pretty = kwargs.pop("pretty")
        since = since and self.check_valid_date(since)

        self.set_hub(**kwargs)
        history = self.get_history(fqdn, since or utcnow() - timedelta(days=1))
        print(
            json.dumps(
                {i: entry for i, entry in enumerate(history)},
                sort_keys=True,
                indent=4 if pretty else None,
            )
        )

    def get_history(self, fqdn, since):
        """Return the activity of the system since the given UTC time, oldest first."""
        requests_session = self.requests_session()
        history = []
        page = 1
        while True:
            response = requests_session.get(
                "systems/%s/activity/" % quote(fqdn, safe=""),
                params={
                    "q": "created:[%s TO *]" % since.strftime("%Y-%m-%d"),
                    "sort_by": "id",
                    "page": page,
                    "page_size": PAGE_SIZE,
                },
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
            result = response.json()
            for entry in result["entries"]:
                created = datetime.strptime(entry["created"], "%Y-%m-%d %H:%M:%S")
                if created >= since:
                    history.append(
                        {
                            "created": created.strftime("%Y%m%dT%H:%M:%S"),
                            "user": entry["user"]["user_name"] if entry["user"] else None,
                            "service": entry["service"],
                            "action": entry["action"],
                            "field_name": entry["field_name"],
                            "old_value": entry["old_value"],
                            "new_value": entry["new_value"],
                        }
                    )
            if page * PAGE_SIZE >= result["count"]:
                return history
            page += 1
