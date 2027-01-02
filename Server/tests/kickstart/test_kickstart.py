# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from pathlib import Path
from typing import Protocol
from unittest.mock import Mock

import jinja2
import pytest
from pykickstart.parser import KickstartParser
from pykickstart.version import DEVEL, makeVersion
from sqlalchemy.orm.attributes import set_committed_value

from bkr.server import kickstart
from bkr.server.installopts import InstallOptions
from bkr.server.model import (
    Arch,
    Distro,
    DistroTree,
    DistroTreeRepo,
    GuestRecipe,
    Installation,
    Job,
    KernelType,
    LabController,
    LabControllerDistroTree,
    MachineRecipe,
    OSMajor,
    OSVersion,
    Recipe,
    RecipeSet,
    RecipeTask,
    RetentionTag,
    SSHPubKey,
    System,
    TaskPackage,
    User,
)
from bkr.server.model.distrolibrary import (
    default_install_options_for_distro,
    split_osmajor_name_version,
)

DATA = Path(__file__).parent / "data"
LAB = "http://lab.example.com"
RHEL8 = ("RedHatEnterpriseLinux8", "10")
RHEL9 = ("RedHatEnterpriseLinux9", "9")
RHEL10 = ("RedHatEnterpriseLinux10", "3")
CENTOS_STREAM10 = ("CentOSStream10", "0")
ORACLE10 = ("OracleLinux10", "3")
ROCKY8 = ("RockyLinux8", "10")
ROCKY9 = ("RockyLinux9", "9")
ROCKY10 = ("RockyLinux10", "3")
ALMA10 = ("AlmaLinux10", "0")
FEDORA = ("Fedora45", "0")
RAWHIDE = ("FedoraRawhide", "0")
DISTROS = [
    RHEL8,
    RHEL9,
    RHEL10,
    CENTOS_STREAM10,
    ORACLE10,
    ROCKY8,
    ROCKY9,
    ROCKY10,
    ALMA10,
    FEDORA,
    RAWHIDE,
]


class Render(Protocol):
    def __call__(
        self,
        distro: tuple[str, str],
        ks_meta: str = "",
        arch: str = "x86_64",
        template: str | None = None,
    ) -> str: ...


def create_distro_tree(osmajor: str, osminor: str, arch: str) -> DistroTree:
    if osmajor.startswith("Fedora"):
        variant = "Everything"
        repos = [
            DistroTreeRepo(repo_id="Fedora", repo_type="variant", path="."),
            DistroTreeRepo(repo_id="Fedora-debuginfo", repo_type="debug", path="../debug"),
        ]
    else:
        variant = "BaseOS"
        repos = []
        for name in ("AppStream", "BaseOS", "CRB"):
            path = f"../../../{name}/{arch}"
            repos += [
                DistroTreeRepo(repo_id=name, repo_type="variant", path=f"{path}/os"),
                DistroTreeRepo(
                    repo_id=f"{name}-debuginfo", repo_type="debug", path=f"{path}/debug/tree"
                ),
            ]
    osversion = OSVersion(OSMajor(osmajor), osminor)
    distro = Distro(name=f"{osmajor}.{osminor}")
    distro.osversion = osversion
    tree = DistroTree(variant=variant)
    tree.distro = distro
    tree.arch = Arch(arch)
    tree.repos = repos
    return tree


