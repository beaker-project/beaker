# Copyright Contributors to the Beaker project.
# SPDX-License-Identifier: GPL-2.0-or-later

from datetime import datetime

from selenium.webdriver.common.by import By

from bkr.common.helpers import utcnow
from bkr.inttest import data_setup, get_server_base, with_transaction
from bkr.inttest.server.selenium import WebDriverTestCase
from bkr.inttest.server.webdriver_utils import login
from bkr.server.database import session
from bkr.server.model import Note


class SystemNoteTests(WebDriverTestCase):
    @with_transaction
    def setUp(self):
        self.system = data_setup.create_system()
        self.owner = data_setup.create_user(password="password")
        self.system.owner = self.owner
        self.nobody = data_setup.create_user(password="password")
        self.browser = self.get_browser()

    def go_to_notes_tab(self):
        b = self.browser
        b.get(get_server_base() + "view/%s" % self.system.fqdn)
        b.find_element(By.XPATH, '//title[normalize-space(text())="%s"]' % self.system.fqdn)
        b.find_element(By.XPATH, '//ul[contains(@class, "system-nav")]//a[text()="Notes"]').click()
        return b.find_element(By.ID, "notes")

    def test_no_notes(self):
        pane = self.go_to_notes_tab()
        self.assertEqual(
            pane.find_element(By.XPATH, "p[1]").text, "No notes have been recorded for this system."
        )

    def add_note(self):
        pane = self.go_to_notes_tab()
        note = data_setup.unique_name("note%s")
        pane.find_element(By.NAME, "text").send_keys(note)
        pane.find_element(By.TAG_NAME, "form").submit()
        # Wait for it to appear
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % note,
        )
        return note

    def delete_note(self, note):
        b = self.browser
        pane = b.find_element(By.ID, "notes")
        note_div = pane.find_element(
            By.XPATH,
            'div[@class="system-note" and div[@class="system-note-text"]/p[text()="%s"]]' % note,
        )
        note_div.find_element(By.XPATH, './/button[normalize-space(string(.))="Delete"]').click()
        modal = b.find_element(By.CLASS_NAME, "modal")
        modal.find_element(By.XPATH, './/p[text()="Are you sure you want to delete this note?"]')
        modal.find_element(By.XPATH, './/button[text()="OK"]').click()
        # Test that it is hidden
        b.find_element(
            By.XPATH,
            '//div[@id="notes" and not(.//div[@class="system-note-text"]/p[text()="%s"])]' % note,
        )

    def test_can_show_deleted_notes(self):
        note_text = "deleteme"
        with session.begin():
            self.system.notes.append(Note(text=note_text, user=self.owner))
        b = self.browser
        login(b)
        pane = self.go_to_notes_tab()
        self.delete_note(note_text)
        # Test that we have acreated a new element to toggle the notes
        deleted_div = pane.find_element(By.XPATH, 'div[@class="deleted-system-notes"]')
        self.assertEqual(deleted_div.text, "1 deleted note is not shown Show")
        deleted_div.find_element(By.XPATH, 'button[text()="Show"]').click()
        # Test that it reappears when toggled
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % note_text,
        )

    def test_deleted_notes_stay_in_order(self):
        with session.begin():
            for hour, text in ((9, "older"), (10, "newer")):
                note = Note(text=text, user=self.owner)
                note.created = datetime(2026, 1, 1, hour)
                self.system.notes.append(note)
        login(self.browser)
        pane = self.go_to_notes_tab()
        self.delete_note("older")
        pane.find_element(By.XPATH, './/button[text()="Show"]').click()
        pane.find_element(By.XPATH, './/div[@class="system-note-text"]/p[text()="older"]')
        notes = pane.find_elements(By.CLASS_NAME, "system-note-text")
        self.assertEqual(["newer", "older"], [note.text for note in notes])

    def test_notes_are_hidden_by_default(self):
        note_text = "something-deleted"
        with session.begin():
            self.system.notes.append(Note(text=note_text, user=self.owner))
            self.system.notes[0].deleted = utcnow()
        pane = self.go_to_notes_tab()
        # Test existing deleted notes are hidden
        deleted_div = pane.find_element(By.XPATH, 'div[@class="deleted-system-notes"]')
        self.assertEqual(deleted_div.text, "1 deleted note is not shown Show")
        deleted_div.find_element(By.XPATH, 'button[text()="Show"]').click()
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % note_text,
        )

    def test_multiple_hidden_notes(self):
        b = self.browser
        login(b)
        note = self.add_note()
        self.delete_note(note)
        # Add another note, delete it, and then toggle to make sure
        # both of the deleted notes display together, and are hidden together
        note_2 = self.add_note()
        self.delete_note(note_2)
        pane = b.find_element(By.ID, "notes")
        pane.find_element(By.XPATH, './/button[text()="Show"]').click()
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % note,
        )
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % note_2,
        )

    def test_notes_as_owner(self):
        login(self.browser, user=self.owner.user_name, password="password")
        note = self.add_note()
        self.delete_note(note)

    def test_notes_as_nobody(self):
        with session.begin():
            self.system.notes.append(Note(text="something", user=self.owner))
        login(self.browser, user=self.nobody.user_name, password="password")
        self.go_to_notes_tab()
        b = self.browser
        # Test that we cannot add another as unprivileged user
        b.find_element(
            By.XPATH, '//div[@id="notes" and not(.//button[normalize-space(string(.))="Add"])]'
        )
        # Delete button should also not be present
        b.find_element(
            By.XPATH, '//div[@id="notes" and not(.//button[normalize-space(string(.))="Delete"])]'
        )

    def test_notes_logged_out(self):
        with session.begin():
            self.system.notes.append(Note(text="something", user=self.owner))
        b = self.browser
        self.go_to_notes_tab()
        # Test that we cannot add another note without logging in
        b.find_element(
            By.XPATH, '//div[@id="notes" and not(.//button[normalize-space(string(.))="Add"])]'
        )
        # Delete button should also not be present
        b.find_element(
            By.XPATH, '//div[@id="notes" and not(.//button[normalize-space(string(.))="Delete"])]'
        )

    def test_markdown_formatting(self):
        note_text = """Here is my note.

It has multiple paragraphs, *and emphasis*.
Also a URL <http://example.com/>."""
        with session.begin():
            self.system.notes.append(Note(text=note_text, user=self.owner))
        pane = self.go_to_notes_tab()
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]'
            '/div[@class="system-note-text"]/p[1][text()="Here is my note."]',
        )
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]'
            '/div[@class="system-note-text"]/p[2][em/text()="and emphasis"]',
        )
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]'
            '/div[@class="system-note-text"]/p[2][a/@href="http://example.com/"]',
        )

    # https://bugzilla.redhat.com/show_bug.cgi?id=1014870
    def test_html_is_escaped(self):
        bad_note = "Console is available via: console -l <user> <system_fqdn>"
        with session.begin():
            self.system.notes.append(Note(text=bad_note, user=self.owner))
        pane = self.go_to_notes_tab()
        pane.find_element(
            By.XPATH,
            'div[@class="system-note"]/div[@class="system-note-text"]/p[text()="%s"]' % bad_note,
        )
