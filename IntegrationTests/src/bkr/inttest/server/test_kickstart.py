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
from bkr.inttest import Process, data_setup
from bkr.inttest.kickstart_helpers import (
    compare_expected,
    create_lab_controller,
    create_rhel62,
    create_rhel62_server_x86_64,
    create_user,
    create_x86_64_automated,
    jinja_choice_loader,
)
from bkr.server.kickstart import template_env
from bkr.server.model import (
    Arch,
    DistroTreeRepo,
    Key_Value_String,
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
            Key_Value_String(key=data_setup.get_key_type("NETBOOT_METHOD"), key_value="efigrub")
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
            Key_Value_String(key=data_setup.get_key_type("NETBOOT_METHOD"), key_value="grub2")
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
