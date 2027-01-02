# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from flask import redirect
from pydantic import MISSING

from bkr.common.helpers import utcnow
from bkr.server import identity, mail
from bkr.server.api.system_actions import _edit_access_policy_rules, _update_system
from bkr.server.api.systems import (
    get_editable_system,
    get_search_criteria,
    get_system_by_fqdn,
)
from bkr.server.app import app
from bkr.server.core.access_policies import (
    to_access_policy_response,
    to_filtered_access_policy_response,
)
from bkr.server.core.distro_trees import to_distro_tree_name_response
from bkr.server.core.lab_controllers import to_lab_controller_response
from bkr.server.core.schemas import (
    AccessPolicyResponse,
    AccessPolicyRuleQuery,
    AddAccessPolicyRuleRequest,
    Page,
    SaveAccessPolicyRequest,
)
from bkr.server.core.users import to_user_response
from bkr.server.core.validation import ApiResponse, api
from bkr.server.database import session
from bkr.server.distro_trees.repository import DistroTreeRepository
from bkr.server.flask_util import (
    BadRequest400,
    Conflict409,
    Forbidden403,
    NotFound404,
    Unauthorised401,
    auth_required,
    convert_internal_errors,
)
from bkr.server.groups.repository import GroupRepository
from bkr.server.installopts import InstallOptions
from bkr.server.key_types.repository import KeyRepository
from bkr.server.kickstart import generate_kickstart
from bkr.server.model import (
    Arch,
    Command,
    Cpu,
    Disk,
    DistroTree,
    ExcludeOSMajor,
    ExcludeOSVersion,
    Group,
    ImageType,
    Installation,
    KernelType,
    Key,
    Key_Value_Int,
    Key_Value_String,
    LabInfo,
    Note,
    OSMajor,
    OSVersion,
    Power,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
    Recipe,
    ReleaseAction,
    Reservation,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemPermission,
    SystemStatus,
    SystemType,
    TaskStatus,
    User,
)
from bkr.server.os_majors.repository import OSMajorRepository
from bkr.server.os_versions.repository import OSVersionRepository
from bkr.server.systems import queries
from bkr.server.systems.queries import CommandItem, ReservationItem
from bkr.server.systems.schemas import (
    AccessPolicyFilterQuery,
    ActiveAccessPolicyResponse,
    AddKeyValueRequest,
    AddSystemFormRequest,
    AddSystemNoteRequest,
    AddSystemRequest,
    CpuSummaryResponse,
    CurrentReservationResponse,
    DiskResponse,
    EndReservationRequest,
    ExcludedFamiliesResponse,
    ExcludedFamilyResponse,
    GrantLoanRequest,
    HardwareScanResponse,
    InstallationResponse,
    KeyValueResponse,
    KeyValuesResponse,
    KickstartLinkResponse,
    LabInfoResponse,
    LoanRequest,
    LoanResponse,
    NotifyCcResponse,
    PowerCommandListQuery,
    PowerCommandListResponse,
    PowerCommandResponse,
    ProblemReportRequest,
    ProvisionSystemRequest,
    ReplaceExcludedFamiliesRequest,
    ReservationListQuery,
    ReservationListResponse,
    ReservationResponse,
    ReturnedLoanResponse,
    SaveSystemInstallOptionsRequest,
    SystemCommandFormRequest,
    SystemCommandRequest,
    SystemDetailsResponse,
    SystemInstallOptionsEntryResponse,
    SystemInstallOptionsResponse,
    SystemListQuery,
    SystemListResponse,
    SystemNoteResponse,
    SystemReservationResponse,
    SystemStatusResponse,
    SystemSummaryResponse,
    UpdateLabInfoRequest,
    UpdateLoanRequest,
    UpdateSystemNoteRequest,
    UpdateSystemRequest,
)
from bkr.server.users import service as users
from bkr.server.util import absolute_url

_INSTALL_OPTIONS = ("ks_meta", "kernel_options", "kernel_options_post")
_COSTS = ("orig_cost", "curr_cost")
_MAX_INT = 2**31 - 1
_MAX_TEXT_BYTES = 65535

type _Options = Provision | ProvisionFamily | ProvisionFamilyUpdate
type _Level = tuple[Arch, OSMajor | None, OSVersion | None]
type _FamilyKey = tuple[str, str, str | None]


def _to_reservation_response(item: ReservationItem) -> ReservationResponse:
    return ReservationResponse(
        id=item.id,
        fqdn=item.fqdn,
        loaned_to=item.loaned_to,
        pools=item.pools,
        started_at=item.started.replace(tzinfo=UTC),
        user=item.user,
        type=item.type,
        recipe_id=item.recipe_id,
    )


def to_reservation_list_response(
    page: Page[ReservationItem], query: ReservationListQuery
) -> ReservationListResponse:
    """Return the page as a response body."""
    return ReservationListResponse.from_page(
        [_to_reservation_response(item) for item in page.entries], page, query
    )


@app.route("/reservations", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ReservationListResponse))
def get_reservations(query: ReservationListQuery) -> ReservationListResponse:
    page = queries.list_open_reservations(session, query, identity.current.user)
    return to_reservation_list_response(page, query)


def _get_family_key(exclusion: ExcludeOSMajor | ExcludeOSVersion) -> _FamilyKey:
    if isinstance(exclusion, ExcludeOSMajor):
        return exclusion.arch.arch, exclusion.osmajor.osmajor, None
    osversion = exclusion.osversion
    return exclusion.arch.arch, osversion.osmajor.osmajor, osversion.osminor or ""


def _find_exclusions(system: System) -> list[ExcludeOSMajor | ExcludeOSVersion]:
    return [
        exclusion
        for exclusion in system.excluded_osmajor + system.excluded_osversion
        if exclusion.arch in system.arch
    ]


def to_excluded_families_response(system: System) -> ExcludedFamiliesResponse:
    """Return the OS families and versions which the system is excluded from."""
    keys = {_get_family_key(exclusion) for exclusion in _find_exclusions(system)}
    return ExcludedFamiliesResponse(
        entries=[
            ExcludedFamilyResponse(arch=arch, osmajor=osmajor, osminor=osminor)
            for arch, osmajor, osminor in sorted(
                keys, key=lambda key: (key[0], key[1], key[2] is not None, key[2] or "")
            )
        ]
    )


def _find_excludable(
    key: _FamilyKey,
    arches: dict[str, Arch],
    osmajors: dict[str, OSMajor],
    osversions: dict[tuple[str, str], OSVersion],
) -> OSMajor | OSVersion:
    arch, osmajor, osminor = key
    if arch not in arches:
        raise BadRequest400("The system does not have arch %s" % arch)
    if osmajor not in osmajors:
        raise BadRequest400("No such OS major %s" % osmajor)
    if osminor is None:
        return osmajors[osmajor]
    if (osmajor, osminor) not in osversions:
        raise BadRequest400("No such OS version %s.%s" % (osmajor, osminor))
    return osversions[osmajor, osminor]


def _record_family_change(system: System, action: str, key: _FamilyKey) -> None:
    arch, osmajor, osminor = key
    family = osmajor if osminor is None else "%s.%s" % (osmajor, osminor)
    description = "%s/%s" % (family, arch)
    system.record_activity(
        user=identity.current.user,
        service="HTTP",
        action=action,
        field="Excluded_families",
        old=description if action == "Removed" else "",
        new=description if action == "Added" else "",
    )


@app.route("/systems/<fqdn>/excluded-families", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=ExcludedFamiliesResponse, errors=(404,)))
def get_system_excluded_families(fqdn: str) -> ExcludedFamiliesResponse:
    return to_excluded_families_response(get_system_by_fqdn(fqdn))


