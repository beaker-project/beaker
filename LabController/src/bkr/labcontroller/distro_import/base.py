# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import urllib.error
import urllib.request

from bkr.common.bexceptions import BX


def read_url(url: str) -> str | None:
    """Return the content of the file, or None if it does not exist"""
    try:
        with urllib.request.urlopen(url) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.URLError:
        return None


def url_exists(url):
    try:
        urllib.request.urlopen(url)
    except urllib.error.URLError:
        return False
    except OSError as e:
        # errno 21 is you tried to retrieve a directory.  Thats ok. We just
        # want to ensure the path is valid so far.
        if e.errno == 21:
            pass
        else:
            raise
    return True


class IncompleteTree(BX):
    """
    IncompleteTree is raised when there is a discrepancy between
    what is specified in a .composeinfo/.treeinfo, and what is actually
    found on disk.
    """


class Importer:
    def check_input(self, options):
        pass

    def check_arches(self, arches, multiple=True, single=True):
        if not arches:
            return
        if len(arches) > 1 and not multiple:
            raise BX(
                "Multiple values for arch are incompatible with %s "
                "importer" % self.__class__.__name__
            )
        if not single:
            raise BX(
                "Specific value for arch is incompatible with %s importer" % self.__class__.__name__
            )

    def check_variants(self, variants, multiple=True, single=True):
        if not variants:
            return
        if len(variants) > 1 and not multiple:
            raise BX(
                "Multiple values for variant are incompatible with %s "
                "importer" % self.__class__.__name__
            )
        if not single:
            raise BX(
                "Specific value for variant is incompatible with %s "
                "importer" % self.__class__.__name__
            )

    def process(self, urls, options):
        raise NotImplementedError

    def run_jobs(self):
        raise NotImplementedError
