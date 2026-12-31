# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import itertools
import os
import os.path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from importlib.resources import files

import lxml.etree
from passlib.handlers.md5_crypt import md5_crypt

from bkr.common.helpers import ensure_binary, ensure_str
from bkr.inttest import Process, data_setup, get_server_base
from bkr.inttest.kickstart_helpers import (
    compare_expected,
    create_lab_controller,
    create_rhel62,
    create_rhel62_server_x86_64,
    create_user,
    create_x86_64_automated,
    jinja_choice_loader,
)
from bkr.server.kickstart import generate_kickstart, template_env
from bkr.server.model import (
    Arch,
    DistroTreeRepo,
    Key,
    Key_Value_String,
    LabControllerDistroTree,
    OSMajor,
    OSMajorInstallOptions,
    Provision,
    ProvisionFamily,
    SSHPubKey,
    session,
)
from bkr.server.model.distrolibrary import DistroTreeImage, KernelType
from bkr.server.model.types import ImageType
from bkr.server.rpc.jobs import Jobs

_snippets_dir = str(files("bkr.server").joinpath("snippets"))
_http_server = str(files("bkr.inttest").joinpath("http_server.py"))


class HTTPKickstartTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.http_base_dir = tempfile.mkdtemp()
        self.template_dir = tempfile.mkdtemp(dir=self.http_base_dir)
        self.addCleanup(shutil.rmtree, self.http_base_dir, ignore_errors=True)
        self.http_server = Process(
            "http_server.py",
            args=[sys.executable, _http_server, "--base", self.http_base_dir],
            listen_port=19998,
        )
        self.http_server.start()
        self.http_server_url = "http://localhost:19998/"

    def tearDown(self):
        session.close()
        self.http_server.stop()

    def test_fetch_curl_follows_redirect(self):
        expected_file_contents = "Welcome to Beaker by redirect"
        with open(os.path.join(self.http_base_dir, "liveimg.txt"), "w") as f:
            f.write(expected_file_contents)

        img_url = os.path.join(self.http_server_url, "redirect", "302", "liveimg.txt")
        snippet_template = template_env.get_template(os.path.join("snippets", "fetch_wrapper"))
        with tempfile.NamedTemporaryFile(dir=self.template_dir) as f:
            context = {}
            context["snippet"] = snippet_template.render({})
            context["url"] = img_url

            template = template_env.from_string("""
            set -xe
            {{ snippet }}
            fetch - {{ url }}""")
            result = template.render(context)
            f.write(ensure_binary(result))
            f.flush()

            out, err = subprocess.Popen(
                ["/bin/sh", f.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
            ).communicate()
        self.assertIn(expected_file_contents, ensure_str(out))


# Not inheriting from DatabaseTestCase here because we have class-level setup,
# so we don't want to expunge it from the session after each case
class KickstartTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.orig_template_loader = template_env.loader
        template_env.loader = jinja_choice_loader(cls.orig_template_loader)
        with session.begin():
            cls.lab_controller = create_lab_controller()
            cls.system = create_x86_64_automated(cls.lab_controller)
            cls.system_s390x = data_setup.create_system(
                arch="s390x",
                fqdn="test02.test-kickstart.invalid",
                status="Automated",
                lab_controller=cls.lab_controller,
            )
            # set postreboot ksmeta for RHEL7
            s390x = Arch.by_name("s390x")
            rhel7 = OSMajor.lazy_create(osmajor="RedHatEnterpriseLinux7")
            cls.system_s390x.provisions[s390x] = Provision(arch=s390x)
            cls.system_s390x.provisions[s390x].provision_families[rhel7] = ProvisionFamily(
                osmajor=rhel7, ks_meta="postreboot"
            )
            cls.system_armhfp = data_setup.create_system(
                arch="armhfp",
                fqdn="test03.test-kickstart.invalid",
                status="Automated",
                lab_controller=cls.lab_controller,
            )

            cls.rhel58server = data_setup.create_distro(
                name="RHEL5-Server-U8", osmajor="RedHatEnterpriseLinuxServer5", osminor="8"
            )
            cls.rhel58server_x86_64 = data_setup.create_distro_tree(
                distro=cls.rhel58server,
                variant="",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-5-Server/U8/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/RHEL-5-Server/U8/x86_64/os/",
                ],
            )
            cls.rhel58server_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="Cluster", repo_type="addon", path="Cluster"),
                DistroTreeRepo(repo_id="ClusterStorage", repo_type="addon", path="ClusterStorage"),
                DistroTreeRepo(repo_id="Server", repo_type="os", path="Server"),
                DistroTreeRepo(repo_id="VT", repo_type="addon", path="VT"),
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.rhel58server_ia64 = data_setup.create_distro_tree(
                distro=cls.rhel58server,
                variant="",
                arch="ia64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-5-Server/U8/ia64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/RHEL-5-Server/U8/ia64/os/",
                ],
            )
            cls.rhel58server_ia64.repos[:] = [
                DistroTreeRepo(repo_id="Cluster", repo_type="addon", path="Cluster"),
                DistroTreeRepo(repo_id="ClusterStorage", repo_type="addon", path="ClusterStorage"),
                DistroTreeRepo(repo_id="Server", repo_type="os", path="Server"),
                DistroTreeRepo(repo_id="VT", repo_type="addon", path="VT"),
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.rhel62 = create_rhel62()
            cls.rhel62_server_x86_64 = create_rhel62_server_x86_64(cls.lab_controller)
            cls.rhel62_server_ppc64 = data_setup.create_distro_tree(
                distro=cls.rhel62,
                variant="Server",
                arch="ppc64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-6.2/Server/ppc64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/RHEL-6.2/Server/ppc64/os/",
                ],
            )
            cls.rhel62_server_ppc64.repos[:] = [
                DistroTreeRepo(repo_id="Server", repo_type="os", path="Server"),
                DistroTreeRepo(
                    repo_id="optional-ppc64-os", repo_type="addon", path="../../optional/ppc64/os"
                ),
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
                DistroTreeRepo(
                    repo_id="optional-ppc64-debug",
                    repo_type="debug",
                    path="../../optional/ppc64/debug",
                ),
            ]
            cls.rhel62_server_s390x = data_setup.create_distro_tree(
                distro=cls.rhel62,
                variant="Server",
                arch="s390x",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-6.2/Server/s390x/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/RHEL-6.2/Server/s390x/os/",
                ],
            )
            cls.rhel62_server_s390x.repos[:] = [
                DistroTreeRepo(repo_id="Server", repo_type="os", path="Server"),
                DistroTreeRepo(
                    repo_id="optional-s390x-os", repo_type="addon", path="../../optional/s390x/os"
                ),
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
                DistroTreeRepo(
                    repo_id="optional-s390x-debug",
                    repo_type="debug",
                    path="../../optional/s390x/debug",
                ),
            ]

            cls.rhel70nightly = data_setup.create_distro(
                name="RHEL-7.0-20120314.0", osmajor="RedHatEnterpriseLinux7", osminor="0"
            )
            cls.rhel70nightly_workstation_x86_64 = data_setup.create_distro_tree(
                distro=cls.rhel70nightly,
                variant="Workstation",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Workstation/x86_64/os/",
                    "nfs+iso://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Workstation/x86_64/iso/",
                ],
            )
            cls.rhel70nightly_workstation_x86_64.repos[:] = [
                DistroTreeRepo(
                    repo_id="repos_debug_Workstation_optional",
                    repo_type="debug",
                    path="../../../Workstation-optional/x86_64/debuginfo",
                ),
                DistroTreeRepo(
                    repo_id="repos_debug_Workstation", repo_type="debug", path="../debuginfo"
                ),
                DistroTreeRepo(
                    repo_id="repos_Workstation-optional",
                    repo_type="addon",
                    path="../../../Workstation-optional/x86_64/os",
                ),
                DistroTreeRepo(repo_id="repos_Workstation", repo_type="os", path="."),
                DistroTreeRepo(
                    repo_id="repos_addons_ScalableFileSystem",
                    repo_type="addon",
                    path="addons/ScalableFileSystem",
                ),
            ]
            cls.rhel70nightly_server_s390x = data_setup.create_distro_tree(
                distro=cls.rhel70nightly,
                variant="Server",
                arch="s390x",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Server/s390x/os/"
                ],
            )
            cls.rhel70nightly_server_s390x.repos[:] = [
                DistroTreeRepo(
                    repo_id="repos_debug_Server_optional",
                    repo_type="debug",
                    path="../../../Server-optional/s390x/debuginfo",
                ),
                DistroTreeRepo(
                    repo_id="repos_debug_Server", repo_type="debug", path="../debuginfo"
                ),
                DistroTreeRepo(
                    repo_id="repos_Server-optional",
                    repo_type="addon",
                    path="../../../Server-optional/s390x/os",
                ),
                DistroTreeRepo(repo_id="repos_Server", repo_type="os", path="."),
            ]
            cls.rhel70nightly_server_ppc64 = data_setup.create_distro_tree(
                distro=cls.rhel70nightly,
                variant="Server",
                arch="ppc64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Server/ppc64/os/"
                ],
            )
            cls.rhel70nightly_server_ppc64.repos[:] = [
                DistroTreeRepo(
                    repo_id="repos_debug_Server_optional",
                    repo_type="debug",
                    path="../../../Server-optional/ppc64/debuginfo",
                ),
                DistroTreeRepo(
                    repo_id="repos_debug_Server", repo_type="debug", path="../debuginfo"
                ),
                DistroTreeRepo(
                    repo_id="repos_Server-optional",
                    repo_type="addon",
                    path="../../../Server-optional/ppc64/os",
                ),
                DistroTreeRepo(repo_id="repos_Server", repo_type="os", path="."),
            ]

            cls.rhel72 = data_setup.create_distro(
                name="RHEL-7.2-20151030.0", osmajor="RedHatEnterpriseLinux7", osminor="2"
            )
            cls.rhel72_server_ppc64 = data_setup.create_distro_tree(
                distro=cls.rhel72,
                variant="Server",
                arch="ppc64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-7.2-20151030.0/Server/ppc64/os/"
                ],
            )
            cls.rhel72_server_ppc64.repos[:] = [
                DistroTreeRepo(
                    repo_id="repos_debug_Server_optional",
                    repo_type="debug",
                    path="../../../Server-optional/ppc64/debuginfo",
                ),
                DistroTreeRepo(
                    repo_id="repos_debug_Server", repo_type="debug", path="../debuginfo"
                ),
                DistroTreeRepo(
                    repo_id="repos_Server-optional",
                    repo_type="addon",
                    path="../../../Server-optional/ppc64/os",
                ),
                DistroTreeRepo(repo_id="repos_Server", repo_type="os", path="."),
            ]

            cls.rhel7_alt_nightly = data_setup.create_distro(
                name="RHEL-ALT-7.6-20181023.n.0",
                osmajor="RedHatEnterpriseLinuxAlternateArchitectures7",
                osminor="6",
            )
            cls.rhel7_alt_workstation_x86_64 = data_setup.create_distro_tree(
                distro=cls.rhel7_alt_nightly,
                variant="Workstation",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-ALT-7.6-20181023.n.0/compose/Workstation/x86_64/os/",
                    "nfs+iso://lab.test-kickstart.invalid/distros/RHEL-ALT-7.6-20181023.n.0/compose/Workstation/x86_64/iso/",
                ],
            )
            cls.rhel7_alt_workstation_x86_64.repos[:] = [
                DistroTreeRepo(
                    repo_id="repos_debug_Workstation_optional",
                    repo_type="debug",
                    path="../../../Workstation-optional/x86_64/debuginfo",
                ),
                DistroTreeRepo(
                    repo_id="repos_debug_Workstation", repo_type="debug", path="../debuginfo"
                ),
                DistroTreeRepo(
                    repo_id="repos_Workstation-optional",
                    repo_type="addon",
                    path="../../../Workstation-optional/x86_64/os",
                ),
                DistroTreeRepo(repo_id="repos_Workstation", repo_type="os", path="."),
                DistroTreeRepo(
                    repo_id="repos_addons_ScalableFileSystem",
                    repo_type="addon",
                    path="addons/ScalableFileSystem",
                ),
            ]

            cls.rhel76_alt_nightly = data_setup.create_distro(
                name="RHEL-ALT-7.6-20181031.n.0",
                osmajor="RedHatEnterpriseLinuxAlternateArchitectures7",
                osminor="6",
            )

            cls.rhel76_server_s390x = data_setup.create_distro_tree(
                distro=cls.rhel76_alt_nightly,
                variant="Server",
                arch="s390x",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-ALT-7.6-20181031.n.0/compose/Server/s390x/os/"
                ],
            )

            cls.rhel76_server_s390x.repos[:] = [
                DistroTreeRepo(
                    repo_id="Server-optional-debuginfo",
                    repo_type="debug",
                    path="../../../Server-optional/s390x/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="Server-debuginfo",
                    repo_type="debug",
                    path="../../../Server/s390x/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="Server-optional",
                    repo_type="optional",
                    path="../../../Server-optional/s390x/os",
                ),
                DistroTreeRepo(
                    repo_id="Server", repo_type="variant", path="../../../Server/s390x/os"
                ),
            ]

            cls.rhel8_nightly = data_setup.create_distro(
                name="RHEL-8.0-20181114.n.0", osmajor="RedHatEnterpriseLinux8", osminor="0"
            )

            cls.rhel8_nightly_server = data_setup.create_distro_tree(
                distro=cls.rhel8_nightly,
                variant="BaseOS",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/RHEL-8.0-20181114.n.0/compose/BaseOS/x86_64/os/"
                ],
            )

            cls.rhel8_nightly_server.repos[:] = [
                DistroTreeRepo(
                    repo_id="BaseOS-debuginfo",
                    repo_type="debug",
                    path="../../../BaseOS/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="AppStream-debuginfo",
                    repo_type="debug",
                    path="../../../AppStream/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="CRB-debuginfo",
                    repo_type="debug",
                    path="../../../CRB/x86_64/debug/tree",
                ),
                DistroTreeRepo(repo_id="CRB", repo_type="variant", path="../../../CRB/x86_64/os"),
                DistroTreeRepo(
                    repo_id="BaseOS", repo_type="variant", path="../../../BaseOS/x86_64/os"
                ),
                DistroTreeRepo(
                    repo_id="AppStream", repo_type="variant", path="../../../AppStream/x86_64/os"
                ),
            ]

            cls.rhel9_1122 = data_setup.create_distro(
                name="RHEL-9.0.0-20201122.0", osmajor="RedHatEnterpriseLinux9", osminor="0"
            )

            cls.rhel9_1122_baseos = data_setup.create_distro_tree(
                distro=cls.rhel9_1122,
                variant="BaseOS",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/"
                    "RHEL-9.0.0-20201122.0/compose/BaseOS/x86_64/os/"
                ],
            )

            cls.rhel9_1122_baseos.repos[:] = [
                DistroTreeRepo(
                    repo_id="BaseOS-debuginfo",
                    repo_type="debug",
                    path="../../../BaseOS/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="AppStream-debuginfo",
                    repo_type="debug",
                    path="../../../AppStream/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="CRB-debuginfo",
                    repo_type="debug",
                    path="../../../CRB/x86_64/debug/tree",
                ),
                DistroTreeRepo(repo_id="CRB", repo_type="variant", path="../../../CRB/x86_64/os"),
                DistroTreeRepo(
                    repo_id="BaseOS", repo_type="variant", path="../../../BaseOS/x86_64/os"
                ),
                DistroTreeRepo(
                    repo_id="AppStream", repo_type="variant", path="../../../AppStream/x86_64/os"
                ),
            ]

            cls.rhel10_0423 = data_setup.create_distro(
                name="RHEL-10.0-20240423.83", osmajor="RedHatEnterpriseLinux10", osminor="0"
            )

            cls.rhel10_0423_baseos = data_setup.create_distro_tree(
                distro=cls.rhel10_0423,
                variant="BaseOS",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/"
                    "RHEL-10.0-20240423.83/compose/BaseOS/x86_64/os/"
                ],
            )

            cls.rhel10_0423_baseos.repos[:] = [
                DistroTreeRepo(
                    repo_id="BaseOS-debuginfo",
                    repo_type="debug",
                    path="../../../BaseOS/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="AppStream-debuginfo",
                    repo_type="debug",
                    path="../../../AppStream/x86_64/debug/tree",
                ),
                DistroTreeRepo(
                    repo_id="CRB-debuginfo",
                    repo_type="debug",
                    path="../../../CRB/x86_64/debug/tree",
                ),
                DistroTreeRepo(repo_id="CRB", repo_type="variant", path="../../../CRB/x86_64/os"),
                DistroTreeRepo(
                    repo_id="BaseOS", repo_type="variant", path="../../../BaseOS/x86_64/os"
                ),
                DistroTreeRepo(
                    repo_id="AppStream", repo_type="variant", path="../../../AppStream/x86_64/os"
                ),
            ]

            cls.centos7 = data_setup.create_distro(name="CentOS-7", osmajor="CentOS7", osminor="0")
            cls.centos7_x86_64 = data_setup.create_distro_tree(
                distro=cls.centos7,
                variant="",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=["http://lab.test-kickstart.invalid/distros/CentOS-7/os/x86_64/"],
            )
            cls.centos7_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="distro", repo_type="distro", path="."),
            ]

            cls.f17 = data_setup.create_distro(name="Fedora-17", osmajor="Fedora17", osminor="0")
            cls.f17_armhfp = data_setup.create_distro_tree(
                distro=cls.f17,
                variant="Fedora",
                arch="armhfp",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-17/GOLD/Fedora/armhfp/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-17/GOLD/Fedora/armhfp/os/",
                ],
            )
            cls.f17_armhfp.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.f18 = data_setup.create_distro(name="Fedora-18", osmajor="Fedora18", osminor="0")
            cls.f18_x86_64 = data_setup.create_distro_tree(
                distro=cls.f18,
                variant="Fedora",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-18/GOLD/Fedora/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-18/GOLD/Fedora/x86_64/os/",
                ],
            )
            cls.f18_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.f18_armhfp = data_setup.create_distro_tree(
                distro=cls.f18,
                variant="Fedora",
                arch="armhfp",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-18/GOLD/Fedora/armhfp/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-18/GOLD/Fedora/armhfp/os/",
                ],
            )

            cls.f18_armhfp.images.extend(
                [
                    DistroTreeImage(
                        image_type=ImageType.kernel,
                        kernel_type=KernelType.by_name("highbank"),
                        path="images/pxeboot/vmlinuz-highbank",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.uimage,
                        kernel_type=KernelType.by_name("highbank"),
                        path="images/pxeboot/uImage-highbank",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.initrd,
                        kernel_type=KernelType.by_name("highbank"),
                        path="images/pxeboot/initrd-highbank.img",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.uinitrd,
                        kernel_type=KernelType.by_name("highbank"),
                        path="images/pxeboot/uInitrd-highbank",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.kernel,
                        kernel_type=KernelType.by_name("mvebu"),
                        path="images/pxeboot/vmlinuz-mvebu",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.uimage,
                        kernel_type=KernelType.by_name("mvebu"),
                        path="images/pxeboot/uImage-mvebu",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.initrd,
                        kernel_type=KernelType.by_name("mvebu"),
                        path="images/pxeboot/initrd-mvebu.img",
                    ),
                    DistroTreeImage(
                        image_type=ImageType.uinitrd,
                        kernel_type=KernelType.by_name("mvebu"),
                        path="images/pxeboot/uInitrd-mvebu",
                    ),
                ]
            )
            cls.f18_armhfp.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.f21 = data_setup.create_distro(name="Fedora-21", osmajor="Fedora21", osminor="0")
            cls.f21_x86_64 = data_setup.create_distro_tree(
                distro=cls.f21,
                variant="Everything",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-21/GOLD/Everything/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-21/GOLD/Everything/x86_64/os/",
                ],
            )
            cls.f21_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.f21_aarch64 = data_setup.create_distro_tree(
                distro=cls.f21,
                variant="Everything",
                arch="aarch64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-21/GOLD/Everything/aarch64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-21/GOLD/Everything/aarch64/os/",
                ],
            )
            cls.f21_aarch64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.f21_ppc = data_setup.create_distro_tree(
                distro=cls.f21,
                variant="Everything",
                arch="ppc",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-21/GOLD/Everything/ppc/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-21/GOLD/Everything/ppc/os/",
                ],
            )
            cls.f21_ppc.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.f21_ppc64 = data_setup.create_distro_tree(
                distro=cls.f21,
                variant="Everything",
                arch="ppc64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-21/GOLD/Everything/ppc64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-21/GOLD/Everything/ppc64/os/",
                ],
            )
            cls.f21_ppc64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.f21_ppc64le = data_setup.create_distro_tree(
                distro=cls.f21,
                variant="Everything",
                arch="ppc64le",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-21/GOLD/Everything/ppc64le/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-21/GOLD/Everything/ppc64le/os/",
                ],
            )
            cls.f21_ppc64le.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.f30 = data_setup.create_distro(name="Fedora-30", osmajor="Fedora30", osminor="0")
            cls.f30_x86_64 = data_setup.create_distro_tree(
                distro=cls.f30,
                variant="Everything",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-30/GOLD/Everything/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-30/GOLD/Everything/x86_64/os/",
                ],
            )
            cls.f30_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.f31 = data_setup.create_distro(name="Fedora-31", osmajor="Fedora31", osminor="0")
            cls.f31_x86_64 = data_setup.create_distro_tree(
                distro=cls.f31,
                variant="Everything",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/F-31/GOLD/Everything/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/F-31/GOLD/Everything/x86_64/os/",
                ],
            )
            cls.f31_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.frawhide = data_setup.create_distro(
                name="Fedora-rawhide", osmajor="Fedorarawhide", osminor="0"
            )
            cls.frawhide_x86_64 = data_setup.create_distro_tree(
                distro=cls.frawhide,
                variant="Fedora",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/development/rawhide/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid/distros/development/rawhide/x86_64/os/",
                ],
            )
            cls.frawhide_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.frawhide_ppc64 = data_setup.create_distro_tree(
                distro=cls.frawhide,
                variant="Fedora",
                arch="ppc64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/development/rawhide/ppc64/os/",
                    "nfs://lab.test-kickstart.invalid/distros/development/rawhide/ppc64/os/",
                ],
            )
            cls.frawhide_ppc64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]
            cls.frawhide_ppc64le = data_setup.create_distro_tree(
                distro=cls.frawhide,
                variant="Fedora",
                arch="ppc64le",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/development/rawhide/ppc64le/os/",
                    "nfs://lab.test-kickstart.invalid/distros/development/rawhide/ppc64le/os/",
                ],
            )
            cls.frawhide_ppc64le.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.frawhide_aarch64 = data_setup.create_distro_tree(
                distro=cls.frawhide,
                variant="Fedora",
                arch="aarch64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/development/rawhide/aarch64/os/",
                    "nfs://lab.test-kickstart.invalid/distros/development/rawhide/aarch64/os/",
                ],
            )
            cls.frawhide_aarch64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

            cls.atomic = data_setup.create_distro(
                name="Atomic-Host", osmajor="AtomicHost", osminor="0"
            )
            cls.atomic_x86_64 = data_setup.create_distro_tree(
                distro=cls.atomic,
                variant="",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=["http://lab.test-kickstart.invalid/distros/atomic/images/PXE/"],
            )

            atomic_osmajor = cls.atomic_x86_64.distro.osversion.osmajor
            session.add(
                OSMajorInstallOptions(
                    osmajor=atomic_osmajor,
                    arch=cls.atomic_x86_64.arch,
                    ks_meta="has_rpmostree bootloader_type=extlinux",
                )
            )

            cls.rhvh = data_setup.create_distro(name="RHVH 4.0", osmajor="RHVH4", osminor="0")
            cls.rhvh_x86_64 = data_setup.create_distro_tree(
                distro=cls.rhvh,
                variant="RHVH",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=["http://lab.test-kickstart.invalid/distros/rhvh"],
            )

            rhvh_osmajor = cls.rhvh_x86_64.distro.osversion.osmajor
            session.add(
                OSMajorInstallOptions(
                    osmajor=rhvh_osmajor, arch=cls.rhvh_x86_64.arch, ks_meta="autopart_type=thinp"
                )
            )

        # This forces any subsequent access of the above ORM objects to retrieve
        # the data from the DB, thus ensuring that relationships are ordered correctly.
        # Correct ordering of relationships are needed to ensure that the kickstarts
        # are rendered as expected.
        session.expire_all()

    def setUp(self):
        session.begin()
        self.user = create_user()

    def tearDown(self):
        session.rollback()

    @classmethod
    def tearDownClass(cls):
        session.close()
        template_env.loader = cls.orig_template_loader

    def provision_recipe(self, xml, system=None, virt=False):
        """
        Pass either system, or virt=True.
        """
        xmljob = lxml.etree.fromstring(xml)
        job = Jobs().process_xmljob(xmljob, self.user)
        recipe = job.recipesets[0].recipes[0]
        session.flush()
        data_setup.mark_job_complete(
            job, system=system, virt=virt, lab_controller=self.lab_controller
        )
        return recipe

    def test_rhel5server_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "RedHatEnterpriseLinuxServer5-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel5server_auth(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="auth='--useshadow --enablemd5'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertIn(
            "\nauth --useshadow --enablemd5\n", recipe.installation.rendered_kickstart.kickstart
        )

    def test_rhel5server_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <repos>
                            <repo name="custom"
                            url="http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinuxServer5/"/>
                        </repos>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertTrue(
            r"""repo --name=custom --baseurl=http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinuxServer5/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        for line in recipe.installation.rendered_kickstart.kickstart.splitlines():
            if line.startswith("repo"):
                self.assertTrue(r"""--cost""" not in line, line)

    def test_rhel6_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "RedHatEnterpriseLinux6-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_auth(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="auth='--useshadow --enablemd5'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            "\nauth --useshadow --enablemd5\n", recipe.installation.rendered_kickstart.kickstart
        )

    def test_rhel6_http(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="method=http">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertTrue(
            r"""url --url=http://lab.test-kickstart.invalid/distros/RHEL-6.2/Server/x86_64/os/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_ondisk(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="ondisk=/dev/sda">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        ondisk_lines = [
            r"""clearpart --all --initlabel --drives /dev/sda""",
            r"""part /boot --size 250 --recommended --asprimary --ondisk=/dev/sda""",
            r"""part / --size 1024 --grow --ondisk=/dev/sda""",
            r"""part swap --recommended --ondisk=/dev/sda""",
        ]

        for line in ondisk_lines:
            self.assertTrue(
                line in recipe.installation.rendered_kickstart.kickstart.splitlines(),
                recipe.installation.rendered_kickstart.kickstart,
            )

    def test_rhel6_partitions(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="home" size="5" />
                        </partitions>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        part_lines = [
            r"""part /boot --size 250 --recommended --asprimary""",
            r"""part / --size 1024 --grow""",
            r"""part swap --recommended""",
            r"""part /home --size=5120 --fstype ext4""",
        ]

        for line in part_lines:
            self.assertTrue(
                line in recipe.installation.rendered_kickstart.kickstart.splitlines(),
                recipe.installation.rendered_kickstart.kickstart,
            )

    def test_rhel6_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <repos>
                            <repo name="custom"
                            url="http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinux6/"/>
                        </repos>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertTrue(
            r"""repo --name=custom --cost=100 --baseurl=http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinux6/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_s390x(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="s390x" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system_s390x,
        )

        self.assertTrue(
            r"""nfs --server lab.test-kickstart.invalid --dir /distros/RHEL-6.2/Server/s390x/os/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""xconfig""" not in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""vmcp ipl""" in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_unsupported_hardware(self):

        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="unsupported_hardware"
        )

        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        self.assertTrue(
            r"""unsupported_hardware"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_guest_console(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe guestargs="--ram=1024 vcpus=1">
                            <distroRequires>
                                <distro_name op="=" value="RHEL-6.2" />
                                <distro_arch op="=" value="x86_64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                            <task name="/distribution/reservesys" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>""",
            self.system,
        )
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        compare_expected("RedHatEnterpriseLinux6-scheduler-guest", guest.id, ks)

    def test_rhel6_autopart_type_ignored(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="autopart_type='xfs'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertNotIn(
            "\nautopart --type xfs\n", recipe.installation.rendered_kickstart.kickstart
        )
        self.assertIn("\nautopart\n", recipe.installation.rendered_kickstart.kickstart)

    def test_rhel7_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "RedHatEnterpriseLinux7-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel7_nfs_iso(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="method=nfs+iso">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            r"""nfs --server lab.test-kickstart.invalid --dir /distros/RHEL-7.0-20120314.0/compose/Workstation/x86_64/iso/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel7_auth(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="auth='--useshadow --enablemd5'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            "\nauth --useshadow --enablemd5\n", recipe.installation.rendered_kickstart.kickstart
        )

    def test_rhel7_manual(self):
        system = data_setup.create_system(
            arch="x86_64",
            status="Automated",
            fqdn="test-manual-1.test-kickstart.invalid",
            lab_controller=self.lab_controller,
        )
        system.provisions[system.arch[0]] = Provision(arch=system.arch[0], ks_meta="manual")

        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        compare_expected(
            "RedHatEnterpriseLinux7-scheduler-manual",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel7_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <repos>
                            <repo name="custom"
                            url="http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinux7/"/>
                        </repos>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertTrue(
            r"""repo --name=custom --cost=100 --baseurl=http://repos.fedorapeople.org/repos/beaker/server/RedHatEnterpriseLinux7/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel7_s390x(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="s390x" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system_s390x,
        )

        self.assertTrue(
            r"""url --url=http://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Server/s390x/os/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""xconfig""" not in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""vmcp ipl""" not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""clearpart --all --initlabel --cdl"""
            not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1636550
    def test_rhel76_alt_s390x(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-ALT-7.6-20181031.n.0" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="s390x" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system_s390x,
        )

        self.assertTrue(
            r"""clearpart --all --initlabel --cdl"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel7_autopart_type(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="autopart_type='xfs'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn("\nautopart --type xfs\n", recipe.installation.rendered_kickstart.kickstart)

    def test_rhel7_alt_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-ALT-7.6-20181023.n.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "RedHatEnterpriseLinuxAlternateArchitectures7-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1676571
    def test_rhel8_manual(self):
        system = data_setup.create_system(
            arch="x86_64",
            status="Automated",
            fqdn="test-manual-1.test-kickstart.invalid",
            lab_controller=self.lab_controller,
        )
        system.provisions[system.arch[0]] = Provision(arch=system.arch[0], ks_meta="manual")
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        self.assertTrue(
            r"""ignoredisk --interactive""" not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""ignoredisk""" not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1676571
    def test_rhel8_manual_vnc(self):
        system = data_setup.create_system(
            arch="x86_64",
            status="Automated",
            fqdn="test-manual-1.test-kickstart.invalid",
            lab_controller=self.lab_controller,
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="manual mode=vnc"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        self.assertTrue(
            r"""ignoredisk --interactive""" not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""ignoredisk""" not in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertTrue(
            r"""vnc""" in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora18_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "Fedora18-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora18_auth(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="auth='--useshadow --enablemd5'">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            "\nauth --useshadow --enablemd5\n", recipe.installation.rendered_kickstart.kickstart
        )

    def test_fedora_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <repos>
                            <repo name="custom"
                            url="http://repos.fedorapeople.org/repos/beaker/server/Fedora18/"/>
                        </repos>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertTrue(
            r"""repo --name=custom --cost=100 --baseurl=http://repos.fedorapeople.org/repos/beaker/server/Fedora18/"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel8_root_ssh_snippet(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            r"""sed -i '/^#PermitRootLogin /s/^#//' /etc/ssh/sshd_config"""
            not in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel9_root_ssh_snippet(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-9.0.0-20201122.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            r"""sed -i '/^#PermitRootLogin /s/^#//' /etc/ssh/sshd_config"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )
        self.assertTrue(
            r"""sed -i 's|PermitRootLogin .*|PermitRootLogin yes|' /etc/ssh/sshd_config"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )
        self.assertTrue(
            r"""systemctl restart sshd"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora30_root_ssh_snippet(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-30" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            r"""sed -i '/^#PermitRootLogin /s/^#//' /etc/ssh/sshd_config"""
            not in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora31_root_ssh_snippet(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-31" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            r"""sed -i '/^#PermitRootLogin /s/^#//' /etc/ssh/sshd_config"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )
        self.assertTrue(
            r"""sed -i 's|PermitRootLogin .*|PermitRootLogin yes|' /etc/ssh/sshd_config"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )
        self.assertTrue(
            r"""systemctl restart sshd"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora_rawhide_defaults(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "Fedorarawhide-scheduler-defaults",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora_rawhide_force_task_requirements(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="install_task_requires">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <packages>
                          <package name="python-glanceclient" />
                        </packages>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            "%packages --ignoremissing\npython-glanceclient\nemacs\n",
            recipe.installation.rendered_kickstart.kickstart,
        )
        self.assertIn("python-glanceclient", recipe.installation.rendered_kickstart.kickstart)
        self.assertNotIn(
            "# Task requirements will be installed by the harness",
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora_rawhide_replace_packages_by_ksmeta(self):
        """Packages ks_meta variable replaces kickstart %packages contents"""
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="packages=vim-enhanced:emacs">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            "%packages --ignoremissing\nvim-enhanced\nemacs\n# no snippet data for packages\nchrony\n%end",
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora_rawhide_add_packages(self):
        """Test that additional packages can be installed"""
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <packages>
                          <package name="python-glanceclient" />
                          <package name="-mariadb-galera-server" />
                        </packages>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn(
            """
%packages --ignoremissing
-mariadb-galera-server
python-glanceclient
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_fedora_rawhide_autopart_type(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="autopart_type='xfs'">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertIn("\nautopart --type xfs\n", recipe.installation.rendered_kickstart.kickstart)

    def test_job_group_clear_text_password(self):
        # set clear text password
        root_password = "blappy7gloopy"
        group = data_setup.create_group(group_name="group1", root_password=root_password)
        group.add_member(self.user)
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        session.commit()
        session.begin()

        recipe = self.provision_recipe(
            """
            <job group='group1'>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        for line in recipe.installation.rendered_kickstart.kickstart.splitlines():
            if line.startswith("rootpw"):
                crypted_root_password = line.split()[2]
                self.assertTrue(md5_crypt.verify(root_password, crypted_root_password))
                break

    def test_group_job_crypted_password(self):
        # set crypted password
        crypted_root_password = md5_crypt.hash("blappy7")
        group = data_setup.create_group(group_name="group1", root_password=crypted_root_password)
        group.add_member(self.user)
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        session.commit()
        session.begin()

        recipe = self.provision_recipe(
            """
            <job group='group1'>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        self.assertTrue(
            "rootpw --iscrypted %s" % crypted_root_password
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_ignoredisk(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="ignoredisk=--only-use=sda"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            r"""ignoredisk --only-use=sda"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_skipx(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(arch=system.arch[0], ks_meta="skipx")
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            r"""skipx""" in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_manual(self):
        system = data_setup.create_system(
            arch="x86_64",
            status="Automated",
            fqdn="test-manual-1.test-kickstart.invalid",
            lab_controller=self.lab_controller,
        )
        system.provisions[system.arch[0]] = Provision(arch=system.arch[0], ks_meta="manual")
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )

        compare_expected(
            "RedHatEnterpriseLinux6-scheduler-manual",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_leavebootorder(self):
        system = data_setup.create_system(
            arch=["ppc64", "ppc64le"], status="Automated", lab_controller=self.lab_controller
        )
        # ppc64
        system.provisions[system.arch[0]] = Provision(arch=system.arch[0])
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="ppc64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            r"""bootloader --location=mbr --leavebootorder"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        # ppc64le
        system.provisions[system.arch[1]] = Provision(arch=system.arch[1])
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="ppc64le" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            r"""bootloader --location=mbr --leavebootorder"""
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

        # --leavebootorder is only in RHEL7+ and F18+
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="ppc64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertNotIn("--leavebootorder", recipe.installation.rendered_kickstart.kickstart)

    def test_grubport(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="grubport=0x02f8"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertIn("--port=0x02f8", recipe.installation.rendered_kickstart.kickstart)
        self.assertIn(
            "for file in /boot/grub2/grub.cfg /boot/efi/EFI/redhat/grub.cfg ; do",
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_grubport_rhel9(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="grubport=0x02f8"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-9.0.0-20201122.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertIn("--port=0x02f8", recipe.installation.rendered_kickstart.kickstart)
        self.assertIn(
            "for file in /boot/grub2/grub.cfg ; do",
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel5_devices(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="scsidevices=cciss"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            "device scsi cciss" in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_rhel6_devices(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], ks_meta="scsidevices=cciss"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            "device cciss" in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_kopts_post(self):
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        system.provisions[system.arch[0]] = Provision(
            arch=system.arch[0], kernel_options_post="console=ttyS0,9600n8 pci=nomsi"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            'bootloader --location=mbr --append="console=ttyS0,9600n8 pci=nomsi"'
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_partitions_lvm(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition type="lvm" fs="btrfs" name="butter" size="25" />
                        </partitions>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            """
part /boot --size 250 --recommended --asprimary
part / --size 1024 --grow
part swap --recommended
part pv.001 --size=25605
volgroup TestVolume001 pv.001
logvol /butter --name=butter --vgname=TestVolume001 --size=25600 --fstype btrfs
"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_sshkeys_group(self):
        self.user.sshpubkeys.append(SSHPubKey("ssh-rsa", "neveroddoreven", "description"))
        user2 = data_setup.create_user()
        user2.sshpubkeys.append(SSHPubKey("ssh-rsa", "murderforajarofredrum", "description"))
        group = data_setup.create_group(group_name=data_setup.unique_name("group%s"))
        group.add_member(self.user)
        group.add_member(user2)
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        recipe = self.provision_recipe(
            """
            <job group="%s">
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """
            % group.group_name,
            system,
        )

        self.assertTrue(
            """
mkdir -p /root/.ssh
cat >>/root/.ssh/authorized_keys <<"__EOF__"
ssh-rsa neveroddoreven description
ssh-rsa murderforajarofredrum description
__EOF__
restorecon -R /root/.ssh
chmod go-w /root /root/.ssh /root/.ssh/authorized_keys
"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_sshkeys(self):
        self.user.root_password = "$1$beaker$yMeLK4p1IVkFa80RyTkpE."
        self.user.sshpubkeys.append(SSHPubKey("ssh-rsa", "lolthisismykey", "description"))
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        self.assertTrue(
            """
mkdir -p /root/.ssh
cat >>/root/.ssh/authorized_keys <<"__EOF__"
ssh-rsa lolthisismykey description
__EOF__
restorecon -R /root/.ssh
chmod go-w /root /root/.ssh /root/.ssh/authorized_keys
"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=832226
    def test_sshkeys_s390x(self):
        self.user.sshpubkeys.append(SSHPubKey("ssh-rsa", "AAAAhhh", "help"))
        system = data_setup.create_system(
            arch="s390x", status="Automated", lab_controller=self.lab_controller
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_family op="=" value="RedHatEnterpriseLinux7" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="s390x" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        # check the reboot snippet is after the ssh key
        self.assertTrue(
            "Force a reboot"
            in recipe.installation.rendered_kickstart.kickstart.split(
                "cat >>/root/.ssh/authorized_keys"
            )[1],
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_ksappends(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <ks_appends>
                            <ks_append>
%post
echo Hello World
%end</ks_append>
                        </ks_appends>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            """
%post
echo Hello World
%end"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_custom_kickstart_rhel6(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr

%packages 
mysillypackage
%end
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            k.startswith(
                "nfs --server lab.test-kickstart.invalid --dir /distros/RHEL-6.2/Server/x86_64/os/"
            ),
            k,
        )
        self.assertTrue(
            """
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr
"""
            in k,
            k,
        )

        self.assertNotIn(
            """
cat >> /etc/profile.d/task-overrides-rhts.sh <<END
export RHTS_OPTION_COMPATIBLE=
export RHTS_OPTION_COMPAT_SERVICE=
END
%end""",
            k,
        )

        klines = k.splitlines()
        self.assertTrue("mysillypackage" in klines, k)
        # should also contain the various Beaker bits
        self.assertTrue("%pre --log=/dev/console" in klines, k)
        self.assertTrue("# Check in with Beaker Server" in klines, k)
        self.assertTrue("%post --log=/dev/console" in klines, k)
        self.assertTrue("# Add Harness Repo" in klines, k)
        self.assertTrue("$package_command -y install restraint-rhts" in klines, k)

    def test_custom_kickstart_rhel7(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr

%packages 
mysillypackage
%end
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            k.startswith(
                "url --url=http://lab.test-kickstart.invalid"
                "/distros/RHEL-7.0-20120314.0/compose/Workstation/x86_64/os/\n"
            ),
            k,
        )
        self.assertTrue(
            """
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr
"""
            in k,
            k,
        )

        self.assertIn(
            """
cat >> /etc/profile.d/task-overrides-rhts.sh <<END
export RHTS_OPTION_COMPATIBLE=
export RHTS_OPTION_COMPAT_SERVICE=
END
%end""",
            k,
        )

        klines = k.splitlines()
        self.assertTrue("mysillypackage" in klines, k)
        # should also contain the various Beaker bits
        self.assertTrue("%pre --log=/dev/console" in klines, k)
        self.assertTrue("# Check in with Beaker Server" in klines, k)
        self.assertTrue("%post --log=/dev/console" in klines, k)
        self.assertTrue("# Add Harness Repo" in klines, k)
        self.assertTrue("$package_command -y install restraint-rhts" in klines, k)

    def test_custom_kickstart_fedora_rawhide(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr

%packages 
mysillypackage
%end
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            k.startswith(
                "nfs --server lab.test-kickstart.invalid "
                "--dir /distros/development/rawhide/x86_64/os/"
            ),
            k,
        )
        self.assertTrue(
            """
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr
"""
            in k,
            k,
        )

        self.assertIn(
            """
cat >> /etc/profile.d/task-overrides-rhts.sh <<END
export RHTS_OPTION_COMPATIBLE=
export RHTS_OPTION_COMPAT_SERVICE=
END
%end""",
            k,
        )

        klines = k.splitlines()
        self.assertTrue("mysillypackage" in klines, k)
        # should also contain the various Beaker bits
        self.assertTrue("%pre --log=/dev/console" in klines, k)
        self.assertTrue("# Check in with Beaker Server" in klines, k)
        self.assertTrue("%post --log=/dev/console" in klines, k)
        self.assertTrue("# Add Harness Repo" in klines, k)
        self.assertTrue("$package_command -y install restraint-rhts" in klines, k)

    def test_custom_kickstart_fedora(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr

%packages 
mysillypackage
%end
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            k.startswith(
                "nfs --server lab.test-kickstart.invalid --dir /distros/F-18/GOLD/Fedora/x86_64/os/"
            ),
            k,
        )
        self.assertTrue(
            """
install
lang en_AU.UTF-8
timezone --utc Australia/Brisbane
rootpw --iscrypted $1$beaker$yMeLK4p1IVkFa80RyTkpE.
selinux --enforcing
firewall --service=ssh
bootloader --location=mbr
"""
            in k,
            k,
        )

        self.assertIn(
            """
cat >> /etc/profile.d/task-overrides-rhts.sh <<END
export RHTS_OPTION_COMPATIBLE=
export RHTS_OPTION_COMPAT_SERVICE=
END
%end""",
            k,
        )

        klines = k.splitlines()
        self.assertTrue("mysillypackage" in klines, k)
        # should also contain the various Beaker bits
        self.assertTrue("%pre --log=/dev/console" in klines, k)
        self.assertTrue("# Check in with Beaker Server" in klines, k)
        self.assertTrue("%post --log=/dev/console" in klines, k)
        self.assertTrue("# Add Harness Repo" in klines, k)
        self.assertTrue("$package_command -y install restraint-rhts" in klines, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=801676
    def test_custom_kickstart_ssh_keys(self):
        self.user.sshpubkeys.append(SSHPubKey("ssh-rsa", "lolthisismykey", "description"))
        system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
%packages
mysillypackage
%end
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("ssh-rsa lolthisismykey description" in k.splitlines(), k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1077251
    def test_custom_kickstart_can_access_model_objects(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
{% if distro_tree is arch('i386', 'x86_64') %}
# arch test is true
{% endif %}
{% if distro is osversion('RedHatEnterpriseLinux7.0', 'CentOS7.0') %}
# osversion test is true
{% endif %}
{% if distro is osmajor('RedHatEnterpriseLinux7', 'CentOS7') %}
# osmajor test is true
{% endif %}
{% if distro.osversion.osmajor.name == 'RedHatEnterpriseLinux' and distro.osversion.osmajor.number|int >= 6 %}
# conditional using osmajor name and number is true
{% endif %}
{% if distro_tree.variant == 'Workstation' %}
# variant test is true
{% endif %}
# tree url is {{ distro_tree.url_in_lab(lab_controller, required=True) }}
# recipe id is {{ recipe.id }}
                        ]]></kickstart>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
install
# arch test is true
# osversion test is true
# osmajor test is true
# conditional using osmajor name and number is true
# variant test is true
# tree url is http://lab.test-kickstart.invalid/distros/RHEL-7.0-20120314.0/compose/Workstation/x86_64/os/
""",
            ks,
        )
        self.assertIn("\n# recipe id is %s\n" % recipe.id, ks)

    def test_custom_kickstart_rhel5_with_conflicts_groups(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
%packages
*
{% for group in conflicts_groups %}
-@{{ group }}
{% endfor %}
%end
                        ]]></kickstart>
                        <task name="/distribution/utils/dummy" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
install
%packages
# Task requirements will be installed by the harness
*
-@conflicts
%end
""",
            ks,
        )

    def test_custom_kickstart_rhel7_with_conflicts_groups(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
%packages
*
{% for group in conflicts_groups %}
-@{{ group }}
{% endfor %}
%end
                        ]]></kickstart>
                        <task name="/distribution/utils/dummy" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
install
%packages
# Task requirements will be installed by the harness
*
-@conflicts-workstation
%end
""",
            ks,
        )

    def test_custom_kickstart_centos7_with_conflicts_groups(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="CentOS-7" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
%packages
*
{% for group in conflicts_groups %}
-@{{ group }}
{% endfor %}
%end
                        ]]></kickstart>
                        <task name="/distribution/utils/dummy" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
install
%packages
# Task requirements will be installed by the harness
*
-@conflicts-client
-@conflicts-server
-@conflicts-workstation
%end
""",
            ks,
            ks,
        )

    def test_custom_kickstart_fedora_without_conflicts_groups(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
%packages
*
{% for group in conflicts_groups %}
-{{ group }}
{% endfor %}
%end
                        ]]></kickstart>
                        <task name="/distribution/utils/dummy" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
install
%packages
# Task requirements will be installed by the harness
*
%end
""",
            ks,
        )

    def test_no_debug_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_debug_repos">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-debug" not in k, k)
        self.assertTrue("repo --name=beaker-optional-x86_64-debug" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-debug.repo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-optional-x86_64-debug.repo" not in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_no_repo_CRB(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_repo_CRB">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" not in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_no_repo_CRB_disable_repo_CRB(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_repo_CRB disable_repo_CRB">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" not in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_disable_repo_CRB(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="disable_repo_CRB">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" not in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" in k, k)
        self.assertTrue("CRB/x86_64/os\nenabled=0\n" in k, k)
        self.assertTrue("CRB/x86_64/debug/tree\nenabled=1\n" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_disable_debug_repos(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="disable_debug_repos">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" not in k, k)
        self.assertTrue("repo --name=beaker-AppStream-debuginfo" not in k, k)
        self.assertTrue("repo --name=beaker-BaseOS-debuginfo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-AppStream-debuginfo.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-BaseOS-debuginfo.repo" in k, k)
        self.assertTrue("CRB/x86_64/os\nenabled=1\n" in k, k)
        self.assertTrue("CRB/x86_64/debug/tree\nenabled=0\n" in k, k)
        self.assertTrue("AppStream/x86_64/debug/tree\nenabled=0\n" in k, k)
        self.assertTrue("BaseOS/x86_64/debug/tree\nenabled=0\n" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_disable_repo_CRB_and_debuginfo(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="disable_repo_CRB disable_repo_CRB-debuginfo">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" not in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" in k, k)
        self.assertTrue("CRB/x86_64/os\nenabled=0\n" in k, k)
        self.assertTrue("CRB/x86_64/debug/tree\nenabled=0\n" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1664750
    def test_no_debug_repos_disable_repo_CRB(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_debug_repos disable_repo_CRB">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-8.0-20181114.n.0" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=beaker-CRB --cost" not in k, k)
        self.assertTrue("repo --name=beaker-CRB-debuginfo" not in k, k)
        self.assertTrue("repo --name=beaker-AppStream-debuginfo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB.repo" in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-CRB-debuginfo.repo" not in k, k)
        self.assertTrue("/etc/yum.repos.d/beaker-AppSteam-debuginfo.repo" not in k, k)
        self.assertTrue("CRB/x86_64/os\nenabled=0\n" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=874191
    def test_no_updates_repos_fedora(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_updates_repos">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=fedora-updates" not in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1202075
    def test_disable_repos_configured_by_fedora_release(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_updates_repos">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            r"""
sed -i -e '/\[fedora\]/,/^\[/s/enabled=1/enabled=0/' /etc/yum.repos.d/fedora.repo
"""
            in k,
            k,
        )
        self.assertTrue(
            r"""
sed -i -e '/\[updates\]/,/^\[/s/enabled=1/enabled=0/' /etc/yum.repos.d/fedora-updates.repo
"""
            in k,
            k,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=869758
    def test_repo_url_containing_yum_variable(self):
        # Anaconda can't substitute yum variables like $releasever, so to avoid
        # breakages we don't pass it any repo URLs containing $
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <repos>
                            <repo name="custom" url="http://example.com/$releasever/"/>
                        </repos>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("repo --name=custom" not in k, k)
        self.assertTrue("# skipping custom" in k, k)

    def test_beaker_url(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue('export BEAKER="%s"' % get_server_base() in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=691442
    def test_whiteboards(self):
        # This test checks that the job and recipe whiteboards are made
        # available in the test environments via the kickstart templates
        whiteboard = """This "1"\nIs '2'a"""
        recipe_xml = """
            <job>
                <whiteboard>Job: %s</whiteboard>
                <recipeSet>
                    <recipe whiteboard="Recipe: %s">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """ % (whiteboard, whiteboard.replace('"', "&quot;"))
        recipe_entry = "Recipe: " + " ".join(line for line in whiteboard.splitlines())
        recipe = self.provision_recipe(recipe_xml, self.system)
        recipe_whiteboard = recipe.whiteboard
        self.assertEqual(recipe_whiteboard, recipe_entry)

        job_entry = "Job: " + whiteboard
        job_whiteboard = recipe.recipeset.job.whiteboard
        self.assertEqual(job_whiteboard, job_entry)

        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("""export BEAKER_JOB_WHITEBOARD='Job: This "1"\nIs '"'"'2'"'"'a'""", ks)
        self.assertIn("""export BEAKER_RECIPE_WHITEBOARD='Recipe: This "1" Is '"'"'2'"'"'a'""", ks)
        self.assertIn("""setenv BEAKER_JOB_WHITEBOARD 'Job: This "1"\nIs '"'"'2'"'"'a'""", ks)
        self.assertIn("""setenv BEAKER_RECIPE_WHITEBOARD 'Recipe: This "1" Is '"'"'2'"'"'a'""", ks)

    def test_no_whiteboards(self):
        # This test checks that everything works as expected with no
        # recipe whiteboard defined and an empty job whiteboard
        recipe_xml = """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """
        recipe = self.provision_recipe(recipe_xml, self.system)
        self.assertEqual(recipe.whiteboard, None)
        self.assertEqual(recipe.recipeset.job.whiteboard, "")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("export BEAKER_JOB_WHITEBOARD=''" in ks, ks)
        self.assertTrue("export BEAKER_RECIPE_WHITEBOARD=''" in ks, ks)
        self.assertTrue("setenv BEAKER_JOB_WHITEBOARD ''" in ks, ks)
        self.assertTrue("setenv BEAKER_RECIPE_WHITEBOARD ''" in ks, ks)

    def test_no_recipe(self):
        # This test checks that everything works as expected with no
        # recipe defined at all (which can happen when systems are
        # switched to manual mode instead of automatic)
        tree = self.rhel62_server_x86_64
        installation = tree.create_installation_from_tree()
        installation.tree_url = tree.url_in_lab(lab_controller=self.system.lab_controller)
        ks = generate_kickstart(
            install_options=self.system.manual_provision_install_options(tree),
            distro_tree=tree,
            system=self.system,
            user=self.user,
            installation=installation,
        ).kickstart
        compare_expected("RedHatEnterpriseLinux6-manual-defaults", None, ks)

    def test_no_system_or_recipe(self):
        # We need one or the other in order to find the lab controller
        tree = self.rhel62_server_x86_64
        self.assertRaises(
            ValueError,
            generate_kickstart,
            self.system.manual_provision_install_options(tree),
            tree,
            None,
            None,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=834147
    def test_ftp_no_http(self):
        ftp_lc = data_setup.create_labcontroller()
        system = data_setup.create_system(arch="x86_64", lab_controller=ftp_lc)
        self.rhel62_server_x86_64.lab_controller_assocs.append(
            LabControllerDistroTree(lab_controller=ftp_lc, url="ftp://something/")
        )
        session.flush()
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            "repo --name=beaker-Server --cost=100 --baseurl=ftp://something/Server" in k, k
        )
        self.assertTrue("name=beaker-Server\nbaseurl=ftp://something/Server" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=838671
    def test_root_password(self):
        self.user.root_password = None
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        for line in recipe.installation.rendered_kickstart.kickstart.split("\n"):
            match = re.match("rootpw --iscrypted (.*)", line)
            if match:
                self.assertTrue(md5_crypt.verify("beaker", match.group(1)))
                break
        else:
            self.fail("Password missing from kickstart")

    # https://bugzilla.redhat.com/show_bug.cgi?id=743441
    def test_rootfstype(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="rootfstype=btrfs">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            """
part /boot --size 250 --recommended --asprimary
part / --size 1024 --grow --fstype btrfs
part swap --recommended

"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=865679
    def test_fstype(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="fstype=ext4">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertTrue(
            """
part /boot --size 250 --recommended --asprimary --fstype ext4
part / --size 1024 --grow --fstype ext4
part swap --recommended

"""
            in recipe.installation.rendered_kickstart.kickstart,
            recipe.installation.rendered_kickstart.kickstart,
        )

    def test_no_networks(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_networks">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-31" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertNotIn(
            """
        network --bootproto=dhcp --hostname=test01.test-kickstart.invalid
        """,
            k,
        )

    def test_rhel10_networks(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-10.0-20240423.83" />
                            <osversion major="RedHatEnterpriseLinux10" minor="0" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """
network  --hostname=test01.test-kickstart.invalid
""",
            k,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=578812
    def test_static_networks(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="static_networks=00:11:22:33:44:55,192.168.99.1/24;66:77:88:99:aa:bb,192.168.100.1/24">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """
network --bootproto=dhcp --hostname=test01.test-kickstart.invalid
network --bootproto=static --device=00:11:22:33:44:55 --ip=192.168.99.1 --netmask=255.255.255.0
network --bootproto=static --device=66:77:88:99:aa:bb --ip=192.168.100.1 --netmask=255.255.255.0
""",
            k,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=920470
    def test_dhcp_networks(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="dhcp_networks=00:11:22:33:44:55;66:77:88:99:aa:bb">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """
network --bootproto=dhcp --hostname=test01.test-kickstart.invalid
network --bootproto=dhcp --device=00:11:22:33:44:55
network --bootproto=dhcp --device=66:77:88:99:aa:bb
""",
            k,
        )

    def test_highbank(self):
        system = data_setup.create_system(
            arch="armhfp",
            status="Automated",
            lab_controller=self.lab_controller,
            kernel_type="highbank",
        )
        session.flush()
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="armhfp" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("# Install U-Boot boot.scr" in k.splitlines(), k)
        self.assertTrue("Highbank Fedora" in k, k)

    def test_mvebu(self):
        system = data_setup.create_system(
            arch="armhfp",
            status="Automated",
            lab_controller=self.lab_controller,
            kernel_type="mvebu",
        )
        session.flush()
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="armhfp" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("# Install U-Boot boot.scr" in k.splitlines(), k)
        self.assertTrue("Yosemite Fedora" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=728410
    def test_per_system_packages(self):
        system = data_setup.create_system(
            fqdn="bz728410-system-with-packages",
            arch="x86_64",
            status="Automated",
            lab_controller=self.lab_controller,
        )
        session.flush()
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("special-weird-driver-package" in k.splitlines(), k)

    def test_packages_arent_duplicated(self):
        system = data_setup.create_system(
            fqdn="testForPackageDuplication",
            arch="x86_64",
            status="Automated",
            lab_controller=self.lab_controller,
        )
        task1 = data_setup.create_task(requires=["requires1"])
        task2 = data_setup.create_task(requires=["requires1"])
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="install_task_requires">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="%s" />
                        <task name="%s" />
                    </recipe>
                </recipeSet>
            </job>
            """
            % (task1.name, task2.name),
            system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        kickstart_lines = k.splitlines()
        self.assertTrue(kickstart_lines.count("requires1") == 1)

    def test_packages_ksmeta_replaces_recipe_packages(self):
        # Users can pass a colon-separated list of packages in ksmeta and it
        # will replace all the recipe packages (from <packages/> and task
        # requirements).
        # This was never really intended behaviour (since it's not very
        # useful), it was just a side-effect of how Beaker passed recipe
        # packages to Cobbler through ksmeta. However to avoid breaking
        # compatibility we need to continue supporting it.
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="packages=@core:httpd">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            """\
%packages --ignoremissing
@core
httpd
# no snippet data for packages
%end
""",
            k,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=952635
    def test_task_requirements_with_colons_are_preserved(self):
        # Note that no package ever contains colons in its name, and a task
        # cannot use arbitrary RPM virtual requirements (like
        # perl(Archive::Tar) or similar), it has to depend on actual package
        # names because Anaconda only accepts real package names in %packages.
        # But, for completelness, we ensure colons are preserved as is in the
        # kickstart.
        task = data_setup.create_task(requires=["some::weird::package"])
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="install_task_requires">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="%s" />
                    </recipe>
                </recipeSet>
            </job>
            """
            % task.name
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("%packages --ignoremissing\nsome::weird::package\n", k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=865680
    def test_linkdelay(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="linkdelay=20">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue(
            """
for cfg in /etc/sysconfig/network-scripts/ifcfg-* ; do
    if [ "$(basename "$cfg")" != "ifcfg-lo" ] ; then
        echo "LINKDELAY=20" >>$cfg
    fi
done
"""
            in k,
            k,
        )

    def test_harness_api(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="harness=my-alternative-harness">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertTrue("beah" not in k, k)
        self.assertTrue(
            'export BEAKER_LAB_CONTROLLER_URL="http://%s:8000/"' % self.lab_controller.fqdn in k, k
        )
        self.assertTrue("export BEAKER_LAB_CONTROLLER=%s" % self.lab_controller.fqdn in k, k)
        self.assertTrue("export BEAKER_RECIPE_ID=%s" % recipe.id in k, k)
        self.assertTrue('export BEAKER_HUB_URL="%s"' % get_server_base() in k, k)
        self.assertTrue("$package_command -y install my-alternative-harness" in k, k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1328153
    def test_harness_is_installed_with_multilib_policy_best_on_ia64(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="harness=restraint-rhts">
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="ia64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        self.assertIn(
            "cp -p /etc/yum.conf{,.orig}\n"
            "echo multilib_policy=best >>/etc/yum.conf\n"
            "$package_command -y install restraint-rhts\n"
            "mv /etc/yum.conf{.orig,}\n",
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=978640
    def test_oats_api(self):
        # This is not a documented API at all, but OATS relies on
        # LAB_CONTROLLER being defined in /etc/profile.d/rh-env.sh and we don't
        # want to break that.
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            "> /etc/profile.d/rh-env.sh\nexport LAB_CONTROLLER=%s\n" % self.lab_controller.fqdn, k
        )

    def test_btrfs_volume(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="btrfs" name="mnt/testarea1" size="10" type="part"/>
                            <partition fs="btrfs" name="mnt/testarea2" size="10" type="part"/>
                        </partitions>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertIn(
            """
part /boot --recommended --asprimary
part / --size 1024 --grow
part swap --recommended
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertIn(
            """
part btrfs.mnt_testarea1 --size=10240
btrfs /mnt/testarea1 --label=mnt_testarea1 btrfs.mnt_testarea1
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertIn(
            """
part btrfs.mnt_testarea2 --size=10240
btrfs /mnt/testarea2 --label=mnt_testarea2 btrfs.mnt_testarea2
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1002261
    def test_btrfs_volume_rhel6(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="btrfs" name="mnt/testarea1" size="10" type="part"/>
                            <partition fs="btrfs" name="mnt/testarea2" size="10" type="part"/>
                        </partitions>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertIn(
            """
part /boot --size 250 --recommended --asprimary
part / --size 1024 --grow
part swap --recommended
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertIn(
            """
part /mnt/testarea1 --size=10240 --fstype btrfs
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

        self.assertIn(
            """
part /mnt/testarea2 --size=10240 --fstype btrfs
""",
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1088761
    def test_x86_efi_partition(self):
        efi_system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        efi_system.key_values_string.append(
            Key_Value_String(key=Key.by_name("NETBOOT_METHOD"), key_value="efigrub")
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            efi_system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart /boot/efi --fstype vfat --size 250 --recommended\n", ks)
        self.assertNotIn("\npart /boot ", ks)
        # also check when combined with ondisk
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="ondisk=vdb">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            efi_system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart /boot/efi --fstype vfat --size 250 --recommended --ondisk=vdb\n", ks)
        self.assertNotIn("\npart /boot ", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1510710
    def test_x86_efi_partition_with_grub2(self):
        newer_efi_system = data_setup.create_system(
            arch="x86_64", status="Automated", lab_controller=self.lab_controller
        )
        newer_efi_system.key_values_string.append(
            Key_Value_String(key=Key.by_name("NETBOOT_METHOD"), key_value="grub2")
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            newer_efi_system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart /boot/efi --fstype vfat --size 250 --recommended\n", ks)
        self.assertNotIn("\npart /boot ", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1108393
    def test_x86_biosboot(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart biosboot --size 1 --fstype biosboot\n", ks)
        # also check when combined with ondisk
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="ondisk=vdb">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart biosboot --size 1 --fstype biosboot --ondisk=vdb\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1162513
    def test_ppc_prep_boot_partition(self):
        system = data_setup.create_system(
            arch=["ppc", "ppc64", "ppc64le"], status="Automated", lab_controller=self.lab_controller
        )
        for arch in ["ppc", "ppc64", "ppc64le"]:
            recipe = self.provision_recipe(
                """
                <job>
                    <whiteboard/>
                    <recipeSet>
                        <recipe>
                            <distroRequires>
                                <distro_name op="=" value="Fedora-21" />
                                <distro_arch op="=" value="%s" />
                            </distroRequires>
                            <hostRequires/>
                            <partitions>
                                <partition fs="ext4" name="mnt" size="10" />
                            </partitions>
                            <task name="/distribution/check-install" />
                        </recipe>
                    </recipeSet>
                </job>
                """
                % arch,
                system,
            )
            ks = recipe.installation.rendered_kickstart.kickstart
            self.assertIn(
                """
part None --fstype 'PPC PReP Boot' --size 8
part /boot --recommended --asprimary
""",
                ks,
            )
            self.assertIn("\npart /mnt --size=10240 --fstype ext4\n", ks)
            # also check when combined with ondisk and fstype
            recipe = self.provision_recipe(
                """
                <job>
                    <whiteboard/>
                    <recipeSet>
                        <recipe ks_meta="ondisk=vdb fstype=ext4">
                            <distroRequires>
                                <distro_name op="=" value="Fedora-21" />
                                <distro_arch op="=" value="%s" />
                            </distroRequires>
                            <hostRequires/>
                            <partitions/>
                            <task name="/distribution/check-install" />
                        </recipe>
                    </recipeSet>
                </job>
                """
                % arch,
                system,
            )
            ks = recipe.installation.rendered_kickstart.kickstart
            self.assertIn(
                """
part None --fstype 'PPC PReP Boot' --size 8 --ondisk=vdb
part /boot --recommended --asprimary --fstype ext4 --ondisk=vdb
""",
                ks,
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1219965
    def test_aarch64_efi_partition(self):
        efi_system = data_setup.create_system(
            arch="aarch64", status="Automated", lab_controller=self.lab_controller
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-21" />
                            <distro_arch op="=" value="aarch64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            efi_system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart /boot/efi --fstype vfat --recommended\n", ks)
        self.assertNotIn("\npart /boot ", ks)
        # also check when combined with ondisk
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="ondisk=vdb">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-21" />
                            <distro_arch op="=" value="aarch64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            efi_system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart /boot/efi --fstype vfat --recommended --ondisk=vdb\n", ks)
        self.assertNotIn("\npart /boot ", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1230997
    def test_reqpart(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <partitions>
                            <partition name="lol" fs="xfs" size="100"/>
                        </partitions>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.2-20151030.0" />
                            <distro_arch op="=" value="ppc64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertIn("\nreqpart --add-boot\n", recipe.installation.rendered_kickstart.kickstart)
        self.assertIn(
            "\npart / --size 1024 --grow\n", recipe.installation.rendered_kickstart.kickstart
        )
        self.assertIn(
            "\npart swap --recommended\n", recipe.installation.rendered_kickstart.kickstart
        )
        self.assertIn(
            "\npart /lol --size=102400 --fstype xfs\n",
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1262098
    def test_boot_partition_size(self):
        # On RHEL7 and later we just use --recommended, for earlier RHELs that
        # doesn't work so we have to supply a size.
        # We use fstype= here to trigger custom partitioning.
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="fstype=ext4">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-21" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertIn(
            "\npart /boot --recommended --asprimary --fstype ext4\n",
            recipe.installation.rendered_kickstart.kickstart,
        )
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="fstype=xfs">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertIn(
            "\npart /boot --recommended --asprimary --fstype xfs\n",
            recipe.installation.rendered_kickstart.kickstart,
        )
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="fstype=ext4">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertIn(
            "\npart /boot --size 250 --recommended --asprimary --fstype ext4\n",
            recipe.installation.rendered_kickstart.kickstart,
        )
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="fstype=ext3">
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertIn(
            "\npart /boot --size 250 --recommended --asprimary --fstype ext3\n",
            recipe.installation.rendered_kickstart.kickstart,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=854229
    def test_swapsize(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="swapsize=2048">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("\npart swap --size 2048\n", ks)

    def test_anamon(self):
        # Test that we can override the anamon URL
        recipe_xml = """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="anamon=http://example.com/myanamon">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """
        recipe = self.provision_recipe(recipe_xml, self.system)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("http://example.com/myanamon", ks)
        self.assertNotIn("http://lab.test-kickstart.invalid/beaker/anamon", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1029681
    def test_boot_order_manipulation_skipped_for_guest_recipes(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe guestargs="--ram=1024 vcpus=1">
                            <distroRequires>
                                <distro_name op="=" value="RHEL5-Server-U8" />
                                <distro_arch op="=" value="ia64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="ia64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        self.assertNotIn("efibootmgr", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1063090
    def test_forcing_beah_version(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="harness=beah beah_rpm=beah-0.6.48">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("$package_command -y install beah-0.6.48 ", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1065811
    def test_disable_ipv6_beah(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="beah_no_ipv6 harness=beah">
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="ia64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertEqual(ks.count("IPV6_DISABLED=True\n"), 2)

    def test_firstboot_opt(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="firstboot=--enabled">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition fs="ext4" name="mnt" size="10" />
                        </partitions>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
        """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("firstboot --enabled", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1099231
    def test_remote_post(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="remote_post=http://path/to/myscript">
                        <distroRequires>
                            <distro_name op="=" value="RHEL5-Server-U8" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            "fetch remote_script http://path/to/myscript "
            "&& chmod +x remote_script && ./remote_script",
            ks,
        )

        # Manual provision
        self.system.provisions[self.system.arch[0]] = Provision(
            arch=self.system.arch[0], ks_meta="remote_post=http://path/to/myscript"
        )
        tree = self.rhel62_server_x86_64
        install_options = self.system.manual_provision_install_options(tree)
        ks = generate_kickstart(
            install_options=install_options,
            distro_tree=tree,
            system=self.system,
            user=self.user,
            installation=recipe.installation,
        ).kickstart
        self.assertIn(
            "fetch remote_script http://path/to/myscript "
            "&& chmod +x remote_script && ./remote_script",
            ks.splitlines(),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1123700
    def test_systemd(self):
        distro_tree = data_setup.create_distro_tree(
            osmajor="CustomRHEL7",
            variant="Server",
            arch="x86_64",
            lab_controllers=[self.lab_controller],
        )
        osmajor = distro_tree.distro.osversion.osmajor
        osmajor.install_options_by_arch[None] = OSMajorInstallOptions(ks_meta="systemd=True")
        session.flush()
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_family op="=" value="CustomRHEL7" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("export RHTS_OPTION_COMPATIBLE=\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1138533
    def test_guest_kickstarts_use_osmajor_default_install_options(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe>
                            <distroRequires>
                                <distro_name op="=" value="Fedora-18"/>
                                <distro_arch op="=" value="x86_64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        self.assertIn("export RHTS_OPTION_COMPATIBLE=\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1138533
    def test_dynamic_virt_kickstarts_use_osmajor_default_install_options(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""",
            virt=True,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("export RHTS_OPTION_COMPATIBLE=\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1139951
    def test_guest_kickstarts_use_osmajor_custom_install_options(self):
        osmajor = OSMajor.by_name("Fedora18")
        osmajor.install_options_by_arch[None] = OSMajorInstallOptions(ks_meta="!has_systemd")
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe>
                            <distroRequires>
                                <distro_name op="=" value="Fedora-18"/>
                                <distro_arch op="=" value="x86_64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        self.assertNotIn("export RHTS_OPTION_COMPATIBLE=\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1139951
    def test_dynamic_virt_kickstarts_use_osmajor_custom_install_options(self):
        osmajor = OSMajor.by_name("Fedora18")
        osmajor.install_options_by_arch[None] = OSMajorInstallOptions(ks_meta="!has_systemd")
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""",
            virt=True,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertNotIn("export RHTS_OPTION_COMPATIBLE=\n", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1131388
    def test_contained_harness(self):
        # default
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_default_harness_repo harness=restraint-rhts contained_harness selinux=--disabled">
                        <repos> <repo name="restraint" url="http://my/repo/"/> </repos>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        compare_expected(
            "Fedora18-harness-contained",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

        # Specify a custom image URL, harness entrypoint
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_default_harness_repo harness=restraint-rhts contained_harness contained_harness_entrypoint=/usr/bin/mybinary harness_docker_base_image=docker-registry.mysys.com/fedora:latest selinux=--disabled">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        compare_expected(
            "Fedora18-harness-contained-custom",
            recipe.id,
            recipe.installation.rendered_kickstart.kickstart,
        )

        # Fedora rawhide host docker package name
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_default_harness_repo harness=restraint-rhts contained_harness selinux=--disabled">
                        <repos> <repo name="restraint" url="http://my/repo/"/> </repos>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        self.assertNotIn("\ndocker-io\n", recipe.installation.rendered_kickstart.kickstart)
        self.assertIn("\ndocker\n", recipe.installation.rendered_kickstart.kickstart)

    def test_disable_readahead_collection(self):
        # RHEL6, readahead collection disabled by default
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn('READAHEAD_COLLECT="no"', ks)

        # RHEL7, readahead collection disabled by default
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("disable systemd-readahead-collect", ks)

        # no_disable_readahead
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_disable_readahead">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertNotIn("disable systemd-readahead-collect", ks)
        self.assertNotIn('READAHEAD_COLLECT="no"', ks)

    def test_provision_rhvh(self):
        recipe = self.provision_recipe(
            """
        <job>
            <whiteboard/>
            <recipeSet>
                <recipe ks_meta="liveimg=Packages/redhat-virtualization-host-image-update.noarch.rpm">
                   <distroRequires>
                       <distro_name op="=" value="RHVH 4.0" />
                       <distro_variant op="=" value="RHVH" />
                       <distro_arch op="=" value="x86_64" />
                   </distroRequires>
                   <hostRequires/>
                  <task name="/distribution/check-install" />
                </recipe>
            </recipeSet>
        </job>
        """,
            self.system,
        )
        compare_expected(
            "RHVH-defaults", recipe.id, recipe.installation.rendered_kickstart.kickstart
        )

    def test_provision_rpmostree(self):
        recipe = self.provision_recipe(
            """
        <job>
            <whiteboard/>
            <recipeSet>
                <recipe ks_meta="no_default_harness_repo ostree_repo_url=http://foo/bar/repo ostree_ref=my/remote/ref harness_docker_base_image=registry.hub.docker.com/fedora:20 selinux=--disabled">
                   <repos> <repo name="restraint" url="http://my/repo/"/> </repos>2728
                   <distroRequires>
                       <distro_name op="=" value="Atomic-Host" />
                       <distro_arch op="=" value="x86_64" />
                   </distroRequires>
                   <hostRequires/>
                  <task name="/distribution/check-install" />
                </recipe>
            </recipeSet>
        </job>
        """,
            self.system,
        )
        compare_expected(
            "AtomicHost-defaults", recipe.id, recipe.installation.rendered_kickstart.kickstart
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1198881
    def test_no_autopart(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_autopart">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-6.2" />
                            <distro_variant op="=" value="Server" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <ks_appends>
                            <ks_append>
part raid.01 --size=20480 --ondisk=sda
part raid.02 --size=20480 --ondisk=sdb
part raid.03 --size=20480 --ondisk=sdc
volgroup bootvg --pesize=32768 pv.01
                            </ks_append>
                        </ks_appends>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )

        self.assertNotIn("autopart", recipe.installation.rendered_kickstart.kickstart)
        part_lines = [
            r"""part raid.01 --size=20480 --ondisk=sda""",
            r"""part raid.02 --size=20480 --ondisk=sdb""",
            r"""part raid.03 --size=20480 --ondisk=sdc""",
            r"""volgroup bootvg --pesize=32768 pv.01""",
        ]
        for line in part_lines:
            self.assertTrue(
                line in recipe.installation.rendered_kickstart.kickstart.splitlines(),
                recipe.installation.rendered_kickstart.kickstart,
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1255210
    def test_systemctl_service_suffix(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="harness=beah">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-18" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """)
        k = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("systemctl enable beah-srv.service", k)
        self.assertIn("systemctl enable beah-beaker-backend.service", k)
        self.assertIn("systemctl enable beah-fwd-backend.service", k)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1387256
    def test_pkgoptions(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="pkgoptions='--excludedocs --resolvedeps --instLangs=en_US'">
                        <distroRequires>
                            <distro_name op="=" value="Fedora-rawhide" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("%packages --excludedocs --resolvedeps --instLangs=en_US", ks)

    def test_no_default_harness_repo(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="no_default_harness_repo">
                        <distroRequires>
                            <distro_name op="=" value="Atomic-Host" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                        <task name="/distribution/reservesys" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn(
            "The default Beaker harness repository is not included, because you set 'no_default_harness_repo' via ks_meta",
            ks,
        )
        self.assertNotIn("[beaker-harness]", ks)

    def test_rhel7_disable_onerror(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="disable_onerror">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertNotIn("%onerror", ks)

    def test_kickstart_overflow(self):
        with self.assertRaises(ValueError):
            self.provision_recipe(
                """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe ks_meta="">
                        <ks_appends>
                            {0}
                        </ks_appends>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """.format("<ks_append>{0}</ks_append>".format("A" * 64000) * 300)
            )

    def test_multiple_harness_ks_meta(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard>Define harness ks_meta twice</whiteboard>
                <recipeSet>
                    <recipe ks_meta="harness='great-restraint' harness='dead-beah'">
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """,
            self.system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        ks_lines = ks.splitlines()
        self.assertTrue("$package_command -y install great-restraint dead-beah" in ks_lines, ks)

    def test_user_defined_kickstart(self):
        payload = ["install", "This-is-going-to-be-really-invalid"]
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard>User Defined Kickstart</whiteboard>
                <recipeSet>
                    <recipe ks_meta='no_ks_template'>
                        <kickstart>%s</kickstart>
                        <distroRequires>
                            <distro_name op="=" value="RHEL-7.0-20120314.0" />
                            <distro_variant op="=" value="Workstation" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """
            % "\n".join(payload),
            self.system,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        ks_lines = ks.splitlines()
        for actual, expected in itertools.zip_longest(payload, ks_lines):
            self.assertTrue(actual == expected, ks)
