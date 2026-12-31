# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import io
import logging
import posixpath
import urllib.error
from collections.abc import Callable
from pathlib import Path
from unittest.mock import Mock

import pytest

from bkr.labcontroller.distro_import import cli
from bkr.labcontroller.distro_tree import ImportedTree

type Mirror = dict[str, bytes]
type RunImport = Callable[..., list[ImportedTree]]

DATA = Path(__file__).parent / "data"
MIRROR = "http://mirror.example.com"
NFS = "nfs://nfs.example.com:"
NFS_ISO = "nfs+iso://nfs.example.com:"

PXEBOOT_IMAGES = [
    {"type": "kernel", "path": "images/pxeboot/vmlinuz"},
    {"type": "initrd", "path": "images/pxeboot/initrd.img"},
]
IMAGES = {
    "x86_64": PXEBOOT_IMAGES,
    "aarch64": PXEBOOT_IMAGES,
    "ppc64le": [
        {"type": "kernel", "path": "ppc/ppc64/vmlinuz"},
        {"type": "initrd", "path": "ppc/ppc64/initrd.img"},
    ],
    "s390x": [
        {"type": "kernel", "path": "images/kernel.img"},
        {"type": "initrd", "path": "images/initrd.img"},
    ],
}
FEDORA_BUILD_TIMES = {
    ("Everything", "aarch64"): "1793218672",
    ("Everything", "ppc64le"): "1793218686",
    ("Everything", "s390x"): "1793218697",
    ("Everything", "x86_64"): "1793218703",
    ("Server", "aarch64"): "1793218713",
    ("Server", "ppc64le"): "1793218727",
    ("Server", "s390x"): "1793218738",
    ("Server", "x86_64"): "1793218752",
}


def add_file(mirror: Mirror, path: str, content: bytes = b"") -> None:
    mirror[posixpath.normpath(f"{MIRROR}/{path}")] = content


def add_tree(mirror: Mirror, path: str, treeinfo: str) -> None:
    add_file(mirror, path)
    add_file(mirror, f"{path}/repodata")
    add_file(mirror, f"{path}/.treeinfo", (DATA / treeinfo).read_bytes())
    discinfo = (DATA / treeinfo).with_suffix(".discinfo")
    if discinfo.exists():
        add_file(mirror, f"{path}/.discinfo", discinfo.read_bytes())


def fedora_tree(variant: str, arch: str) -> ImportedTree:
    """Return the expected tree of the Fedora 45 compose"""
    return {
        "name": "Fedora-45",
        "osmajor": "Fedora45",
        "osminor": "0",
        "variant": variant,
        "arch": arch,
        "arches": [],
        "tree_build_time": FEDORA_BUILD_TIMES[variant, arch],
        "tags": [],
        "urls": [f"{MIRROR}/fedora/{variant}/{arch}/os/"],
        "repos": [
            {"repoid": "Fedora", "type": "variant", "path": "."},
            {
                "repoid": "Fedora-Everything",
                "type": "fedora",
                "path": f"../../../Everything/{arch}/os",
            },
        ],
        "images": IMAGES[arch],
        "kernel_options": None,
        "kernel_options_post": None,
        "ks_meta": None,
    }


@pytest.fixture
def mirror(monkeypatch: pytest.MonkeyPatch) -> Mirror:
    """Files and directories which exist on the mocked mirror"""
    files: Mirror = {}

    def urlopen(url: str) -> io.BytesIO:
        try:
            return io.BytesIO(files[posixpath.normpath(url)])
        except KeyError:
            raise urllib.error.URLError("Not Found") from None

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    return files


@pytest.fixture
def fedora_compose(mirror: Mirror) -> str:
    """URL of the Fedora 45 compose"""
    add_file(mirror, "fedora/.composeinfo", (DATA / "fedora-45.composeinfo").read_bytes())
    for variant, arch in FEDORA_BUILD_TIMES:
        treeinfo = f"fedora-45-{variant.lower()}-{arch}.treeinfo"
        add_tree(mirror, f"fedora/{variant}/{arch}/os", treeinfo)
    return f"{MIRROR}/fedora/"


