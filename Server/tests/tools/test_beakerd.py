# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import pytest

from bkr.server.tools.beakerd import assign_systems, find_unusable_systems

A, B, C, D, E = 1, 2, 3, 4, 5


@pytest.mark.parametrize(
    ("candidates", "unusable"),
    [
        pytest.param([{A, B}, {A, B}], [], id="enough systems"),
        pytest.param([{A}, {A}], [{A}, {A}], id="two recipes need the same system"),
        pytest.param([{A, B}, set()], [{A, B}, set()], id="one recipe has no system"),
        pytest.param([{A}, {B}], [set(), set()], id="one system each"),
        pytest.param([{A}, {A, B}], [set(), {A}], id="shared system goes to the smaller list"),
        pytest.param(
            [{A}, {B}, {A, B}, {A, B, C}],
            [{A}, {B}, {A, B}, {A, B, C}],
            id="four recipes, three systems",
        ),
        pytest.param(
            [{A, B}, {A, B}, {A, B}], [{A, B}, {A, B}, {A, B}], id="three recipes, two systems"
        ),
        pytest.param(
            [{A, B}, {B, C}, {A, C}], [{B}, {C}, {A}], id="every recipe shares all its systems"
        ),
        pytest.param([{A, B}, {A, B}, {B, C}], [{B}, {A}, {B}], id="two recipes share a system"),
        pytest.param([{A, B}, {A, B}, {B, C, D}], [{B}, {A}, {B}], id="spare system is kept"),
        pytest.param([{A}, {A, B}, {A, B}], [{A}, {A, B}, {A, B}], id="one system is missing"),
        pytest.param(
            [{A, B}, {A, B}, {A, B, C, D}], [set(), set(), {A, B}], id="pair keeps its systems"
        ),
        pytest.param(
            [{A}, {B, D}, {C, D, E}], [set(), {D}, set()], id="one recipe keeps the shared system"
        ),
        pytest.param(
            [{A, B}, {A, B, C}, {C, D}], [set(), {A, B}, {C}], id="all systems stay in use"
        ),
    ],
)
def test_find_unusable_systems(candidates: list[set[int]], unusable: list[set[int]]) -> None:
    result = find_unusable_systems(dict(enumerate(candidates)), len(candidates))
    assert result == dict(enumerate(unusable))


def test_guest_recipes_count_as_needed_systems() -> None:
    assert find_unusable_systems({1: {A, B}, 2: {A, B, C}}, 2) == {}
    assert find_unusable_systems({1: {A, B}, 2: {A, B, C}}, 3) == {1: set(), 2: {A, B}}


def test_assign_systems_with_many_recipes() -> None:
    size = 2000
    candidates = {recipe: {recipe, recipe + 1} for recipe in range(size)}
    candidates[size] = {0}
    assigned = assign_systems(candidates)
    assert sorted(assigned.values()) == list(range(size + 1))
    assert all(system in candidates[recipe] for recipe, system in assigned.items())
