# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import os
import shutil
import sys
import tempfile
from importlib.resources import files

from bkr.inttest import Process
from bkr.inttest.labcontroller import LabControllerTestCase
from bkr.labcontroller.pxemenu import write_menus
from bkr.server.model import session
from bkr.server.tests import data_setup


class PxemenuTest(LabControllerTestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        # Need to populate a directory with fake images, and serve it over
        # HTTP, so that beaker-pxemenu can download the images when it builds
        # the menus.
        cls.distro_dir = tempfile.mkdtemp()
        os.mkdir(os.path.join(cls.distro_dir, "pxeboot"))
        open(os.path.join(cls.distro_dir, "pxeboot/vmlinuz"), "w").write("lol")
        open(os.path.join(cls.distro_dir, "pxeboot/initrd"), "w").write("lol")
        cls.distro_server = Process(
            "http_server.py",
            args=[
                sys.executable,
                str(files("bkr.inttest").joinpath("http_server.py")),
                "--base",
                cls.distro_dir,
            ],
            listen_port=19998,
        )
        cls.distro_server.start()
        cls.tftp_dir = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.distro_dir, ignore_errors=True)
        shutil.rmtree(cls.tftp_dir, ignore_errors=True)
        cls.distro_server.stop()

    def test_distro_tree_with_bad_url_throws_relevant_error(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_bad_url"
            distro_tree = data_setup.create_distro_tree(
                osmajor="SuperBadWindows10",
                osminor="1",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["barf://localhost:19998/error/404"],
            )
        with self.assertRaises(ValueError) as exc:
            write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        self.assertIn("Unrecognised URL scheme found in distro tree URL(s)", str(exc.exception))

    def test_skip_distro_tree_for_which_image_cannot_be_fetched(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_image_not_found"
            distro_tree = data_setup.create_distro_tree(
                osmajor="SuperBadWindows10",
                osminor="1",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/error/404"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "pxelinux.cfg", "beaker_menu")).read()
        self.assertNotIn("menu title SuperBadWindows10", menu)
        menu = open(os.path.join(self.tftp_dir, "ipxe", "beaker_menu")).read()
        self.assertNotIn("menu SuperBadWindows10", menu)

    def test_pxelinux_menu(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_pxelinux_menu"
            distro_tree = data_setup.create_distro_tree(
                osmajor="PinkUshankaLinux8",
                osminor="1",
                distro_name="PinkUshankaLinux8.1-20140620.0",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "pxelinux.cfg", "beaker_menu")).read()
        self.assertEqual(
            menu,
            f"""\
default menu
prompt 0
timeout 6000
ontimeout local
menu title Beaker
label local
    menu label (local)
    menu default
    localboot 0

menu begin
menu title PinkUshankaLinux8

menu begin
menu title PinkUshankaLinux8.1

label PinkUshankaLinux8.1-20140620.0-Server-x86_64
    menu title PinkUshankaLinux8.1-20140620.0 Server x86_64
    kernel /distrotrees/{distro_tree.id}/kernel
    append initrd=/distrotrees/{distro_tree.id}/initrd method=http://localhost:19998/ repo=http://localhost:19998/ 

menu end

menu end
""",
        )

    def test_ipxe_menu(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_ipxe_menu"
            distro_tree = data_setup.create_distro_tree(
                osmajor="PinkUshankaLinux8",
                osminor="1",
                distro_name="PinkUshankaLinux8.1-20140620.42",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "ipxe", "beaker_menu")).read()
        self.assertEqual(
            menu,
            """\
#!ipxe

chain /ipxe/${ip:hexraw} ||

:main_menu
menu Beaker
item local (local)
item PinkUshankaLinux8 PinkUshankaLinux8 ->
choose --default local --timeout 600000 target && goto ${target} || goto local

:local
echo Booting local disk...
iseq ${builtin/platform} pcbios && sanboot --no-describe --drive 0x80 ||
# exit 1 generates an error message but req'd for some systems to fall through
exit 1 || goto main_menu

:PinkUshankaLinux8
menu PinkUshankaLinux8
item PinkUshankaLinux8.1 PinkUshankaLinux8.1 ->
item main_menu back <-
choose target && goto ${target} || goto main_menu

:PinkUshankaLinux8.1
menu PinkUshankaLinux8.1
item PinkUshankaLinux8.1-20140620.42-Server-x86_64 PinkUshankaLinux8.1-20140620.42 Server x86_64
item PinkUshankaLinux8 back <-
choose target && goto ${target} || goto PinkUshankaLinux8

:PinkUshankaLinux8.1-20140620.42-Server-x86_64
set options kernel initrd=initrd method=http://localhost:19998/ repo=http://localhost:19998/ 
echo Kernel command line: ${options}
prompt --timeout 5000 Press any key for additional options... && set opts 1 || clear opts
isset ${opts} && echo -n Additional options: ${} ||
isset ${opts} && read useropts ||
kernel /distrotrees/%s/kernel || goto PinkUshankaLinux8.1
initrd /distrotrees/%s/initrd || goto PinkUshankaLinux8.1
imgargs ${options} ${useropts}
boot || goto PinkUshankaLinux8.1

"""
            % (distro_tree.id, distro_tree.id),
        )

    def test_efigrub_menu(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_efigrub_menu"
            distro_tree = data_setup.create_distro_tree(
                osmajor="PinkUshankaLinux8",
                osminor="1",
                distro_name="PinkUshankaLinux8.1-20140620.1",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
            # https://bugzilla.redhat.com/show_bug.cgi?id=1420471
            # i386 and RHEL3-5 should be filtered out
            ignored_combos = [
                ("PinkUshankaLinux8", "1", "i386"),
                ("RedHatEnterpriseLinux3", "9", "x86_64"),
                ("RedHatEnterpriseLinux4", "9", "x86_64"),
                ("RedHatEnterpriseLinuxServer5", "10", "x86_64"),
            ]
            for osmajor, osminor, arch in ignored_combos:
                data_setup.create_distro_tree(
                    osmajor=osmajor,
                    osminor=osminor,
                    arch=arch,
                    distro_tags=[tag],
                    lab_controllers=[lc],
                    urls=["http://localhost:19998/"],
                )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "grub", "efidefault")).read()
        self.assertEqual(
            menu,
            f"""\

title PinkUshankaLinux8.1-20140620.1 Server x86_64
    root (nd)
    kernel /distrotrees/{distro_tree.id}/kernel method=http://localhost:19998/ repo=http://localhost:19998/
    initrd /distrotrees/{distro_tree.id}/initrd
""",
        )

    def test_aarch64_menu(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_aarch64_menu"
            distro_tree = data_setup.create_distro_tree(
                osmajor="PinkUshankaLinux8",
                osminor="1",
                distro_name="PinkUshankaLinux8.1-20140620.2",
                distro_tags=[tag],
                arch="aarch64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "aarch64", "beaker_menu.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "PinkUshankaLinux8" {

submenu "PinkUshankaLinux8.1" {

menuentry "PinkUshankaLinux8.1-20140620.2 Server aarch64" {
    linux /distrotrees/%s/kernel method=http://localhost:19998/ repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1087090
    def test_grub2_menu_for_efi(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_grub2_menu_for_efi"
            distro_tree = data_setup.create_distro_tree(
                osmajor="PinkUshankaLinux8",
                osminor="1",
                distro_name="PinkUshankaLinux8.1-20140620.3",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "boot", "grub2", "beaker_menu_x86.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "PinkUshankaLinux8" {

submenu "PinkUshankaLinux8.1" {

menuentry "PinkUshankaLinux8.1-20140620.3 Server x86_64" {
    linux /distrotrees/%s/kernel method=http://localhost:19998/ repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )

    # Below test changes for latest distros

    def test_x86_menus_for_latest_distros(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_grub2_menu_for_efi_and_latest_distros"
            distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux9",
                osminor="0",
                distro_name="RHEL-9.0.0-20211201.1",
                distro_tags=[tag],
                arch="x86_64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        # Menu 1 of 3
        menu = open(os.path.join(self.tftp_dir, "boot", "grub2", "beaker_menu_x86.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "RedHatEnterpriseLinux9" {

submenu "RedHatEnterpriseLinux9.0" {

menuentry "RHEL-9.0.0-20211201.1 Server x86_64" {
    linux /distrotrees/%s/kernel  inst.repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )

        # Menu 2 of 3
        menu = open(os.path.join(self.tftp_dir, "ipxe", "beaker_menu")).read()
        self.assertEqual(
            menu,
            """\
#!ipxe

chain /ipxe/${ip:hexraw} ||

:main_menu
menu Beaker
item local (local)
item RedHatEnterpriseLinux9 RedHatEnterpriseLinux9 ->
choose --default local --timeout 600000 target && goto ${target} || goto local

:local
echo Booting local disk...
iseq ${builtin/platform} pcbios && sanboot --no-describe --drive 0x80 ||
# exit 1 generates an error message but req'd for some systems to fall through
exit 1 || goto main_menu

:RedHatEnterpriseLinux9
menu RedHatEnterpriseLinux9
item RedHatEnterpriseLinux9.0 RedHatEnterpriseLinux9.0 ->
item main_menu back <-
choose target && goto ${target} || goto main_menu

:RedHatEnterpriseLinux9.0
menu RedHatEnterpriseLinux9.0
item RHEL-9.0.0-20211201.1-Server-x86_64 RHEL-9.0.0-20211201.1 Server x86_64
item RedHatEnterpriseLinux9 back <-
choose target && goto ${target} || goto RedHatEnterpriseLinux9

:RHEL-9.0.0-20211201.1-Server-x86_64
set options kernel initrd=initrd  inst.repo=http://localhost:19998/ 
echo Kernel command line: ${options}
prompt --timeout 5000 Press any key for additional options... && set opts 1 || clear opts
isset ${opts} && echo -n Additional options: ${} ||
isset ${opts} && read useropts ||
kernel /distrotrees/%s/kernel || goto RedHatEnterpriseLinux9.0
initrd /distrotrees/%s/initrd || goto RedHatEnterpriseLinux9.0
imgargs ${options} ${useropts}
boot || goto RedHatEnterpriseLinux9.0

"""
            % (distro_tree.id, distro_tree.id),
        )  # noqa: W291

        # Menu 3 of 3
        menu = open(os.path.join(self.tftp_dir, "pxelinux.cfg", "beaker_menu")).read()
        self.assertEqual(
            menu,
            f"""\
default menu
prompt 0
timeout 6000
ontimeout local
menu title Beaker
label local
    menu label (local)
    menu default
    localboot 0

menu begin
menu title RedHatEnterpriseLinux9

menu begin
menu title RedHatEnterpriseLinux9.0

label RHEL-9.0.0-20211201.1-Server-x86_64
    menu title RHEL-9.0.0-20211201.1 Server x86_64
    kernel /distrotrees/{distro_tree.id}/kernel
    append initrd=/distrotrees/{distro_tree.id}/initrd  inst.repo=http://localhost:19998/ 

menu end

menu end
""",
        )  # noqa: W291

    def test_aarch64_menu_and_latest_distros(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_aarch64_menu_and_latest_distros"
            distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux9",
                osminor="0",
                distro_name="RHEL-9.0.0-20211201.1-Server-aarch64",
                distro_tags=[tag],
                arch="aarch64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "aarch64", "beaker_menu.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "RedHatEnterpriseLinux9" {

submenu "RedHatEnterpriseLinux9.0" {

menuentry "RHEL-9.0.0-20211201.1-Server-aarch64 Server aarch64" {
    linux /distrotrees/%s/kernel  inst.repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )

    def test_ppc64le_menu_and_latest_distros(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_ppc64le_menu_and_latest_distros"
            distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux9",
                osminor="0",
                distro_name="RHEL-9.0.0-20211201.1-Server-ppc64le",
                distro_tags=[tag],
                arch="ppc64le",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "boot", "grub2", "beaker_menu_ppc64le.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "RedHatEnterpriseLinux9" {

submenu "RedHatEnterpriseLinux9.0" {

menuentry "RHEL-9.0.0-20211201.1-Server-ppc64le Server ppc64le" {
    linux /distrotrees/%s/kernel  inst.repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )

    def test_ppc64_menu_and_latest_distros(self):
        with session.begin():
            lc = self.get_lc()
            tag = "test_ppc64_menu_and_latest_distros"
            distro_tree = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux9",
                osminor="0",
                distro_name="RHEL-9.0.0-20211201.1-Server-ppc64",
                distro_tags=[tag],
                arch="ppc64",
                lab_controllers=[lc],
                urls=["http://localhost:19998/"],
            )
        write_menus(self.tftp_dir, tags=[tag], xml_filter=None)
        menu = open(os.path.join(self.tftp_dir, "boot", "grub2", "beaker_menu_ppc64.cfg")).read()
        self.assertEqual(
            menu,
            """\
set default="Exit PXE"
set timeout=60
menuentry "Exit PXE" {
    exit
}

submenu "RedHatEnterpriseLinux9" {

submenu "RedHatEnterpriseLinux9.0" {

menuentry "RHEL-9.0.0-20211201.1-Server-ppc64 Server ppc64" {
    linux /distrotrees/%s/kernel  inst.repo=http://localhost:19998/
    initrd /distrotrees/%s/initrd
}

}

}
"""
            % (distro_tree.id, distro_tree.id),
        )
