# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime

import lxml.etree
import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.server.configuration import service as configuration
from bkr.server.database import session
from bkr.server.model import Job, LabControllerDistroTree, SystemStatus, User


class ReserveWorkflowHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the reserve workflow page.
    """

    def setUp(self):
        with session.begin():
            self.lc = data_setup.create_labcontroller()
            data_setup.create_system(arch="i386", shared=True, lab_controller=self.lc)
            data_setup.create_system(arch="x86_64", shared=True, lab_controller=self.lc)
            self.distro = data_setup.create_distro()
            self.distro_tree_i386 = data_setup.create_distro_tree(
                variant="Server", arch="i386", distro=self.distro
            )
            self.distro_tree_x86_64 = data_setup.create_distro_tree(
                variant="Server", arch="x86_64", distro=self.distro
            )
        self.requests_session = requests.Session()
        requests_login(self.requests_session)

    def submit(self, distro_trees, **kwargs):
        data = [("distro_tree_id", tree.id) for tree in distro_trees]
        data.extend(kwargs.items())
        return self.requests_session.post(get_server_base() + "reserveworkflow/doit", data=data)

    def reserve(self, distro_trees, **kwargs):
        response = self.submit(distro_trees, distro=self.distro.name, **kwargs)
        self.assertEqual(response.status_code, 201, response.text)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def check_error(self, message, distro_trees, **kwargs):
        response = self.submit(distro_trees, **kwargs)
        self.assertEqual(response.status_code, 400)
        self.assertIn(message, response.text)

    def check_whiteboard(self, job, system_choice):
        self.assertEqual(
            job.whiteboard,
            "Reserve Workflow provision of distro %s on %s for 86400 seconds"
            % (self.distro.name, system_choice),
        )

    def test_expired_root_password_is_rejected(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            user.root_password = "gyfrinachol"
            user.rootpw_changed = utcnow() - datetime.timedelta(days=35)
            configuration.set_value(
                session, "root_password_validity", 30, user=User.by_user_name(data_setup.ADMIN_USER)
            )
        requests_login(self.requests_session, user=user.user_name, password="password")
        self.check_error("root password has expired", [self.distro_tree_i386])

    def test_login_is_required(self):
        response = requests.post(
            get_server_base() + "reserveworkflow/doit",
            data={"distro_tree_id": self.distro_tree_i386.id},
        )
        self.assertEqual(response.status_code, 401)

    def test_job_without_distro_tree_is_rejected(self):
        self.check_error("No RecipeSets!", [], pick="auto")

    def test_reserve_multiple_arch_got_distro(self):
        job_id = self.reserve([self.distro_tree_i386, self.distro_tree_x86_64])
        with session.begin():
            job = Job.by_id(job_id)
            self.assertEqual(
                [rs.recipes[0].distro_tree for rs in job.recipesets],
                [self.distro_tree_i386, self.distro_tree_x86_64],
            )

    def test_reserve_single_arch(self):
        job_id = self.reserve([self.distro_tree_i386])
        with session.begin():
            job = Job.by_id(job_id)
            self.check_whiteboard(job, "any system")
            self.assertEqual(len(job.recipesets), 1)
            self.assertEqual(job.recipesets[0].recipes[0].distro_tree, self.distro_tree_i386)

    # https://bugzilla.redhat.com/show_bug.cgi?id=630902
    def test_filtering_by_lab_controller(self):
        with session.begin():
            other_lc = data_setup.create_labcontroller()
            self.distro_tree_i386.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=other_lc, url="http://whatever")
            ]
        self.check_error(
            "%s Server i386 is not available on %s" % (self.distro.name, self.lc.fqdn),
            [self.distro_tree_i386],
            pick="lab",
            lab=self.lc.fqdn,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1062086
    def test_no_matching_systems(self):
        with session.begin():
            distro_tree = data_setup.create_distro_tree(
                osmajor="Fedora21",
                distro_name="Fedora-21",
                variant="Server",
                arch="aarch64",
                lab_controllers=[self.lc],
            )
        self.check_error("No available systems", [distro_tree], pick="lab", lab=self.lc.fqdn)
        self.check_error("No available systems", [distro_tree])

    # https://bugzilla.redhat.com/show_bug.cgi?id=1188539
    def test_uses_new_check_install_task(self):
        job_id = self.reserve([self.distro_tree_i386])
        with session.begin():
            first_task = Job.by_id(job_id).recipesets[0].recipes[0].tasks[0]
            self.assertEqual(first_task.task.name, "/distribution/check-install")

    def test_reserve_time(self):
        job_id = self.reserve([self.distro_tree_i386], reserve_duration=345600)
        with session.begin():
            reserve_task = Job.by_id(job_id).recipesets[0].recipes[0].tasks[1]
            self.assertEqual(reserve_task.task.name, "/distribution/reservesys")
            self.assertEqual(reserve_task.params[0].name, "RESERVETIME")
            self.assertEqual(reserve_task.params[0].value, "345600")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1284368
    def test_rejects_reserve_time_over_maximum(self):
        self.check_error(
            "Reservation time exceeds maximum time of 99 hours",
            [self.distro_tree_i386],
            reserve_duration=604800,
        )

    def test_rejects_reserve_time_below_one_second(self):
        self.check_error(
            "Reservation time must be at least 1 second",
            [self.distro_tree_i386],
            reserve_duration=0,
        )

    def test_rejects_reserve_time_which_is_not_a_whole_number(self):
        for reserve_duration in ("abc", "1.5"):
            response = self.submit([self.distro_tree_i386], reserve_duration=reserve_duration)
            self.assertEqual(response.status_code, 400)
            [error] = response.json()["errors"]
            self.assertEqual(error["field"], "reserve_duration")

    def test_rejects_install_options_with_an_unclosed_quote(self):
        self.check_error(
            "Error parsing ks_meta: No closing quotation", [self.distro_tree_i386], ks_meta="'"
        )

    def test_empty_fields_are_not_set(self):
        job_id = self.reserve([self.distro_tree_i386], reserve_duration="", ks_meta="")
        with session.begin():
            job = Job.by_id(job_id)
            self.check_whiteboard(job, "any system")
            self.assertIsNone(job.recipesets[0].recipes[0].ks_meta)

    def test_needs_a_form(self):
        response = self.requests_session.post(
            get_server_base() + "reserveworkflow/doit",
            json={"distro_tree_id": [self.distro_tree_i386.id]},
        )
        self.assertEqual(response.status_code, 415)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1122659
    def test_only_reserves_machines(self):
        job_id = self.reserve([self.distro_tree_i386])
        with session.begin():
            recipe = Job.by_id(job_id).recipesets[0].recipes[0]
            self.assertEqual(
                recipe.host_requires, '<hostRequires><system_type value="Machine"/></hostRequires>'
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1144205
    def test_preserves_lab_requirement(self):
        job_id = self.reserve([self.distro_tree_i386], pick="lab", lab=self.lc.fqdn)
        with session.begin():
            job = Job.by_id(job_id)
            self.check_whiteboard(job, "any lab system")
            cloned_job_xml = lxml.etree.tostring(job.to_xml(clone=True), encoding=str)
            self.assertIn(
                '<hostRequires><labcontroller op="=" value="%s"/>'
                '<system_type op="=" value="Machine"/></hostRequires>' % self.lc.fqdn,
                cloned_job_xml,
            )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1093226
    def test_can_reserve_manual_system(self):
        with session.begin():
            manual_system = data_setup.create_system(
                arch="i386", shared=True, status=SystemStatus.manual, lab_controller=self.lc
            )
        job_id = self.reserve([self.distro_tree_i386], pick="fqdn", system=manual_system.fqdn)
        with session.begin():
            job = Job.by_id(job_id)
            self.check_whiteboard(job, "a specific system")
            cloned_job_xml = lxml.etree.tostring(job.to_xml(clone=True), encoding=str)
            self.assertIn('<hostRequires force="%s"/>' % manual_system.fqdn, cloned_job_xml)

    def test_unsupported_lab_controllers(self):
        with session.begin():
            other_lc = data_setup.create_labcontroller()
            self.distro_tree_i386.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=self.lc, url="http://whatever")
            ]
        response = requests.get(
            get_server_base() + "reserveworkflow/unsupported-lab-controllers",
            params={"distro_tree_id": self.distro_tree_i386.id},
        )
        response.raise_for_status()
        unsupported = response.json()["options"][str(self.distro_tree_i386)]
        self.assertIn(other_lc.fqdn, unsupported)
        self.assertNotIn(self.lc.fqdn, unsupported)

    def get_entries(self, path, **params):
        response = requests.get(get_server_base() + "reserveworkflow/" + path, params=params)
        response.raise_for_status()
        return response.json()["entries"]

    def test_distros(self):
        with session.begin():
            osmajor = data_setup.unique_name("ReserveLinux%s")
            system = data_setup.create_system(arch="i386", shared=True, lab_controller=self.lc)
            older, newer, other_arch = [
                data_setup.create_distro_tree(
                    osmajor=osmajor,
                    arch=arch,
                    lab_controllers=[self.lc],
                    distro_name=data_setup.unique_name("reserve%s"),
                ).distro
                for arch in ("i386", "i386", "ppc64")
            ]
            for day, distro in enumerate([older, newer, other_arch], 1):
                distro.date_created = datetime.datetime(2020, 1, day)
            older.tags.append("RESERVE")
            not_in_lab = data_setup.create_distro_tree(
                osmajor=osmajor, lab_controllers=[], distro_name=data_setup.unique_name("reserve%s")
            ).distro
        entries = self.get_entries("distros", osmajor=osmajor)
        self.assertEqual(
            entries,
            [{"id": distro.id, "name": distro.name} for distro in (other_arch, newer, older)],
        )
        self.assertNotIn(not_in_lab.name, [entry["name"] for entry in entries])
        for params, expected in [
            ({"tag": "RESERVE"}, [older.id]),
            ({"tag": ""}, [other_arch.id, newer.id, older.id]),
            ({"system": system.fqdn}, [newer.id, older.id]),
            ({"system": "nosuchsystem"}, []),
        ]:
            entries = self.get_entries("distros", osmajor=osmajor, **params)
            self.assertEqual([entry["id"] for entry in entries], expected, params)
        self.assertEqual(self.get_entries("distros"), [])

    def test_distro_trees(self):
        with session.begin():
            system = data_setup.create_system(arch="i386", shared=True, lab_controller=self.lc)
            for tree in (self.distro_tree_i386, self.distro_tree_x86_64):
                tree.lab_controller_assocs[:] = [
                    LabControllerDistroTree(lab_controller=self.lc, url="http://whatever")
                ]
            data_setup.create_distro_tree(
                variant="Server", arch="ppc64", distro=self.distro, lab_controllers=[]
            )
        i386, x86_64 = [
            {"id": tree.id, "name": str(tree)}
            for tree in (self.distro_tree_i386, self.distro_tree_x86_64)
        ]
        name = self.distro.name
        self.assertEqual(self.get_entries("distro-trees", distro=name), [i386, x86_64])
        self.assertEqual(self.get_entries("distro-trees", distro=name, system=system.fqdn), [i386])
        self.assertEqual(self.get_entries("distro-trees", distro=name, system="nosuch"), [])
        self.assertEqual(self.get_entries("distro-trees", distro="nosuch"), [])
        self.assertEqual(self.get_entries("distro-trees"), [])
