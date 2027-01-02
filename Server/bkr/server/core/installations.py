# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import UTC, datetime
from typing import Protocol

from bkr.server.core.distro_trees import to_distro_tree_name_response
from bkr.server.core.schemas import (
    InstallationResponse,
    KickstartLinkResponse,
    PowerCommandResponse,
)
from bkr.server.core.times import to_utc
from bkr.server.core.users import to_user_response
from bkr.server.model import CommandStatus, Installation, User


class CommandFields(Protocol):
    """The fields of a power command, from the model or from a query."""

    @property
    def id(self) -> int: ...
    @property
    def user(self) -> User | None: ...
    @property
    def service(self) -> str: ...
    @property
    def queue_time(self) -> datetime: ...
    @property
    def start_time(self) -> datetime | None: ...
    @property
    def finish_time(self) -> datetime | None: ...
    @property
    def action(self) -> str: ...
    @property
    def error_message(self) -> str | None: ...
    @property
    def status(self) -> CommandStatus: ...


def to_power_command_response(command: CommandFields) -> PowerCommandResponse:
    """Return the power command with its user as a response body."""
    return PowerCommandResponse(
        id=command.id,
        user=to_user_response(command.user) if command.user else None,
        service=command.service,
        submitted=command.queue_time.replace(tzinfo=UTC),
        start_time=to_utc(command.start_time),
        finish_time=to_utc(command.finish_time),
        action=command.action,
        message=command.error_message,
        status=command.status.value,
    )


def to_installation_response(installation: Installation) -> InstallationResponse:
    """Return the installation with its power commands as a response body."""
    distro_tree = installation.distro_tree
    kickstart = installation.rendered_kickstart
    commands = sorted(installation.commands, key=lambda command: command.id)
    return InstallationResponse(
        id=installation.id,
        created=installation.created.replace(tzinfo=UTC),
        distro_tree=to_distro_tree_name_response(distro_tree) if distro_tree else None,
        arch=installation.arch.arch if installation.arch else None,
        distro_name=installation.distro_name,
        osmajor=installation.osmajor,
        osminor=installation.osminor,
        variant=installation.variant,
        tree_url=installation.tree_url,
        kernel_path=installation.kernel_path,
        initrd_path=installation.initrd_path,
        image_path=installation.image_path,
        kernel_options=installation.kernel_options,
        kickstart=KickstartLinkResponse(id=kickstart.id, href=kickstart.link)
        if kickstart
        else None,
        commands=[to_power_command_response(command) for command in commands],
        rebooted=to_utc(installation.rebooted),
        install_started=to_utc(installation.install_started),
        install_finished=to_utc(installation.install_finished),
        postinstall_finished=to_utc(installation.postinstall_finished),
    )