@pytest.fixture
def rhel8_compose(mirror: Mirror) -> str:
    """URL of the RHEL 8.0 compose"""
    add_file(mirror, "rhel/.composeinfo", (DATA / "rhel-8.0.composeinfo").read_bytes())
    add_tree(mirror, "rhel/BaseOS/x86_64/os", "rhel-8.0-baseos-x86_64.treeinfo")
    add_file(mirror, "rhel/BaseOS/x86_64/iso")
    add_file(mirror, "rhel/BaseOS/x86_64/debug/tree/repodata")
    add_file(mirror, "rhel/AppStream/x86_64/os/repodata")
    add_file(mirror, "rhel/AppStream/x86_64/debug/tree/repodata")
    return f"{MIRROR}/rhel/"


@pytest.fixture
def rhel8_tree() -> ImportedTree:
    """Expected tree of the RHEL 8.0 compose"""
    return {
        "name": "RHEL-8.0-20180531.2",
        "osmajor": "RedHatEnterpriseLinux8",
        "osminor": "0",
        "variant": "BaseOS",
        "arch": "x86_64",
        "arches": [],
        "tree_build_time": "1523757763",
        "tags": ["Alpha-1.2"],
        "urls": [f"{MIRROR}/rhel/BaseOS/x86_64/os/"],
        "repos": [
            {"repoid": "AppStream", "type": "variant", "path": "../../../AppStream/x86_64/os"},
            {
                "repoid": "AppStream-debuginfo",
                "type": "debug",
                "path": "../../../AppStream/x86_64/debug/tree",
            },
            {"repoid": "BaseOS", "type": "variant", "path": "../../../BaseOS/x86_64/os"},
            {
                "repoid": "BaseOS-debuginfo",
                "type": "debug",
                "path": "../../../BaseOS/x86_64/debug/tree",
            },
        ],
        "images": PXEBOOT_IMAGES,
        "kernel_options": None,
        "kernel_options_post": None,
        "ks_meta": None,
    }


@pytest.fixture
def run_import(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mirror: Mirror
) -> RunImport:
    """Run beaker-import and return the trees which it sends to the server"""
    server_proxy = Mock()

    def run(*args: str) -> list[ImportedTree]:
        monkeypatch.setattr("sys.argv", ["beaker-import", *args])
        assert not cli.main()
        return [call.args[0] for call in server_proxy().add_distro_tree.call_args_list]

    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(cli, "log_to_stream", lambda stream, level: None)
    monkeypatch.setattr("xmlrpc.client.ServerProxy", server_proxy)
    return run


@pytest.mark.parametrize(
    ("version", "arch", "build_time"),
    [
        ("9", "x86_64", "1797307268"),
        ("9", "aarch64", "1797307237"),
        ("9", "ppc64le", "1797307247"),
        ("9", "s390x", "1797307261"),
        ("10", "x86_64", "1797308407"),
        ("10", "aarch64", "1797308375"),
        ("10", "ppc64le", "1797308388"),
        ("10", "s390x", "1797308400"),
    ],
)
def test_centos_stream_tree(
    mirror: Mirror, run_import: RunImport, version: str, arch: str, build_time: str
) -> None:
    path = f"{version}-stream/BaseOS/{arch}/os"
    add_tree(mirror, path, f"centos-stream-{version}-baseos-{arch}.treeinfo")
    assert run_import(f"{MIRROR}/{path}/") == [
        {
            "name": f"CentOS Stream {version}",
            "osmajor": f"CentOSStream{version}",
            "osminor": "0",
            "variant": "BaseOS",
            "arch": arch,
            "arches": [],
            "tree_build_time": build_time,
            "tags": [],
            "urls": [f"{MIRROR}/{path}/"],
            "repos": [],
            "images": IMAGES[arch],
            "kernel_options": None,
            "kernel_options_post": None,
            "ks_meta": None,
        }
    ]


