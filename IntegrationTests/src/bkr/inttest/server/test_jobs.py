# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import datetime
from importlib.resources import files

import lxml.etree

from bkr.common.helpers import ensure_str
from bkr.inttest import DatabaseTestCase, data_setup, get_server_base
from bkr.server.core.errors import InvalidError
from bkr.server.database import session
from bkr.server.jobs.service import submit_job
from bkr.server.jobs.xml import parse_job_xml


class TestJobsController(DatabaseTestCase):
    maxDiff = None

    def setUp(self):
        session.begin()

        self.user = data_setup.create_user(
            user_name="test-job-owner", email_address="test-job-owner@example.com"
        )
        group = data_setup.create_group(group_name="somegroup")
        group.add_member(self.user)
        data_setup.create_product(product_name="the_product")
        session.flush()

    def tearDown(self):
        session.rollback()

    def test_uploading_job_without_recipeset_raises_exception(self):
        xmljob = lxml.etree.fromstring("""
            <job>
                <whiteboard>job with norecipesets</whiteboard>
            </job>
            """)
        self.assertRaises(
            InvalidError, lambda: submit_job(session, parse_job_xml(xmljob), self.user)
        )

    def test_uploading_job_with_invalid_hostRequires_raises_exception(self):
        xmljob = lxml.etree.fromstring("""
            <job>
                <whiteboard>job with invalid hostRequires</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                            <memory op=">=" value="500MB" />
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE">
                            <params/>
                        </task>
                    </recipe>
                </recipeSet>
            </job>
            """)
        self.assertRaises(
            InvalidError, lambda: submit_job(session, parse_job_xml(xmljob), self.user)
        )

    def test_job_xml_can_be_roundtripped(self):
        # Ideally the logic for parsing job XML into a Job instance would live in model code,
        # so that this test doesn't have to go through the web layer...
        complete_job_xml = files("bkr.inttest").joinpath("complete-job.xml").read_bytes()
        xmljob = lxml.etree.fromstring(complete_job_xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        roundtripped_xml = ensure_str(
            lxml.etree.tostring(job.to_xml(clone=True), pretty_print=True, encoding="utf8")
        )
        self.assertMultiLineEqual(roundtripped_xml, ensure_str(complete_job_xml))

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_job_with_custom_distro_without_optional_attributes_can_be_roundtripped(self):
        complete_job_xml = """
                    <job>
                        <whiteboard>
                            so pretty
                        </whiteboard>
                        <recipeSet>
                            <recipe>
                                <distro>
                                    <tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/"/>
                                    <initrd url="pxeboot/initrd"/>
                                    <kernel url="pxeboot/vmlinuz"/>
                                    <arch value="i386"/>
                                    <osversion major="RedHatEnterpriseLinux7"/>
                                </distro>
                                <hostRequires/>
                                <task name="/distribution/check-install"/>
                            </recipe>
                        </recipeSet>
                    </job>
                """
        xmljob = lxml.etree.fromstring(complete_job_xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        roundtripped_xml = ensure_str(
            lxml.etree.tostring(job.to_xml(clone=True), pretty_print=True, encoding="utf8")
        )
        self.assertIn(
            '<tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/"/>',
            roundtripped_xml,
        )
        self.assertIn('<initrd url="pxeboot/initrd"/>', roundtripped_xml)
        self.assertIn('<kernel url="pxeboot/vmlinuz"/>', roundtripped_xml)
        self.assertIn('<arch value="i386"/>', roundtripped_xml)
        self.assertIn('<osversion major="RedHatEnterpriseLinux7" minor="0"/>', roundtripped_xml)

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_job_with_custom_distro_with_image_url_can_be_roundtripped(self):
        complete_job_xml = """
                    <job>
                        <whiteboard>
                            so pretty
                        </whiteboard>
                        <recipeSet>
                            <recipe>
                                <distro>
                                    <tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/aarch64/os/"/>
                                    <initrd url="pxeboot/initrd"/>
                                    <kernel url="pxeboot/vmlinuz"/>
                                    <image  url="EFI/BOOT/grubaa64.efi"/>
                                    <arch value="aarch64"/>
                                    <osversion major="RedHatEnterpriseLinux8"/>
                                </distro>
                                <hostRequires/>
                                <task name="/distribution/check-install"/>
                            </recipe>
                        </recipeSet>
                    </job>
                """
        xmljob = lxml.etree.fromstring(complete_job_xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        roundtripped_xml = ensure_str(
            lxml.etree.tostring(job.to_xml(clone=True), pretty_print=True, encoding="utf8")
        )
        self.assertIn(
            '<tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/aarch64/os/"/>',
            roundtripped_xml,
        )
        self.assertIn('<initrd url="pxeboot/initrd"/>', roundtripped_xml)
        self.assertIn('<kernel url="pxeboot/vmlinuz"/>', roundtripped_xml)
        self.assertIn('<image url="EFI/BOOT/grubaa64.efi"/>', roundtripped_xml)
        self.assertIn('<arch value="aarch64"/>', roundtripped_xml)
        self.assertIn('<osversion major="RedHatEnterpriseLinux8" minor="0"/>', roundtripped_xml)

    def test_complete_job_results(self):
        complete_job_xml = files("bkr.inttest").joinpath("complete-job.xml").read_bytes()
        xmljob = lxml.etree.fromstring(complete_job_xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        session.flush()

        # Complete the job, filling in values to match what's hardcoded in
        # complete-job-results.xml...
        recipe = job.recipesets[0].recipes[0]
        guestrecipe = recipe.guests[0]
        data_setup.mark_recipe_running(
            recipe,
            fqdn="system.test-complete-job-results",
            start_time=datetime.datetime(2016, 1, 31, 23, 0, 0),
            install_started=datetime.datetime(2016, 1, 31, 23, 0, 1),
            install_finished=datetime.datetime(2016, 1, 31, 23, 0, 2),
            postinstall_finished=datetime.datetime(2016, 1, 31, 23, 0, 3),
            task_start_time=datetime.datetime(2016, 1, 31, 23, 0, 4),
        )
        data_setup.mark_recipe_complete(
            guestrecipe,
            fqdn="guest.test-complete-job-results",
            mac_address="ff:ff:ff:00:00:00",
            start_time=datetime.datetime(2016, 1, 31, 23, 30, 0),
            install_started=datetime.datetime(2016, 1, 31, 23, 30, 1),
            install_finished=datetime.datetime(2016, 1, 31, 23, 30, 2),
            postinstall_finished=datetime.datetime(2016, 1, 31, 23, 30, 3),
            finish_time=datetime.datetime(2016, 1, 31, 23, 30, 4),
        )
        data_setup.mark_recipe_complete(
            recipe,
            only=True,
            start_time=datetime.datetime(2016, 1, 31, 23, 0, 4),
            finish_time=datetime.datetime(2016, 1, 31, 23, 59, 0),
        )
        recipe.installation.rendered_kickstart.url = "http://example.com/recipe.ks"
        guestrecipe.installation.rendered_kickstart.url = "http://example.com/guest.ks"
        session.flush()
        # Hack up the database ids... This will fail if it's flushed, but it's
        # the easiest way to make them match the expected values.
        job.id = 1
        job.recipesets[0].id = 1
        recipe.id = 1
        guestrecipe.id = 2
        recipe.tasks[0].id = 1
        recipe.tasks[1].id = 2
        guestrecipe.tasks[0].id = 3
        guestrecipe.tasks[0].results[0].id = 1
        recipe.tasks[0].results[0].id = 2
        recipe.tasks[1].results[0].id = 3

        expected_results_xml = ensure_str(
            files("bkr.inttest").joinpath("complete-job-results.xml").read_bytes()
        )
        expected_results_xml = expected_results_xml.replace(
            "${BEAKER_SERVER_BASE_URL}", get_server_base()
        )
        actual_results_xml = ensure_str(
            lxml.etree.tostring(job.to_xml(clone=False), pretty_print=True, encoding="utf8")
        )
        self.assertMultiLineEqual(expected_results_xml, actual_results_xml)

    def test_does_not_fail_when_whiteboard_empty(self):
        xml = """
            <job>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5"/>
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
        """
        xmljob = lxml.etree.fromstring(xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertEqual(job.whiteboard, "")

    def test_creates_taskpackages_successfully(self):
        # Note: installPackage is deprecated but we still provide backwards compatibility
        xml = """
        <job>
            <recipeSet>
                <recipe>
                    <distroRequires>
                        <distro_name op="=" value="BlueShoeLinux5-5"/>
                    </distroRequires>
                    <hostRequires/>
                    <installPackage>libbeer</installPackage>
                    <task name="/distribution/check-install" role="STANDALONE"/>
                </recipe>
            </recipeSet>
        </job>
        """
        xmljob = lxml.etree.fromstring(xml)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertListEqual(
            ["libbeer"], [x.package for x in job.recipesets[0].recipes[0].custom_packages]
        )

    def test_package_with_trailing_space_is_added_once(self):
        xmljob = lxml.etree.fromstring("""
        <job>
            <recipeSet>
                <recipe>
                    <distroRequires>
                        <distro_name op="=" value="BlueShoeLinux5-5"/>
                    </distroRequires>
                    <hostRequires/>
                    <packages>
                        <package name="libbeer"/>
                        <package name="libbeer "/>
                    </packages>
                    <task name="/distribution/check-install" role="STANDALONE"/>
                </recipe>
            </recipeSet>
        </job>
        """)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertEqual(len(job.recipesets[0].recipes[0].custom_packages), 1)

    def test_upload_xml_catches_invalid_xml(self):
        """We want that invalid Job XML is caught in the validation step."""
        xmljob = lxml.etree.fromstring("""
            <job>
                <whriteboard>job with arbitrary XML in namespaces</whriteboard>
                <recipeSet>
                    <rawcipe>
                        <distroRequires>
                            <distro_name />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </rawcipe>
                </recipeSet>
            </job>
        """)
        self.assertRaises(
            InvalidError, lambda: submit_job(session, parse_job_xml(xmljob), self.user)
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1112131
    def test_preserves_arbitrary_XML_elements_in_namespace(self):
        complete_job_xml = str(files("bkr.inttest").joinpath("complete-job.xml"))
        with open(complete_job_xml) as f:
            contents = f.read()
            xmljob = lxml.etree.fromstring(contents)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        tree = job.to_xml(clone=True)
        self.assertEqual(2, len(tree.xpath("*[namespace-uri()]")))
        self.assertEqual(
            '<b:option xmlns:b="http://example.com/bar">--foobar arbitrary</b:option>',
            ensure_str(lxml.etree.tostring(tree.xpath("*[namespace-uri()]")[0], encoding="utf8")),
        )
        self.assertEqual(
            '<f:test xmlns:f="http://example.com/foo">unicode text: heißer Шис</f:test>'.encode(),
            lxml.etree.tostring(tree.xpath("*[namespace-uri()]")[1], encoding="utf8"),
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1295642
    def test_parses_reservesys(self):
        xmljob = lxml.etree.fromstring("""
            <job>
                <whriteboard>job with reservesys</whriteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires/> <hostRequires/>
                        <task name="/distribution/check-install"/>
                        <reservesys/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertEqual(job.recipesets[0].recipes[0].reservation_request.duration, 86400)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1295642
    def test_parses_reservesys_with_duration(self):
        xmljob = lxml.etree.fromstring("""
            <job>
                <whriteboard>job with reservesys with duration</whriteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires/> <hostRequires/>
                        <task name="/distribution/check-install"/>
                        <reservesys duration="600"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertEqual(job.recipesets[0].recipes[0].reservation_request.duration, 600)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1302857
    def test_strips_whitespace_from_whiteboard(self):
        xmljob = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires/> <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(xmljob), self.user)
        self.assertEqual(job.whiteboard, "so pretty")

    # https://bugzilla.redhat.com/show_bug.cgi?id=911515
    def test_distro_metadata_stored_at_job_submission_time_for_user_defined_distro(self):
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/"/>
                            <initrd url="pxeboot/initrd"/>
                            <kernel url="pxeboot/vmlinuz"/>
                            <arch value="i386"/>
                            <osversion major="RedHatEnterpriseLinux7" minor="4"/>
                            <name value="MyCustomLinux1.0"/>
                            <variant value="Server"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(jobxml), self.user)
        recipe = job.recipesets[0].recipes[0]
        self.assertEqual(
            recipe.installation.tree_url,
            "ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/",
        )
        self.assertEqual(recipe.installation.initrd_path, "pxeboot/initrd")
        self.assertEqual(recipe.installation.kernel_path, "pxeboot/vmlinuz")
        self.assertEqual(recipe.installation.arch.arch, "i386")
        self.assertEqual(recipe.installation.distro_name, "MyCustomLinux1.0")
        self.assertEqual(recipe.installation.osmajor, "RedHatEnterpriseLinux7")
        self.assertEqual(recipe.installation.osminor, "4")
        self.assertEqual(recipe.installation.variant, "Server")
        self.assertEqual(recipe.distro_requires, None)

    def test_distro_metadata_stored_at_job_submission_time_for_traditional_distro(self):
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(jobxml), self.user)
        recipe = job.recipesets[0].recipes[0]
        self.assertIsNone(recipe.installation.tree_url)
        self.assertIsNone(recipe.installation.initrd_path)
        self.assertIsNone(recipe.installation.kernel_path)
        self.assertIsNone(recipe.installation.image_path)
        self.assertEqual(recipe.installation.arch.arch, "i386")
        self.assertEqual(recipe.installation.distro_name, "BlueShoeLinux5-5")
        self.assertEqual(recipe.installation.osmajor, "BlueShoeLinux5")
        self.assertEqual(recipe.installation.osminor, "9")
        self.assertEqual(recipe.installation.variant, "Server")
        self.assertNotEqual(recipe.distro_requires, None)

    def test_unknown_arch_in_user_defined_distro_throws_exception(self):
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/"/>
                            <initrd url="pxeboot/initrd"/>
                            <kernel url="pxeboot/vmlinuz"/>
                            <arch value="idontexist"/>
                            <osversion major="RedHatEnterpriseLinux7" minor="4"/>
                            <name value="MyCustomLinux1.0"/>
                            <variant value="Server"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        with self.assertRaisesRegex(InvalidError, "No arch matches"):
            submit_job(session, parse_job_xml(jobxml), self.user)

    def test_osminor_defaults_to_zero_when_not_provided_in_distro_metadata(self):
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="ftp://dummylab.example.com/distros/MyCustomLinux1.0/Server/i386/os/"/>
                            <initrd url="pxeboot/initrd"/>
                            <kernel url="pxeboot/vmlinuz"/>
                            <arch value="i386"/>
                            <osversion major="RedHatEnterpriseLinux7"/>
                            <name value="MyCustomLinux1.0"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        job = submit_job(session, parse_job_xml(jobxml), self.user)
        recipe = job.recipesets[0].recipes[0]
        self.assertEqual(recipe.installation.osminor, "0")

    def test_required_attributes_throw_exception_when_empty(self):
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="some/random/tree"/>
                            <kernel url="some/kernel"/>
                            <arch value="i386"/>
                            <osversion major=""/>
                            <name value="MyCustomLinux1.0"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        with self.assertRaisesRegex(InvalidError, "<initrd/> element is required"):
            submit_job(session, parse_job_xml(jobxml), self.user)
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="some/random/tree"/>
                            <initrd url="some/random/initrd"/>
                            <arch value="i386"/>
                            <osversion major=""/>
                            <name value="MyCustomLinux1.0"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        with self.assertRaisesRegex(InvalidError, "<kernel/> element is required"):
            submit_job(session, parse_job_xml(jobxml), self.user)
        jobxml = lxml.etree.fromstring("""
            <job>
                <whiteboard>
                    so pretty
                </whiteboard>
                <recipeSet>
                    <recipe>
                        <distro>
                            <tree url="/some/random/tree"/>
                            <initrd url="/some/random/initrd"/>
                            <kernel url="/some/random/kernel"/>
                            <arch value="i386"/>
                            <name value="MyCustomLinux1.0"/>
                        </distro>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
        """)
        with self.assertRaisesRegex(InvalidError, "<osmajor/> element is required"):
            submit_job(session, parse_job_xml(jobxml), self.user)