def validate(osmajor: str, content: str) -> None:
    """Parse the kickstart like Anaconda of this distro does"""
    name, number = split_osmajor_name_version(osmajor)
    if number == "rawhide":
        version = DEVEL
    else:
        version = f"F{number}" if name == "Fedora" else f"RHEL{number}"
    KickstartParser(makeVersion(version)).readKickstartFromString(content)


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Render without a database and without the server config"""
    monkeypatch.setattr(kickstart, "session", Mock())
    monkeypatch.setitem(
        kickstart.template_env.globals,
        "absolute_url",
        lambda path, labdomain: f"http://beaker.example.com{path}",
    )


@pytest.fixture
def lab_urls() -> list[str]:
    """URLs of the distro tree in the lab"""
    return [f"{LAB}/compose/BaseOS/x86_64/os/"]


@pytest.fixture
def user() -> User:
    user = User(user_name="tester")
    user.root_password = "$1$beaker$yMeLK4p1IVkFa80RyTkpE."
    return user


@pytest.fixture
def system(lab_controller: LabController) -> System:
    system = System(fqdn="test.example.com")
    system.lab_controller = lab_controller
    system.kernel_type = KernelType(kernel_type="default")
    return system


@pytest.fixture
def recipe(request: pytest.FixtureRequest, lab_controller: LabController, user: User) -> Recipe:
    recipe = getattr(request, "param", MachineRecipe)()
    recipe.id = 1
    recipe.add_task(RecipeTask(name="/distribution/check-install"))
    recipeset = RecipeSet([recipe], lab_controller=lab_controller)
    Job(
        owner=user,
        whiteboard="",
        retention_tag=RetentionTag(tag="scratch"),
        recipesets=[recipeset],
    )
    return recipe


@pytest.fixture
def ks_appends() -> list[str]:
    return []


@pytest.fixture
def customrepos() -> list[dict[str, str]]:
    return []


@pytest.fixture
def render(
    lab_controller: LabController,
    lab_urls: list[str],
    user: User,
    system: System,
    recipe: Recipe | None,
    ks_appends: list[str],
    customrepos: list[dict[str, str]],
) -> Render:
    """Render the kickstart of the recipe and validate it"""

    def render(
        distro: tuple[str, str],
        ks_meta: str = "",
        arch: str = "x86_64",
        template: str | None = None,
    ) -> str:
        osmajor, osminor = distro
        tree = create_distro_tree(osmajor, osminor, arch)
        assocs = [
            LabControllerDistroTree(lab_controller=lab_controller, url=url) for url in lab_urls
        ]
        set_committed_value(tree, "lab_controller_assocs", assocs)
        options = InstallOptions.reduce(
            [
                default_install_options_for_distro(osmajor, osminor, tree.variant, tree.arch),
                InstallOptions({"customrepos": customrepos}, {}, {}),
                InstallOptions.from_strings(ks_meta, "", "console=ttyS0,115200n8"),
            ]
        )
        installation = Installation(
            osmajor=osmajor, osminor=osminor, distro_name=tree.distro.name, variant=tree.variant
        )
        installation.arch = tree.arch
        content = kickstart.generate_kickstart(
            options,
            tree,
            system,
            user,
            recipe=recipe,
            ks_appends=ks_appends,
            kickstart=template,
            installation=installation,
        ).kickstart
        validate(osmajor, content)
        return content

    return render


@pytest.mark.parametrize("arch", ["x86_64", "aarch64", "ppc64le", "s390x"])
@pytest.mark.parametrize("distro", DISTROS, ids=lambda distro: distro[0])
@pytest.mark.parametrize("ks_meta", ["", "manual", "partitions=/mnt/data:part:10:xfs"])
def test_is_valid(render: Render, distro: tuple[str, str], arch: str, ks_meta: str) -> None:
    render(distro, ks_meta, arch)


@pytest.mark.parametrize("distro", [RHEL10, FEDORA], ids=lambda distro: distro[0])
def test_defaults(render: Render, distro: tuple[str, str]) -> None:
    expected = (DATA / f"{distro[0]}.ks").read_text()
    assert render(distro).splitlines() == expected.splitlines()


@pytest.mark.parametrize(
    ("ks_meta", "line"),
    [
        ("ignoredisk=--only-use=sda", "ignoredisk --only-use=sda"),
        ("skipx", "skipx"),
        ("autopart_type=lvm", "autopart --type lvm"),
        ("firewall=22:tcp,80:tcp", "firewall --enabled --port=22:tcp,80:tcp"),
        ("firstboot=--enabled", "firstboot --enabled"),
        ("selinux=--permissive", "selinux --permissive"),
        ("lang=cs_CZ.UTF-8", "lang cs_CZ.UTF-8"),
        ("keyboard=cz", "keyboard cz"),
        ("timezone=Europe/Prague", "timezone Europe/Prague"),
        ("hwclock_is_utc", "timezone --utc America/New_York"),
        ("mode=cmdline", "cmdline"),
        (
            "pkgoptions='--exclude-weakdeps --ignoremissing'",
            "%packages --exclude-weakdeps --ignoremissing",
        ),
        (
            "remote_post=http://example.com/script",
            (
                "fetch remote_script http://example.com/script "
                "&& chmod +x remote_script && ./remote_script"
            ),
        ),
        ("harness=my-harness", "dnf -y install my-harness"),
        ("harness=one harness=two", "dnf -y install one two"),
    ],
)
def test_ks_meta(render: Render, ks_meta: str, line: str) -> None:
    assert line not in render(RHEL10).splitlines()
    assert line in render(RHEL10, ks_meta).splitlines()


@pytest.mark.parametrize(
    ("ks_meta", "text"),
    [
        ("no_networks", "\nnetwork "),
        ("no_autopart", "\nautopart"),
        ("no_clock_sync", "chrony"),
        ("disable_onerror", "%onerror"),
        ("manual", "\nbootloader "),
        ("manual", "\nautopart"),
        ("no_debug_repos", "-debuginfo"),
    ],
)
def test_ks_meta_removes(render: Render, ks_meta: str, text: str) -> None:
    assert text in render(RHEL10)
    assert text not in render(RHEL10, ks_meta)


def test_contained_harness(render: Render) -> None:
    expected = (DATA / "Fedora45-contained-harness.ks").read_text()
    assert render(FEDORA, "contained_harness").splitlines() == expected.splitlines()


def test_contained_harness_with_custom_image(render: Render) -> None:
    content = render(
        FEDORA,
        "contained_harness contained_harness_entrypoint=/usr/bin/mybinary "
        "harness_docker_base_image=registry.example.com/fedora:latest",
    )
    assert "\nFROM registry.example.com/fedora:latest\n" in content
    assert "\nCMD /usr/bin/mybinary\n" in content
    assert "install systemd" not in content


@pytest.mark.parametrize(
    ("distro", "image"),
    [
        (RHEL8, "registry.access.redhat.com/ubi8/ubi"),
        (RHEL10, "registry.access.redhat.com/ubi10/ubi"),
        (CENTOS_STREAM10, "quay.io/centos/centos:stream10"),
        (ORACLE10, "docker.io/oraclelinux:10"),
        (ROCKY10, "docker.io/rockylinux:10"),
        (ALMA10, "docker.io/almalinux:10"),
        (FEDORA, "registry.fedoraproject.org/fedora:45"),
        (RAWHIDE, "registry.fedoraproject.org/fedora:rawhide"),
    ],
)
def test_contained_harness_image(render: Render, distro: tuple[str, str], image: str) -> None:
    assert f"\nFROM {image}\n" in render(distro, "contained_harness")


@pytest.mark.parametrize(
    "customrepos", [[{"repo_id": "custom", "path": "http://example.com/repo/"}]]
)
def test_contained_harness_repos(render: Render) -> None:
    ks_meta = (
        "contained_harness taskrepo=beaker-tasks,http://example.com/tasks/ "
        "harnessrepo=beaker-harness,http://example.com/harness/"
    )
    lines = render(RHEL10, ks_meta).splitlines()
    for repo in ("beaker-tasks", "beaker-harness", "custom"):
        assert f"cp /etc/yum.repos.d/{repo}.repo /root/customrepos/" in lines


@pytest.mark.parametrize(
    ("distro", "groups"),
    [(RHEL10, "-@conflicts-baseos\n"), (CENTOS_STREAM10, ""), (FEDORA, "")],
)
def test_conflicts_groups(render: Render, distro: tuple[str, str], groups: str) -> None:
    template = """%packages