@app.route("/systems/<fqdn>/excluded-families", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=ExcludedFamiliesResponse, errors=(401, 403, 404, 415)))
def update_system_excluded_families(
    fqdn: str, json: ReplaceExcludedFamiliesRequest
) -> ExcludedFamiliesResponse:
    """Replace the whole list of excluded families."""
    system = get_editable_system(fqdn)
    wanted = {(entry.arch, entry.osmajor, entry.osminor) for entry in json.entries}
    current = {}
    for exclusion in _find_exclusions(system):
        current.setdefault(_get_family_key(exclusion), []).append(exclusion)

    arches = {arch.arch: arch for arch in system.arch}
    osmajors = {osmajor.osmajor or "": osmajor for osmajor in OSMajor.query}
    osversions = {
        (osversion.osmajor.osmajor, osversion.osminor or ""): osversion
        for osversion in OSVersionRepository(session).list_all()
    }
    added = [
        (key, _find_excludable(key, arches, osmajors, osversions))
        for key in wanted
        if key not in current
    ]
    for key, excludable in added:
        arch = arches[key[0]]
        if isinstance(excludable, OSMajor):
            system.excluded_osmajor.append(ExcludeOSMajor(arch=arch, osmajor=excludable))
        else:
            system.excluded_osversion.append(ExcludeOSVersion(arch=arch, osversion=excludable))
        _record_family_change(system, "Added", key)
    for key, exclusions in current.items():
        if key in wanted:
            continue
        for exclusion in exclusions:
            if isinstance(exclusion, ExcludeOSMajor):
                system.excluded_osmajor.remove(exclusion)
            else:
                system.excluded_osversion.remove(exclusion)
        _record_family_change(system, "Removed", key)
    return to_excluded_families_response(system)


def _to_install_options_entry(
    options: _Options,
    arch: Arch,
    osmajor: OSMajor | None = None,
    osversion: OSVersion | None = None,
) -> SystemInstallOptionsEntryResponse:
    return SystemInstallOptionsEntryResponse(
        arch=arch.arch or "",
        osmajor=osmajor.osmajor if osmajor else None,
        osminor=osversion.osminor if osversion else None,
        ks_meta=options.ks_meta or "",
        kernel_options=options.kernel_options or "",
        kernel_options_post=options.kernel_options_post or "",
    )


def _osminor_sort_key(osversion: OSVersion) -> tuple[int, int, str]:
    osminor = osversion.osminor or ""
    return (0, int(osminor), "") if osminor.isdigit() else (1, 0, osminor)


def to_install_options_response(system: System) -> SystemInstallOptionsResponse:
    """Return the install options of the system, each arch followed by its families."""
    entries = []
    for arch in sorted(system.provisions, key=lambda arch: arch.arch):
        provision = system.provisions[arch]
        entries.append(_to_install_options_entry(provision, arch))
        for osmajor in OSMajor.ordered_by_osmajor(provision.provision_families):
            family = provision.provision_families[osmajor]
            entries.append(_to_install_options_entry(family, arch, osmajor))
            for osversion in sorted(family.provision_family_updates, key=_osminor_sort_key):
                update = family.provision_family_updates[osversion]
                entries.append(_to_install_options_entry(update, arch, osmajor, osversion))
    return SystemInstallOptionsResponse(entries=entries)


def _find_level(system: System, arch: str, osmajor: str | None, osminor: str | None) -> _Level:
    arches = {a.arch: a for a in list(system.arch) + list(system.provisions)}
    if arch not in arches:
        raise NotFound404("System %s does not have arch %s" % (system.fqdn, arch))
    if osmajor is None:
        return arches[arch], None, None
    major = OSMajorRepository(session).get_by_name(osmajor)
    if major is None:
        raise NotFound404("OS major %s does not exist" % osmajor)
    if osminor is None:
        return arches[arch], major, None
    version = OSVersion.query.filter_by(osmajor=major, osminor=osminor).first()
    if version is None:
        raise NotFound404("OS version %s.%s does not exist" % (osmajor, osminor))
    return arches[arch], major, version


def _find_options(system: System, level: _Level) -> _Options | None:
    arch, osmajor, osversion = level
    options = system.provisions.get(arch)
    if options is not None and osmajor is not None:
        options = options.provision_families.get(osmajor)
    if options is not None and osversion is not None:
        options = options.provision_family_updates.get(osversion)
    return options


def _record_option_changes(
    system: System,
    action: str,
    level: _Level,
    old: dict[str, str | None],
    new: dict[str, str | None],
) -> None:
    arch, osmajor, osversion = level
    target = "%s" % arch if osmajor is None else "%s/%s" % (arch, osversion or osmajor)
    for name in _INSTALL_OPTIONS:
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action=action,
            field="InstallOption:%s:%s" % (name, target),
            old=old[name],
            new=new[name],
        )
    system.date_modified = utcnow()


def _get_or_create[Name, Value](
    collection: dict[Name, Value], key: Name, create: Callable[[], Value]
) -> Value:
    if key not in collection:
        collection[key] = create()
    return collection[key]


