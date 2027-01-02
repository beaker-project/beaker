# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from collections.abc import Callable, Iterable
from datetime import UTC
from decimal import Decimal

from pydantic import MISSING

from bkr.common.helpers import utcnow
from bkr.server import identity, mail
from bkr.server.api.system_actions import _edit_access_policy_rules
from bkr.server.api.systems import get_editable_system, get_system_by_fqdn
from bkr.server.app import app
from bkr.server.core.access_policies import (
    to_access_policy_response,
    to_filtered_access_policy_response,
)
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
from bkr.server.flask_util import (
    BadRequest400,
    Forbidden403,
    NotFound404,
    Unauthorised401,
    auth_required,
    convert_internal_errors,
)
from bkr.server.groups.repository import GroupRepository
from bkr.server.key_types.repository import KeyRepository
from bkr.server.model import (
    Arch,
    ExcludeOSMajor,
    ExcludeOSVersion,
    Group,
    Key,
    Key_Value_Int,
    Key_Value_String,
    LabInfo,
    Note,
    OSMajor,
    OSVersion,
    Provision,
    ProvisionFamily,
    ProvisionFamilyUpdate,
    Recipe,
    Reservation,
    System,
    SystemAccessPolicy,
    SystemAccessPolicyRule,
    SystemPermission,
    TaskStatus,
    User,
)
from bkr.server.os_majors.repository import OSMajorRepository
from bkr.server.os_versions.repository import OSVersionRepository
from bkr.server.systems import queries
from bkr.server.systems.queries import ReservationItem
from bkr.server.systems.schemas import (
    AccessPolicyFilterQuery,
    AddKeyValueRequest,
    AddSystemNoteRequest,
    CurrentReservationResponse,
    EndReservationRequest,
    ExcludedFamiliesResponse,
    ExcludedFamilyResponse,
    GrantLoanRequest,
    KeyValueResponse,
    KeyValuesResponse,
    LabInfoResponse,
    LoanRequest,
    LoanResponse,
    NotifyCcResponse,
    ProblemReportRequest,
    ReplaceExcludedFamiliesRequest,
    ReservationListQuery,
    ReservationListResponse,
    ReservationResponse,
    ReturnedLoanResponse,
    SaveSystemInstallOptionsRequest,
    SystemInstallOptionsEntryResponse,
    SystemInstallOptionsResponse,
    SystemNoteResponse,
    SystemReservationResponse,
    SystemStatusResponse,
    UpdateLabInfoRequest,
    UpdateLoanRequest,
    UpdateSystemNoteRequest,
)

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
