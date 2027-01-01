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
import pytest
from passlib.handlers.sha2_crypt import sha512_crypt

from bkr.common.helpers import ensure_binary, ensure_str
from bkr.inttest import Process, data_setup
from bkr.inttest.kickstart_helpers import (
    compare_expected,
    create_centos_stream10_x86_64,
    create_lab_controller,
    create_user,
    create_x86_64_automated,
    jinja_choice_loader,
)
from bkr.server.jobs.service import submit_job
from bkr.server.jobs.xml import parse_job_xml
from bkr.server.kickstart import template_env
from bkr.server.model import (
    DistroTreeRepo,
    OSMajor,
    OSMajorInstallOptions,
    SSHPubKey,
    session,
)

_snippets_dir = str(files("bkr.server").joinpath("snippets"))
_http_server = str(files("bkr.inttest").joinpath("http_server.py"))


@pytest.mark.real_commits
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
@pytest.mark.real_commits
class KickstartTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.orig_template_loader = template_env.loader
        template_env.loader = jinja_choice_loader(cls.orig_template_loader)
        with session.begin():
            cls.lab_controller = create_lab_controller()
            cls.system = create_x86_64_automated(cls.lab_controller)
            create_centos_stream10_x86_64(cls.lab_controller)
            fedora45 = data_setup.create_distro(name="Fedora-45", osmajor="Fedora45", osminor="0")
            data_setup.create_distro_tree(
                distro=fedora45,
                variant="Everything",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/Fedora-45/Everything/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid:/distros/Fedora-45/Everything/x86_64/os/",
                ],
            )
            rawhide = data_setup.create_distro(
                name="Fedora-rawhide", osmajor="Fedorarawhide", osminor="0"
            )
            rawhide_x86_64 = data_setup.create_distro_tree(
                distro=rawhide,
                variant="Fedora",
                arch="x86_64",
                lab_controllers=[cls.lab_controller],
                urls=[
                    "http://lab.test-kickstart.invalid/distros/development/rawhide/x86_64/os/",
                    "nfs://lab.test-kickstart.invalid/distros/development/rawhide/x86_64/os/",
                ],
            )
            rawhide_x86_64.repos[:] = [
                DistroTreeRepo(repo_id="debug", repo_type="debug", path="../debug"),
            ]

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
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        recipe = job.recipesets[0].recipes[0]
        session.flush()
        data_setup.mark_job_complete(
            job, system=system, virt=virt, lab_controller=self.lab_controller
        )
        return recipe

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
                            <distro_name op="=" value="CentOS-Stream-10" />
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

        for line in recipe.installation.rendered_kickstart.kickstart.splitlines():
            if line.startswith("rootpw"):
                crypted_root_password = line.split()[2]
                self.assertTrue(sha512_crypt.verify(root_password, crypted_root_password))
                break

    def test_group_job_crypted_password(self):
        # set crypted password
        crypted_root_password = sha512_crypt.using(rounds=5000).hash("blappy7")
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
                            <distro_name op="=" value="CentOS-Stream-10" />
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
            "rootpw --iscrypted %s" % crypted_root_password
            in recipe.installation.rendered_kickstart.kickstart.splitlines(),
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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
        self.assertTrue("dnf -y install restraint-rhts" in klines, k)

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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
                            <distro_arch op="=" value="x86_64" />
                        </distroRequires>
                        <hostRequires/>
                        <kickstart><![CDATA[
install
{% if distro_tree is arch('i386', 'x86_64') %}
# arch test is true
{% endif %}
{% if distro is osversion('RedHatEnterpriseLinux10.0', 'CentOSStream10.0') %}
# osversion test is true
{% endif %}
{% if distro is osmajor('RedHatEnterpriseLinux10', 'CentOSStream10') %}
# osmajor test is true
{% endif %}
{% if distro.osversion.osmajor.name == 'CentOSStream' and distro.osversion.osmajor.number|int >= 10 %}
# conditional using osmajor name and number is true
{% endif %}
{% if distro_tree.variant == 'BaseOS' %}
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
# tree url is nfs://lab.test-kickstart.invalid:/distros/CentOS-Stream-10/BaseOS/x86_64/os/
""",
            ks,
        )
        self.assertIn("\n# recipe id is %s\n" % recipe.id, ks)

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
                            <distro_name op="=" value="CentOS-Stream-10" />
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
        for line in recipe.installation.rendered_kickstart.kickstart.split("\n"):
            match = re.match("rootpw --iscrypted (.*)", line)
            if match:
                self.assertTrue(sha512_crypt.verify("beaker", match.group(1)))
                break
        else:
            self.fail("Password missing from kickstart")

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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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

    # https://bugzilla.redhat.com/show_bug.cgi?id=1138533
    def test_guest_kickstarts_use_osmajor_default_install_options(self):
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe>
                            <distroRequires>
                                <distro_name op="=" value="Fedora-45"/>
                                <distro_arch op="=" value="x86_64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="CentOS-Stream-10" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        self.assertIn("PermitRootLogin yes", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1138533
    def test_dynamic_virt_kickstarts_use_osmajor_default_install_options(self):
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-45" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""",
            virt=True,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertIn("PermitRootLogin yes", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1139951
    def test_guest_kickstarts_use_osmajor_custom_install_options(self):
        osmajor = OSMajor.by_name("Fedora45")
        osmajor.install_options_by_arch[None] = OSMajorInstallOptions(
            ks_meta="!disabled_root_access"
        )
        recipe = self.provision_recipe("""
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <guestrecipe>
                            <distroRequires>
                                <distro_name op="=" value="Fedora-45"/>
                                <distro_arch op="=" value="x86_64" />
                            </distroRequires>
                            <hostRequires/>
                            <task name="/distribution/check-install" />
                        </guestrecipe>
                        <distroRequires>
                            <distro_name op="=" value="CentOS-Stream-10" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""")
        guest = recipe.guests[0]
        ks = guest.installation.rendered_kickstart.kickstart
        self.assertNotIn("PermitRootLogin yes", ks)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1139951
    def test_dynamic_virt_kickstarts_use_osmajor_custom_install_options(self):
        osmajor = OSMajor.by_name("Fedora45")
        osmajor.install_options_by_arch[None] = OSMajorInstallOptions(
            ks_meta="!disabled_root_access"
        )
        recipe = self.provision_recipe(
            """
            <job>
                <whiteboard/>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="Fedora-45" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>""",
            virt=True,
        )
        ks = recipe.installation.rendered_kickstart.kickstart
        self.assertNotIn("PermitRootLogin yes", ks)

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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
                            <distro_name op="=" value="CentOS-Stream-10" />
                            <distro_variant op="=" value="BaseOS" />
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