@pytest.mark.parametrize(
    ("treeinfo", "name", "osmajor", "osminor", "variant", "build_time"),
    [
        (
            "rocky-10-baseos-x86_64.treeinfo",
            "Rocky Linux 10.3",
            "RockyLinux10",
            "3",
            "BaseOS",
            "1794533114",
        ),
        (
            "almalinux-10-baseos-x86_64.treeinfo",
            "AlmaLinux 10.3",
            "AlmaLinux10",
            "3",
            "BaseOS",
            "1794586561",
        ),
        (
            "oracle-linux-10-x86_64.treeinfo",
            "Oracle Linux 10.3.0",
            "OracleLinux10",
            "3",
            "AppStream",
            "1794852243",
        ),
    ],
    ids=["rocky", "alma", "oracle"],
)
def test_rhel_rebuild_tree(
    mirror: Mirror,
    run_import: RunImport,
    treeinfo: str,
    name: str,
    osmajor: str,
    osminor: str,
    variant: str,
    build_time: str,
) -> None:
    add_tree(mirror, "x86_64/os", treeinfo)
    assert run_import(f"{MIRROR}/x86_64/os/") == [
        {
            "name": name,
            "osmajor": osmajor,
            "osminor": osminor,
            "variant": variant,
            "arch": "x86_64",
            "arches": [],
            "tree_build_time": build_time,
            "tags": [],
            "urls": [f"{MIRROR}/x86_64/os/"],
            "repos": [],
            "images": IMAGES["x86_64"],
            "kernel_options": None,
            "kernel_options_post": None,
            "ks_meta": None,
        }
    ]


@pytest.mark.parametrize("release", [b"AlmaLinux 10", b"AlmaLinux 9.9", b""])
def test_discinfo_without_minor_version(
    mirror: Mirror, run_import: RunImport, release: bytes
) -> None:
    add_tree(mirror, "x86_64/os", "almalinux-10-baseos-x86_64.treeinfo")
    add_file(mirror, "x86_64/os/.discinfo", b"1794585444.928826\n" + release + b"\nx86_64\nALL\n")
    (tree,) = run_import(f"{MIRROR}/x86_64/os/")
    assert (tree["name"], tree["osmajor"], tree["osminor"]) == ("AlmaLinux 10", "AlmaLinux10", "0")


def test_version_option(mirror: Mirror, run_import: RunImport) -> None:
    add_tree(mirror, "x86_64/os", "almalinux-10-baseos-x86_64.treeinfo")
    (tree,) = run_import("--version", "10.2", "--name", "Alma", f"{MIRROR}/x86_64/os/")
    assert (tree["name"], tree["osmajor"], tree["osminor"]) == ("Alma", "AlmaLinux10", "2")


def test_fedora_compose(fedora_compose: str, run_import: RunImport) -> None:
    trees = run_import(fedora_compose)
    assert sorted(trees, key=lambda tree: (tree["variant"], tree["arch"])) == [
        fedora_tree(variant, arch) for variant, arch in FEDORA_BUILD_TIMES
    ]


def test_compose_with_arch_and_variant(fedora_compose: str, run_import: RunImport) -> None:
    trees = run_import("--arch", "aarch64", "--variant", "Server", fedora_compose)
    assert trees == [fedora_tree("Server", "aarch64")]


def test_compose_ignores_unknown_arch(fedora_compose: str, run_import: RunImport) -> None:
    trees = run_import("--arch", "CISC", "--arch", "x86_64", fedora_compose)
    assert trees == [fedora_tree("Everything", "x86_64"), fedora_tree("Server", "x86_64")]


def test_fedora_compose_with_json(
    mirror: Mirror, fedora_compose: str, run_import: RunImport
) -> None:
    add_file(
        mirror,
        "fedora/metadata/composeinfo.json",
        (DATA / "fedora-45.composeinfo.json").read_bytes(),
    )
    trees = run_import("--arch", "x86_64", fedora_compose)
    expected = [fedora_tree(variant, "x86_64") for variant in ("Everything", "Server")]
    for tree in expected:
        tree["name"] = "Fedora-45-20261028.1"
        tree["tags"] = ["RC-1.4"]
    assert trees == expected


