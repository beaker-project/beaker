# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from lxml import etree
from pydantic import ValidationError

from bkr.server.core.errors import InvalidError
from bkr.server.jobs.schemas import (
    DistroRequest,
    GuestRecipeRequest,
    MachineRecipeRequest,
    RecipeRequest,
    RecipeSetRequest,
    RepoRequest,
    ReservationRequest,
    SubmitJobRequest,
    TaskParamRequest,
    TaskRequest,
)


def parse_job_xml(xmljob: etree._Element) -> SubmitJobRequest:
    """Return the request to submit the job in the job XML."""
    try:
        return _parse_job(xmljob)
    except ValidationError as error:
        [detail, *_] = error.errors()
        field = ".".join(str(part) for part in detail["loc"])
        raise InvalidError("Invalid job XML: %s: %s" % (field, detail["msg"]))


def _parse_job(xmljob: etree._Element) -> SubmitJobRequest:
    return SubmitJobRequest(
        owner=xmljob.get("user") or None,
        group=xmljob.get("group") or None,
        retention_tag=xmljob.get("retention_tag") or None,
        product=xmljob.get("product"),
        recipesets=[_parse_recipeset(xmlrecipeset) for xmlrecipeset in xmljob.iter("recipeSet")],
        whiteboard=xmljob.findtext("whiteboard", default="").strip(),
        cc=[xmlcc.text or "" for xmlcc in xmljob.iterfind("notify/cc")],
        extra_xml="".join(
            etree.tostring(element, encoding=str).strip()
            for element in xmljob
            if isinstance(element.tag, str) and etree.QName(element).namespace
        ),
    )


def _parse_recipeset(xmlrecipeset: etree._Element) -> RecipeSetRequest:
    return RecipeSetRequest(
        recipes=[_parse_machine_recipe(xmlrecipe) for xmlrecipe in xmlrecipeset.iter("recipe")],
        priority=xmlrecipeset.get("priority"),
    )


def _parse_machine_recipe(xmlrecipe: etree._Element) -> MachineRecipeRequest:
    guests = [
        _parse_recipe(
            GuestRecipeRequest,
            xmlguest,
            guestname=xmlguest.get("guestname"),
            guestargs=xmlguest.get("guestargs"),
        )
        for xmlguest in xmlrecipe.iter("guestrecipe")
    ]
    return _parse_recipe(MachineRecipeRequest, xmlrecipe, guests=guests)


def _parse_recipe[AnyRecipe: RecipeRequest](
    recipe_class: type[AnyRecipe], xmlrecipe: etree._Element, **fields: object
) -> AnyRecipe:
    partitions = xmlrecipe.find("partitions")
    return recipe_class(
        distro=_parse_distro(xmlrecipe),
        host_requires=etree.tostring(_get_required(xmlrecipe, "hostRequires"), encoding=str),
        tasks=[_parse_task(xmltask) for xmltask in xmlrecipe.iterfind("task")],
        partitions=None if partitions is None else etree.tostring(partitions, encoding=str),
        whiteboard=xmlrecipe.get("whiteboard"),
        role=xmlrecipe.get("role", "None"),
        kickstart=xmlrecipe.findtext("kickstart"),
        ks_appends=[element.text for element in xmlrecipe.iterfind("ks_appends/ks_append")],
        ks_meta=xmlrecipe.get("ks_meta"),
        kernel_options=xmlrecipe.get("kernel_options"),
        kernel_options_post=xmlrecipe.get("kernel_options_post"),
        autopick_random=_is_autopick_random(xmlrecipe),
        panic=_get_panic(xmlrecipe),
        reservation=_parse_reservation(xmlrecipe),
        packages=[
            *(package.get("name", "None") for package in xmlrecipe.iterfind("packages/package")),
            *(str(package.text) for package in xmlrecipe.iter("installPackage")),
        ],
        repos=[
            RepoRequest(name=xmlrepo.get("name", "None"), url=xmlrepo.get("url", "None"))
            for xmlrepo in xmlrecipe.iterfind("repos/repo")
        ],
        **fields,
    )


def _parse_distro(xmlrecipe: etree._Element) -> str | DistroRequest:
    distro_requires = xmlrecipe.find("distroRequires")
    if distro_requires is not None:
        return etree.tostring(distro_requires, encoding=str)
    distro = xmlrecipe.find("distro")
    if distro is None:
        raise InvalidError("You must define either <distroRequires/> or <distro/> element")
    arch, tree, initrd, kernel = (
        _get_required(distro, name) for name in ("arch", "tree", "initrd", "kernel")
    )
    osversion = distro.find("osversion")
    if osversion is None:
        raise InvalidError("<osmajor/> element is required")
    image, name, variant = (distro.find(name) for name in ("image", "name", "variant"))
    return DistroRequest(
        tree_url=tree.get("url"),
        initrd_path=initrd.get("url"),
        kernel_path=kernel.get("url"),
        image_path=None if image is None else image.get("url"),
        arch=arch.get("value", ""),
        name=None if name is None else name.get("value"),
        osmajor=osversion.get("major"),
        osminor=osversion.get("minor", "0"),
        variant=None if variant is None else variant.get("value"),
    )


def _get_required(parent: etree._Element, name: str) -> etree._Element:
    element = parent.find(name)
    if element is None:
        raise InvalidError("<%s/> element is required" % name)
    return element


def _is_autopick_random(xmlrecipe: etree._Element) -> bool:
    autopick = xmlrecipe.find("autopick")
    return autopick is not None and autopick.get("random", "").lower() in ("true", "1")


def _get_panic(xmlrecipe: etree._Element) -> str | None:
    watchdog = xmlrecipe.find("watchdog")
    return None if watchdog is None else watchdog.get("panic", "None")


def _parse_reservation(xmlrecipe: etree._Element) -> ReservationRequest | None:
    reservesys = xmlrecipe.find("reservesys")
    if reservesys is None:
        return None
    fields = {
        name: reservesys.get(name) for name in ("duration", "when") if name in reservesys.attrib
    }
    return ReservationRequest.model_validate(fields, strict=False)


def _parse_task(xmltask: etree._Element) -> TaskRequest:
    fetch = xmltask.find("fetch")
    if fetch is not None and not fetch.get("url"):
        raise InvalidError("<fetch/> needs a url attribute")
    return TaskRequest(
        name=xmltask.get("name"),
        role=xmltask.get("role", "None"),
        params=[
            TaskParamRequest(name=xmlparam.get("name", "None"), value=xmlparam.get("value", "None"))
            for xmlparam in xmltask.iterfind("params/param")
        ],
        fetch_url=None if fetch is None else fetch.get("url"),
        fetch_subdir=None if fetch is None else fetch.get("subdir", ""),
    )