@app.route("/systems/<fqdn>/install-options/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemInstallOptionsResponse, errors=(404,)))
def get_system_install_options(fqdn: str) -> SystemInstallOptionsResponse:
    return to_install_options_response(get_system_by_fqdn(fqdn))


def _save_install_options(
    fqdn: str,
    json: SaveSystemInstallOptionsRequest,
    arch_name: str,
    osmajor_name: str | None = None,
    osminor: str | None = None,
) -> SystemInstallOptionsEntryResponse:
    system = get_editable_system(fqdn)
    level = arch, osmajor, osversion = _find_level(system, arch_name, osmajor_name, osminor)
    exists = _find_options(system, level) is not None
    options = provision = _get_or_create(system.provisions, arch, lambda: Provision(arch=arch))
    if osmajor is not None:
        options = family = _get_or_create(
            provision.provision_families, osmajor, lambda: ProvisionFamily(osmajor=osmajor)
        )
        if osversion is not None:
            options = _get_or_create(
                family.provision_family_updates,
                osversion,
                lambda: ProvisionFamilyUpdate(osversion=osversion),
            )
    old = {name: getattr(options, name) for name in _INSTALL_OPTIONS}
    new = {name: value or "" for name, value in json.model_dump().items()}
    for name in _INSTALL_OPTIONS:
        setattr(options, name, new[name])
    _record_option_changes(system, "Changed" if exists else "Added", level, old, new)
    return _to_install_options_entry(options, *level)


def _delete_install_options(
    fqdn: str, arch_name: str, osmajor_name: str | None = None, osminor: str | None = None
) -> None:
    system = get_editable_system(fqdn)
    level = arch, osmajor, osversion = _find_level(system, arch_name, osmajor_name, osminor)
    options = _find_options(system, level)
    if options is None:
        raise NotFound404("System %s has no such install options" % system.fqdn)
    _record_option_changes(
        system,
        "Removed",
        level,
        old={name: getattr(options, name) for name in _INSTALL_OPTIONS},
        new=dict.fromkeys(_INSTALL_OPTIONS),
    )
    if osmajor is None:
        del system.provisions[arch]
    elif osversion is None:
        del system.provisions[arch].provision_families[osmajor]
    else:
        family = system.provisions[arch].provision_families[osmajor]
        del family.provision_family_updates[osversion]


@app.route("/systems/<fqdn>/install-options/<arch>", methods=["PUT"])
@auth_required
@api.validate(
    resp=ApiResponse(HTTP_200=SystemInstallOptionsEntryResponse, errors=(401, 403, 404, 415))
)
def update_system_install_options(
    fqdn: str, arch: str, json: SaveSystemInstallOptionsRequest
) -> SystemInstallOptionsEntryResponse:
    return _save_install_options(fqdn, json, arch)


@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>", methods=["PUT"])
@auth_required
@api.validate(
    resp=ApiResponse(HTTP_200=SystemInstallOptionsEntryResponse, errors=(401, 403, 404, 415))
)
def update_system_install_options_major(
    fqdn: str, arch: str, osmajor: str, json: SaveSystemInstallOptionsRequest
) -> SystemInstallOptionsEntryResponse:
    return _save_install_options(fqdn, json, arch, osmajor)


@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>/<osminor>", methods=["PUT"])
@auth_required
@api.validate(
    resp=ApiResponse(HTTP_200=SystemInstallOptionsEntryResponse, errors=(401, 403, 404, 415))
)
def update_system_install_options_minor(
    fqdn: str, arch: str, osmajor: str, osminor: str, json: SaveSystemInstallOptionsRequest
) -> SystemInstallOptionsEntryResponse:
    return _save_install_options(fqdn, json, arch, osmajor, osminor)


@app.route("/systems/<fqdn>/install-options/<arch>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_system_install_options(fqdn: str, arch: str):
    """Delete the options of an arch, and of all families under it."""
    _delete_install_options(fqdn, arch)
    return "", 204


@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_system_install_options_major(fqdn: str, arch: str, osmajor: str):
    """Delete the options of a family, and of all versions under it."""
    _delete_install_options(fqdn, arch, osmajor)
    return "", 204


@app.route("/systems/<fqdn>/install-options/<arch>/<osmajor>/<osminor>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_system_install_options_minor(fqdn: str, arch: str, osmajor: str, osminor: str):
    """Delete the options of an OS version."""
    _delete_install_options(fqdn, arch, osmajor, osminor)
    return "", 204


def _get_key_value_id(key_value: Key_Value_Int | Key_Value_String) -> str:
    return "%s-%s" % (key_value.key_type, key_value.id)


def _to_key_value_response(key_value: Key_Value_Int | Key_Value_String) -> KeyValueResponse:
    return KeyValueResponse(
        id=_get_key_value_id(key_value),
        key_name=key_value.key.key_name,
        key_value=key_value.key_value,
    )


def to_key_values_response(system: System) -> KeyValuesResponse:
    """Return the key values of the system, sorted by key and value."""
    key_values = []
    for values in (system.key_values_int, system.key_values_string):
        key_values.extend(sorted(values, key=lambda value: value.key_value))
    key_values.sort(key=lambda value: value.key.key_name)
    return KeyValuesResponse(entries=[_to_key_value_response(value) for value in key_values])


def _create_key_value(key: Key, value: str | int) -> Key_Value_Int | Key_Value_String:
    if not key.numeric:
        if not isinstance(value, str) or not value:
            raise BadRequest400("Value of key %s must be a non-empty string" % key.key_name)
        if len(value.encode("utf8")) > _MAX_TEXT_BYTES:
            raise BadRequest400("Value of key %s is too long" % key.key_name)
        return Key_Value_String(key, value)
    try:
        number = int(value)
    except ValueError:
        raise BadRequest400("Value of key %s must be an integer" % key.key_name)
    if abs(number) > _MAX_INT:
        raise BadRequest400("Value of key %s is out of range" % key.key_name)
    return Key_Value_Int(key, number)


def _record_key_value_change(system: System, action: str, old: str = "", new: str = "") -> None:
    system.record_activity(
        user=identity.current.user,
        service="HTTP",
        action=action,
        field="Key/Value",
        old=old,
        new=new,
    )
    system.date_modified = utcnow()


@app.route("/systems/<fqdn>/key-values/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=KeyValuesResponse, errors=(404,)))
def get_system_key_values(fqdn: str) -> KeyValuesResponse:
    return to_key_values_response(get_system_by_fqdn(fqdn))


@app.route("/systems/<fqdn>/key-values/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_201=KeyValueResponse, errors=(401, 403, 404, 415)))
def add_system_key_value(fqdn: str, json: AddKeyValueRequest):
    system = get_editable_system(fqdn)
    key = KeyRepository(session).get_by_name(json.key_name)
    if key is None:
        raise BadRequest400("Invalid key %s" % json.key_name)
    key_value = _create_key_value(key, json.key_value)
    if key.numeric:
        system.key_values_int.append(key_value)
    else:
        system.key_values_string.append(key_value)
    _record_key_value_change(system, "Added", new="%s/%s" % (key.key_name, key_value.key_value))
    session.flush()
    return _to_key_value_response(key_value), 201


@app.route("/systems/<fqdn>/key-values/<id>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_system_key_value(fqdn: str, id: str):
    system = get_editable_system(fqdn)
    for key_values in (system.key_values_int, system.key_values_string):
        for key_value in key_values:
            if _get_key_value_id(key_value) == id:
                _record_key_value_change(
                    system, "Removed", old="%s/%s" % (key_value.key.key_name, key_value.key_value)
                )
                key_values.remove(key_value)
                return "", 204
    raise NotFound404("Key value %s does not exist on %s" % (id, system.fqdn))


def _to_float(cost: Decimal | None) -> float | None:
    return None if cost is None else float(cost)


def _to_int(measure: float | None) -> int | None:
    return None if measure is None else int(measure)


def to_lab_info_response(system: System) -> LabInfoResponse:
    """Return the lab info of the system, where unknown values are None."""
    lab_info = system.labinfo or LabInfo()
    return LabInfoResponse(
        orig_cost=_to_float(lab_info.orig_cost),
        curr_cost=_to_float(lab_info.curr_cost),
        dimensions=lab_info.dimensions,
        weight=_to_int(lab_info.weight),
        wattage=_to_int(lab_info.wattage),
        cooling=_to_int(lab_info.cooling),
    )


@app.route("/systems/<fqdn>/lab-info", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=LabInfoResponse, errors=(404,)))
def get_system_lab_info(fqdn: str) -> LabInfoResponse:
    return to_lab_info_response(get_system_by_fqdn(fqdn))


@app.route("/systems/<fqdn>/lab-info", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=LabInfoResponse, errors=(401, 403, 404, 415)))
def update_system_lab_info(fqdn: str, json: UpdateLabInfoRequest) -> LabInfoResponse:
    system = get_editable_system(fqdn)
    for field, new in json.model_dump().items():
        if field in _COSTS and new is not None:
            new = Decimal(new).quantize(Decimal("0.01"))
        old = getattr(system.labinfo, field) if system.labinfo else None
        if new == old:
            continue
        if not system.labinfo:
            system.labinfo = LabInfo()
        setattr(system.labinfo, field, new)
        system.record_activity(
            user=identity.current.user,
            service="HTTP",
            action="Changed",
            field=field,
            old=str(old) if old is not None else None,
            new=str(new) if new is not None else None,
        )
        system.date_modified = utcnow()
    return to_lab_info_response(system)


def _record_cc_change(
    system: System, action: str, old: str | None = None, new: str | None = None
) -> None:
    system.record_activity(
        user=identity.current.user, service="HTTP", action=action, field="Cc", old=old, new=new
    )
    system.date_modified = utcnow()


@app.route("/systems/<fqdn>/cc/<email>", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=NotifyCcResponse, errors=(401, 403, 404)))
def add_cc(fqdn: str, email: str) -> NotifyCcResponse:
    """Add an email address which gets the notifications about the system."""
    system = get_editable_system(fqdn)
    if email not in system.cc:
        system.cc.append(email)
        _record_cc_change(system, "Added", new=email)
    return NotifyCcResponse(notify_cc=list(system.cc))


@app.route("/systems/<fqdn>/cc/<email>", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=NotifyCcResponse, errors=(401, 403, 404)))
def remove_cc(fqdn: str, email: str) -> NotifyCcResponse:
    """Remove an email address from the notifications about the system."""
    system = get_editable_system(fqdn)
    if email in system.cc:
        system.cc.remove(email)
        _record_cc_change(system, "Removed", old=email)
    return NotifyCcResponse(notify_cc=list(system.cc))


def _to_note_response(note: Note) -> SystemNoteResponse:
    return SystemNoteResponse(
        id=note.id,
        user=to_user_response(note.user) if note.user else None,
        created=note.created.replace(tzinfo=UTC),
        deleted=note.deleted.replace(tzinfo=UTC) if note.deleted else None,
        text=note.text,
    )


def _get_note(system: System, id: int) -> Note:
    for note in system.notes:
        if note.id == id:
            return note
    raise NotFound404("Note %s does not exist on %s" % (id, system))


@app.route("/systems/<fqdn>/notes/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SystemNoteResponse, errors=(401, 403, 404, 415)))
def add_system_note(fqdn: str, json: AddSystemNoteRequest) -> SystemNoteResponse:
    """
    Records a new note for a system. System owners can use notes to record
    important, long-term information about a system in human-readable form.
    Use this to record any known limitations or unusual configurations which
    other users may need to be aware of.

    Notes are shown on the system page, rendered as Markdown.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string text: The text of the new note.
    """
    system = get_editable_system(fqdn)
    with convert_internal_errors():
        note = system.add_note(text=json.text, user=identity.current.user, service="HTTP")
    session.flush()
    session.refresh(note)
    return _to_note_response(note)


@app.route("/systems/<fqdn>/notes/<int:id>", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemNoteResponse, errors=(404,)))
def get_system_note(fqdn: str, id: int) -> SystemNoteResponse:
    """
    Returns details of a note recorded against a system.

    :param fqdn: The system's fully-qualified domain name.
    :param id: The id of the note.
    """
    return _to_note_response(_get_note(get_system_by_fqdn(fqdn), id))


@app.route("/systems/<fqdn>/notes/<int:id>", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SystemNoteResponse, errors=(401, 403, 404, 415)))
def update_system_note(fqdn: str, id: int, json: UpdateSystemNoteRequest) -> SystemNoteResponse:
    """
    Updates an existing note for a system.

    Currently, the only permitted operation is to mark a note as deleted, by
    setting the "deleted" key to "now". Deleted notes are hidden by default in
    the web UI, although users can still view them by requesting them
    explicitly.

    :param fqdn: The system's fully-qualified domain name.
    :param id: The id of the note to be updated.
    :jsonparam string deleted: Timestamp at which the note should be deleted.
      The only permitted value is "now".
    """
    note = _get_note(get_editable_system(fqdn), id)
    note.deleted = utcnow().replace(microsecond=0)
    return _to_note_response(note)


def _find_rules(
    policy: SystemAccessPolicy | None, query: AccessPolicyFilterQuery
) -> Iterable[SystemAccessPolicyRule]:
    user_names = query.user
    if query.mine:
        if not identity.current.user:
            raise Unauthorised401("The 'mine' access policy filter requires authentication")
        user_names = [identity.current.user.user_name]
    if policy is None:
        return []
    rules = SystemAccessPolicyRule.query.filter(SystemAccessPolicyRule.policy == policy)
    if user_names:
        rules = rules.join(SystemAccessPolicyRule.user).filter(User.user_name.in_(user_names))
    elif query.group:
        rules = rules.join(SystemAccessPolicyRule.group).filter(Group.group_name.in_(query.group))
    return rules


def _get_editable_policy(fqdn: str) -> SystemAccessPolicy:
    system = get_system_by_fqdn(fqdn)
    if not system.can_edit_policy(identity.current.user):
        raise Forbidden403("Cannot edit system policy")
    if not system.custom_access_policy:
        system.custom_access_policy = SystemAccessPolicy()
    return system.custom_access_policy


@app.route("/systems/<fqdn>/access-policy", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=AccessPolicyResponse, errors=(401, 404)))
def get_system_access_policy(fqdn: str, query: AccessPolicyFilterQuery) -> AccessPolicyResponse:
    """
    Returns the custom access policy for a system, including all the rules making up
    the policy.

    :param fqdn: The system's fully-qualified domain name.
    """
    policy = get_system_by_fqdn(fqdn).custom_access_policy
    return to_filtered_access_policy_response(policy, _find_rules(policy, query))