def test_rocky_compose(mirror: Mirror, run_import: RunImport) -> None:
    add_file(
        mirror,
        "rocky/metadata/composeinfo.json",
        (DATA / "rocky-10.composeinfo.json").read_bytes(),
    )
    add_tree(mirror, "rocky/BaseOS/x86_64/os", "rocky-10-baseos-x86_64.treeinfo")
    add_file(mirror, "rocky/BaseOS/x86_64/debug/tree/repodata")
    variants = ["AppStream", "CRB", "HighAvailability", "NFV", "RT", "SAP", "SAPHANA"]
    for variant in variants:
        add_tree(mirror, f"rocky/{variant}/x86_64/os", "rocky-10-appstream-x86_64.treeinfo")
    (tree,) = run_import("--arch", "x86_64", f"{MIRROR}/rocky/")
    assert tree["name"] == "Rocky-10.3-20261112.0"
    assert (tree["osmajor"], tree["osminor"]) == ("RockyLinux10", "3")
    assert (tree["variant"], tree["arch"]) == ("BaseOS", "x86_64")
    assert tree["urls"] == [f"{MIRROR}/rocky/BaseOS/x86_64/os/"]
    assert tree["images"] == IMAGES["x86_64"]
    assert tree["repos"] == [
        {
            "repoid": "AppStream",
            "type": "variant",
            "path": "../../../AppStream/x86_64/os",
        },
        {"repoid": "BaseOS", "type": "variant", "path": "../../../BaseOS/x86_64/os"},
        {
            "repoid": "BaseOS-debuginfo",
            "type": "debug",
            "path": "../../../BaseOS/x86_64/debug/tree",
        },
        *(
            {"repoid": variant, "type": "variant", "path": f"../../../{variant}/x86_64/os"}
            for variant in variants[1:]
        ),
    ]


def test_compose_without_installable_tree(
    mirror: Mirror, run_import: RunImport, caplog: pytest.LogCaptureFixture
) -> None:
    add_file(
        mirror,
        "rocky/metadata/composeinfo.json",
        (DATA / "rocky-8-devel.composeinfo.json").read_bytes(),
    )
    add_tree(mirror, "rocky/devel/x86_64/os", "rocky-8-devel-x86_64.treeinfo")
    with pytest.raises(SystemExit) as raised:
        run_import("--arch", "x86_64", f"{MIRROR}/rocky/")
    assert raised.value.code == 127
    assert f"No installable tree found in {MIRROR}/rocky/" in caplog.text


def test_tree_without_install_images(
    mirror: Mirror, run_import: RunImport, caplog: pytest.LogCaptureFixture
) -> None:
    add_tree(mirror, "AppStream/x86_64/os", "rocky-10-appstream-x86_64.treeinfo")
    with pytest.raises(SystemExit) as raised:
        run_import(f"{MIRROR}/AppStream/x86_64/os/")
    assert raised.value.code == 127
    assert "has no install images" in caplog.text


@pytest.mark.parametrize("path", ["metadata/composeinfo.json", ".composeinfo", ".treeinfo"])
def test_broken_file(
    mirror: Mirror, run_import: RunImport, caplog: pytest.LogCaptureFixture, path: str
) -> None:
    add_file(mirror, f"broken/{path}", b"<html>Not Found</html>")
    with pytest.raises(SystemExit) as raised:
        run_import(f"{MIRROR}/broken/")
    assert raised.value.code == 127
    assert f"{path} is not parsable" in caplog.text


# https://bugzilla.redhat.com/show_bug.cgi?id=1140995
def test_incomplete_compose(mirror: Mirror, run_import: RunImport) -> None:
    add_file(mirror, "fedora/.composeinfo", (DATA / "fedora-45.composeinfo").read_bytes())
    add_tree(mirror, "fedora/Server/x86_64/os", "fedora-45-server-x86_64.treeinfo")
    expected = fedora_tree("Server", "x86_64")
    expected["repos"] = [{"repoid": "Fedora", "type": "variant", "path": "."}]
    assert run_import("--ignore-missing-tree-compose", f"{MIRROR}/fedora/") == [expected]


