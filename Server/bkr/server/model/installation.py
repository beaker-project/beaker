# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from datetime import datetime

from lxml.builder import E
from sqlalchemy import DateTime, ForeignKey, Integer, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column, relationship

from bkr.common.helpers import utcnow
from bkr.server.util import absolute_url

from .base import DeclarativeMappedObject
from .distrolibrary import Arch, DistroTree
from .inventory import Command, System


class Installation(DeclarativeMappedObject):
    """
    Represents a single occurrence of installing a new operating system onto
    a system.
    """

    __tablename__ = "installation"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    distro_tree_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("distro_tree.id", name="installation_distro_tree_id_fk"), nullable=True
    )
    distro_tree = relationship(DistroTree)
    kernel_options: Mapped[str | None] = mapped_column(UnicodeText)
    rendered_kickstart_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "rendered_kickstart.id",
            name="installation_rendered_kickstart_id_fk",
            ondelete="SET NULL",
        ),
    )
    rendered_kickstart = relationship("RenderedKickstart")
    created: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    rebooted: Mapped[datetime | None] = mapped_column(DateTime)
    install_started: Mapped[datetime | None] = mapped_column(DateTime)
    install_finished: Mapped[datetime | None] = mapped_column(DateTime)
    postinstall_finished: Mapped[datetime | None] = mapped_column(DateTime)
    # System where this installation was done. Note that this is optional, the
    # installation might have been done on a dynamically created VM instead.
    system_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("system.id", name="installation_system_id_fk")
    )
    system = relationship(System, back_populates="installations")
    # Power commands which were triggered to perform this installation. Note
    # that this list might be empty, if the installation was done on
    # a dynamically created VM instead of a real system.
    commands = relationship(Command, back_populates="installation")
    # Installation can be associated with a recipe. Note this is optional,
    # installations can also be requested by hand outside of a recipe
    # ("manual provision").
    recipe_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recipe.id", name="installation_recipe_id_fk")
    )
    recipe = relationship("Recipe", back_populates="installation")
    tree_url: Mapped[str | None] = mapped_column(UnicodeText)
    initrd_path: Mapped[str | None] = mapped_column(UnicodeText)
    kernel_path: Mapped[str | None] = mapped_column(UnicodeText)
    arch = relationship(Arch)
    arch_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("arch.id", name="installation_arch_id_fk")
    )
    distro_name: Mapped[str | None] = mapped_column(UnicodeText)
    osmajor: Mapped[str | None] = mapped_column(UnicodeText)
    osminor: Mapped[str | None] = mapped_column(UnicodeText)
    variant: Mapped[str | None] = mapped_column(UnicodeText)
    image_path: Mapped[str | None] = mapped_column(UnicodeText)

    def distro_to_xml(self):
        distro_xml = E.distro(
            E.tree(url=self.tree_url or ""),
            E.kernel(url=self.kernel_path or ""),
            E.initrd(url=self.initrd_path or ""),
            E.arch(value=self.arch.arch),
            E.osversion(major=self.osmajor or "", minor=self.osminor or ""),
        )
        if self.image_path:
            distro_xml.append(E.image(url=self.image_path))
        if self.distro_name:
            distro_xml.append(E.name(value=self.distro_name))
        if self.variant:
            distro_xml.append(E.variant(value=self.variant))
        return distro_xml

    def __repr__(self):
        return (
            "%s(created=%r, system=%r, distro_tree=%r, kernel_options=%r, "
            "rendered_kickstart=%r, rebooted=%r, install_started=%r, "
            "install_finished=%r, postinstall_finished=%r, tree_url=%r,"
            " initrd_path=%r, kernel_path=%r, arch=%r, distro_name=%r,"
            " osmajor=%r, osminor=%r, image_path=%r,"
            " variant=%r)"
            % (
                self.__class__.__name__,
                self.created,
                self.system,
                self.distro_tree,
                self.kernel_options,
                self.rendered_kickstart,
                self.rebooted,
                self.install_started,
                self.install_finished,
                self.postinstall_finished,
                self.tree_url,
                self.initrd_path,
                self.kernel_path,
                self.arch,
                self.distro_name,
                self.osmajor,
                self.osminor,
                self.image_path,
                self.variant,
            )
        )

    def __json__(self):
        return {
            "id": self.id,
            "distro_tree": self.distro_tree,
            "kernel_options": self.kernel_options,
            "kickstart": self.rendered_kickstart,
            "created": self.created,
            "rebooted": self.rebooted,
            "install_started": self.install_started,
            "install_finished": self.install_finished,
            "postinstall_finished": self.postinstall_finished,
            "tree_url": self.tree_url,
            "initrd_path": self.initrd_path,
            "kernel_path": self.kernel_path,
            "image_path": self.image_path,
            "arch": self.arch,
            "distro_name": self.distro_name,
            "osmajor": self.osmajor,
            "osminor": self.osminor,
            "variant": self.variant,
            "commands": self.commands,
        }


class RenderedKickstart(DeclarativeMappedObject):
    # This is for storing final generated kickstarts to be provisioned,
    # not user-supplied kickstart templates or anything else like that.

    __tablename__ = "rendered_kickstart"
    __table_args__ = {"mysql_engine": "InnoDB"}
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Either kickstart or url should be populated -- if url is present,
    # it means fetch the kickstart from there instead
    kickstart: Mapped[str | None] = mapped_column(UnicodeText(length=2**18 - 1))
    url: Mapped[str | None] = mapped_column(UnicodeText)

    def __repr__(self):
        return "%s(id=%r, kickstart=%s, url=%r)" % (
            self.__class__.__name__,
            self.id,
            "<%s chars>" % len(self.kickstart) if self.kickstart is not None else "None",
            self.url,
        )

    def __json__(self):
        return {
            "id": self.id,
            "href": self.link,
        }

    @property
    def link(self):
        if self.url:
            return self.url
        assert self.id is not None, "not flushed?"
        url = absolute_url("/kickstart/%s" % self.id, scheme="http", labdomain=True)
        return url