@app.route("/systems/<fqdn>/active-access-policy/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=AccessPolicyResponse, errors=(401, 404)))
def get_active_access_policy(fqdn: str, query: AccessPolicyFilterQuery) -> AccessPolicyResponse:
    """
    Returns the active access policy for a system, including all the rules making up
    the policy.

    :param fqdn: The system's fully-qualified domain name.

    """
    policy = get_system_by_fqdn(fqdn).active_access_policy
    return to_filtered_access_policy_response(policy, _find_rules(policy, query))


@app.route("/systems/<fqdn>/access-policy", methods=["PUT"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=AccessPolicyResponse, errors=(401, 403, 404, 415)))
def save_system_access_policy(fqdn: str, json: SaveAccessPolicyRequest) -> AccessPolicyResponse:
    """
    Updates the custom access policy for a system.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam array rules: List of rules to include in the new policy. This
      replaces all existing rules in the policy. Each rule is a JSON object
      with ``user``, ``group``, and ``everybody`` keys.
    """
    policy = _get_editable_policy(fqdn)
    _edit_access_policy_rules(policy.system, policy, [rule.model_dump() for rule in json.rules])
    session.flush()
    return to_access_policy_response(policy)


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/access-policy", methods=["POST"])
def save_system_access_policy_post(fqdn):
    return save_system_access_policy(fqdn)


@app.route("/systems/<fqdn>/access-policy/rules/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404, 415)))
def add_system_access_policy_rule(fqdn: str, json: AddAccessPolicyRuleRequest):
    """
    Adds a new rule to the custom access policy for a system. Each rule in the policy
    grants a permission to a single user, a group of users, or to everybody.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string permission: Name of the permission to grant. See
      :ref:`system-access-policies`.
    :jsonparam string user: User name of the user to whom the permission is
      granted.
    :jsonparam string group: Name of the group to which the permission is
      granted.
    :jsonparam bool everybody: If true, the permission is granted to everybody.

    A rule can only apply to a user, or a group, or everybody, therefore the
    ``user``, ``group``, and ``everybody`` keys are mutually exclusive. It is
    invalid for more than one of them to be non-``null``.
    """
    policy = _get_editable_policy(fqdn)
    user = None
    group = None
    if json.user:
        user = User.by_user_name(json.user)
        if not user:
            raise BadRequest400("User '%s' does not exist" % json.user)
        if user.removed:
            raise BadRequest400("Cannot add deleted user %s to access policy" % user.user_name)
    if json.group:
        group = GroupRepository(session).get_by_name(json.group)
        if group is None:
            raise BadRequest400("Group '%s' does not exist" % json.group)
    rule = policy.add_rule(
        user=user,
        group=group,
        everybody=json.everybody,
        permission=SystemPermission(json.permission),
    )
    rule.record_creation(service="HTTP")
    return "", 204


@app.route("/systems/<fqdn>/access-policy/rules/", methods=["DELETE"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_204", errors=(401, 403, 404)))
def delete_system_access_policy_rules(fqdn: str, query: AccessPolicyRuleQuery):
    """
    Deletes one or more matching rules from a system's custom access policy.

    :param fqdn: The system's fully-qualified domain name.
    :queryparam permission: Delete rules which grant the named permission. See
      :ref:`system-access-policies`.
    :queryparam user: Delete rules which apply to the user with this username.
    :queryparam group: Delete rules which apply to this group.
    :queryparam everybody: Delete rules which apply to everybody. The value of
      this parameter is ignored.
    :status 204: Matching rules have been deleted.
    :status 400: The permission is missing, or the user, group or everybody.
    """
    policy = _get_editable_policy(fqdn)
    rules = SystemAccessPolicyRule.query.filter(
        SystemAccessPolicyRule.policy == policy,
        SystemAccessPolicyRule.permission.in_([SystemPermission(p) for p in query.permission]),
    )
    if query.user is not MISSING:
        rules = rules.join(SystemAccessPolicyRule.user).filter(User.user_name.in_(query.user))
    elif query.group is not MISSING:
        rules = rules.join(SystemAccessPolicyRule.group).filter(Group.group_name.in_(query.group))
    else:
        rules = rules.filter(SystemAccessPolicyRule.everybody)
    for rule in rules:
        rule.record_deletion(service="HTTP")
        policy.rules.remove(rule)
    return "", 204


@app.route("/systems/<fqdn>/problem-reports/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_201", errors=(401, 404, 415)))
def report_problem(fqdn: str, json: ProblemReportRequest):
    """
    Submits a problem report about a system. The report is forwarded to the
    system owner and any other addresses on the system's notification cc list.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string message: Description of the problem being reported.
    :jsonparam int recipe_id: Optional id of the recipe which had the problem.
        The report includes a link to it.
    :status 201: Problem report was created.
    :status 400: The recipe does not exist.
    """
    system = get_system_by_fqdn(fqdn)
    message = (json.message or "").strip()
    recipe = None
    if json.recipe_id is not None:
        recipe = session.get(Recipe, json.recipe_id)
        if recipe is None:
            raise BadRequest400("Recipe not found")
    user = identity.current.user
    mail.system_problem_report(system, message, recipe=recipe, reporter=user)
    system.record_activity(
        user=user, service="HTTP", action="Reported problem", field="Status", new=message
    )
    return "Reported", 201


@app.route("/systems/<fqdn>/loan-requests/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_201", errors=(401, 404, 415)))
def request_loan(fqdn: str, json: LoanRequest):
    """
    Submits a loan request for a system. The loan request is forwarded to the
    system owner and any other addresses on the system's notification cc list
    for their action.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string message: Reason for the loan request.
    :status 201: The loan request was created.
    """
    system = get_system_by_fqdn(fqdn)
    message = (json.message or "").strip()
    mail.system_loan_request(system, message, identity.current.user, system.owner.email_address)
    return "Requested", 201


def _to_system_reservation_response(reservation: Reservation) -> SystemReservationResponse:
    finish_time = reservation.finish_time
    return SystemReservationResponse(
        type=reservation.type,
        user=to_user_response(reservation.user),
        start_time=reservation.start_time.replace(tzinfo=UTC),
        finish_time=finish_time.replace(tzinfo=UTC) if finish_time else None,
        recipe_id=reservation.recipe.id if reservation.recipe else None,
    )


@app.route("/systems/<fqdn>/reservations/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SystemReservationResponse, errors=(401, 403, 404)))
def reserve(fqdn: str) -> SystemReservationResponse:
    """
    Reserves the system "manually" (that is, bypassing the scheduler).

    :param fqdn: The system's fully-qualified domain name.
    """
    system = get_system_by_fqdn(fqdn)
    with convert_internal_errors():
        reservation = system.reserve_manually(service="HTTP", user=identity.current.user)
    session.flush()
    session.refresh(reservation)
    return _to_system_reservation_response(reservation)


@app.route("/systems/<fqdn>/reservations/+current", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SystemReservationResponse, errors=(401, 403, 404, 415)))
def update_reservation(fqdn: str, json: EndReservationRequest) -> SystemReservationResponse:
    """
    Updates the system's current reservation. The only permitted update is to
    end the reservation (returning the system).

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string finish_time: Must be the string ``now``, indicating that
      the reservation should end now. The system will be returned.
    """
    system = get_system_by_fqdn(fqdn)
    user = identity.current.user
    if not system.can_unreserve(user):
        raise Forbidden403("Cannot return system")
    reservation = system.open_reservation
    if not reservation:
        raise BadRequest400("System %s is not currently reserved" % fqdn)
    with convert_internal_errors():
        if reservation.type == "recipe":
            recipe = reservation.recipe
            if recipe.status != TaskStatus.reserved:
                raise BadRequest400("Cannot return system with running R:%s" % recipe.id)
            recipe.return_reservation()
        else:
            system.unreserve(service="HTTP", reservation=reservation, user=user)
    session.flush()
    session.refresh(reservation)
    return _to_system_reservation_response(reservation)


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/reservations/+current", methods=["PUT"])
def update_reservation_put(fqdn):
    return update_reservation(fqdn)


def _to_loan_response(system: System) -> LoanResponse:
    return LoanResponse(
        recipient=system.loaned.user_name,
        recipient_user=to_user_response(system.loaned),
        comment=system.loan_comment,
    )


@app.route("/systems/<fqdn>/loans/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=LoanResponse, errors=(401, 403, 404, 415)))
def grant_loan(fqdn: str, json: GrantLoanRequest) -> LoanResponse:
    """
    Lends the system to the specified user, or borrows the system for
    the current user if no other user is specified.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam object recipient: JSON object containing a ``user_name`` key
      identifying the user to whom the loan will be granted. If this parameter
      is ``null`` or absent, the loan is granted to the user submitting this
      request.
    :jsonparam string comment: Comment recorded with the loan. Used to record
      the purpose or conditions of the loan.
    """
    system = get_system_by_fqdn(fqdn)
    if json.recipient is None:
        user_name = identity.current.user.user_name
    elif isinstance(json.recipient, str):
        user_name = json.recipient
    else:
        user_name = json.recipient.user_name
    if not user_name:
        raise BadRequest400("The user name of the recipient is empty")
    with convert_internal_errors():
        system.grant_loan(user_name, json.comment, service="HTTP")
    return _to_loan_response(system)


@app.route("/systems/<fqdn>/loans/+current", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=ReturnedLoanResponse, errors=(401, 403, 404, 415)))
def update_loan(fqdn: str, json: UpdateLoanRequest) -> ReturnedLoanResponse:
    """
    Updates the current loan for a system. Currently, the only permitted update
    is to end the loan.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string finish: Must be the string ``now``, indicating that the
      reservation should end now. The system will be returned.
    """
    system = get_system_by_fqdn(fqdn)
    with convert_internal_errors():
        system.return_loan(service="HTTP")
    return ReturnedLoanResponse()


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/loans/+current", methods=["PUT"])
def update_loan_put(fqdn):
    return update_loan(fqdn)


def _to_current_reservation_response(system: System) -> CurrentReservationResponse:
    response = CurrentReservationResponse(
        user=to_user_response(system.user), user_name=system.user.user_name
    )
    reservation = system.open_reservation
    if reservation and reservation.type == "recipe":
        response.recipe_id = str(reservation.recipe.id)
        response.start_time = "%s UTC" % reservation.recipe.start_time
    return response


@app.route("/systems/<fqdn>/status", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemStatusResponse, errors=(404,)))
def get_system_status(fqdn: str) -> SystemStatusResponse:
    system = get_system_by_fqdn(fqdn)
    return SystemStatusResponse(
        condition=system.status.value,
        current_loan=_to_loan_response(system) if system.loaned else None,
        current_reservation=_to_current_reservation_response(system) if system.user else None,
    )


def _to_utc(time: datetime | None) -> datetime | None:
    return time.replace(tzinfo=UTC) if time else None


def _to_power_command_response(command: Command | CommandItem) -> PowerCommandResponse:
    return PowerCommandResponse(
        id=command.id,
        user=to_user_response(command.user) if command.user else None,
        service=command.service,
        submitted=command.queue_time.replace(tzinfo=UTC),
        start_time=_to_utc(command.start_time),
        finish_time=_to_utc(command.finish_time),
        action=command.action,
        message=command.error_message,
        status=command.status.value,
    )


def _to_installation_response(installation: Installation) -> InstallationResponse:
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
        commands=[_to_power_command_response(command) for command in commands],
        rebooted=_to_utc(installation.rebooted),
        install_started=_to_utc(installation.install_started),
        install_finished=_to_utc(installation.install_finished),
        postinstall_finished=_to_utc(installation.postinstall_finished),
    )