*
{% for group in conflicts_groups %}
-@{{ group }}
{% endfor %}
%end"""
    assert f"%packages\n*\n{groups}%end" in render(distro, template=template)


def test_kernel_options_post(render: Render) -> None:
    assert (
        'bootloader --location=mbr --append="console=ttyS0,115200n8"' in render(RHEL10).splitlines()
    )


@pytest.mark.parametrize("distro", DISTROS, ids=lambda distro: distro[0])
def test_leavebootorder(render: Render, distro: tuple[str, str]) -> None:
    assert " --leavebootorder\n" in render(distro, arch="ppc64le")
    assert " --leavebootorder\n" not in render(distro)


def test_clearpart_cdl_on_rhel8_s390x(render: Render) -> None:
    assert "clearpart --all --initlabel --cdl" in render(RHEL8, arch="s390x").splitlines()
    assert "clearpart --all --initlabel" in render(RHEL8).splitlines()


def test_s390x_reboots_after_ssh_keys(render: Render, user: User) -> None:
    user.sshpubkeys = [SSHPubKey("ssh-ed25519", "AAAA", "tester")]
    content = render(RHEL10, arch="s390x")
    assert content.index("Force a reboot") > content.index("/root/.ssh/authorized_keys")
    assert "Force a reboot" not in render(RHEL10, "postreboot", arch="s390x")


def test_ssh_keys(render: Render, user: User) -> None:
    user.sshpubkeys = [SSHPubKey("ssh-ed25519", "AAAA", "tester")]
    assert """
