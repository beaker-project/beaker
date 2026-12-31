# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.


from bkr.inttest import data_setup
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server.database import session


class TestJobDelete(XmlRpcTestCase):
    @classmethod
    def setUpClass(cls):
        with session.begin():
            cls.product_one = data_setup.create_product()
            cls.product_two = data_setup.create_product()
            cls.distro_tree = data_setup.create_distro_tree(osmajor="customosmajor")
            cls.password = "password"
            cls.user = data_setup.create_user(password=cls.password)
            cls.active_job = data_setup.create_completed_job(
                retention_tag="active",
                owner=cls.user,
                product=cls.product_one,
                distro_tree=cls.distro_tree,
            )
            cls.audit_job = data_setup.create_completed_job(
                retention_tag="audit", product=cls.product_two, owner=cls.user
            )
        cls.server = cls.get_server()
        cls.server.auth.login_password(cls.user.user_name, cls.password)

    def test_by_tag(self):
        output = self.server.jobs.delete_jobs(
            [], [self.active_job.retention_tag.tag], None, None, True, None
        )
        if self.audit_job.t_id in output:
            self.fail("Found %s when deleting by 'active'" % self.audit_job.t_id)
        if self.active_job.t_id not in output:
            self.fail("Did not find %s when deleting by 'active'" % self.active_job.t_id)

    def test_by_product(self):
        output = self.server.jobs.delete_jobs([], None, None, None, True, [self.product_one.name])
        if self.audit_job.t_id in output:
            self.fail(
                "Found %s when deleting by '%s'" % (self.audit_job.t_id, self.product_one.name)
            )
        if self.active_job.t_id not in output:
            self.fail(
                "Did not find %s when deleting by '%s'"
                % (self.active_job.t_id, self.product_one.name)
            )

    def test_by_family(self):
        output = self.server.jobs.delete_jobs([], None, None, "customosmajor", True, None)
        if self.audit_job.t_id in output:
            self.fail("Found %s when deleting by family" % self.audit_job.t_id)
        if self.active_job.t_id not in output:
            self.fail("Did not find %s when deleting by family" % (self.active_job.t_id))

    def test_by_job(self):
        output = self.server.jobs.delete_jobs(
            [self.audit_job.t_id, self.active_job.t_id], None, None, None, True, None
        )
        if self.audit_job.t_id not in output:
            self.fail("Did not find %s by family job-id" % self.audit_job.t_id)
        if self.active_job.t_id not in output:
            self.fail("Did not find %s when deleting by job-id" % (self.active_job.t_id))

    @classmethod
    def tearDownClass(cls):
        pass