def _provision(
    system: System, distro_tree: DistroTree, options: InstallOptions, user: User
) -> Installation:
    installation = distro_tree.create_installation_from_tree()
    installation.tree_url = distro_tree.url_in_lab(lab_controller=system.lab_controller)
    installation.system = system
    session.add(installation)

    ks_keyword = options.ks_meta.get("ks_keyword", "inst.ks")
    if ks_keyword not in options.kernel_options:
        kickstart = generate_kickstart(
            install_options=options,
            distro_tree=distro_tree,
            system=system,
            user=user,
            installation=installation,
        )
        options.kernel_options[ks_keyword] = kickstart.link
    else:
        kickstart = None
    uses_uboot = system.kernel_type and system.kernel_type.uboot
    by_kernel = ImageType.uimage if uses_uboot else ImageType.kernel
    by_initrd = ImageType.uinitrd if uses_uboot else ImageType.initrd
    kernel_type = system.kernel_type or KernelType.by_name("default")
    installation.kernel_path = distro_tree.image_by_type(by_kernel, kernel_type).path
    installation.initrd_path = distro_tree.image_by_type(by_initrd, kernel_type).path
    installation.kernel_options = options.kernel_options_str
    installation.rendered_kickstart = kickstart
    system.configure_netboot(installation=installation, service="HTTP")
    system.record_activity(
        user=user,
        service="HTTP",
        action="Provision",
        field="Distro Tree",
        new=str(distro_tree),
    )
    return installation