mkdir -p /root/.ssh
cat >>/root/.ssh/authorized_keys <<"__EOF__"
ssh-ed25519 AAAA tester
__EOF__
restorecon -R /root/.ssh
chmod go-w /root /root/.ssh /root/.ssh/authorized_keys
""" in render(RHEL10)


@pytest.mark.parametrize("distro", [distro for distro in DISTROS if distro not in (RHEL8, ROCKY8)])
def test_root_can_log_in_with_password(render: Render, distro: tuple[str, str]) -> None:
    lines = render(distro).splitlines()
    assert "sed -i 's|PermitRootLogin .*|PermitRootLogin yes|' /etc/ssh/sshd_config" in lines
    assert "systemctl restart sshd" in lines


@pytest.mark.parametrize("distro", [RHEL8, ROCKY8])
def test_sshd_config_is_not_changed_on_rhel8(render: Render, distro: tuple[str, str]) -> None:
    assert "PermitRootLogin" not in render(distro)


def test_grubport(render: Render) -> None:
    assert "for file in /boot/grub2/grub.cfg /boot/efi/EFI/redhat/grub.cfg ; do" in render(
        RHEL8, "grubport=0x02f8"
    )
    for distro in (RHEL9, ORACLE10):
        content = render(distro, "grubport=0x02f8")
        assert "for file in /boot/grub2/grub.cfg ; do" in content
        assert "--port=0x02f8" in content


@pytest.mark.parametrize("ks_appends", [["%post\necho Hello World\n%end"]])
def test_ks_appends(render: Render) -> None:
    assert "\n%post\necho Hello World\n%end\n" in render(RHEL10)


@pytest.mark.parametrize(
    "ks_appends", [["part raid.01 --size=20480 --ondisk=sda\npart / --size=20480 --ondisk=sdb"]]
)
def test_no_autopart_with_ks_appends(render: Render) -> None:
    lines = render(RHEL10, "no_autopart").splitlines()
    assert "part raid.01 --size=20480 --ondisk=sda" in lines
    assert "autopart" not in lines


def test_repos(render: Render) -> None:
    content = render(RHEL10)
    url = f"{LAB}/compose/CRB/x86_64/os"
    assert f"repo --name=beaker-CRB --cost=100 --baseurl={url}" in content.splitlines()
    assert f"[beaker-CRB]\nname=beaker-CRB\nbaseurl={url}\nenabled=1\n" in content


@pytest.mark.parametrize(
    ("ks_meta", "installer", "enabled", "disabled"),
    [
        ("no_debug_repos", {"CRB"}, {"CRB"}, set()),
        ("disable_debug_repos", {"CRB"}, {"CRB"}, {"CRB-debuginfo"}),
        ("no_repo_CRB", {"CRB-debuginfo"}, {"CRB-debuginfo"}, set()),
        ("no_repo_CRB disable_repo_CRB", {"CRB-debuginfo"}, {"CRB-debuginfo"}, set()),
        ("disable_repo_CRB", {"CRB-debuginfo"}, {"CRB-debuginfo"}, {"CRB"}),
        ("disable_repo_CRB disable_repo_CRB-debuginfo", set(), set(), {"CRB", "CRB-debuginfo"}),
        ("no_debug_repos disable_repo_CRB", set(), set(), {"CRB"}),
    ],
)
def test_disabled_repos(
    render: Render, ks_meta: str, installer: set[str], enabled: set[str], disabled: set[str]
) -> None:
    content = render(RHEL10, ks_meta)
    paths = {"CRB": "CRB/x86_64/os", "CRB-debuginfo": "CRB/x86_64/debug/tree"}
    assert {repo for repo in paths if f"repo --name=beaker-{repo} " in content} == installer
    assert {repo for repo in paths if f"{paths[repo]}\nenabled=1\n" in content} == enabled
    assert {repo for repo in paths if f"{paths[repo]}\nenabled=0\n" in content} == disabled


@pytest.mark.parametrize("lab_urls", [["ftp://ftp.example.com/BaseOS/x86_64/os/"]])
def test_repos_over_ftp(render: Render) -> None:
    url = "ftp://ftp.example.com/CRB/x86_64/os"
    content = render(RHEL10)
    assert f"repo --name=beaker-CRB --cost=100 --baseurl={url}\n" in content
    assert f"name=beaker-CRB\nbaseurl={url}\n" in content


@pytest.mark.parametrize("lab_urls", [["nfs://nfs.example.com:/BaseOS/x86_64/os/"]])
def test_install_over_nfs(render: Render) -> None:
    line = "nfs --server nfs.example.com --dir /BaseOS/x86_64/os/"
    assert line in render(RHEL10).splitlines()


@pytest.mark.parametrize(
    "customrepos", [[{"repo_id": "custom", "path": "http://example.com/repo/"}]]
)
def test_custom_repo(render: Render) -> None:
    content = render(RHEL10)
    assert "repo --name=custom --cost=100 --baseurl=http://example.com/repo/\n" in content
    assert "[custom]\nname=custom\nbaseurl=http://example.com/repo/\nenabled=1\n" in content


@pytest.mark.parametrize(
    "customrepos", [[{"repo_id": "custom", "path": "http://example.com/$releasever/"}]]
)
def test_custom_repo_with_yum_variable(render: Render) -> None:
    content = render(RHEL10)
    assert "repo --name=custom" not in content
    assert "# skipping custom" in content
    assert "baseurl=http://example.com/$releasever/\n" in content


def test_rawhide_repos(render: Render) -> None:
    content = render(RAWHIDE)
    assert "repo --name=fedora-updates " not in content
    assert r"sed -i -e '/\[fedora\]/,/^\[/s/enabled=1/enabled=0/'" in content


def test_fedora_repos(render: Render) -> None:
    disable_fedora = r"sed -i -e '/\[fedora\]/,/^\[/s/enabled=1/enabled=0/'"
    disable_updates = r"sed -i -e '/\[updates\]/,/^\[/s/enabled=1/enabled=0/'"
    content = render(FEDORA)
    assert "repo --name=fedora-updates " in content
    assert disable_fedora in content
    assert disable_updates not in content
    content = render(FEDORA, "no_updates_repos")
    assert "repo --name=fedora-updates " not in content
    assert disable_fedora in content
    assert disable_updates in content


@pytest.mark.parametrize(
    ("distro", "line"),
    [
        (RHEL9, "network --bootproto=dhcp --hostname=test.example.com"),
        (RHEL10, "network  --hostname=test.example.com"),
        (CENTOS_STREAM10, "network  --hostname=test.example.com"),
        (ORACLE10, "network  --hostname=test.example.com"),
        (ROCKY9, "network --bootproto=dhcp --hostname=test.example.com"),
        (ROCKY10, "network  --hostname=test.example.com"),
        (ALMA10, "network  --hostname=test.example.com"),
        (FEDORA, "network --bootproto=dhcp --hostname=test.example.com"),
    ],
)
def test_network(render: Render, distro: tuple[str, str], line: str) -> None:
    assert line in render(distro).splitlines()


def test_static_networks(render: Render) -> None:
    networks = "00:11:22:33:44:55,192.168.99.1/24;66:77:88:99:aa:bb,192.168.100.1/24"
    lines = render(RHEL10, f"static_networks='{networks}'").splitlines()
    assert [line for line in lines if "--bootproto=static" in line] == [
        (
            "network --bootproto=static --device=00:11:22:33:44:55 "
            "--ip=192.168.99.1 --netmask=255.255.255.0"
        ),
        (
            "network --bootproto=static --device=66:77:88:99:aa:bb "
            "--ip=192.168.100.1 --netmask=255.255.255.0"
        ),
    ]


def test_dhcp_networks(render: Render) -> None:
    lines = render(RHEL10, "dhcp_networks='00:11:22:33:44:55;66:77:88:99:aa:bb'").splitlines()
    assert "network --bootproto=dhcp --device=00:11:22:33:44:55" in lines
    assert "network --bootproto=dhcp --device=66:77:88:99:aa:bb" in lines


@pytest.mark.parametrize(
    ("ks_meta", "partitions"),
    [
        ("rootfstype=ext4", ["/ --size 1024 --grow --fstype ext4", "swap --recommended"]),
        ("fstype=ext4", ["/ --size 1024 --grow --fstype ext4", "swap --recommended"]),
        ("swapsize=2048", ["/ --size 1024 --grow", "swap --size 2048"]),
        (
            "ondisk=vdb",
            ["/ --size 1024 --grow --ondisk=vdb", "swap --recommended --ondisk=vdb"],
        ),
        (
            "partitions=/mnt/data:part:10:xfs",
            [
                "/ --size 1024 --grow",
                "swap --recommended",
                "/mnt/data --size=10240 --fstype xfs",
            ],
        ),
    ],
)
def test_partitions(render: Render, ks_meta: str, partitions: list[str]) -> None:
    lines = render(RHEL10, ks_meta).splitlines()
    assert "reqpart --add-boot" in lines
    assert "autopart" not in lines
    assert [line for line in lines if line.startswith("part ")] == [
        f"part {partition}" for partition in partitions
    ]


def test_lvm_partition(render: Render) -> None:
    assert """
