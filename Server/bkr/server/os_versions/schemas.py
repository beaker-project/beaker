# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from typing import Annotated, Literal

from pydantic import MISSING, Field

from bkr.server.core.schemas import ListQuery, ListResponse, RequestModel, ResponseModel

InstallOptionString = Annotated[str, Field(max_length=1024)]


class UpdateOSVersionRequest(RequestModel):
    arches: list[str] | MISSING | None = MISSING


class UpdateOSMajorRequest(RequestModel):
    alias: Annotated[str, Field(max_length=25)] | MISSING | None = MISSING


class InstallOptionsEntry(RequestModel):
    arch: str | None = None
    ks_meta: InstallOptionString | None = None
    kernel_options: InstallOptionString | None = None
    kernel_options_post: InstallOptionString | None = None


class ReplaceInstallOptionsRequest(RequestModel):
    entries: list[InstallOptionsEntry]


class OSVersionResponse(ResponseModel):
    id: int
    osmajor: str
    alias: str | None
    osminor: str | None
    arches: list[str]


class OSMajorResponse(ResponseModel):
    osmajor: str
    alias: str | None
    arches: list[str]


class InstallOptionsEntryResponse(ResponseModel):
    arch: str | None
    ks_meta: str
    kernel_options: str
    kernel_options_post: str


class InstallOptionsResponse(ResponseModel):
    entries: list[InstallOptionsEntryResponse]


OSVersionListQuery = ListQuery[Literal["id", "osmajor", "alias", "osminor"]]
OSVersionListResponse = ListResponse[OSVersionResponse]