@app.route("/systems/<fqdn>/installations/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=InstallationResponse, errors=(401, 403, 404, 415)))
def provision_system(fqdn: str, json: ProvisionSystemRequest) -> InstallationResponse:
    """
    Instructs Beaker to begin provisioning a system (installing an operating
    system).

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam object distro_tree: JSON object containing an ``id`` key
      identifying the distro tree to be provisionied.
    :jsonparam string ks_meta: Kickstart metadata variables. See
      :ref:`kickstart-metadata`.
    :jsonparam string koptions: Kernel options to be passed to the installer.
      See :ref:`kernel-options`.
    :jsonparam string koptions_post: Kernel options to be configured after
      installation.
    :jsonparam boolean reboot: If true, the system will be rebooted immediately
      after the installer netboot configuration has been set up.
    """
    system = get_system_by_fqdn(fqdn)
    user = identity.current.user
    if not system.can_configure_netboot(user):
        raise Forbidden403("Cannot provision system")
    distro_tree = DistroTreeRepository(session).get(json.distro_tree.id)
    if distro_tree is None:
        raise BadRequest400("Distro tree not found")
    if users.is_root_password_expired(session, user):
        raise Forbidden403(
            "Your root password has expired, you must change or clear it in order to provision."
        )
    with convert_internal_errors():
        options = system.manual_provision_install_options(distro_tree).combined_with(
            InstallOptions.from_strings(json.ks_meta, json.koptions, json.koptions_post)
        )
        installation = _provision(system, distro_tree, options, user)
        if json.reboot:
            system.action_power(action="reboot", installation=installation, service="HTTP")
    session.flush()
    session.expire_all()
    return _to_installation_response(installation)


@app.route("/systems/<fqdn>/commands/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=PowerCommandListResponse, errors=(404,)))
def get_system_command_queue(fqdn: str, query: PowerCommandListQuery) -> PowerCommandListResponse:
    """
    Returns a pageable JSON collection of the power commands for a system.
    Refer to :ref:`pageable-json-collections`.

    The following fields are supported for filtering and sorting:

    ``id``
        ID of the power command.
    ``user``
        Username of the user who performed the action.
    ``user.user_name``
        Username of the user who performed the action.
    ``user.email_address``
        Email address of the user who performed the action.
    ``user.display_name``
        Full display name of the user who performed the action.
    ``service``
        Service through which the power command was submitted. Usually this is
        ``XMLRPC``, ``HTTP``, or ``Scheduler``.
    ``submitted``
        Timestamp at which the command was submitted (enqueued).
    ``start_time``
        Timestamp at which the command started running. This is ``null`` for
        commands which are still queued.
    ``finish_time``
        Timestamp at which the command finished. This is ``null`` for commands
        which are still queued or which were aborted due to a problem with
        command processing.
    ``action``
        Power action to be performed: ``on``, ``off``, ``interrupt``,
        ``clear_netboot``, ``configure_netboot``, ``truncate_logs``.
    ``status``
        Status of this command: ``Queued``, ``Running``, ``Completed``,
        ``Failed``, ``Aborted``.
    ``message``
        If the command is failed or aborted, the message gives further
        information. For queued, running, and completed commands the message is
        empty.
    """
    page = queries.list_commands(session, query, get_system_by_fqdn(fqdn))
    return PowerCommandListResponse.from_page(
        [_to_power_command_response(command) for command in page.entries], page, query
    )


@app.route("/systems/<fqdn>/commands/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=PowerCommandResponse, errors=(401, 403, 404, 415)))
def system_command(
    fqdn: str, json: SystemCommandRequest, form: SystemCommandFormRequest
) -> PowerCommandResponse:
    """
    Queues a power command for a system. After a command is queued the lab
    controller will pick it up and execute it.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string action: Action to be queued: ``on``, ``off``,
      ``interrupt``, ``clear_netboot``.
    :jsonparam bool only_if_current_user_matches: Queue a power command only
      if the current user matches the system user.
    """
    system = get_system_by_fqdn(fqdn)
    user = identity.current.user
    if not system.lab_controller:
        raise BadRequest400("System is not attached to a lab controller")
    if not system.can_power(user):
        raise Forbidden403("You do not have permission to control this system")
    body = json or form
    if body.only_if_current_user_matches and system.user is not None and system.user != user:
        raise Forbidden403("You are not the current user of the system")
    if body.action == "clear_netboot":
        command = system.clear_netboot(service="HTTP")
    elif system.power:
        command = system.action_power(service="HTTP", action=body.action)
    else:
        raise BadRequest400("System is not configured for power support")
    session.flush()
    session.refresh(command)
    return _to_power_command_response(command)


def _to_cpu_summary_response(cpu: Cpu) -> CpuSummaryResponse:
    return CpuSummaryResponse(
        vendor=cpu.vendor,
        model=cpu.model,
        model_name=cpu.model_name,
        family=cpu.family,
        stepping=cpu.stepping,
        speed=cpu.speed,
        processors=cpu.processors,
        cores=cpu.cores,
        sockets=cpu.sockets,
        hyper=cpu.hyper,
    )


def _to_system_summary_response(system: System, user: User | None) -> SystemSummaryResponse:
    reservation = system.open_reservation
    return SystemSummaryResponse(
        id=system.id,
        fqdn=system.fqdn,
        status=system.status.value,
        type=system.type.value,
        vendor=system.vendor,
        model=system.model,
        serial=system.serial,
        location=system.location,
        lender=system.lender,
        memory=system.memory,
        hypervisor=system.hypervisor.hypervisor if system.hypervisor else None,
        numa_nodes=system.numa.nodes if system.numa else None,
        arches=[arch.arch for arch in system.arch],
        pools=sorted(pool.name for pool in system.pools),
        owner=system.owner.user_name,
        user=system.user.user_name if system.user else None,
        loaned_to=system.loaned.user_name if system.loaned else None,
        loan_comment=system.loan_comment,
        lab_controller=system.lab_controller.fqdn if system.lab_controller else None,
        power_type=system.power.power_type.name if system.power else None,
        notes=[note.text for note in system.notes if not note.deleted],
        added_at=system.date_added.replace(tzinfo=UTC),
        inventoried_at=_to_utc(system.date_lastcheckin),
        reserved_at=_to_utc(reservation.start_time) if reservation else None,
        is_free=system.is_free(user) if user else None,
        cpu=_to_cpu_summary_response(system.cpu) if system.cpu else None,
    )


def list_systems(query: SystemListQuery) -> SystemListResponse:
    """Return one page as a response body."""
    user = identity.current.user
    distro_tree_id = None if query.distro_tree_id is MISSING else query.distro_tree_id
    criteria = get_search_criteria(query.scope, query.q, distro_tree_id)
    page = queries.list_systems(session, query, user, criteria)
    return SystemListResponse.from_page(
        [_to_system_summary_response(system, user) for system in page.entries], page, query
    )


@app.route("/systems", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemListResponse, errors=(401,)))
def get_systems(query: SystemListQuery) -> SystemListResponse:
    return list_systems(query)


_SYSTEM_PERMISSIONS = (
    "can_change_fqdn",
    "can_add_to_pool",
    "can_change_owner",
    "can_edit_policy",
    "can_change_notify_cc",
    "can_change_status",
    "can_change_type",
    "can_change_hardware",
    "can_change_power",
    "can_change_notes",
    "can_view_power",
    "can_power",
    "can_configure_netboot",
    "can_take",
    "can_return",
    "can_borrow",
    "can_lend",
    "can_return_loan",
    "can_reserve",
)


def _get_system_permissions(system: System, user: User | None) -> dict[str, bool]:
    if user is None:
        return dict.fromkeys(_SYSTEM_PERMISSIONS, False)
    can_edit = system.can_edit(user)
    reservation = system.open_reservation
    return {
        "can_change_fqdn": can_edit,
        "can_add_to_pool": can_edit,
        "can_change_owner": bool(system.can_change_owner(user)),
        "can_edit_policy": bool(system.can_edit_policy(user)),
        "can_change_notify_cc": can_edit,
        "can_change_status": can_edit,
        "can_change_type": can_edit,
        "can_change_hardware": can_edit,
        "can_change_power": can_edit,
        "can_change_notes": can_edit,
        "can_view_power": bool(system.can_view_power(user)),
        "can_power": bool(system.can_power(user)),
        "can_configure_netboot": bool(system.can_configure_netboot(user)),
        "can_take": bool(system.is_free(user) and system.can_reserve_manually(user)),
        "can_return": bool(
            reservation is not None and reservation.type != "recipe" and system.can_unreserve(user)
        ),
        "can_borrow": bool(system.loaned is not user and system.can_borrow(user)),
        "can_lend": bool(system.can_lend(user)),
        "can_return_loan": bool(system.loaned is not None and system.can_return_loan(user)),
        "can_reserve": bool(system.can_reserve(user)),
    }


def _get_power_fields(power: Power | None, power_types: Sequence[str]) -> dict[str, object]:
    return {
        "power_type": power.power_type.name if power else None,
        "power_address": power.power_address if power else None,
        "power_user": power.power_user if power else None,
        "power_password": power.power_passwd if power else None,
        "power_id": power.power_id if power else None,
        "power_quiescent_period": power.power_quiescent_period
        if power
        else Power.default_quiescent_period,
        "possible_power_types": list(power_types),
    }


def _get_cpu_fields(cpu: Cpu) -> dict[str, object]:
    return {
        "cpu_flags": [flag.flag for flag in cpu.flags],
        "cpu_vendor": cpu.vendor,
        "cpu_model": cpu.model,
        "cpu_family": cpu.family,
        "cpu_stepping": cpu.stepping,
        "cpu_speed": cpu.speed,
        "cpu_processors": cpu.processors,
        "cpu_cores": cpu.cores,
        "cpu_sockets": cpu.sockets,
        "cpu_hyper": cpu.hyper,
    }


def _to_hardware_scan_response(recipe: Recipe) -> HardwareScanResponse:
    return HardwareScanResponse(
        recipe_id=recipe.id, job_id=recipe.recipeset.job.t_id, status=recipe.status.value
    )


def _to_disk_response(disk: Disk) -> DiskResponse:
    return DiskResponse(
        model=disk.model,
        size=disk.size,
        sector_size=disk.sector_size,
        phys_sector_size=disk.phys_sector_size,
    )


def _to_active_access_policy_response(system: System) -> ActiveAccessPolicyResponse:
    pool = system.active_access_policy.system_pool
    if pool is None:
        return ActiveAccessPolicyResponse(type="custom")
    return ActiveAccessPolicyResponse(type="pool", pool_name=pool.name)


def to_system_details_response(system: System, user: User | None) -> SystemDetailsResponse:
    """Return the system with everything the user can see and do as a response body."""
    choices = queries.get_system_choices(session, system)
    usage = queries.get_system_usage(session, system, since=utcnow() - timedelta(days=7))
    permissions = _get_system_permissions(system, user)
    policy = system.custom_access_policy
    distro_tree = system.reprovision_distro_tree
    scan = system.find_current_hardware_scan_recipe()
    current, previous = system.open_reservation, usage.previous_reservation
    fields: dict[str, object] = {**permissions}
    if permissions["can_view_power"]:
        fields |= _get_power_fields(system.power, choices.power_types)
    if system.cpu:
        fields |= _get_cpu_fields(system.cpu)
    return SystemDetailsResponse.model_validate(
        {
            **fields,
            "id": system.id,
            "fqdn": system.fqdn,
            "owner": to_user_response(system.owner),
            "notify_cc": list(system.cc),
            "status": system.status.value,
            "possible_statuses": [status.value for status in SystemStatus],
            "status_reason": system.status_reason,
            "status_since": system.status_durations[0].start_time.replace(tzinfo=UTC),
            "type": system.type.value,
            "possible_types": [type.value for type in SystemType],
            "arches": [arch.arch for arch in system.arch],
            "possible_arches": [arch.arch for arch in choices.arches],
            "lab_controller_id": system.lab_controller_id,
            "possible_lab_controllers": [
                to_lab_controller_response(lab_controller)
                for lab_controller in choices.lab_controllers
            ],
            "possible_osmajors": [osmajor.osmajor for osmajor in choices.osmajors],
            "kernel_type": system.kernel_type.kernel_type,
            "possible_kernel_types": list(choices.kernel_types),
            "location": system.location,
            "lender": system.lender,
            "release_action": system.release_action.value,
            "possible_release_actions": [action.value for action in ReleaseAction],
            "reprovision_distro_tree": distro_tree and to_distro_tree_name_response(distro_tree),
            "has_power": bool(system.power and system.power.power_type),
            "has_console": False,
            "created_date": system.date_added.replace(tzinfo=UTC),
            "hardware_scan_date": _to_utc(system.date_lastcheckin),
            "in_progress_scan": scan and _to_hardware_scan_response(scan),
            "hypervisor": system.hypervisor and system.hypervisor.hypervisor,
            "possible_hypervisors": list(choices.hypervisors),
            "vendor": system.vendor,
            "model": system.model,
            "serial_number": system.serial,
            "mac_address": system.mac_address,
            "memory": system.memory,
            "numa_nodes": system.numa and system.numa.nodes,
            "cpu_model_name": system.cpu and system.cpu.model_name,
            "disks": [_to_disk_response(disk) for disk in system.disks],
            "disk_space": sum(disk.size or 0 for disk in system.disks) if system.disks else None,
            "disk_count": len(system.disks) or None,
            "notes": [_to_note_response(note) for note in system.notes],
            "pools": [pool.name for pool in system.pools],
            "active_access_policy": _to_active_access_policy_response(system),
            "access_policy": to_filtered_access_policy_response(
                policy, policy.rules if policy else []
            ),
            "queue_size": usage.queue_size,
            "recipes_run_past_week": usage.recipes,
            "recipes_aborted_past_week": usage.aborted_recipes,
            "current_reservation": current and _to_system_reservation_response(current),
            "previous_reservation": previous and _to_system_reservation_response(previous),
            "current_loan": _to_loan_response(system) if system.loaned else None,
            "can_remove_from_pool": {
                pool.name: bool(user and (permissions["can_add_to_pool"] or pool.can_edit(user)))
                for pool in system.pools
            },
        }
    )


@app.route("/systems/", methods=["POST"])
@auth_required
@api.validate(resp=ApiResponse("HTTP_302", errors=(401, 403, 409, 415)))
def add_system(json: AddSystemRequest, form: AddSystemFormRequest):
    """
    Adds a new system to Beaker. The request must be :mimetype:`application/json`.

    :jsonparam string fqdn: Fully-qualified domain name for the new system.
    :jsonparam object owner: JSON object containing a ``user_name`` key
      identifying the new owner for the system.
    :jsonparam string status: System status: ``Automated``, ``Manual``,
      ``Broken``, or ``Removed``.
    :jsonparam string status_reason: Description of why the status has been
      changed. Only valid when the status is ``Broken`` or ``Removed``.
    :jsonparam string type: System type: ``Machine``, ``Prototype``,
      ``Resource``.
    :jsonparam array arches: Array of architecture names (strings) supported by
      the system, for example ``['i386', 'x86_64']``.
    :jsonparam int lab_controller_id: Lab controller which the system is
      attached to.
    :jsonparam object lab_controller: JSON object containing a ``fqdn`` key
      identifying the lab controller which the system is attached to.
    :jsonparam string power_type: Remote power control type. This value must be
      a valid power type configured by the Beaker administrator (or one of the
      Beaker defaults).
    :jsonparam string power_address: Address passed to the power control script.
    :jsonparam string power_user: Username passed to the power control script.
    :jsonparam string power_password: Password passed to the power control script.
    :jsonparam string power_id: Unique identifier passed to the power control
      script. The meaning of the power ID depends on which power type is
      selected. Typically this field identifies a particular plug, socket,
      port, or virtual guest name.
    :jsonparam int power_quiescent_period: Quiescent period for power control.
      Beaker will delay at least this long between consecutive power commands.
    :jsonparam string release_action: Action to take whenever a reservation for
      this system is returned: ``PowerOff``, ``LeaveOn``, ``ReProvision``.
    :jsonparam object reprovision_distro_tree: JSON object containing an ``id``
      key identifying the distro tree to be installed when the release action
      is ``ReProvision``.
    :jsonparam string location: Physical location of the system.
    :jsonparam string lender: Organization who lent this system to Beaker's
      inventory.
    :jsonparam string kernel_type: Kernel types are only relevant for the ARM
      architecture.
    :jsonparam string hypervisor: Type of hypervisor which this system is
      hosted on, or ``null`` if it is not virtualized. Valid values are
      configurable by the Beaker administrator, but by default include:
      ``KVM``, ``Xen``, ``HyperV``, ``VMWare``.
    :jsonparam string vendor: Vendor who produced the system.
    :jsonparam string model: Model name or number.
    :jsonparam string serial_number: Serial number.
    :jsonparam string mac_address: MAC address of the default network interface.
    :jsonparam int memory: Amount of memory (MB) installed in the system.
    :jsonparam int numa_nodes: Number of nodes in the system's NUMA topology.
    :jsonparam object active_access_policy: JSON object containing a ``pool_name``
      key with the name of the system pool or a ``custom`` key set to True to change
      the active access policy for the system.

    :status 302: The system was successfully created and can be found at the
      redirected location.
    """
    data = json.model_dump(exclude_unset=True) if json else {}
    fqdn = json.fqdn if json else form.fqdn
    user = identity.current.user
    if queries.has_system(session, fqdn):
        raise Conflict409("System with fqdn %r already exists" % fqdn)
    with convert_internal_errors():
        system = System(fqdn=fqdn, owner=user)
        session.add(system)
        # new systems are visible to everybody by default
        system.custom_access_policy = SystemAccessPolicy()
        system.custom_access_policy.rules.append(
            SystemAccessPolicyRule(permission=SystemPermission.view)
        )
        _update_system(system, data)
    # XXX this should be 201 with Location: /systems/FQDN/ but 302 is more
    # convenient because it lets us use a traditional browser form without AJAX
    # handling, and for now we're redirecting to /view/FQDN until that is moved
    # to /systems/FQDN/
    return redirect(absolute_url(system.href))


@app.route("/systems/<fqdn>/", methods=["GET"])
@api.validate(resp=ApiResponse(HTTP_200=SystemDetailsResponse, errors=(404,)))
def get_system(fqdn: str) -> SystemDetailsResponse:
    """
    Provides detailed information about a system in JSON format. In a future
    release this will be consolidated with the :http:get:`/view/(fqdn)`
    resource.

    :param fqdn: The system's fully-qualified domain name.
    """
    return to_system_details_response(get_system_by_fqdn(fqdn), identity.current.user)


def _rename_system(system: System, fqdn: str) -> None:
    if queries.has_system(session, fqdn):
        raise Conflict409("System %s already exists" % fqdn)
    old_fqdn = system.fqdn
    with convert_internal_errors():
        system.fqdn = fqdn
    system.record_activity(
        user=identity.current.user,
        service="HTTP",
        action="Changed",
        field="FQDN",
        old=old_fqdn,
        new=fqdn,
    )


@app.route("/systems/<fqdn>/", methods=["PATCH"])
@auth_required
@api.validate(resp=ApiResponse(HTTP_200=SystemDetailsResponse, errors=(401, 403, 404, 409, 415)))
def update_system(fqdn: str, json: UpdateSystemRequest):
    """
    Updates attributes of an existing system. The request body must be a JSON
    object containing one or more of the following keys.

    :param fqdn: The system's fully-qualified domain name.
    :jsonparam string fqdn: New FQDN for the system (it will be renamed).

    See :http:POST:`/systems/` for more parameters.

    :status 200: System was updated.
    :status 400: Invalid data was given.
    :status 409: Attempted to change the lab controller while the system is
      reserved. Return the system (cancel the running recipe) before changing
      which lab controller it is attached to.
    """
    system = get_system_by_fqdn(fqdn)
    changed = _update_system(system, json.model_dump(exclude_unset=True))
    headers = {}
    if json.fqdn is not MISSING and json.fqdn.lower() != system.fqdn:
        _rename_system(system, json.fqdn.lower())
        changed = True
        headers["Location"] = absolute_url(system.href)
    if changed:
        # XXX clear checksum!?
        system.date_modified = utcnow()
    session.flush()
    session.expire_all()
    return to_system_details_response(system, identity.current.user), 200, headers


# For compat only. Separate function so that it doesn't appear in the docs.
@app.route("/systems/<fqdn>/", methods=["POST"])
def update_system_post(fqdn):
    return update_system(fqdn)