part pv.001 --size=25605
volgroup TestVolume001 pv.001
logvol /data --name=data --vgname=TestVolume001 --size=25600 --fstype xfs
""" in render(RHEL10, "partitions=data:lvm:25:xfs")


def test_btrfs_partition(render: Render) -> None:
    assert """
part btrfs.mnt_data --size=10240
btrfs /mnt/data --label=mnt_data btrfs.mnt_data
""" in render(FEDORA, "partitions=mnt/data:part:10:btrfs")


def test_recipe_packages(render: Render, recipe: Recipe) -> None:
    recipe.custom_packages = [TaskPackage(package=name) for name in ("httpd", "-emacs")]
    assert "%packages --ignoremissing\n-emacs\nhttpd\n" in render(RHEL10)


def test_packages_replaces_recipe_packages(render: Render, recipe: Recipe) -> None:
    recipe.custom_packages = [TaskPackage(package="emacs")]
    assert (
        "%packages --ignoremissing\n@core\nhttpd\n# no snippet data for packages\nchrony\n%end\n"
        in render(RHEL10, "packages=@core:httpd")
    )


def test_harness_environment(render: Render) -> None:
    lines = render(RHEL10).splitlines()
    assert 'export BEAKER_LAB_CONTROLLER_URL="http://lab.example.com:8000/"' in lines
    assert "export BEAKER_LAB_CONTROLLER=lab.example.com" in lines
    assert "export BEAKER_RECIPE_ID=1" in lines
    assert 'export BEAKER_HUB_URL="http://beaker.example.com/"' in lines
    assert "export LAB_CONTROLLER=lab.example.com" in lines


def test_harness_repo(render: Render) -> None:
    ks_meta = "harnessrepo=beaker-harness,http://example.com/harness/"
    assert "[beaker-harness]" in render(RHEL10, ks_meta)
    assert "[beaker-harness]" not in render(RHEL10, f"{ks_meta} no_default_harness_repo")


def test_anamon_url(render: Render) -> None:
    content = render(RHEL10, "anamon=http://example.com/myanamon")
    assert "fetch /tmp/anamon http://example.com/myanamon3\n" in content
    assert "http://lab.example.com/beaker/anamon" not in content


def test_boot_order(render: Render) -> None:
    assert 'efibootmgr -n "$os_boot_entry"' in render(RHEL10)


@pytest.mark.parametrize("recipe", [GuestRecipe], indirect=True)
def test_boot_order_is_not_changed_in_guests(render: Render, recipe: GuestRecipe) -> None:
    recipe.hostrecipe = MachineRecipe()
    assert "efibootmgr" not in render(RHEL10)


def test_link_delay(render: Render) -> None:
    assert 'echo "LINKDELAY=20" >>$cfg' in render(RHEL9, "linkdelay=20")
    assert "LINKDELAY" not in render(RHEL9)


def test_whiteboards(render: Render, recipe: Recipe) -> None:
    recipe.recipeset.job.whiteboard = """Job: This "1"\nIs '2'a"""
    recipe.whiteboard = """Recipe: This "1" Is '2'a"""
    content = render(RHEL10)
    job = """'Job: This "1"\nIs '"'"'2'"'"'a'\n"""
    assert f"export BEAKER_JOB_WHITEBOARD={job}" in content
    assert f"setenv BEAKER_JOB_WHITEBOARD {job}" in content
    whiteboard = """'Recipe: This "1" Is '"'"'2'"'"'a'\n"""
    assert f"export BEAKER_RECIPE_WHITEBOARD={whiteboard}" in content
    assert f"setenv BEAKER_RECIPE_WHITEBOARD {whiteboard}" in content


@pytest.mark.parametrize("recipe", [None])
def test_no_recipe(render: Render) -> None:
    content = render(RHEL10)
    assert "fetch - http://lab.example.com:8000/nopxe/test.example.com\n" in content
    assert "install_start" not in content
    assert "RECIPE.TXT" not in content
    assert "BEAKER_RECIPE_ID" not in content


@pytest.mark.parametrize("distro", DISTROS, ids=lambda distro: distro[0])
def test_custom_kickstart(render: Render, distro: tuple[str, str]) -> None:
    template = """lang en_AU.UTF-8
