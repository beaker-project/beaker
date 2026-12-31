# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import configparser
import io
import urllib.error
import urllib.request

from bkr.common.bexceptions import BX


class Parser:
    """
    base class to use for processing .composeinfo and .treeinfo
    """

    url = None
    parser = configparser.ConfigParser()
    last_modified = 0.0
    infofile = None  # overriden in subclasses
    discinfo = None

    def parse(self, url):
        self.url = url
        try:
            f = urllib.request.urlopen("%s/%s" % (self.url, self.infofile))
            data = f.read().decode("utf-8", errors="replace")
            f.close()
            self.parser = configparser.ConfigParser()
            self.parser.read_file(io.StringIO(data))
        except urllib.error.URLError:
            return False
        except configparser.MissingSectionHeaderError as e:
            raise BX("%s/%s is not parsable: %s" % (self.url, self.infofile, e))

        if self.discinfo:
            try:
                f = urllib.request.urlopen("%s/%s" % (self.url, self.discinfo))
                data = f.read().decode("utf-8", errors="replace")
                f.close()
                self.last_modified = data.split("\n")[0]
            except urllib.error.URLError:
                pass
        return True

    def get(self, section, key, default=None):
        if self.parser:
            try:
                default = self.parser.get(section, key)
            except (configparser.NoSectionError, configparser.NoOptionError) as e:
                if default is None:
                    raise
        return default

    def sections(self):
        return self.parser.sections()

    def has_option(self, section, option):
        return self.parser.has_option(section, option)

    def has_section_startswith(self, s):
        for section in self.parser.sections():
            if section.startswith(s):
                return True
        return False

    def __repr__(self):
        return "%s/%s" % (self.url, self.infofile)


class Cparser(Parser):
    infofile = ".composeinfo"
    discinfo = None


class Tparser(Parser):
    infofile = ".treeinfo"
    discinfo = ".discinfo"


class TparserRhel5(Tparser):
    def get(self, section, key, default=None):
        value = super().get(section, key, default=default)
        # .treeinfo for RHEL5 incorrectly reports ppc when it should report ppc64
        if section == "general" and key == "arch" and value == "ppc":
            value = "ppc64"
        return value
