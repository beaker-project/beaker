# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from dataclasses import dataclass
from typing import Self

from lxml import etree

from bkr.server.core.errors import InvalidError


@dataclass(frozen=True)
class HostRequires:
    """The hostRequires XML, which selects the systems a recipe may run on."""

    xml: str

    def __post_init__(self) -> None:
        try:
            etree.fromstring(self.xml)
        except etree.XMLSyntaxError as error:
            raise InvalidError("Error in hostRequires: %s" % error)

    @classmethod
    def for_system(cls, fqdn: str) -> Self:
        """Return the requirement for this system only."""
        return cls(etree.tostring(etree.Element("hostRequires", force=fqdn), encoding=str))

    @classmethod
    def for_lab(cls, fqdn: str) -> Self:
        """Return the requirement for a machine in this lab."""
        host_requires = etree.Element("hostRequires")
        etree.SubElement(host_requires, "labcontroller", op="=", value=fqdn)
        etree.SubElement(host_requires, "system_type", op="=", value="Machine")
        return cls(etree.tostring(host_requires, encoding=str))