%packages
mysillypackage
{% snippet 'rhts_packages' %}
%end
%pre --log=/dev/console
{% snippet 'rhts_pre' %}
%end
%post --log=/dev/console
{% snippet 'rhts_post' %}
%end
"""
    content = render(distro, template=template)
    assert content.startswith(
        "url --url=http://lab.example.com/compose/BaseOS/x86_64/os/\n"
        "lang en_AU.UTF-8\n%packages\nmysillypackage\n"
    )
    assert "fetch - http://lab.example.com:8000/install_start/1\n" in content
    assert "dnf -y install restraint-rhts\n" in content
    assert "autopart" not in content


@pytest.fixture
def snippets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Directory of the admin whose snippets replace the packaged ones"""
    packaged = kickstart.template_env.loader
    assert packaged is not None
    loader = jinja2.ChoiceLoader([jinja2.FileSystemLoader(tmp_path), packaged])
    monkeypatch.setattr(kickstart.template_env, "loader", loader)
    directory = tmp_path / "snippets"
    directory.mkdir()
    return directory


def test_snippet_changes_take_effect_immediately(render: Render, snippets: Path) -> None:
    packaged = render(RHEL10)
    network = snippets / "network"
    network.write_text("# first version")
    assert "# first version" in render(RHEL10)
    network.write_text("# other version")
    assert "# other version" in render(RHEL10)
    network.unlink()
    assert render(RHEL10) == packaged


