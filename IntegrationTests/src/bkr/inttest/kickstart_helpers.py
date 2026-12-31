# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import difflib
import urllib.parse
from importlib.resources import files

import jinja2
from sqlalchemy.orm.exc import NoResultFound

from bkr.common.helpers import ensure_str
from bkr.inttest import data_setup, get_server_base
from bkr.server.bexceptions import DatabaseLookupError
from bkr.server.model import Arch, Distro, DistroTree, DistroTreeRepo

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


def create_centos_stream10_x86_64(lab_controller):
    name = "CentOS-Stream-10"
    x86_64 = Arch.by_name("x86_64")
    try:
        distro = Distro.by_name(name)
        return DistroTree.query.filter_by(distro=distro, variant="BaseOS", arch=x86_64).one()
    except (DatabaseLookupError, NoResultFound):
        distro = data_setup.create_distro(name=name, osmajor="CentOSStream10", osminor="0")
    url = "lab.test-kickstart.invalid%s/distros/CentOS-Stream-10/BaseOS/x86_64/os/"
    distro_tree = data_setup.create_distro_tree(
        distro=distro,
        variant="BaseOS",
        arch="x86_64",
        lab_controllers=[lab_controller],
        urls=["http://" + url % "", "nfs://" + url % ":"],
    )
    distro_tree.repos[:] = [
        DistroTreeRepo(
            repo_id="AppStream", repo_type="variant", path="../../../AppStream/x86_64/os"
        ),
        DistroTreeRepo(repo_id="BaseOS", repo_type="variant", path="../../../BaseOS/x86_64/os"),
        DistroTreeRepo(
            repo_id="BaseOS-debuginfo",
            repo_type="debug",
            path="../../../BaseOS/x86_64/debug/tree",
        ),
    ]
    return distro_tree


def compare_expected(name, recipe_id, actual):
    expected = ensure_str(
        files("bkr.inttest").joinpath("server/kickstarts/%s.expected" % name).read_bytes()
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
        expected_path = str(files("bkr.inttest").joinpath("server/kickstarts/%s.expected" % name))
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
