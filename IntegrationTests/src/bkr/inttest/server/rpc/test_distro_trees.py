# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.inttest import data_setup
from bkr.inttest.server.rpc import XmlRpcTestCase
from bkr.server.database import session
from bkr.server.model import LabControllerDistroTree


class DistroTreesFilterXmlRpcTest(XmlRpcTestCase):
    def setUp(self):
        self.server = self.get_server()

    def test_filtering_by_lab_controller(self):
        with session.begin():
            good_lc = data_setup.create_labcontroller()
            bad_lc = data_setup.create_labcontroller()
            distro_tree_in = data_setup.create_distro_tree()
            distro_tree_out = data_setup.create_distro_tree()
            session.flush()
            distro_tree_in.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=good_lc, url="http://notimportant")
            ]
            distro_tree_out.lab_controller_assocs[:] = [
                LabControllerDistroTree(lab_controller=bad_lc, url="http://notimportant")
            ]
        distro_trees = self.server.distrotrees.filter({"labcontroller": good_lc.fqdn})
        self.assertTrue(
            distro_tree_in.id in [d["distro_tree_id"] for d in distro_trees], distro_trees
        )
        self.assertTrue(
            distro_tree_out.id not in [d["distro_tree_id"] for d in distro_trees], distro_trees
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=839820
    def test_xml_filter(self):
        with session.begin():
            distro_trees_in = [
                data_setup.create_distro_tree(distro_tags=["MYTAG1"]),
                data_setup.create_distro_tree(distro_tags=["MYTAG2"]),
            ]
            distro_tree_out = data_setup.create_distro_tree(distro_tags=["MYTAG3"])
        distro_trees = self.server.distrotrees.filter(
            {
                "xml": """
            <or>
                <distro_tag value="MYTAG1" />
                <distro_tag value="MYTAG2" />
            </or>
            """
            }
        )
        returned_ids = set(dt["distro_tree_id"] for dt in distro_trees)
        self.assertEqual(returned_ids, set(dt.id for dt in distro_trees_in))