def test_templates_are_compiled_once(render: Render, monkeypatch: pytest.MonkeyPatch) -> None:
    first = render(RHEL10)
    compile_template = Mock(wraps=kickstart.template_env.compile)
    monkeypatch.setattr(kickstart.template_env, "compile", compile_template)
    assert render(RHEL10) == first
    compile_template.assert_not_called()


def test_needs_system_or_recipe() -> None:
    with pytest.raises(ValueError, match="Must specify either a system or a recipe"):
        kickstart.generate_kickstart(InstallOptions({}, {}, {}), None, None, None)


@pytest.mark.parametrize("distro", DISTROS, ids=lambda distro: distro[0])
def test_kernel_options(distro: tuple[str, str]) -> None:
    osmajor, osminor = distro
    options = default_install_options_for_distro(osmajor, osminor, "BaseOS", Arch("ppc64le"))
    assert options.kernel_options["netbootloader"] == "boot/grub2/powerpc-ieee1275/core.elf"
    if distro in (RHEL8, ROCKY8):
        assert options.ks_meta["ks_keyword"] == "ks"
        assert options.kernel_options["ksdevice"] == "bootif"
        assert "leavebootorder" in options.kernel_options
    else:
        assert "ks_keyword" not in options.ks_meta
        assert "ksdevice" not in options.kernel_options
        assert "inst.leavebootorder" in options.kernel_options
