# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

import tempfile
import time
from importlib.resources import files

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from bkr.inttest import data_setup, get_server_base, with_transaction
from bkr.inttest.assertions import wait_for_condition
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    BootstrapSelect,
    click_menu_item,
    is_text_present,
    login,
    logout,
)
from bkr.server.database import session
from bkr.server.model import (
    GuestRecipe,
    Job,
    Product,
    RecipeSetComment,
    RetentionTag,
    TaskPriority,
    TaskStatus,
)


class TestViewJob(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def go_to_job_page(self, job, recipeset=None):
        url = get_server_base() + "jobs/%s" % job.id
        if recipeset:
            url += "#set%s" % recipeset.id
        self.browser.get(url)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1362596
    def test_recipe_summary(self):
        with session.begin():
            job = data_setup.create_completed_job(
                recipe_whiteboard="thewhiteboard",
                role="SERVERS",
                distro_name="RHEL-6.8",
                variant="ComputeNode",
                arch="x86_64",
                fqdn="test-recipe-summary.example.invalid",
            )
            recipe = job.recipesets[0].recipes[0]
        b = self.browser
        self.go_to_job_page(job)
        recipe_row = b.find_element(
            By.XPATH,
            '//table[contains(@class, "job-recipes")]/tbody'
            '/tr[td/a[@class="recipe-id" and string(.)="R:%s"]]' % recipe.id,
        )
        self.assertEqual(
            recipe_row.find_element(By.XPATH, './/span[@class="recipe-whiteboard"]').text,
            "thewhiteboard",
        )
        self.assertEqual(
            recipe_row.find_element(By.XPATH, './/span[@class="recipe-role"]').text, "Role: SERVERS"
        )
        self.assertEqual(
            recipe_row.find_element(By.XPATH, './/span[@class="recipe-distro"]').text,
            "RHEL-6.8 ComputeNode x86_64",
        )
        self.assertEqual(
            recipe_row.find_element(By.XPATH, './/span[@class="recipe-resource"]').text,
            "test-recipe-summary.example.invalid",
        )

    def test_group_job(self):
        with session.begin():
            user = data_setup.create_user()
            group = data_setup.create_group()
            job = data_setup.create_job(group=group)
        b = self.browser
        self.go_to_job_page(job)
        b.find_element(By.LINK_TEXT, job.group.group_name).click()
        b.find_element(By.XPATH, './/h1[normalize-space(text())="%s"]' % group.group_name)

    def test_job_owner_sees_edit_button(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]')

    def test_group_member_sees_edit_button_for_group_job(self):
        with session.begin():
            group = data_setup.create_group()
            job_owner = data_setup.create_user()
            group_member = data_setup.create_user(password="group_member")
            group.add_member(job_owner)
            group.add_member(group_member)
            job = data_setup.create_job(owner=job_owner, group=group)
        b = self.browser
        login(b, user=group_member.user_name, password="group_member")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]')

    def test_other_user_does_not_see_edit_button(self):
        with session.begin():
            other_user = data_setup.create_user(password="other_user")
            job = data_setup.create_job()
        b = self.browser
        login(b, user=other_user.user_name, password="other_user")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//body[not(.//button[normalize-space(string(.))="Edit"])]')

    def test_edit_cc_list(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            job = data_setup.create_job(owner=user, cc=["laika@mir.su", "tereshkova@kosmonavt.su"])
        b = self.browser
        login(b, user=user.user_name, password="password")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        input = modal.find_element(By.NAME, "cc")
        self.assertEqual(input.get_attribute("value"), "laika@mir.su; tereshkova@kosmonavt.su")
        input.clear()
        input.send_keys("tereshkova@kosmonavt.su; gagarin@kosmonavt.su")
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(job.cc, ["gagarin@kosmonavt.su", "tereshkova@kosmonavt.su"])

    def test_edit_job_whiteboard(self):
        with session.begin():
            user = data_setup.create_user(password="asdf")
            job = data_setup.create_job(owner=user)
        b = self.browser
        login(b, user=user.user_name, password="asdf")
        self.go_to_job_page(job)
        new_whiteboard = "new whiteboard value %s" % int(time.time())
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        textarea = modal.find_element(By.NAME, "whiteboard")
        self.assertEqual(textarea.get_attribute("value"), job.whiteboard)
        textarea.clear()
        textarea.send_keys(new_whiteboard)
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(By.XPATH, '//div[@class="job-whiteboard"]/p[text()="%s"]' % new_whiteboard)
        with session.begin():
            session.refresh(job)
            self.assertEqual(job.whiteboard, new_whiteboard)

    def test_change_product(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(
                owner=job_owner, retention_tag="active", product=data_setup.create_product()
            )
            new_product = data_setup.create_product()
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        BootstrapSelect(modal.find_element(By.NAME, "product")).select_by_visible_text(
            new_product.name
        )
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(job.product, new_product)

    def test_change_retention_tag(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner, retention_tag="scratch")
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        BootstrapSelect(modal.find_element(By.NAME, "retention_tag")).select_by_visible_text(
            "60days"
        )
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(job.retention_tag.tag, "60days")

    # https://bugzilla.redhat.com/show_bug.cgi?id=1022333
    def test_change_retention_tag_clearing_product(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(
                owner=job_owner, retention_tag="active", product=data_setup.create_product()
            )
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        BootstrapSelect(modal.find_element(By.NAME, "retention_tag")).select_by_visible_text(
            "scratch"
        )
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(job.retention_tag.tag, "scratch")
            self.assertEqual(job.product, None)

    # https://bugzilla.redhat.com/show_bug.cgi?id=662703
    def test_product_dropdown_is_sorted(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(
                owner=job_owner, retention_tag="audit", product=data_setup.create_product()
            )
            product_before = data_setup.create_product("aardvark")
            product_after = data_setup.create_product("zebra")
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        options = BootstrapSelect(modal.find_element(By.NAME, "product")).options
        before_pos = options.index(product_before.name)
        after_pos = options.index(product_after.name)
        self.assertLess(before_pos, after_pos)

    def test_cancel_job(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH, '//div[@class="page-header"]//button[normalize-space(string(.))="Cancel"]'
        ).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "message").send_keys("lecnac")
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(
            By.XPATH,
            '//div[@class="page-header"]//button[normalize-space(string(.))="Cancelling\u2026"]',
        )
        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(job.status, TaskStatus.cancelled)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1335370
    def test_cancel_job_submission_ctrl_enter(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH, '//div[@class="page-header"]//button[normalize-space(string(.))="Cancel"]'
        ).click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "message").send_keys(
            "LEEEEEEROY, JENKINS" + Keys.CONTROL + Keys.ENTER
        )
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        b.find_element(
            By.XPATH,
            '//div[@class="page-header"]//button[normalize-space(string(.))="Cancelling\u2026"]',
        )
        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(job.status, TaskStatus.cancelled)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1346115
    def test_ctrl_enter_submit_posts_once(self):
        with session.begin():
            job = data_setup.create_completed_job()
            # no special permissions required to comment
            user = data_setup.create_user(password="theuser")
        comment_text = "at least i have chicken"
        b = self.browser
        login(b, user=user.user_name, password="theuser")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH, '//td[@class="recipeset-comments"]/div/a[@class="comments-link"]'
        ).click()
        popover = b.find_element(By.CLASS_NAME, "popover")
        popover.find_element(By.NAME, "comment").send_keys(comment_text + Keys.CONTROL + Keys.ENTER)
        # check the commit is submitted to comments list, textarea is cleared
        popover.find_element(
            By.XPATH,
            '//div[@class="comments"]//div[@class="comment"]/p[2][text()="%s"]' % comment_text,
        )
        self.assertEqual(popover.find_element(By.NAME, "comment").text, "")
        with session.begin():
            self.assertEqual(len(job.recipesets[0].comments), 1)

    def test_cancel_recipeset(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Cancel"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "message").send_keys("lecnac")
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Cancelling\u2026"]')
        with session.begin():
            session.expire_all()
            job.update_status()
            self.assertEqual(recipeset.status, TaskStatus.cancelled)

    def test_can_change_mind_about_cancelling_recipeset(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            '//button[normalize-space(string(.))="Cancel"]' % recipeset.t_id,
        ).click()
        b.find_element(By.CLASS_NAME, "modal").find_element(
            By.XPATH, './/button[text()="Don\u2019t cancel"]'
        ).click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(recipeset.recipes[0].tasks[0].status, TaskStatus.new)

    def test_change_recipeset_priority(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Priority"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/button[normalize-space(string(.))="Low"]').click()
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        with session.begin():
            session.expire_all()
            self.assertEqual(recipeset.priority, TaskPriority.low)

    # https://bugzilla.redhat.com/show_bug.cgi?id=980711
    def test_priority_button_visible_on_job_complete(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_completed_job(owner=job_owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Priority"]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=980711
    def test_on_job_complete_priority_settings_are_disabled_except_current_value(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_completed_job(owner=job_owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=job_owner.user_name, password="owner")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Priority"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(
            By.XPATH, './/button[normalize-space(string(.))="Normal"][contains(@disabled, "")]'
        )
        modal.find_element(
            By.XPATH, './/button[normalize-space(string(.))="Low"][contains(@disabled, "disabled")]'
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=881387
    def test_guestrecipes_appear_after_host(self):
        with session.begin():
            # hack to force the GuestRecipe to be inserted first
            guest = data_setup.create_recipe(cls=GuestRecipe)
            job = data_setup.create_job_for_recipes([guest])
            session.flush()
            host = data_setup.create_recipe()
            job.recipesets[0].recipes.append(host)
            host.guests.append(guest)
            session.flush()
            self.assertTrue(guest.id < host.id)
        b = self.browser
        self.go_to_job_page(job)
        recipe_order = [elem.text for elem in b.find_elements(By.XPATH, '//a[@class="recipe-id"]')]
        self.assertEqual(recipe_order, [host.t_id, guest.t_id])

    # https://bugzilla.redhat.com/show_bug.cgi?id=995012
    def test_job_activities_view(self):
        with session.begin():
            job_owner = data_setup.create_user(password="owner")
            job = data_setup.create_job(owner=job_owner)
            job.record_activity(
                user=job_owner, service="test", field="test", action="change", old="old", new="new"
            )
        login(self.browser, user=job_owner.user_name, password="owner")
        b = self.browser
        self.go_to_job_page(job)
        b.find_element(By.LINK_TEXT, "(Job activity)").click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        activity_row = modal.find_element(By.XPATH, ".//table/tbody/tr[1]")
        activity_row.find_element(By.XPATH, './td[2][text()="%s"]' % "test")
        activity_row.find_element(By.XPATH, './td[4][text()="%s"]' % job.t_id)
        activity_row.find_element(By.XPATH, './td[6][text()="%s"]' % "change")

    def test_view_job_which_does_not_have_submitter(self):
        with session.begin():
            job = data_setup.create_job()
            job.submitter = None
        b = self.browser
        login(b)
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]')

    def test_view_job_containing_guest_recipe(self):
        with session.begin():
            job = data_setup.create_running_job(num_guestrecipes=1, whiteboard="contains a guest")
        b = self.browser
        login(b)
        self.go_to_job_page(job)
        b.find_element(By.XPATH, '//button[normalize-space(string(.))="Edit"]')
        b.find_element(By.XPATH, '//div[@class="job-whiteboard"]/p[text()="contains a guest"]')
        b.find_element(
            By.XPATH,
            '//a[@class="recipe-id" and normalize-space(string(.))="%s"]'
            % job.recipesets[0].recipes[0].t_id,
        )
        b.find_element(
            By.XPATH,
            '//a[@class="recipe-id" and normalize-space(string(.))="%s"]'
            % job.recipesets[0].recipes[0].guests[0].t_id,
        )

    def test_export_xml(self):
        # Make sure the export link is present on the jobs page. We can't click
        # it because WebDriver can't handle XML documents in the browser.
        # Covered by HTTP API tests below instead.
        with session.begin():
            job = data_setup.create_completed_job()
        b = self.browser
        self.go_to_job_page(job)
        b.find_element(By.LINK_TEXT, "Beaker results XML")

    def test_waive_recipeset(self):
        with session.begin():
            owner = data_setup.create_user(password="asdf")
            job = data_setup.create_completed_job(owner=owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=owner.user_name, password="asdf")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Waive"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "comment").send_keys("fnord")
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/span[@class="label label-warning" and text()="Waived"]')
        with session.begin():
            session.refresh(recipeset)
            self.assertEqual(recipeset.waived, True)
            self.assertEqual(recipeset.comments[-1].comment, "fnord")
            self.assertEqual(recipeset.comments[-1].user, owner)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1340689
    def test_can_waive_recipeset_after_clicking_the_comments_link(self):
        with session.begin():
            owner = data_setup.create_user(password="password")
            job = data_setup.create_completed_job(owner=owner)
            recipeset = job.recipesets[0]
        b = self.browser
        login(b, user=owner.user_name, password="password")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.CLASS_NAME, "comments-link").click()
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Waive"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "comment").send_keys("fnord")
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/span[@class="label label-warning" and text()="Waived"]')
        with session.begin():
            session.refresh(recipeset)
            self.assertEqual(recipeset.waived, True)
            self.assertEqual(recipeset.comments[-1].comment, "fnord")
            self.assertEqual(recipeset.comments[-1].user, owner)

    def test_unwaive_waived_recipeset(self):
        with session.begin():
            owner = data_setup.create_user(password="asdf")
            job = data_setup.create_completed_job(owner=owner)
            recipeset = job.recipesets[0]
            recipeset.waived = True
        b = self.browser
        login(b, user=owner.user_name, password="asdf")
        self.go_to_job_page(job)
        rs_row = b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            % recipeset.t_id,
        )
        rs_row.find_element(By.XPATH, './/span[@class="label label-warning" and text()="Waived"]')
        rs_row.find_element(By.XPATH, './/button[normalize-space(string(.))="Unwaive"]').click()
        # wait for Waive button to re-appear, indicating that unwaiving is complete
        b.find_element(
            By.XPATH,
            '//tr[td/span[@class="recipeset-id" and normalize-space(string(.))="%s"]]'
            '//button[normalize-space(string(.))="Waive"]' % recipeset.t_id,
        )
        with session.begin():
            session.refresh(recipeset)
            self.assertEqual(recipeset.waived, False)

    def test_anonymous_can_see_comments(self):
        with session.begin():
            job = data_setup.create_completed_job(num_recipesets=2)
            # comment on first recipe set, no comments on second recipe set
            job.recipesets[0].comments.append(
                RecipeSetComment(comment="something", user=data_setup.create_user())
            )
        b = self.browser
        self.go_to_job_page(job)
        # first recipe set row should have comments link
        comments_link = b.find_element(
            By.XPATH,
            '//tbody[1]/tr[@class="recipeset"]/td[@class="recipeset-comments"]'
            '/div/a[@class="comments-link"]',
        )
        self.assertEqual(comments_link.text, "1")  # it's actually "1 <commenticon>"
        # second recipe set row should have no comments link
        b.find_element(
            By.XPATH,
            '//tbody[2]/tr[@class="recipeset"]/td[@class="recipeset-comments" and not(./div/a)]',
        )

    def test_authenticated_user_can_comment(self):
        with session.begin():
            job = data_setup.create_completed_job()
            # no special permissions required to comment
            user = data_setup.create_user(password="otheruser")
        comment_text = "comments are fun"
        b = self.browser
        login(b, user=user.user_name, password="otheruser")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH, '//td[@class="recipeset-comments"]/div/a[@class="comments-link"]'
        ).click()
        popover = b.find_element(By.CLASS_NAME, "popover")
        popover.find_element(By.NAME, "comment").send_keys(comment_text)
        popover.find_element(By.TAG_NAME, "form").submit()
        # check if the commit is in the comments list indicating the comment is submitted
        popover.find_element(
            By.XPATH,
            '//div[@class="comments"]//div[@class="comment"]/p[2][text()="%s"]' % comment_text,
        )
        self.assertEqual(popover.find_element(By.NAME, "comment").text, "")
        with session.begin():
            session.expire_all()
            self.assertEqual(job.recipesets[0].comments[0].user, user)
            self.assertEqual(job.recipesets[0].comments[0].comment, comment_text)
        # comments link should indicate the new comment
        comments_link = b.find_element(
            By.XPATH, '//td[@class="recipeset-comments"]/div/a[@class="comments-link"]'
        ).text
        self.assertEqual(comments_link, "1")

    def test_popup_comment_box_is_closed_when_clicking_outside(self):
        with session.begin():
            job = data_setup.create_completed_job()
            user = data_setup.create_user(password="otheruser")
        b = self.browser
        login(b, user=user.user_name, password="otheruser")
        self.go_to_job_page(job)
        b.find_element(
            By.XPATH, '//td[@class="recipeset-comments"]/div/a[@class="comments-link"]'
        ).click()
        # make sure the popover is open
        b.find_element(By.CLASS_NAME, "popover")
        b.find_element(By.XPATH, "//h1").click()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "popover")])]')

    # https://bugzilla.redhat.com/show_bug.cgi?id=1215030
    def test_html_in_comments_is_escaped(self):
        with session.begin():
            owner = data_setup.create_user(password="owner")
            job = data_setup.create_completed_job(owner=owner)
        bad_comment = "<script>alert('xss')</script>"
        b = self.browser
        login(b, user=owner.user_name, password="owner")
        self.go_to_job_page(job)
        b.find_element(By.XPATH, './/button[normalize-space(string(.))="Waive"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.NAME, "comment").send_keys(bad_comment)
        modal.find_element(By.TAG_NAME, "form").submit()
        b.find_element(By.XPATH, '//body[not(.//div[contains(@class, "modal")])]')
        # showing the comment should not execute a script
        b.find_element(By.CLASS_NAME, "comments-link").click()
        comment_paragraph = b.find_element(
            By.XPATH, '//div[@class="comments"]//div[@class="comment"]/p[text()="%s"]' % bad_comment
        )
        # reload the page, showing the comment should not execute a script
        self.go_to_job_page(job)
        b.find_element(By.CLASS_NAME, "comments-link").click()
        comment_paragraph = b.find_element(
            By.XPATH, '//div[@class="comments"]//div[@class="comment"]/p[text()="%s"]' % bad_comment
        )

    def test_can_control_recipe_reviewed_state(self):
        with session.begin():
            owner = data_setup.create_user(password="asdf")
            job = data_setup.create_completed_job(owner=owner)
            recipe = job.recipesets[0].recipes[0]
            # Recipe is already reviewed
            recipe.set_reviewed_state(owner, True)
        b = self.browser
        login(b, user=owner.user_name, password="asdf")
        self.go_to_job_page(job)
        recipe_row = b.find_element(
            By.XPATH,
            '//tr[td/a[@class="recipe-id" and normalize-space(string(.))="%s"]]' % recipe.t_id,
        )
        reviewed_checkbox = recipe_row.find_element(
            By.XPATH, './/input[@type="checkbox" and @title="Reviewed?"]'
        )
        # Checkbox should be checked because the recipe is already reviewed
        self.assertTrue(reviewed_checkbox.is_selected())
        # Un-check it
        reviewed_checkbox.click()

        # The reviewed checkbox violates our UI guidelines about always
        # indicating when a server request is in progress. But there is really
        # nowhere good we can display a progress indicator because the reviewed
        # checkbox is intentionally very unobtrusive.
        # So we have to resort to poll-waiting on the database instead.
        def _is_not_reviewed():
            with session.begin():
                return recipe.get_reviewed_state(owner) == False

        wait_for_condition(_is_not_reviewed)

    def test_anonymous_cannot_control_recipe_reviewed_state(self):
        with session.begin():
            job = data_setup.create_completed_job()
            recipe = job.recipesets[0].recipes[0]
        b = self.browser
        self.go_to_job_page(job)
        recipe_row = b.find_element(
            By.XPATH,
            '//tr[td/a[@class="recipe-id" and normalize-space(string(.))="%s"]]' % recipe.t_id,
        )
        reviewed_checkbox = recipe_row.find_element(
            By.XPATH, './/input[@type="checkbox" and @title="Reviewed?"]'
        )
        # Checkbox should not be enabled/checked because user is not logged in
        self.assertFalse(reviewed_checkbox.is_selected())
        self.assertFalse(reviewed_checkbox.is_enabled())

    # https://bugzilla.redhat.com/show_bug.cgi?id=894137
    def test_recipeset_in_url_anchor_is_highlighted(self):
        # When the URL is /jobs/123#set456, RS:456 should be focused and highlighted.
        with session.begin():
            job = data_setup.create_completed_job()
            recipeset = job.recipesets[0]
        b = self.browser
        self.go_to_job_page(job, recipeset=recipeset)
        b.find_element(By.XPATH, '//tbody[@id="set%s" and @class="highlight"]' % recipeset.id)

    # https://bugzilla.redhat.com/show_bug.cgi?id=894137
    def test_old_recipeset_anchors_are_replaced(self):
        with session.begin():
            job = data_setup.create_completed_job()
            recipeset = job.recipesets[0]
        b = self.browser
        b.get(get_server_base() + "jobs/%s#RS_%s" % (job.id, recipeset.id))
        b.find_element(By.XPATH, '//tbody[@id="set%s" and @class="highlight"]' % recipeset.id)
        self.assertEqual(
            b.current_url, get_server_base() + "jobs/%s#set%s" % (job.id, recipeset.id)
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1334552
    def test_recipe_whiteboard_appears_as_markdown(self):
        with session.begin():
            whiteboard = (
                "[google](http://www.google.com) is a *really* cool site!\n\nDont you agree?"
            )
            job = data_setup.create_job(recipe_whiteboard=whiteboard)
            self.assertEqual(job.recipesets[0].recipes[0].whiteboard, whiteboard)
        b = self.browser
        login(b)
        self.go_to_job_page(job)
        expected_html = '<a href="http://www.google.com">google</a> is a <em>really</em> cool site!'
        recipe_row = b.find_element(By.XPATH, "//td/span[@class='recipe-whiteboard']")
        self.assertEqual(expected_html, recipe_row.get_attribute("innerHTML"))

    # https://bugzilla.redhat.com/show_bug.cgi?id=1334552
    def test_weird_recipe_whiteboard_content_should_not_be_shown(self):
        with session.begin():
            whiteboard = "* foo\r * bar\r * none\r"
            job = data_setup.create_job(recipe_whiteboard=whiteboard)
            self.assertEqual(job.recipesets[0].recipes[0].whiteboard, whiteboard)
        b = self.browser
        login(b)
        self.go_to_job_page(job)
        recipe_row = b.find_element(By.XPATH, "//td/span[@class='recipe-whiteboard']")
        self.assertEqual(recipe_row.get_attribute("innerHTML"), "")


def queue_loaded_job(browser):
    wait_for_condition(
        lambda: browser.find_element(By.NAME, "textxml").get_attribute("value").strip()
    )
    browser.find_element(By.XPATH, '//button[text()="Queue"]').click()


class NewJobTestWD(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()
        with session.begin():
            self.user = data_setup.create_user(password="password")
            data_setup.create_product(product_name="the_product")

    # https://bugzilla.redhat.com/show_bug.cgi?id=949777
    def test_invalid_inventory_date_with_equal(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        b.get(get_server_base() + "jobs/new")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with invalid date value with equal op</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                           <system>
                              <last_inventoried op="=" value="2010-10-10 10:10:10"/>
                           </system>
                           <system_type value="Machine"/>
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert")]/h4[contains(text(), "Job failed schema validation")]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=949777
    def test_invalid_inventory_date_with_not_equal(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        b.get(get_server_base() + "jobs/new")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with invalid date value with equal op</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                           <system>
                              <last_inventoried op="!=" value="2010-10-10 10:10:10"/>
                           </system>
                           <system_type value="Machine"/>
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        b.find_element(
            By.XPATH,
            '//div[contains(@class, "alert")]/h4[contains(text(), "Job failed schema validation")]',
        )

    def test_valid_submission_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            submission_delegate = data_setup.create_user(password="password")
            user.submission_delegates[:] = [submission_delegate]

        b = self.browser
        login(b, user=submission_delegate.user_name, password="password")
        b.get(get_server_base() + "jobs/new")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write(
            """
            <job user="%s">
                <whiteboard>job with submission delegate who is allowed</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                           <system_type value="Machine"/>
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            """
            % user.user_name
        )
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        flash_text = b.find_element(By.CLASS_NAME, "flash").text
        self.assertTrue("Success!" in flash_text, flash_text)
        self.assertEqual(b.title, "My Jobs")

    def test_invalid_submission_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            invalid_delegate = data_setup.create_user(password="password")

        b = self.browser
        login(b, user=invalid_delegate.user_name, password="password")
        b.get(get_server_base() + "jobs/new")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write(
            """
            <job user="%s">
                <whiteboard>job with submission delegate who is not allowed</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires>
                           <system>
                              <last_inventoried op="&gt;" value="2010-10-10"/>
                           </system>
                           <system_type value="Machine"/>
                        </hostRequires>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            """
            % user.user_name
        )
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        error = b.find_element(By.CLASS_NAME, "alert-error").text
        self.assertIn(
            "Failed to import job because of: %s is not a valid"
            " submission delegate for %s" % (invalid_delegate.user_name, user.user_name),
            error,
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=972412
    def test_invalid_utf8_chars(self):
        b = self.browser
        login(b, user=self.user.user_name, password="password")
        b.get(get_server_base() + "jobs/new")
        xml_file = tempfile.NamedTemporaryFile()
        xml_file.write(b"\x89")
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        self.assertEqual(
            b.find_element(By.CLASS_NAME, "alert-error").text,
            "Invalid job XML: the file is not valid UTF-8",
        )


class NewJobTest(WebDriverTestCase):
    maxDiff = None

    @with_transaction
    def setUp(self):
        data_setup.create_product(product_name="the_product")
        self.browser = self.get_browser()

    def test_warns_about_xsd_validation_errors(self):
        b = self.browser
        login(b)
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with invalid hostRequires</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" role="STANDALONE">
                            <params/>
                        </task>
                        <brokenElement/>
                    </recipe>
                </recipeSet>
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        self.assertEqual(
            b.find_element(By.CSS_SELECTOR, ".alert-error h4").text,
            "Job failed schema validation. Please confirm that you want to submit it.",
        )
        b.find_element(By.XPATH, '//ul[@class="xsd-error-list"]/li')
        b.find_element(By.XPATH, '//button[text()="Queue despite validation errors"]').click()
        b.find_element(By.XPATH, '//title[text()="My Jobs"]')
        flash_message = b.find_element(By.CLASS_NAME, "flash").text
        self.assertTrue(flash_message.startswith("Success!"), flash_message)

    def test_refuses_to_accept_unparseable_xml(self):
        b = self.browser
        login(b)
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with unterminated whiteboard
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        self.assertIn("Failed to import job", b.find_element(By.CLASS_NAME, "alert-error").text)

    def test_valid_job_xml_doesnt_trigger_xsd_warning(self):
        with session.begin():
            group = data_setup.create_group(group_name="somegroup")
            user = data_setup.create_user(password="hornet")
            group.add_member(user)

        b = self.browser
        login(b, user=user.user_name, password="hornet")
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        b.find_element(By.ID, "job_file").send_keys(
            str(files("bkr.inttest").joinpath("complete-job.xml"))
        )
        queue_loaded_job(b)
        flash_message = b.find_element(By.CLASS_NAME, "flash").text
        self.assertTrue(flash_message.startswith("Success!"), flash_message)

    # https://bugzilla.redhat.com/show_bug.cgi?id=689344
    def test_partition_without_fs_doesnt_trigger_validation_warning(self):
        b = self.browser
        login(b)
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with partition without fs</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <partitions>
                            <partition name="/" size="4" type="part"/>
                        </partitions>
                        <task name="/distribution/check-install" role="STANDALONE"/>
                    </recipe>
                </recipeSet>
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        flash_message = b.find_element(By.CLASS_NAME, "flash").text
        self.assertTrue(flash_message.startswith("Success!"), flash_message)

    # https://bugzilla.redhat.com/show_bug.cgi?id=768167
    def test_doesnt_barf_on_xml_encoding_declaration(self):
        b = self.browser
        login(b)
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        xml_file = tempfile.NamedTemporaryFile()
        xml_file.write(
            """<?xml version="1.0" encoding="utf-8"?>
            <job>
                <whiteboard>job with encoding in XML declaration яяя</whiteboard>
                <recipeSet>
                    <recipe>
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install" />
                    </recipe>
                </recipeSet>
            </job>
            """.encode()
        )
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        flash_message = b.find_element(By.CLASS_NAME, "flash").text
        self.assertTrue(flash_message.startswith("Success!"), flash_message)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1171936
    def test_useful_error_message_on_ksmeta_syntax_error(self):
        b = self.browser
        login(b)
        b.get(get_server_base())
        click_menu_item(b, "Scheduler", "New Job")
        xml_file = tempfile.NamedTemporaryFile(mode="w")
        xml_file.write("""
            <job>
                <whiteboard>job with ksmeta syntax error</whiteboard>
                <recipeSet>
                    <recipe ks_meta="'">
                        <distroRequires>
                            <distro_name op="=" value="BlueShoeLinux5-5" />
                        </distroRequires>
                        <hostRequires/>
                        <task name="/distribution/check-install"/>
                    </recipe>
                </recipeSet>
            </job>
            """)
        xml_file.flush()
        b.find_element(By.ID, "job_file").send_keys(xml_file.name)
        queue_loaded_job(b)
        self.assertIn(
            "Failed to import job because of: Error parsing ks_meta: No closing quotation",
            b.find_element(By.CLASS_NAME, "alert-error").text,
        )


class CloneJobTest(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def test_edit_and_queue_cloned_job(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            job = data_setup.create_job(owner=user, whiteboard="<before> & \u044f")
        b = self.browser
        login(b, user=user.user_name, password="password")
        b.get(get_server_base() + "jobs/clone?job_id=%s" % job.id)
        b.find_element(By.XPATH, '//title[text()="Clone Job %s"]' % job.id)
        self.assertEqual(b.find_elements(By.ID, "job_file"), [])
        textarea = b.find_element(By.NAME, "textxml")
        xml = textarea.get_attribute("value")
        self.assertIn("&lt;before&gt; &amp; \u044f", xml)
        b.execute_script(
            "arguments[0].value = arguments[1]", textarea, xml.replace("before", "after")
        )
        b.find_element(By.XPATH, '//button[text()="Queue"]').click()
        flash = b.find_element(By.XPATH, '//div[contains(@class, "flash")]').text
        self.assertIn("Success! job id: ", flash)
        self.assertEqual(b.title, "My Jobs")
        with session.begin():
            new_job = Job.by_id(int(flash.split(": ")[1]))
            self.assertEqual(new_job.whiteboard, "<after> & \u044f")

    def test_invalid_ids(self):
        b = self.browser
        login(b)
        for param, message in [
            ("job_id", "Invalid job id 0"),
            ("recipeset_id", "Invalid recipeset id 0"),
        ]:
            b.get(get_server_base() + "jobs/clone?%s=0" % param)
            b.find_element(
                By.XPATH, '//div[contains(@class, "flash") and contains(., "%s")]' % message
            )

    def test_cloning_recipeset_from_job_with_product(self):
        with session.begin():
            job = data_setup.create_job()
            job.retention_tag = RetentionTag.list_by_requires_product()[0]
            job.product = Product("product_name")
        b = self.browser
        login(b)
        b.get(get_server_base() + "jobs/clone?job_id=%s" % job.id)
        cloned_from_job = b.find_element(By.XPATH, '//textarea[@name="textxml"]').text
        b.get(get_server_base() + "jobs/clone?recipeset_id=%s" % job.recipesets[0].id)
        cloned_from_rs = b.find_element(By.XPATH, '//textarea[@name="textxml"]').text
        self.assertEqual(cloned_from_job, cloned_from_rs)

    def test_cloning_recipeset(self):
        with session.begin():
            job = data_setup.create_job()
        b = self.browser
        login(b)
        b.get(get_server_base() + "jobs/clone?job_id=%s" % job.id)
        cloned_from_job = b.find_element(By.XPATH, '//textarea[@name="textxml"]').text
        b.get(get_server_base() + "jobs/clone?recipeset_id=%s" % job.recipesets[0].id)
        cloned_from_rs = b.find_element(By.XPATH, '//textarea[@name="textxml"]').text
        self.assertEqual(cloned_from_job, cloned_from_rs)


class TestJobsGrid(WebDriverTestCase):
    def setUp(self):
        self.browser = self.get_browser()

    def check_job_row(self, rownum, job_t_id, group):
        b = self.browser
        job_id = b.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody/tr[%d]/td[1]' % rownum
        ).text
        group_name = b.find_element(
            By.XPATH, '//div[@id="grid"]/table/tbody/tr[%d]/td[3]' % rownum
        ).text
        self.assertEqual(job_id, job_t_id)
        if group:
            self.assertEqual(group_name, group.group_name)
        else:
            self.assertEqual(group_name, "")

    def test_myjobs_group(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            user2 = data_setup.create_user(password="password")
            group = data_setup.create_group()
            group.add_member(user)
            group.add_member(user2)
            job = data_setup.create_job(owner=user, group=group)
        b = self.browser
        login(b, user=user2.user_name, password="password")
        b.get(get_server_base() + "jobs/mygroups")
        b.find_element(By.XPATH, '//title[normalize-space(text())="My Group Jobs"]')
        self.assertTrue(is_text_present(b, job.t_id))
        logout(b)
        login(b, user=user.user_name, password="password")
        b.get(get_server_base() + "jobs/mygroups")
        b.find_element(By.XPATH, '//title[normalize-space(text())="My Group Jobs"]')
        self.assertTrue(is_text_present(b, job.t_id))

    def test_myjobs_individual(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            job = data_setup.create_job(owner=user, group=None)
        b = self.browser
        login(b, user=user.user_name, password="password")
        b.find_element(By.LINK_TEXT, "My Jobs").click()
        b.find_element(By.XPATH, '//title[normalize-space(text())="My Jobs"]')
        self.assertTrue(is_text_present(b, job.t_id))

    def test_myjobs_submission_delegate(self):
        with session.begin():
            user = data_setup.create_user()
            submission_delegate = data_setup.create_user(password="password")
            user.submission_delegates[:] = [submission_delegate]
            job = data_setup.create_job(owner=user, group=None, submitter=submission_delegate)
        b = self.browser
        login(b, user=submission_delegate.user_name, password="password")
        b.find_element(By.LINK_TEXT, "My Jobs").click()
        b.find_element(By.XPATH, '//title[normalize-space(text())="My Jobs"]')
        self.assertTrue(is_text_present(b, job.t_id))

    def test_jobs_group_column(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            group1 = data_setup.create_group(owner=user)
            group2 = data_setup.create_group()
            group2.add_member(user)
            job1 = data_setup.create_job(owner=user, group=None)
            job2 = data_setup.create_job(owner=user, group=group1)
            job3 = data_setup.create_job(owner=user, group=group2)

        b = self.browser

        # jobs/mine
        login(b, user=user.user_name, password="password")
        b.find_element(By.LINK_TEXT, "My Jobs").click()
        b.find_element(By.XPATH, '//title[normalize-space(text())="My Jobs"]')

        self.check_job_row(rownum=1, job_t_id=job3.t_id, group=group2)
        self.check_job_row(rownum=2, job_t_id=job2.t_id, group=group1)
        self.check_job_row(rownum=3, job_t_id=job1.t_id, group=None)

        # jobs
        logout(b)
        b.get(get_server_base() + "jobs/")
        self.check_job_row(rownum=1, job_t_id=job3.t_id, group=group2)
        self.check_job_row(rownum=2, job_t_id=job2.t_id, group=group1)
        self.check_job_row(rownum=3, job_t_id=job1.t_id, group=None)

    # https://bugzilla.redhat.com/show_bug.cgi?id=1420106
    def test_renders_whiteboard_as_markdown(self):
        with session.begin():
            job = data_setup.create_job(
                whiteboard="hello & *here* is "
                "[a link](http://example.com/) lol\n\n"
                "with a separate paragraph that is ignored"
            )
        b = self.browser
        b.get(get_server_base() + "jobs/")
        whiteboard_cell = b.find_element(By.XPATH, '//div[@id="grid"]/table/tbody/tr[1]/td[2]')
        self.assertEqual(whiteboard_cell.text, "hello & here is a link lol")
        self.assertEqual(whiteboard_cell.find_element(By.XPATH, ".//em").text, "here")
        self.assertEqual(
            whiteboard_cell.find_element(By.XPATH, ".//a").get_attribute("href"),
            "http://example.com/",
        )

    def cell(self, job, column):
        return self.browser.find_element(
            By.XPATH,
            '//div[@id="grid"]/table/tbody/tr[td[1]/a/text()="%s"]/td[%d]' % (job.t_id, column),
        )

    def go_to_job(self, job):
        self.browser.get(get_server_base() + "jobs/?q=id:%s" % job.id)

    def test_columns(self):
        with session.begin():
            group = data_setup.create_group()
            job = data_setup.create_completed_job(group=group)
            job._mark_clean()
            job.ttasks, job.ntasks, job.ptasks = 3, 0, 1
            job.wtasks, job.ftasks, job.ktasks = 0, 1, 0
        self.go_to_job(job)
        headers = self.browser.find_elements(By.XPATH, '//div[@id="grid"]/table/thead//th')
        self.assertEqual(
            [th.text for th in headers],
            ["ID", "Whiteboard", "Group", "Owner", "Progress", "Status", "Result", "Action"],
        )
        base = get_server_base()
        for column, text, href in [
            (1, job.t_id, base + "jobs/%s" % job.id),
            (3, group.group_name, base + "groups/%s" % group.group_name),
            (4, job.owner.user_name, "mailto:%s" % job.owner.email_address),
        ]:
            link = self.cell(job, column).find_element(By.TAG_NAME, "a")
            self.assertEqual(link.text, text)
            self.assertEqual(link.get_attribute("href"), href)
        self.assertEqual(self.cell(job, 5).text, "66%")
        self.cell(job, 6).find_element(By.CLASS_NAME, "statusCompleted")
        self.cell(job, 7).find_element(By.CLASS_NAME, "resultPass")
        links = self.cell(job, 8).find_elements(By.TAG_NAME, "a")
        self.assertEqual(
            [(link.text, link.get_attribute("href")) for link in links],
            [
                ("Clone", base + "jobs/clone?job_id=%s" % job.id),
                ("Export", base + "to_xml?taskid=%s" % job.t_id),
            ],
        )

    def test_dirty_job(self):
        with session.begin():
            job = data_setup.create_job()
            job._mark_dirty()
        self.go_to_job(job)
        self.assertEqual(self.cell(job, 6).text, "Updating\u2026")

    def test_whiteboard_without_a_paragraph(self):
        with session.begin():
            job = data_setup.create_job(whiteboard="# only a heading")
        self.go_to_job(job)
        self.assertEqual(self.cell(job, 2).text, "# only a heading")

    def test_shows_50_jobs_per_page(self):
        with session.begin():
            user = data_setup.create_user(password="password")
            for _ in range(51):
                data_setup.create_job(owner=user)
        b = self.browser
        login(b, user=user.user_name, password="password")
        b.get(get_server_base() + "jobs/mine")
        rows = '//div[@id="grid"]/table/tbody[count(tr)=%d]'
        b.find_element(By.XPATH, rows % 50)
        b.find_element(By.XPATH, '//div[contains(@class, "pagination")]//a[text()="2"]').click()
        b.find_element(By.XPATH, rows % 1)
