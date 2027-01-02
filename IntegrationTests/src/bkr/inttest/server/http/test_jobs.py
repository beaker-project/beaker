# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

import datetime

import lxml.etree
import requests

from bkr.common.helpers import utcnow
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.inttest.server.requests_utils import login as requests_login
from bkr.inttest.server.requests_utils import patch_json, post_json
from bkr.server.configuration import service as configuration
from bkr.server.database import session
from bkr.server.model import (
    Job,
    LogRecipe,
    RecipeKSAppend,
    RecipeRepo,
    RecipeReservationCondition,
    RecipeReservationRequest,
    RecipeSetComment,
    RecipeTaskParam,
    ReservationDuration,
    TaskPriority,
    TaskStatus,
    User,
)


class SystemUpdateInventoryHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for updating system inventory
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.lc = data_setup.create_labcontroller()
            self.system1 = data_setup.create_system(owner=self.owner, arch=["i386", "x86_64"])
            self.system1.lab_controller = self.lc
            self.distro_tree1 = data_setup.create_distro_tree(
                osmajor="RedHatEnterpriseLinux6",
                distro_tags=["RELEASED"],
                lab_controllers=[self.lc],
            )

    def test_submit_inventory_job(self):
        s = requests.Session()
        response = s.post(get_server_base() + "jobs/+inventory")
        self.assertEqual(response.status_code, 401)
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": self.system1.fqdn}
        )
        response.raise_for_status()
        with session.begin():
            recipe = self.system1.find_current_hardware_scan_recipe()
            job = recipe.recipeset.job
            self.assertEqual(
                response.json(),
                {
                    "job_id": job.t_id,
                    "recipe_id": recipe.id,
                    "status": "New",
                    "job_xml": lxml.etree.tostring(job.to_xml(clone=True), encoding=str),
                },
            )

        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": self.system1.fqdn}
        )
        self.assertEqual(response.status_code, 409)
        self.assertIn("Hardware scanning already in progress", response.text)

        # Non-existent system
        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": "i.donotexist.name"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("System not found: i.donotexist.name", response.text)

    def test_dryrun_returns_the_job_xml_and_submits_nothing(self):
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "jobs/+inventory",
            session=s,
            data={"fqdn": self.system1.fqdn, "dryrun": True},
        )
        response.raise_for_status()
        data = response.json()
        job_xml = data.pop("job_xml")
        self.assertIn('<hostRequires force="%s"/>' % self.system1.fqdn, job_xml)
        self.assertEqual(data, {"job_id": None, "recipe_id": None, "status": None})
        with session.begin():
            self.assertIsNone(self.system1.find_current_hardware_scan_recipe())
            self.assertEqual(Job.query.filter(Job.owner == self.owner).count(), 0)

        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": self.system1.fqdn}
        )
        response.raise_for_status()
        self.assertEqual(response.json()["job_xml"], job_xml)

    def test_system_without_a_distro_is_rejected(self):
        with session.begin():
            system = data_setup.create_system(owner=self.owner)
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": system.fqdn}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Could not find a compatible distro", response.text)

    def test_inventory_job_with_expired_root_password_is_rejected(self):
        with session.begin():
            self.owner.root_password = "gyfrinachol"
            self.owner.rootpw_changed = utcnow() - datetime.timedelta(days=35)
            configuration.set_value(
                session, "root_password_validity", 30, user=User.by_user_name(data_setup.ADMIN_USER)
            )
        s = requests.Session()
        requests_login(s, user=self.owner.user_name, password="theowner")
        response = post_json(
            get_server_base() + "jobs/+inventory", session=s, data={"fqdn": self.system1.fqdn}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("root password has expired", response.text)


class JobHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface used by the job page.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.job = data_setup.create_job(owner=self.owner, retention_tag="scratch")

    def test_get_job(self):
        response = requests.get(
            get_server_base() + "jobs/%s" % self.job.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], self.job.id)
        self.assertEqual(json["owner"]["user_name"], self.owner.user_name)

    def test_get_missing_job(self):
        response = requests.get(
            get_server_base() + "jobs/0", headers={"Accept": "application/json"}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Job not found")

    def test_get_job_which_does_not_have_submitter(self):
        # A job may not have a submitter prior to Beaker 14.
        # In this case, it should return the owner as the submitter.
        with session.begin():
            job = data_setup.create_job(owner=self.owner)
            job.submitter = None
        response = requests.get(
            get_server_base() + "jobs/%s" % job.id, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["id"], job.id)
        self.assertEqual(json["submitter"]["user_name"], self.owner.user_name)

    def test_get_job_xml(self):
        response = requests.get(get_server_base() + "jobs/%s.xml" % self.job.id)
        response.raise_for_status()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            lxml.etree.tostring(self.job.to_xml(), pretty_print=True, encoding="utf8"),
            response.content,
        )

    def test_job_definition_can_be_submitted(self):
        with session.begin():
            self.job.whiteboard = "<before> & \u044f"
            data_setup.mark_job_complete(self.job)
        response = requests.get(f"{get_server_base()}jobs/{self.job.id}/definition")
        response.raise_for_status()
        self.assertEqual(response.headers["Content-Type"], "application/xml")
        job_xml = lxml.etree.fromstring(response.content)
        self.assertEqual(job_xml.findtext("whiteboard"), "<before> & \u044f")
        self.assertNotIn("id", job_xml.attrib)
        self.assertNotIn("result", job_xml.attrib)
        self.assertNotIn("<log", response.text)

        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = s.post(
            get_server_base() + "jobs/",
            data=response.content,
            headers={"Content-Type": "application/xml"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        with session.begin():
            clone = Job.by_id(response.json()["id"])
            self.assertEqual(clone.whiteboard, "<before> & \u044f")

    def test_definition_of_missing_job(self):
        response = requests.get(get_server_base() + "jobs/0/definition")
        self.assertEqual(response.status_code, 404)

    # https://bugzilla.redhat.com/show_bug.cgi?id=915319#c6
    def test_get_job_xml_without_logs(self):
        response = requests.get(get_server_base() + "jobs/%s.xml?include_logs=false" % self.job.id)
        response.raise_for_status()
        self.assertNotIn("<log", response.text)

    def test_get_junit_xml(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
        response = requests.get(get_server_base() + "jobs/%s.junit.xml" % self.job.id)
        response.raise_for_status()
        self.assertEqual(response.status_code, 200)
        junitxml = lxml.etree.fromstring(response.content)
        self.assertEqual(junitxml.tag, "testsuites")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1169838
    def test_trailing_slash_should_return_404(self):
        response = requests.get(get_server_base() + "jobs/%s/" % self.job.id)
        self.assertEqual(response.status_code, 404)

    def test_set_job_whiteboard(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"whiteboard": "newwhiteboard"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.whiteboard, "newwhiteboard")
            self.assertEqual(self.job.activity[0].field_name, "Whiteboard")
            self.assertEqual(self.job.activity[0].action, "Changed")
            self.assertEqual(self.job.activity[0].new_value, "newwhiteboard")

    def test_update_returns_the_fields_which_can_be_changed(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=True)
            product = data_setup.create_product()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        data = {
            "whiteboard": "newwhiteboard",
            "retention_tag": retention_tag.tag,
            "product": product.name,
            "cc": ["dev@example.com"],
        }
        response = patch_json(get_server_base() + "jobs/%s" % self.job.id, session=s, data=data)
        response.raise_for_status()
        self.assertEqual({"id": self.job.id, **data}, response.json())

    def test_set_retention_tag_and_product(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=True)
            product = data_setup.create_product()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag, "product": product.name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.retention_tag, retention_tag)
            self.assertEqual(self.job.product, product)
            self.assertEqual(self.job.activity[0].field_name, "Product")
            self.assertEqual(self.job.activity[0].action, "Changed")
            self.assertEqual(self.job.activity[0].old_value, None)
            self.assertEqual(self.job.activity[0].new_value, product.name)
            self.assertEqual(self.job.activity[1].field_name, "Retention Tag")
            self.assertEqual(self.job.activity[1].action, "Changed")
            self.assertEqual(self.job.activity[1].old_value, "scratch")
            self.assertEqual(self.job.activity[1].new_value, retention_tag.tag)

    def test_cannot_set_product_if_retention_tag_does_not_need_one(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=False)
            product = data_setup.create_product()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag, "product": product.name},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            "Retention tag %s does not support a product" % retention_tag.tag,
            response.json()["detail"],
        )
        # Same thing, but the retention tag is already set and we are just setting the product.
        with session.begin():
            self.job.retention_tag = retention_tag
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id, session=s, data={"product": product.name}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            "Retention tag %s does not support a product" % retention_tag.tag,
            response.json()["detail"],
        )

    def test_set_retention_tag_without_product(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=False)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.retention_tag, retention_tag)
            self.assertEqual(self.job.product, None)
            self.assertEqual(self.job.activity[0].field_name, "Retention Tag")
            self.assertEqual(self.job.activity[0].action, "Changed")
            self.assertEqual(self.job.activity[0].old_value, "scratch")
            self.assertEqual(self.job.activity[0].new_value, retention_tag.tag)
        # Same thing, but with {product: null} which is equivalent.
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag, "product": None},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.retention_tag, retention_tag)
            self.assertEqual(self.job.product, None)

    def test_set_retention_tag_clearing_product(self):
        # The difference here compared with the test case above is that in this
        # case, the job already has a retention tag and a product set, we are
        # changing it to a different retention tag which requires the product
        # to be cleared.
        with session.begin():
            old_retention_tag = data_setup.create_retention_tag(needs_product=True)
            self.job.retention_tag = old_retention_tag
            self.job.product = data_setup.create_product()
            retention_tag = data_setup.create_retention_tag(needs_product=False)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag, "product": None},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.retention_tag, retention_tag)
            self.assertEqual(self.job.product, None)
            self.assertEqual(self.job.activity[0].field_name, "Product")
            self.assertEqual(self.job.activity[0].action, "Changed")
            self.assertEqual(self.job.activity[0].new_value, None)
            self.assertEqual(self.job.activity[1].field_name, "Retention Tag")
            self.assertEqual(self.job.activity[1].action, "Changed")
            self.assertEqual(self.job.activity[1].old_value, old_retention_tag.tag)
            self.assertEqual(self.job.activity[1].new_value, retention_tag.tag)

    def test_cannot_set_retention_tag_without_product_if_tag_needs_one(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=True)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            "Retention tag %s requires a product" % retention_tag.tag, response.json()["detail"]
        )
        # Same thing, but with {product: null} which is equivalent.
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"retention_tag": retention_tag.tag, "product": None},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            "Retention tag %s requires a product" % retention_tag.tag, response.json()["detail"]
        )

    def test_set_product(self):
        with session.begin():
            retention_tag = data_setup.create_retention_tag(needs_product=True)
            product = data_setup.create_product()
            self.job.retention_tag = retention_tag
            self.job.product = product
            other_product = data_setup.create_product()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"product": other_product.name},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.product, other_product)
            self.assertEqual(self.job.activity[0].field_name, "Product")
            self.assertEqual(self.job.activity[0].action, "Changed")
            self.assertEqual(self.job.activity[0].old_value, product.name)
            self.assertEqual(self.job.activity[0].new_value, other_product.name)

    def test_rejects_invalid_values(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data in (
            {"color": "red"},
            {"whiteboard": 1},
            {"whiteboard": "x" * 4097},
            {"retention_tag": None},
            {"retention_tag": "nosuchtag"},
            {"product": "nosuchproduct"},
            {"cc": None},
        ):
            response = patch_json(get_server_base() + "jobs/%s" % self.job.id, session=s, data=data)
            self.assertEqual(400, response.status_code, data)

    def test_set_cc(self):
        with session.begin():
            self.job.cc = ["capn-crunch@example.com"]
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id,
            session=s,
            data={"cc": ["captain-planet@example.com"]},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.cc, ["captain-planet@example.com"])
            self.assertEqual(self.job.activity[0].field_name, "Cc")
            self.assertEqual(self.job.activity[0].action, "Removed")
            self.assertEqual(self.job.activity[0].old_value, "capn-crunch@example.com")
            self.assertEqual(self.job.activity[1].field_name, "Cc")
            self.assertEqual(self.job.activity[1].action, "Added")
            self.assertEqual(self.job.activity[1].new_value, "captain-planet@example.com")

    def test_invalid_email_address_in_cc_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id, session=s, data={"cc": ["bork;one1"]}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            "Invalid email address %s: An email address must have an @-sign." % repr("bork;one1"),
            response.json()["detail"],
        )

    def test_other_users_cannot_edit_job(self):
        with session.begin():
            user = data_setup.create_user(password="other")
            whiteboard = self.job.whiteboard
        s = requests.Session()
        requests_login(s, user=user, password="other")
        response = patch_json(
            get_server_base() + "jobs/%s" % self.job.id, session=s, data={"whiteboard": "changed"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            "Insufficient permissions: Cannot edit job %s" % self.job.id, response.json()["detail"]
        )
        with session.begin():
            session.expire_all()
            self.assertEqual(self.job.whiteboard, whiteboard)

    def test_other_users_cannot_delete_job(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
            user = data_setup.create_user(password="other")
        s = requests.Session()
        requests_login(s, user=user, password="other")
        response = s.delete(get_server_base() + "jobs/%s" % self.job.id)
        self.assertEqual(response.status_code, 403)
        self.assertEqual("Insufficient permissions: Cannot delete job", response.json()["detail"])

    def test_delete_job(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = s.delete(get_server_base() + "jobs/%s" % self.job.id)
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertTrue(self.job.is_deleted)

    def test_cannot_delete_running_job(self):
        with session.begin():
            data_setup.mark_job_running(self.job)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = s.delete(get_server_base() + "jobs/%s" % self.job.id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual("Cannot delete running job", response.json()["detail"])

    def test_cannot_delete_already_deleted_job(self):
        with session.begin():
            data_setup.mark_job_complete(self.job)
            self.job.deleted = utcnow()
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = s.delete(get_server_base() + "jobs/%s" % self.job.id)
        self.assertEqual(response.status_code, 409)
        self.assertEqual("Job has already been deleted", response.json()["detail"])

    def test_anonymous_cannot_update_status(self):
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id, data={"status": "Cancelled"}
        )
        self.assertEqual(response.status_code, 401)

    def test_other_users_cannot_update_status(self):
        with session.begin():
            user = data_setup.create_user(password="other")
        s = requests.Session()
        requests_login(s, user=user, password="other")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        self.assertEqual(response.status_code, 403)

    def test_submission_delegate_cannot_update_status(self):
        # N.B. submission delegate but *not* submitter
        with session.begin():
            submission_delegate = data_setup.create_user(password="password")
            self.owner.submission_delegates[:] = [submission_delegate]
        s = requests.Session()
        requests_login(s, user=submission_delegate, password="password")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        self.assertEqual(response.status_code, 403)

    def test_cancel_job(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.job.update_status()
            self.assertEqual(self.job.status, TaskStatus.cancelled)
            # https://bugzilla.redhat.com/show_bug.cgi?id=995012
            self.assertEqual(self.job.activity[0].field_name, "Status")
            self.assertEqual(self.job.activity[0].action, "Cancelled")

    def test_submitter_can_cancel(self):
        with session.begin():
            submission_delegate = data_setup.create_user(password="password")
            self.owner.submission_delegates[:] = [submission_delegate]
            self.job.submitter = submission_delegate
        s = requests.Session()
        requests_login(s, user=submission_delegate, password="password")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()

    def test_group_member_can_cancel_group_job(self):
        with session.begin():
            other_member = data_setup.create_user(password="other")
            group = data_setup.create_group()
            group.add_member(self.job.owner)
            group.add_member(other_member)
            self.job.group = group
        s = requests.Session()
        requests_login(s, user=other_member, password="other")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1173376
    def test_clear_rows_in_system_recipe_map(self):
        with session.begin():
            system = data_setup.create_system()
            self.job.recipesets[0].recipes[0].systems[:] = [system]
        # check if rows in system_recipe_map
        self.assertNotEqual(len(self.job.recipesets[0].recipes[0].systems), 0)
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "jobs/%s/status" % self.job.id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.job.recipesets[0].recipes[0].systems), 0)

    def test_get_job_activity(self):
        with session.begin():
            self.job.record_activity(
                user=self.job.owner,
                service="testdata",
                field="green",
                action="blorp",
                new="something",
            )
        response = requests.get(
            get_server_base() + "jobs/%s/activity/" % self.job.id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(len(json["entries"]), 1, json["entries"])
        self.assertEqual(json["entries"][0]["user"]["user_name"], self.job.owner.user_name)
        self.assertEqual(json["entries"][0]["field_name"], "green")
        self.assertEqual(json["entries"][0]["action"], "blorp")
        self.assertEqual(json["entries"][0]["new_value"], "something")


class RecipeSetHTTPTest(DatabaseTestCase):
    """
    Directly tests the HTTP interface for recipe sets used by the job page.
    """

    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.job = data_setup.create_job(
                owner=self.owner, retention_tag="scratch", priority=TaskPriority.normal
            )

    def test_get_recipeset(self):
        response = requests.get(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(json["t_id"], self.job.recipesets[0].t_id)

    def test_get_running_recipeset(self):
        with session.begin():
            system = data_setup.create_system(lab_controller=data_setup.create_labcontroller())
            recipe = data_setup.create_recipe(whiteboard="host", num_tasks=2)
            recipe.partitions = '<partition fs="ext4" name="/home" size="5"/>'
            recipe.repos.append(RecipeRepo("extras", "http://example.com/extras/"))
            recipe.ks_appends.append(RecipeKSAppend("%post"))
            recipe.logs.append(LogRecipe(path="/debug", filename="console.log"))
            recipe.tasks[0].params.append(RecipeTaskParam("SIZE", "5"))
            guest = data_setup.create_guestrecipe(host=recipe, guestname="guest1")
            guest.reservation_request = RecipeReservationRequest(
                ReservationDuration(3600), RecipeReservationCondition.onfail
            )
            job = data_setup.create_job_for_recipes([recipe, guest], owner=self.owner)
            data_setup.mark_recipe_running(recipe, system=system)
            data_setup.mark_recipe_running(guest)
            guest.tasks[0].pass_("/start", 10, "started")
            recipeset = job.recipesets[0]
        url = f"{get_server_base()}recipesets/{recipeset.id}"
        response = requests.get(url)
        response.raise_for_status()
        actual = response.json()
        self.assertEqual(actual["status"], "Running")
        self.assertEqual(actual["ttasks"], 3)
        self.assertEqual(actual["comments"], [])
        self.assertEqual(actual["allowed_priorities"], [])
        self.assertIs(actual["can_cancel"], False)
        [host] = actual["machine_recipes"]
        self.assertEqual(host["t_id"], recipe.t_id)
        self.assertEqual(host["job_id"], job.t_id)
        self.assertEqual(host["whiteboard"], "host")
        self.assertEqual(
            host["resource"],
            {
                "type": "system",
                "fqdn": system.fqdn,
                "system": {"id": system.id, "fqdn": system.fqdn},
            },
        )
        self.assertEqual(
            host["partitions"], [{"name": "/home", "type": "part", "size": "5", "fs": "ext4"}]
        )
        self.assertEqual(host["repos"], [{"name": "extras", "url": "http://example.com/extras/"}])
        self.assertEqual(host["ks_appends"], ["%post"])
        self.assertEqual([log["path"] for log in host["logs"]], ["debug/console.log"])
        self.assertEqual(host["installation"]["distro_tree"]["id"], recipe.distro_tree.id)
        self.assertEqual(host["reservation_request"]["reserve"], False)
        self.assertIsNone(host["reviewed"])
        self.assertEqual([task["id"] for task in host["tasks"]], [t.id for t in recipe.tasks])
        self.assertNotIn("results", host["tasks"][0])
        self.assertEqual(host["tasks"][0]["params"][0]["name"], "SIZE")
        [guest_recipe] = host["guest_recipes"]
        self.assertEqual(guest_recipe["guestname"], "guest1")
        self.assertEqual(guest_recipe["resource"]["type"], "guest")
        self.assertEqual(
            guest_recipe["reservation_request"],
            {
                "id": guest.reservation_request.id,
                "recipe_id": guest.id,
                "reserve": True,
                "duration": 3600,
                "when": "onfail",
            },
        )
        self.assertEqual(guest_recipe["tasks"][0]["results"][0]["message"], "started")
        self.assertEqual(guest_recipe["tasks"][0]["results"][0]["score"], 10)

        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        actual = s.get(url).json()
        self.assertIs(actual["can_cancel"], True)
        self.assertEqual(actual["allowed_priorities"], ["Low", "Medium", "Normal"])
        self.assertIs(actual["machine_recipes"][0]["can_edit"], True)
        self.assertIs(actual["machine_recipes"][0]["reviewed"], False)

    def test_get_recipeset_of_openstack_recipe(self):
        with session.begin():
            recipe = data_setup.create_recipe()
            job = data_setup.create_job_for_recipes([recipe])
            data_setup.mark_recipe_scheduled(recipe, virt=True)
        response = requests.get(f"{get_server_base()}recipesets/{job.recipesets[0].id}")
        response.raise_for_status()
        resource = response.json()["machine_recipes"][0]["resource"]
        self.assertEqual(resource["type"], "virt")
        self.assertEqual(resource["instance_id"], str(recipe.resource.instance_id))

    def test_get_recipeset_without_optional_values(self):
        with session.begin():
            recipe = self.job.recipesets[0].recipes[0]
            recipe.distro_tree = None
            recipe.installation = None
            recipe.ntasks = None
            recipe.recipeset.ntasks = None
        response = requests.get(f"{get_server_base()}recipesets/{self.job.recipesets[0].id}")
        response.raise_for_status()
        actual = response.json()
        self.assertIsNone(actual["ntasks"])
        self.assertIsNone(actual["machine_recipes"][0]["installation"])
        self.assertIsNone(actual["machine_recipes"][0]["distro_tree"])

    def test_invalid_recipeset_update(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data in ({"priority": "Bogus"}, {"waived": "true"}, {"waved": True}):
            for id in (self.job.recipesets[0].id, "by-taskspec/" + self.job.t_id):
                with self.subTest(data=data, id=id):
                    response = patch_json(
                        get_server_base() + "recipesets/%s" % id, session=s, data=data
                    )
                    self.assertEqual(response.status_code, 400)

    def test_update_by_invalid_taskspec(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for taskspec, status in (("R:1", 400), ("J:0", 404), ("RS:0", 404)):
            with self.subTest(taskspec=taskspec):
                response = patch_json(
                    get_server_base() + "recipesets/by-taskspec/" + taskspec,
                    session=s,
                    data={"waived": True},
                )
                self.assertEqual(response.status_code, status)

    def test_recipeset_definition_can_be_submitted(self):
        with session.begin():
            job = data_setup.create_job(owner=self.owner, num_recipesets=2)
            data_setup.mark_job_complete(job)
        recipeset = job.recipesets[1]
        response = requests.get(f"{get_server_base()}recipesets/{recipeset.id}/definition")
        response.raise_for_status()
        job_xml = lxml.etree.fromstring(response.content)
        self.assertEqual(len(job_xml.findall("recipeSet")), 1)
        self.assertEqual(job_xml.xpath("recipeSet/@id"), [])

        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = s.post(
            get_server_base() + "jobs/",
            data=response.content,
            headers={"Content-Type": "application/xml"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        with session.begin():
            clone = Job.by_id(response.json()["id"])
            self.assertEqual(len(clone.recipesets), 1)

    def test_definition_of_missing_recipeset(self):
        response = requests.get(get_server_base() + "recipesets/0/definition")
        self.assertEqual(response.status_code, 404)

    def test_anonymous_cannot_change_recipeset(self):
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            data={"priority": "Low"},
        )
        self.assertEqual(response.status_code, 401)

    def test_other_users_cannot_change_recipeset(self):
        with session.begin():
            user = data_setup.create_user(password="other")
        s = requests.Session()
        requests_login(s, user=user, password="other")
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            session=s,
            data={"priority": "Low"},
        )
        self.assertEqual(response.status_code, 403)

    def test_job_owner_can_reduce_priority(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            session=s,
            data={"priority": "Low"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            recipeset = self.job.recipesets[0]
            self.assertEqual(recipeset.priority, TaskPriority.low)
            self.assertEqual(recipeset.activity[0].field_name, "Priority")
            self.assertEqual(recipeset.activity[0].action, "Changed")
            self.assertEqual(recipeset.activity[0].new_value, "Low")

    def test_job_owner_cannot_increase_priority(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            session=s,
            data={"priority": "Urgent"},
        )
        self.assertEqual(response.status_code, 403)

    def check_changed_recipeset(self):
        recipeset = self.job.recipesets[0]
        self.assertEqual(recipeset.priority, TaskPriority.urgent)
        self.assertEqual(recipeset.activity[0].user.user_name, data_setup.ADMIN_USER)
        self.assertEqual(recipeset.activity[0].field_name, "Priority")
        self.assertEqual(recipeset.activity[0].action, "Changed")
        self.assertEqual(recipeset.activity[0].new_value, "Urgent")

    def test_admin_can_increase_priority(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            session=s,
            data={"priority": "Urgent"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.check_changed_recipeset()

    def test_job_owner_can_waive(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = patch_json(
            get_server_base() + "recipesets/%s" % self.job.recipesets[0].id,
            session=s,
            data={"waived": True},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            recipeset = self.job.recipesets[0]
            self.assertEqual(recipeset.waived, True)
            # https://bugzilla.redhat.com/show_bug.cgi?id=995012
            self.assertEqual(recipeset.activity[0].field_name, "Waived")
            self.assertEqual(recipeset.activity[0].action, "Changed")
            self.assertEqual(recipeset.activity[0].old_value, "False")
            self.assertEqual(recipeset.activity[0].new_value, "True")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1149977
    def test_admin_can_increase_priority_by_tid(self):
        s = requests.Session()
        requests_login(s)
        # by recipe set t_id
        response = patch_json(
            get_server_base() + "recipesets/by-taskspec/%s" % self.job.recipesets[0].t_id,
            session=s,
            data={"priority": "Urgent"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.check_changed_recipeset()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1149977
    def test_admin_can_increase_priority_by_job_tid(self):
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "recipesets/by-taskspec/%s" % self.job.t_id,
            session=s,
            data={"priority": "Urgent"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.check_changed_recipeset()

    # https://bugzilla.redhat.com/show_bug.cgi?id=1497021
    def test_group_member_can_reduce_group_job_priority_by_tid(self):
        with session.begin():
            group = data_setup.create_group()
            group_member = data_setup.create_user(password="member")
            group.add_member(group_member)
            self.job.group = group
        s = requests.Session()
        requests_login(s, user=group_member, password="member")
        response = patch_json(
            get_server_base() + "recipesets/by-taskspec/%s" % self.job.t_id,
            session=s,
            data={"priority": "Low"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            recipeset = self.job.recipesets[0]
            self.assertEqual(recipeset.priority, TaskPriority.low)

    def test_update_containing_no_changes_should_silently_do_nothing(self):
        # PATCH request containing attributes with their existing values
        # should succeed and do nothing, including adding no activity records.
        with session.begin():
            recipeset = self.job.recipesets[0]
            recipeset.priority = TaskPriority.normal
            recipeset.waived = False
            self.assertEqual(recipeset.activity, [])
        s = requests.Session()
        requests_login(s)
        response = patch_json(
            get_server_base() + "recipesets/%s" % recipeset.id,
            session=s,
            data={"priority": "Normal", "waived": False},
        )
        self.assertEqual(response.status_code, 200)
        with session.begin():
            session.expire_all()
            self.assertEqual(recipeset.priority, TaskPriority.normal)
            self.assertEqual(recipeset.waived, False)
            self.assertEqual(recipeset.activity, [])

    def test_anonymous_cannot_update_status(self):
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            data={"status": "Cancelled"},
        )
        self.assertEqual(response.status_code, 401)

    def test_other_users_cannot_update_status(self):
        with session.begin():
            user = data_setup.create_user(password="other")
        s = requests.Session()
        requests_login(s, user=user, password="other")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled"},
        )
        self.assertEqual(response.status_code, 403)

    def test_submission_delegate_cannot_update_status(self):
        # N.B. submission delegate but *not* submitter
        with session.begin():
            submission_delegate = data_setup.create_user(password="password")
            self.owner.submission_delegates[:] = [submission_delegate]
        s = requests.Session()
        requests_login(s, user=submission_delegate, password="password")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled"},
        )
        self.assertEqual(response.status_code, 403)

    def test_cancel_recipeset(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.job.update_status()
            recipeset = self.job.recipesets[0]
            self.assertEqual(recipeset.status, TaskStatus.cancelled)
            # https://bugzilla.redhat.com/show_bug.cgi?id=995012
            self.assertEqual(recipeset.activity[0].field_name, "Status")
            self.assertEqual(recipeset.activity[0].action, "Cancelled")

    def test_submitter_can_cancel(self):
        with session.begin():
            submission_delegate = data_setup.create_user(password="password")
            self.owner.submission_delegates[:] = [submission_delegate]
            self.job.submitter = submission_delegate
        s = requests.Session()
        requests_login(s, user=submission_delegate, password="password")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()

    def test_group_member_can_cancel_in_group_job(self):
        with session.begin():
            other_member = data_setup.create_user(password="other")
            group = data_setup.create_group()
            group.add_member(self.job.owner)
            group.add_member(other_member)
            self.job.group = group
        s = requests.Session()
        requests_login(s, user=other_member, password="other")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled"},
        )
        response.raise_for_status()

    def test_get_recipeset_comments(self):
        with session.begin():
            commenter = data_setup.create_user(user_name="jim")
            self.job.recipesets[0].comments.append(
                RecipeSetComment(
                    user=commenter,
                    created=datetime.datetime(2015, 11, 5, 17, 0, 55),
                    comment="Microsoft and Red Hat to deliver new standard for "
                    "enterprise cloud experiences",
                )
            )
        response = requests.get(
            get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        json = response.json()
        self.assertEqual(len(json["entries"]), 1)
        self.assertEqual(json["entries"][0]["user"]["user_name"], "jim")
        self.assertEqual(json["entries"][0]["created"], "2015-11-05T17:00:55Z")
        self.assertIn("Microsoft", json["entries"][0]["comment"])

    def test_post_recipeset_comment(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
            session=s,
            data={"comment": "we unite on common solutions"},
        )
        response.raise_for_status()
        with session.begin():
            session.expire_all()
            self.assertEqual(len(self.job.recipesets[0].comments), 1)
            self.assertEqual(self.job.recipesets[0].comments[0].user, self.owner)
            self.assertEqual(
                self.job.recipesets[0].comments[0].comment, "we unite on common solutions"
            )
            self.assertEqual(response.json()["id"], self.job.recipesets[0].comments[0].id)

    def test_empty_comment_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
            session=s,
            data={"comment": None},
        )
        self.assertEqual(response.status_code, 400)
        # whitespace-only comment also counts as empty
        response = post_json(
            get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
            session=s,
            data={"comment": " "},
        )
        self.assertEqual(response.status_code, 400)

    def test_cancel_message_is_recorded(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        response = post_json(
            get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
            session=s,
            data={"status": "Cancelled", "msg": "wrong distro"},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        with session.begin():
            session.expire_all()
            results = self.job.recipesets[0].recipes[0].tasks[0].results
            self.assertEqual([result.log for result in results], ["wrong distro"])

    def test_status_must_be_cancelled(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data in (
            {"status": "Completed"},
            {"status": "Bogus"},
            {"msg": "no status"},
            {"status": "Cancelled", "message": "unknown field"},
        ):
            with self.subTest(data=data):
                response = post_json(
                    get_server_base() + "recipesets/%s/status" % self.job.recipesets[0].id,
                    session=s,
                    data=data,
                )
                self.assertEqual(response.status_code, 400)

    def test_invalid_comment_is_rejected(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        for data in ({"comment": "x" * 4001}, {"comment": "hello", "user": "someone"}):
            with self.subTest(data=data):
                response = post_json(
                    get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
                    session=s,
                    data=data,
                )
                self.assertEqual(response.status_code, 400)

    def test_anonymous_cannot_comment(self):
        response = post_json(
            get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id,
            data={"comment": "hello"},
        )
        self.assertEqual(response.status_code, 401)

    def test_any_user_can_comment(self):
        with session.begin():
            user = data_setup.create_user(password="other")
        s = requests.Session()
        requests_login(s, user=user, password="other")
        url = get_server_base() + "recipesets/%s/comments/" % self.job.recipesets[0].id
        response = post_json(url, session=s, data={"comment": "known bug"})
        response.raise_for_status()
        comment = response.json()
        self.assertEqual(comment["comment"], "known bug")
        self.assertEqual(comment["user"]["user_name"], user.user_name)
        self.assertEqual([entry["id"] for entry in s.get(url).json()["entries"]], [comment["id"]])

    def test_missing_recipeset(self):
        s = requests.Session()
        requests_login(s, user=self.owner, password="theowner")
        url = get_server_base() + "recipesets/0"
        for response in (
            s.get(url),
            s.get(url + "/comments/"),
            patch_json(url, session=s, data={"waived": True}),
            post_json(url + "/comments/", session=s, data={"comment": "hello"}),
            post_json(url + "/status", session=s, data={"status": "Cancelled"}),
        ):
            with self.subTest(url=response.url, method=response.request.method):
                self.assertEqual(response.status_code, 404)


class JobListHTTPTest(DatabaseTestCase):
    def setUp(self):
        with session.begin():
            self.owner = data_setup.create_user(password="theowner")
            self.group = data_setup.create_group()
            self.product = data_setup.create_product()
            self.job = data_setup.create_job(
                owner=self.owner,
                group=self.group,
                product=self.product,
                retention_tag="active",
                whiteboard=data_setup.unique_name("some whiteboard%s"),
            )
            self.other_job = data_setup.create_job()

    def get(self, path="jobs/", session=requests, **params):
        response = session.get(
            get_server_base() + path, params=params, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        return response.json()

    def get_ids(self, *args, **params):
        return [entry["id"] for entry in self.get(*args, **params)["entries"]]

    def login(self, user, password):
        s = requests.Session()
        requests_login(s, user=user, password=password)
        return s

    def test_entry(self):
        with session.begin():
            self.job._mark_clean()
            self.job.ttasks, self.job.ntasks, self.job.ptasks = 5, 1, 1
            self.job.wtasks, self.job.ftasks, self.job.ktasks = 1, 1, 0
        (entry,) = self.get(q="id:%s" % self.job.id)["entries"]
        self.assertEqual(
            entry,
            {
                "id": self.job.id,
                "t_id": "J:%s" % self.job.id,
                "whiteboard": self.job.whiteboard,
                "group": self.group.group_name,
                "owner": self.owner.user_name,
                "owner_email": self.owner.email_address,
                "product": self.product.name,
                "retention_tag": "active",
                "task_counts": {"total": 5, "none": 1, "pass": 1, "warn": 1, "fail": 1, "panic": 0},
                "is_dirty": False,
                "status": "New",
                "result": "New",
                "can_cancel": False,
                "can_delete": False,
            },
        )

    def test_permissions(self):
        with session.begin():
            finished_job = data_setup.create_completed_job(owner=self.owner)
        s = self.login(self.owner, "theowner")
        finished, unfinished = self.get("jobs/mine", session=s)["entries"]
        self.assertEqual(finished["id"], finished_job.id)
        self.assertEqual((finished["can_cancel"], finished["can_delete"]), (False, True))
        self.assertEqual((unfinished["can_cancel"], unfinished["can_delete"]), (True, False))

    def test_search(self):
        for query in [
            "J:%s" % self.job.id,
            "group:%s" % self.group.group_name,
            "owner:%s" % self.owner.user_name,
            "owner_email:%s" % self.owner.email_address,
            "product:%s" % self.product.name,
            "retention_tag:active",
            "status:New",
            "result:New",
            'whiteboard:"%s"' % self.job.whiteboard,
        ]:
            ids = self.get_ids(q="id:%s %s" % (self.job.id, query))
            self.assertEqual(ids, [self.job.id], query)
        self.assertEqual(self.get_ids(q="id:%s status:Running" % self.job.id), [])

    def test_job_id_with_prefix(self):
        self.assertEqual(self.get_ids(q=self.job.t_id), [self.job.id])

    def test_text_is_searched_in_the_whiteboard(self):
        text = self.job.whiteboard[2:]
        result = self.get(q=text)
        self.assertEqual([entry["id"] for entry in result["entries"]], [self.job.id])
        self.assertEqual(result["q"], text)

    def test_negative_search_includes_jobs_without_a_value(self):
        for query in ["-group:%s" % self.group.group_name, "-product:%s" % self.product.name]:
            self.assertEqual(
                self.get_ids(q="id:%s %s" % (self.other_job.id, query)), [self.other_job.id], query
            )
            self.assertEqual(self.get_ids(q="id:%s %s" % (self.job.id, query)), [], query)

    def test_negative_search_includes_jobs_without_a_whiteboard(self):
        with session.begin():
            self.other_job.whiteboard = None
        self.assertEqual(
            self.get_ids(q="id:%s -whiteboard:foo" % self.other_job.id), [self.other_job.id]
        )

    def test_search_for_empty_whiteboards(self):
        for whiteboard in (None, ""):
            with session.begin():
                self.other_job.whiteboard = whiteboard
            query = "id:[%s TO %s]" % tuple(sorted([self.job.id, self.other_job.id]))
            self.assertEqual(self.get_ids(q=query + " -whiteboard:*"), [self.other_job.id])
            self.assertEqual(self.get_ids(q=query + " whiteboard:*"), [self.job.id])

    def test_sorting(self):
        with session.begin():
            self.other_job.owner = self.owner
        s = self.login(self.owner, "theowner")
        self.assertEqual(self.get_ids("jobs/mine", session=s), [self.other_job.id, self.job.id])
        for column in ["id", "whiteboard", "group", "owner", "product", "status", "result"]:
            result = self.get("jobs/mine", session=s, sort_by=column, order="asc")
            self.assertEqual(result["sort_by"], column)
            self.assertEqual(len(result["entries"]), 2)
        self.assertEqual(
            self.get_ids("jobs/mine", session=s, sort_by="group", order="desc"),
            [self.job.id, self.other_job.id],
        )

    def test_deleted_jobs_are_left_out(self):
        with session.begin():
            job = data_setup.create_completed_job()
            job.deleted = utcnow()
        self.assertEqual(self.get_ids(q="id:%s" % job.id), [])

    def test_my_jobs(self):
        with session.begin():
            submitted_job = data_setup.create_job(submitter=self.owner)
        s = self.login(self.owner, "theowner")
        self.assertEqual(self.get_ids("jobs/mine", session=s), [submitted_job.id, self.job.id])

    def test_my_group_jobs(self):
        with session.begin():
            member = data_setup.create_user(password="member")
            self.group.add_member(member)
            loner = data_setup.create_user(password="loner")
        s = self.login(member, "member")
        self.assertEqual(self.get_ids("jobs/mygroups", session=s), [self.job.id])
        s = self.login(loner, "loner")
        self.assertEqual(self.get_ids("jobs/mygroups", session=s), [])

    def test_my_lists_need_login(self):
        for path in ["jobs/mine", "jobs/mygroups"]:
            response = requests.get(
                get_server_base() + path, headers={"Accept": "application/json"}
            )
            self.assertEqual(response.status_code, 401)


class JobSubmitHTTPTest(DatabaseTestCase):
    job_xml = """<?xml version="1.0" encoding="utf-8"?>
        <job>
            <whiteboard>submitted \u044f</whiteboard>
            <recipeSet>
                <recipe>
                    <distroRequires>
                        <distro_name op="=" value="BlueShoeLinux5-5"/>
                    </distroRequires>
                    <hostRequires/>
                    <task name="/distribution/check-install"/>
                    %s
                </recipe>
            </recipeSet>
        </job>"""

    def setUp(self):
        with session.begin():
            self.user = data_setup.create_user(password="password")
        self.session = requests.Session()
        requests_login(self.session, user=self.user, password="password")

    def submit(self, xml, content_type="application/xml", **params):
        return self.session.post(
            get_server_base() + "jobs/",
            params=params,
            data=xml.encode("utf8"),
            headers={"Content-Type": content_type},
        )

    def assert_no_job(self):
        with session.begin():
            self.assertEqual(Job.query.filter(Job.owner == self.user).count(), 0)

    def test_submit(self):
        response = self.submit(self.job_xml % "")
        self.assertEqual(response.status_code, 201, response.text)
        with session.begin():
            job = Job.query.filter(Job.owner == self.user).one()
            self.assertEqual(response.json(), {"id": job.id, "t_id": job.t_id})
            self.assertEqual(response.headers["Location"], get_server_base() + "jobs/%s" % job.id)
            self.assertEqual(job.whiteboard, "submitted \u044f")
            self.assertEqual(job.submitter, self.user)

    def test_schema_errors(self):
        xml = self.job_xml % "<brokenElement/>"
        response = self.submit(xml)
        self.assertEqual(response.status_code, 400)
        errors = response.json()["errors"]
        self.assertTrue(errors)
        for error in errors:
            self.assertEqual(sorted(error), ["column", "line", "message"])
        self.assert_no_job()
        response = self.submit(xml, ignore_validation_errors="true")
        self.assertEqual(response.status_code, 201, response.text)

    def test_invalid_jobs(self):
        for xml, message in [
            ("<job>", ""),
            ("", ""),
            (
                '<!DOCTYPE job [<!ENTITY x SYSTEM "file:///etc/passwd">]><job>&x;</job>',
                "not permitted",
            ),
            (
                (self.job_xml % "").replace("<job>", '<job user="nobody">'),
                "nobody is not a valid user name",
            ),
        ]:
            response = self.submit(xml)
            self.assertEqual(response.status_code, 400, xml)
            self.assertIn("Failed to import job because of: ", response.text)
            self.assertIn(message, response.text)
        self.assert_no_job()

    def test_values_which_do_not_fit_in_the_database(self):
        for xml, column in [
            (
                (self.job_xml % "").replace("<recipe>", '<recipe ks_meta="%s">' % ("a" * 1025)),
                "ks_meta",
            ),
            (self.job_xml % ("<kickstart>%s</kickstart>" % ("a" * 65536)), "kickstart"),
        ]:
            response = self.submit(xml)
            self.assertEqual(response.status_code, 400, response.text)
            self.assertIn("Data too long for column '%s'" % column, response.json()["detail"])
            self.assertNotIn("INSERT INTO", response.text)
        self.assert_no_job()

    def test_invalid_reservation_time(self):
        for duration, message in [
            (0, "Reservation time must be at least 1 second"),
            (-5, "Reservation time must be at least 1 second"),
            (99 * 60 * 60 + 1, "Reservation time exceeds maximum time of 99 hours"),
        ]:
            response = self.submit(self.job_xml % ('<reservesys duration="%s"/>' % duration))
            self.assertEqual(response.status_code, 400)
            self.assertIn(message, response.text)
        self.assert_no_job()

    def test_needs_xml_content_type(self):
        response = self.submit(self.job_xml % "", content_type="text/plain")
        self.assertEqual(response.status_code, 415)
        self.assert_no_job()

    def test_needs_login(self):
        self.session = requests.Session()
        self.assertEqual(self.submit(self.job_xml % "").status_code, 401)
