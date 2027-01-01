# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest
from lxml import etree

from bkr.server.core.errors import InvalidError
from bkr.server.jobs.schemas import (
    DistroRequest,
    GuestRecipeRequest,
    MachineRecipeRequest,
    RecipeSetRequest,
    ReservationRequest,
    SubmitJobRequest,
    TaskParamRequest,
    TaskRequest,
)
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.model import RecipeReservationCondition, TaskPriority

DISTRO = """\
<distro>
    <tree url="http://example.com/os/"/>
    <initrd url="initrd"/>
    <kernel url="vmlinuz"/>
    <arch value="x86_64"/>
    <osversion major="CentOSStream10"/>
</distro>"""

FETCH_TASK = """\
<task name="/example" role="SERVERS">
    <fetch url="http://example.com/task.tar.gz"/>
    <params>
        <param name="ARGS" value="a"/>
        <param name="ARGS" value="b"/>
    </params>
</task>"""


def job_xml(
    recipe: str = DISTRO + "<hostRequires/>" + FETCH_TASK,
    job: str = "",
    recipeset: str = "",
) -> etree._Element:
    return etree.fromstring(
        f"<job><recipeSet {recipeset}><recipe>{recipe}</recipe></recipeSet>{job}</job>"
    )


DISTRO_REQUEST = DistroRequest(
    tree_url="http://example.com/os/",
    initrd_path="initrd",
    kernel_path="vmlinuz",
    arch="x86_64",
    osmajor="CentOSStream10",
)

TASK_REQUEST = TaskRequest(
    name="/example",
    role="SERVERS",
    params=[TaskParamRequest(name="ARGS", value="a"), TaskParamRequest(name="ARGS", value="b")],
    fetch_url="http://example.com/task.tar.gz",
    fetch_subdir="",
)


def test_parse_job_xml():
    xml = job_xml(
        job="<whiteboard> hello </whiteboard>"
        "<notify><cc> one@example.com </cc></notify>"
        '<x:extra xmlns:x="urn:x"/>',
        recipeset='priority="Urgent"',
    )

    assert parse_job_xml(xml) == SubmitJobRequest(
        recipesets=[
            RecipeSetRequest(
                recipes=[
                    MachineRecipeRequest(
                        distro=DISTRO_REQUEST,
                        host_requires="<hostRequires/>",
                        tasks=[TASK_REQUEST],
                        role="None",
                    )
                ],
                priority=TaskPriority.urgent,
            )
        ],
        whiteboard="hello",
        cc=[" one@example.com "],
        extra_xml='<x:extra xmlns:x="urn:x"/>',
    )


def test_parse_job_xml_reads_the_guests_of_a_recipe():
    recipe = DISTRO + "<hostRequires/>" + FETCH_TASK

    request = parse_job_xml(job_xml(f"<guestrecipe guestname='g'>{recipe}</guestrecipe>{recipe}"))

    assert request.recipesets[0].recipes[0].guests == [
        GuestRecipeRequest(
            distro=DISTRO_REQUEST,
            host_requires="<hostRequires/>",
            tasks=[TASK_REQUEST],
            role="None",
            guestname="g",
        )
    ]


def test_parse_job_xml_prefers_distro_requires():
    recipe = "<distroRequires/>" + DISTRO + "<hostRequires/>" + FETCH_TASK

    request = parse_job_xml(job_xml(recipe))

    assert request.recipesets[0].recipes[0].distro == "<distroRequires/>"


@pytest.mark.parametrize(
    ("reservesys", "expected"),
    [
        ("<reservesys/>", ReservationRequest()),
        (
            "<reservesys duration='0' when='onfail'/>",
            ReservationRequest(duration=0, when=RecipeReservationCondition.onfail),
        ),
    ],
)
def test_parse_job_xml_reads_the_reservation(reservesys, expected):
    request = parse_job_xml(job_xml(DISTRO + "<hostRequires/>" + reservesys + FETCH_TASK))

    assert request.recipesets[0].recipes[0].reservation == expected


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        (job_xml(FETCH_TASK), "either <distroRequires/> or <distro/>"),
        (job_xml(DISTRO + FETCH_TASK), "<hostRequires/> element is required"),
        (job_xml(DISTRO + "<hostRequires/><task><fetch/></task>"), "<fetch/> needs a url"),
        (job_xml(DISTRO + "<hostRequires/><task><fetch url=''/></task>"), "<fetch/> needs a url"),
        (
            job_xml(DISTRO + "<hostRequires/><reservesys duration='day'/>" + FETCH_TASK),
            "Invalid job XML: duration: Input should be a valid integer",
        ),
        (
            job_xml(DISTRO + "<hostRequires/><reservesys when='never'/>" + FETCH_TASK),
            "Invalid job XML: when: Input should be 'onabort'",
        ),
        (
            job_xml(DISTRO + "<hostRequires/>" + FETCH_TASK, recipeset='priority="bork"'),
            "Invalid job XML: priority: Input should be 'Low'",
        ),
    ],
)
def test_parse_job_xml_rejects_invalid_xml(xml, message):
    with pytest.raises(InvalidError, match=message):
        parse_job_xml(xml)
