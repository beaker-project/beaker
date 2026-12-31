# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import errno
import os
import os.path
import re
import shutil
import sys
import urllib.parse
import urllib.request
import xmlrpc.client
from optparse import OptionParser
from typing import cast

from jinja2 import Environment, PackageLoader

from bkr.common.helpers import (
    atomic_symlink,
    atomically_replaced_file,
)
from bkr.labcontroller.config import get_conf
from bkr.labcontroller.distro_tree import DistroTree


def _get_url(available):
    for lc, url in available:
        # We prefer http
        if url.startswith("http:") or url.startswith("https:"):
            return url
    for lc, url in available:
        if url.startswith("ftp:"):
            return url
    raise ValueError(
        "Unrecognised URL scheme found in distro tree URL(s) %s" % [url for lc, url in available]
    )


def _is_newer_distro(osmajor):
    if osmajor.lower() in ("fedoraeln", "fedorarawhide"):
        return True

    result = re.search(r"([a-zA-Z]+)(\d+)", osmajor)
    if result is None:
        return False
    distro = result.groups()[0]
    version = int(result.groups()[1])
    rhel_like = (
        "RedHatEnterpriseLinux",
        "CentOS",
        "CentOSStream",
        "OracleLinux",
        "RockyLinux",
        "AlmaLinux",
    )
    if distro in rhel_like and version > 8:
        return True
    if distro == "Fedora" and version > 33:
        return True
    return False


def _get_repo_prefix(osmajor):
    """
    Newer distros require prefix of 'inst.' to repo kernel variable
    which ultimately results in inst.repo.
    """
    if _is_newer_distro(osmajor):
        return "inst."
    return ""


def _get_method(osmajor, available):
    """
    Older distros use 'method' kernel variable which has been deprecated by
    inst.repo in newer distros.
    """
    if _is_newer_distro(osmajor):
        return ""
    url = _get_url(available)
    return "method=" + url


def _group_distro_trees(distro_trees):
    grouped = {}
    for dt in distro_trees:
        grouped.setdefault(dt["distro_osmajor"], {}).setdefault(dt["distro_osversion"], []).append(
            dt
        )
    return grouped


def _get_images(tftp_root, distro_tree_id, url, images):
    dest_dir = os.path.join(tftp_root, "distrotrees", str(distro_tree_id))
    os.makedirs(dest_dir, mode=0o755, exist_ok=True)
    for image_type, path in images:
        if image_type in ("kernel", "initrd"):
            dest_path = os.path.join(dest_dir, image_type)
            if os.path.isfile(dest_path):
                print("Skipping existing %s for distro tree %s" % (image_type, distro_tree_id))
            else:
                image_url = urllib.parse.urljoin(url, path)
                print("Fetching %s %s for distro tree %s" % (image_type, image_url, distro_tree_id))
                with atomically_replaced_file(dest_path, binary=True) as dest:
                    shutil.copyfileobj(urllib.request.urlopen(image_url), dest)


def _get_all_images(tftp_root, distro_trees):
    """
    Fetch all images for the given distro trees and return a new list of distro
    trees for which image can be fetched.
    """
    trees = []
    for distro_tree in distro_trees:
        url = _get_url(distro_tree["available"])
        try:
            _get_images(tftp_root, distro_tree["distro_tree_id"], url, distro_tree["images"])
            trees.append(distro_tree)
        except OSError as e:
            sys.stderr.write(
                "Error fetching images for distro tree %s: %s\n"
                % (distro_tree["distro_tree_id"], e)
            )
    return trees


# configure Jinja2 to load menu templates
template_env = Environment(
    loader=PackageLoader("bkr.labcontroller", "pxemenu-templates"), trim_blocks=True
)
template_env.filters["get_url"] = _get_url
template_env.filters["get_repo_prefix"] = _get_repo_prefix
template_env.filters["get_method"] = _get_method


def write_menu(menu, template_name, distro_trees):
    osmajors = _group_distro_trees(distro_trees)
    with menu as menu:
        template = template_env.get_template(template_name)
        menu.write(template.render({"osmajors": osmajors}))


