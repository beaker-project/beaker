# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import difflib
import urllib.parse

import jinja2
import pkg_resources
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import ensure_str
from bkr.inttest import data_setup, get_server_base
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.model import Arch, Distro, DistroTree, DistroTreeRepo, session

# This is the name of the system that is used when testing
# for an expected rendered kickstart. If you are using this
# system, be aware that other tests may also use it.
kickstart_system_fqdn = "test01.test-kickstart.invalid"


def create_user():
    user = data_setup.create_user(password="password")
    user.root_password = "$1$beaker$yMeLK4p1IVkFa80RyTkpE."
    return user


def create_lab_controller():
    return data_setup.create_labcontroller(fqdn="lab.test-kickstart.invalid")


def create_x86_64_automated(lab_controller):
    return data_setup.create_system(
        arch="x86_64",
        fqdn=kickstart_system_fqdn,
        status="Automated",
        lab_controller=lab_controller,
        return_existing=True,
    )


def create_rhel62():
    try:
        return Distro.by_name("RHEL-6.2")
    except DatabaseLookupError:
        rhel62 = data_setup.create_distro(
            name="RHEL-6.2", osmajor="RedHatEnterpriseLinux6", osminor="2"
        )
        return rhel62


def create_rhel62_server_x86_64(lab_controller):
    rhel62 = create_rhel62()
    x86_64 = Arch.by_name("x86_64")
    try:
        return DistroTree.query.filter_by(distro=rhel62, variant="Server", arch=x86_64).one()
    except NoResultFound:
        rhel62_server_x86_64 = data_setup.create_distro_tree(
            distro=rhel62,
            variant="Server",
            arch="x86_64",
            lab_controllers=[lab_controller],
            urls=[
                "http://lab.test-kickstart.invalid/distros/RHEL-6.2/Server/x86_64/os/",
                "nfs://lab.test-kickstart.invalid:/distros/RHEL-6.2/Server/x86_64/os/",
            ],
        )
        rhel62_server_x86_64.repos[:] = [
            DistroTreeRepo(repo_id="HighAvailability", repo_type="addon", path="HighAvailability"),
            DistroTreeRepo(repo_id="LoadBalancer", repo_type="addon", path="LoadBalancer"),
            DistroTreeRepo(repo_id="ResilientStorage", repo_type="addon", path="ResilientStorage"),
            DistroTreeRepo(
                repo_id="ScalableFileSystem", repo_type="addon", path="ScalableFileSystem"
            ),
            DistroTreeRepo(repo_id="Server", repo_type="os", path="Server"),
            DistroTreeRepo(
                repo_id="optional-x86_64-os", repo_type="addon", path="../../optional/x86_64/os"
            ),
            DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            DistroTreeRepo(
                repo_id="optional-x86_64-debug",
                repo_type="debug",
                path="../../optional/x86_64/debug",
            ),
        ]
        return rhel62_server_x86_64


def compare_expected(name, recipe_id, actual):
    expected = ensure_str(
        pkg_resources.resource_string("bkr.inttest", "server/kickstarts/%s.expected" % name)
    )
    # Unfortunately there are a few things that vary for each test run,
    # so we have to substitute them:
    vars = {
        "@RECIPEID@": str(recipe_id),
        "@BEAKER@": get_server_base(),
        "@REPOS@": urllib.parse.urljoin(get_server_base(), "/repos/"),
        "@HARNESS@": urllib.parse.urljoin(get_server_base(), "/harness/"),
    }
    for var, value in vars.items():
        expected = expected.replace(var, value)
    expected = expected.rstrip("\n")
    actual = actual.rstrip("\n")
    if expected != actual:
        expected_path = pkg_resources.resource_filename(
            "bkr.inttest", "server/kickstarts/%s.expected" % name
        )
        diff = "".join(difflib.ndiff(expected.splitlines(True), actual.splitlines(True)))
        raise AssertionError(
            "Actual kickstart does not match expected %s\n%s" % (expected_path, diff)
        )


def jinja_choice_loader(loader):
    return jinja2.ChoiceLoader(
        [
            loader,
            jinja2.DictLoader(
                {
                    "snippets/per_lab/lab_env/lab.test-kickstart.invalid": """
cat << EOF > /etc/profile.d/rh-env.sh
export LAB_CONTROLLER=lab.test-kickstart.invalid
export DUMPSERVER=netdump.test-kickstart.invalid
export NFSSERVERS="RHEL3,rhel3-nfs.test-kickstart.invalid:/export/home RHEL4,rhel4-nfs.test-kickstart.invalid:/export/home RHEL5,rhel5-nfs.test-kickstart.invalid:/export/home RHEL6,rhel6-nfs.test-kickstart.invalid:/export/home NETAPP, SOLARIS,"
export LOOKASIDE=http://download.test-kickstart.invalid/lookaside/
export BUILDURL=http://download.test-kickstart.invalid
EOF
cat << EOF > /etc/profile.d/rh-env.csh
setenv LAB_CONTROLLER lab.test-kickstart.invalid
setenv DUMPSERVER netdump.test-kickstart.invalid
setenv NFSSERVERS "RHEL3,rhel3-nfs.test-kickstart.invalid:/export/home RHEL4,rhel4-nfs.test-kickstart.invalid:/export/home RHEL5,rhel5-nfs.test-kickstart.invalid:/export/home RHEL6,rhel6-nfs.test-kickstart.invalid:/export/home NETAPP, SOLARIS,"
setenv LOOKASIDE http://download.test-kickstart.invalid/lookaside/
setenv BUILDURL http://download.test-kickstart.invalid
EOF
""",
                    "snippets/per_system/packages/bz728410-system-with-packages": "special-weird-driver-package\n",
                }
            ),
        ]
    )