def test_fedora_tree_with_iso(mirror: Mirror, fedora_compose: str, run_import: RunImport) -> None:
    add_file(mirror, "fedora/Server/x86_64/iso")
    expected = fedora_tree("Server", "x86_64")
    expected["name"] = "Fedora 45"
    expected["urls"] += [
        f"{NFS}/fedora/Server/x86_64/os/",
        f"{NFS_ISO}/fedora/Server/x86_64/iso/",
    ]
    trees = run_import(f"{fedora_compose}Server/x86_64/os/", f"{NFS}/fedora/Server/x86_64/os/")
    assert trees == [expected]


def test_fedora_rawhide_tree(mirror: Mirror, run_import: RunImport) -> None:
    add_tree(mirror, "Everything/x86_64/os", "fedora-rawhide-everything-x86_64.treeinfo")
    expected = fedora_tree("Everything", "x86_64")
    expected["name"] = "Fedora Rawhide"
    expected["osmajor"] = "FedoraRawhide"
    expected["tree_build_time"] = "1798696223"
    expected["urls"] = [f"{MIRROR}/Everything/x86_64/os/"]
    assert run_import(f"{MIRROR}/Everything/x86_64/os/") == [expected]


def test_rhel8_compose(rhel8_compose: str, rhel8_tree: ImportedTree, run_import: RunImport) -> None:
    assert run_import(rhel8_compose) == [rhel8_tree]


def test_rhel8_compose_with_iso(
    rhel8_compose: str, rhel8_tree: ImportedTree, run_import: RunImport
) -> None:
    rhel8_tree["urls"] += [
        f"{NFS}/rhel/BaseOS/x86_64/os/",
        f"{NFS_ISO}/rhel/BaseOS/x86_64/iso/",
    ]
    assert run_import(rhel8_compose, f"{NFS}/rhel") == [rhel8_tree]


def test_dry_run(
    caplog: pytest.LogCaptureFixture, rhel8_compose: str, run_import: RunImport
) -> None:
    assert run_import("--dry-run", rhel8_compose) == []
    assert "Dry Run only, no data will be sent to beaker" in caplog.text
    assert "RHEL-8.0-20180531.2 BaseOS x86_64 added to beaker." in caplog.text


def test_naked_tree(run_import: RunImport) -> None:
    trees = run_import(
        "--name=Fedora-CoreOS-45",
        "--family=FedoraCoreOS",
        "--version=45.1",
        "--variant=CoreOS",
        "--arch=x86_64",
        "--kernel=live-kernel.x86_64",
        "--initrd=live-initramfs.x86_64.img",
        "--buildtime=1793218703",
        f"{MIRROR}/fedora-coreos/",
    )
    assert trees == [
        {
            "name": "Fedora-CoreOS-45",
            "osmajor": "FedoraCoreOS45",
            "osminor": "1",
            "variant": "CoreOS",
            "arch": "x86_64",
            "arches": ["x86_64"],
            "tree_build_time": 1793218703.0,
            "tags": [],
            "urls": [f"{MIRROR}/fedora-coreos/"],
            "repos": [],
            "images": [
                {"type": "kernel", "path": "live-kernel.x86_64"},
                {"type": "initrd", "path": "live-initramfs.x86_64.img"},
            ],
            "kernel_options": None,
            "kernel_options_post": None,
            "ks_meta": None,
        }
    ]


def test_preserve_install_options(
    rhel8_compose: str, rhel8_tree: ImportedTree, run_import: RunImport
) -> None:
    del rhel8_tree["kernel_options"], rhel8_tree["kernel_options_post"], rhel8_tree["ks_meta"]
    assert run_import("--preserve-install-options", rhel8_compose) == [rhel8_tree]


@pytest.mark.parametrize("option", ["--kopts", "--kopts-post", "--ks-meta"])
def test_preserve_install_options_with_install_options(
    caplog: pytest.LogCaptureFixture, run_import: RunImport, option: str
) -> None:
    with pytest.raises(SystemExit) as raised:
        run_import("--preserve-install-options", option, "a", f"{MIRROR}/rhel/")
    assert raised.value.code == 4
    assert "--preserve-install-options can not be used with" in caplog.text