def write_menus(tftp_root, tags, xml_filter):
    conf = get_conf()

    # The order of steps for cleaning images is important,
    # to avoid races and to avoid deleting stuff we shouldn't:
    # first read the directory,
    # then fetch the list of trees,
    # and then remove any which aren't in the list.
    try:
        existing_tree_ids = os.listdir(os.path.join(tftp_root, "distrotrees"))
    except OSError as e:
        if e.errno != errno.ENOENT:
            raise
        existing_tree_ids = []

    proxy = xmlrpc.client.ServerProxy("http://localhost:8000", allow_none=True)
    arch_list = ["x86_64", "i386", "aarch64", "ppc64", "ppc64le"]

    # build a dictionary of distros trees for each arch and
    # a full unique set of the current tree IDs for all archs
    arch_distrotrees: dict[str, list[DistroTree]] = {}
    current_tree_ids = set()
    for arch in arch_list:
        arch_distrotrees[arch] = cast(
            "list[DistroTree]",
            proxy.get_distro_trees({"arch": [arch], "tags": tags, "xml": xml_filter}),
        )
        for dt in arch_distrotrees[arch]:
            current_tree_ids.add(str(dt["distro_tree_id"]))

    # determine which of existing tree ids are no longer valid
    obsolete_tree_ids = set(existing_tree_ids).difference(current_tree_ids)
    print("Removing images for %s obsolete distro trees" % len(obsolete_tree_ids))
    for obs in obsolete_tree_ids:
        shutil.rmtree(os.path.join(tftp_root, "distrotrees", obs), ignore_errors=True)

    # Fetch images for all the distro trees first.
    print("Fetching images for all the distro trees")
    for arch in arch_list:
        arch_distrotrees[arch] = _get_all_images(tftp_root, arch_distrotrees[arch])

    x86_distrotrees = arch_distrotrees["x86_64"] + arch_distrotrees["i386"]
    print("Generating PXELINUX menus for %s distro trees" % len(x86_distrotrees))
    os.makedirs(os.path.join(tftp_root, "pxelinux.cfg"), mode=0o755, exist_ok=True)
    pxe_menu = atomically_replaced_file(os.path.join(tftp_root, "pxelinux.cfg", "beaker_menu"))
    write_menu(pxe_menu, "pxelinux-menu", x86_distrotrees)

    ipxe_distrotrees = (
        arch_distrotrees["x86_64"] + arch_distrotrees["aarch64"] + arch_distrotrees["i386"]
    )
    print("Generating iPXE menus for %s distro trees" % len(ipxe_distrotrees))
    os.makedirs(os.path.join(tftp_root, "ipxe"), mode=0o755, exist_ok=True)
    pxe_menu = atomically_replaced_file(os.path.join(tftp_root, "ipxe", "beaker_menu"))
    write_menu(pxe_menu, "ipxe-menu", ipxe_distrotrees)

    x86_efi_distrotrees = arch_distrotrees["x86_64"]
    # Regardless of any filtering options selected by the admin, we always
    # filter out certain distros which are known not to have EFI support. This
    # is a space saving measure for the EFI GRUB menu, which can't be nested so
    # we try to keep it as small possible.
    x86_efi_distrotrees = [
        distro
        for distro in x86_efi_distrotrees
        if not re.match(conf["EFI_EXCLUDED_OSMAJORS_REGEX"], distro["distro_osmajor"])
    ]

    print("Generating EFI GRUB menus for %s distro trees" % len(x86_efi_distrotrees))
    os.makedirs(os.path.join(tftp_root, "grub"), mode=0o755, exist_ok=True)
    atomic_symlink("../distrotrees", os.path.join(tftp_root, "grub", "distrotrees"))
    efi_grub_menu = atomically_replaced_file(os.path.join(tftp_root, "grub", "efidefault"))
    write_menu(efi_grub_menu, "efi-grub-menu", x86_efi_distrotrees)

    print("Generating GRUB2 menus for x86 EFI for %s distro trees" % len(x86_efi_distrotrees))
    os.makedirs(os.path.join(tftp_root, "boot", "grub2"), mode=0o755, exist_ok=True)
    x86_grub2_menu = atomically_replaced_file(
        os.path.join(tftp_root, "boot", "grub2", "beaker_menu_x86.cfg")
    )
    write_menu(x86_grub2_menu, "grub2-menu", x86_efi_distrotrees)

    ppc64_distrotrees = arch_distrotrees["ppc64"]
    if ppc64_distrotrees:
        print("Generating GRUB2 menus for PPC64 EFI for %s distro trees" % len(ppc64_distrotrees))
        os.makedirs(os.path.join(tftp_root, "boot", "grub2"), mode=0o755, exist_ok=True)
        ppc64_grub2_menu = atomically_replaced_file(
            os.path.join(tftp_root, "boot", "grub2", "beaker_menu_ppc64.cfg")
        )
        write_menu(ppc64_grub2_menu, "grub2-menu", ppc64_distrotrees)

    ppc64le_distrotrees = arch_distrotrees["ppc64le"]
    if ppc64le_distrotrees:
        print("Generating GRUB2 menus for PPC64LE EFI for %s distro trees" % len(ppc64_distrotrees))
        os.makedirs(os.path.join(tftp_root, "boot", "grub2"), mode=0o755, exist_ok=True)
        ppc64le_grub2_menu = atomically_replaced_file(
            os.path.join(tftp_root, "boot", "grub2", "beaker_menu_ppc64le.cfg")
        )
        write_menu(ppc64le_grub2_menu, "grub2-menu", ppc64le_distrotrees)

    # XXX: would be nice if we can find a good time to move this into boot/grub2
    aarch64_distrotrees = arch_distrotrees["aarch64"]
    if aarch64_distrotrees:
        print("Generating GRUB2 menus for aarch64 for %s distro trees" % len(aarch64_distrotrees))
        os.makedirs(os.path.join(tftp_root, "aarch64"), mode=0o755, exist_ok=True)
        aarch64_menu = atomically_replaced_file(
            os.path.join(tftp_root, "aarch64", "beaker_menu.cfg")
        )
        write_menu(aarch64_menu, "grub2-menu", aarch64_distrotrees)


def main():
    parser = OptionParser(
        description="""Writes a netboot menu to the TFTP root
directory, containing distros from Beaker."""
    )
    parser.add_option(
        "--tag",
        metavar="TAG",
        action="append",
        dest="tags",
        help="Only include distros tagged with TAG",
    )
    parser.add_option(
        "--xml-filter",
        metavar="XML",
        help="Only include distro trees which match the given "
        "XML filter criteria, as in <distroRequires/>",
    )
    parser.add_option(
        "--tftp-root",
        metavar="DIR",
        default="/var/lib/tftpboot",
        help="Path to TFTP root directory [default: %default]",
    )
    parser.add_option("-q", "--quiet", action="store_true", help="Suppress informational output")
    (opts, args) = parser.parse_args()
    if args:
        parser.error("This command does not accept any arguments")
    if opts.quiet:
        os.dup2(os.open("/dev/null", os.O_WRONLY), 1)
    write_menus(opts.tftp_root, opts.tags, opts.xml_filter)
    return 0


if __name__ == "__main__":
    sys.exit(main())
