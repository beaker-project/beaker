
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from bkr.inttest import data_setup, get_server_base
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import (
    check_job_search_results,
    login,
    search_systems_grid,
)
from bkr.server.database import session


class SearchJobsWD(WebDriverTestCase):

    def setUp(self):
        with session.begin():
            self.running_job = data_setup.create_job()
            self.queued_job = data_setup.create_job(
                whiteboard=data_setup.unique_name(u'default_search%s'))
            self.completed_job = data_setup.create_completed_job()
            data_setup.mark_job_queued(self.queued_job)
            data_setup.mark_job_running(self.running_job)
        self.browser = self.get_browser()

    def check_only_queued_job(self):
        check_job_search_results(self.browser, present=[self.queued_job],
                                 absent=[self.running_job, self.completed_job])

    def test_quick_search(self):
        b = self.browser
        jobs = [self.queued_job, self.running_job, self.completed_job]
        b.get(get_server_base() + 'jobs/')
        for status, job in zip(['Queued', 'Running', 'Completed'], jobs):
            b.find_element_by_xpath('//button[text()="%s"]' % status).click()
            check_job_search_results(b, present=[job], absent=[j for j in jobs if j != job])

    def test_search(self):
        b = self.browser
        b.get(get_server_base() + 'jobs/')
        for query in [
                'default_search',
                self.queued_job.t_id,
                'owner:%s' % self.queued_job.owner.user_name,
                'owner_email:%s' % self.queued_job.owner.email_address,
        ]:
            search_systems_grid(b, query)
            self.check_only_queued_job()

    def check_redirect(self, path, query):
        b = self.browser
        b.get(get_server_base() + path)
        field = b.find_element_by_css_selector('.grid-filter input[type=search]')
        self.assertEqual(field.get_attribute('value'), query)
        self.check_only_queued_job()

    def test_old_search_links(self):
        job = self.queued_job
        self.check_redirect('jobs/?simplesearch=%s' % job.whiteboard, job.whiteboard)
        self.check_redirect('jobs/?simplesearch=%s' % job.t_id, job.t_id)
        self.check_redirect('jobs/?jobsearch.quick_search=Status-is-Queued', 'status:Queued')
        self.check_redirect('jobs/?jobsearch-0.table=Status'
                            '&jobsearch-0.operation=is&jobsearch-0.value=Queued'
                            '&jobsearch-1.table=Id&jobsearch-1.operation=is'
                            '&jobsearch-1.value=%s' % job.id,
                            'status:Queued id:%s' % job.id)

    def test_old_search_link_for_jobs_without_product(self):
        b = self.browser
        b.get(get_server_base() + 'jobs/?jobsearch-0.table=Product'
                                  '&jobsearch-0.operation=is&jobsearch-0.value='
                                  '&jobsearch-1.table=Id&jobsearch-1.operation=is'
                                  '&jobsearch-1.value=%s' % self.queued_job.id)
        self.check_only_queued_job()

    def test_shows_message_from_another_page_once(self):
        b = self.browser
        login(b)
        b.get(get_server_base() + 'jobs/clone?job_id=0')
        b.find_element_by_xpath('//div[contains(@class, "flash") and '
                                'contains(., "Invalid job id 0")]')
        b.refresh()
        b.find_element_by_xpath('//body[not(.//div[contains(@class, "flash")])]')
