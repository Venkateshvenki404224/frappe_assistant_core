# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that the copies Version and Deleted Document keep of a document never give away a
field declared in the assistant_sensitive_fields hook.

Covers:
- get_document, list_documents and fetch on a Version and on a Deleted Document.
- list_documents when the query renames another column to the one that tells which
  DocType the copy belongs to.
- Version masking of child-table changes (row_changed, added, removed).
- A Deleted Document of a DocType the site no longer has.
- The declaration being read once for a list of copies, not once per row.
"""

from unittest.mock import patch

import frappe

from frappe_assistant_core.plugins.core.tools.chatgpt_fetch import ChatGPTFetch
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    HOOK_NAME,
    SensitiveFieldsRoutesTestCase,
    serialise,
)

# Each list selects `data` and puts something other than the real DocType under the name of
# the column that says which DocType the copy belongs to.
VERSION_FIELD_LISTS_RENAMING_REF_DOCTYPE = (
    ["data", "docname as ref_doctype"],
    ["data", "name as ref_doctype"],
    ["data", {"IFNULL": ["docname", "'x'"], "as": "ref_doctype"}],
    ["data", {"IFNULL": [{"NULLIF": ["name", "name"]}, "'ToDo'"], "as": "ref_doctype"}],
    ["data", "ref_doctype as x", "docname as ref_doctype"],
)


DELETED_DOCUMENT_FIELD_LISTS_RENAMING_DELETED_DOCTYPE = (
    ["data", "deleted_name as deleted_doctype"],
    ["data", "name as deleted_doctype"],
)


class CopiesTestCase(SensitiveFieldsRoutesTestCase):
    def create_version(self, ref_doctype, docname, changes):
        """Write the Version frappe would write for a DocType that tracks changes."""
        version = frappe.new_doc("Version")
        version.update({"ref_doctype": ref_doctype, "docname": docname, "data": frappe.as_json(changes)})
        version.insert(ignore_permissions=True)
        return version

    def assert_hidden_or_refused(self, result):
        """A refusal and a masked answer are both fine; the hidden value coming back is not."""
        self.assert_marker_absent(result)
        if not result.get("success"):
            self.assertFalse(result.get("data"))


class TestChangeHistoryOfHiddenFields(SensitiveFieldsRoutesTestCase):
    """Version and Deleted Document keep copies of field values; a hook field stays hidden in them."""

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo(description=f"{self.marker}old", priority="Medium")
        self.todo.description = f"{self.marker}new"
        self.todo.priority = "High"
        # frappe skips Versions while tests run unless asked for one
        self.todo.save(ignore_permissions=True, ignore_version=False)
        self.version_name = frappe.db.get_value(
            "Version", {"ref_doctype": "ToDo", "docname": self.todo.name}, "name"
        )
        self.assertTrue(self.version_name, "ToDo tracks changes, so saving it should write a Version")
        self.declare_sensitive_fields({"ToDo": ["description"]})

    def assert_visible_change_kept(self, result):
        text = serialise(result)
        self.assertIn("priority", text)
        self.assertIn("High", text)

    def create_deleted_todo(self):
        visible_sender = f"visible{frappe.generate_hash(length=8)}@example.com"
        todo = self.create_test_todo(sender=visible_sender)
        frappe.delete_doc("ToDo", todo.name, ignore_permissions=True, force=True)
        deleted_document = frappe.db.get_value(
            "Deleted Document", {"deleted_doctype": "ToDo", "deleted_name": todo.name}, "name"
        )
        return deleted_document, todo.name, visible_sender

    def test_get_document_on_version_hides_old_and_new_values(self):
        result = self.get_document("Version", self.version_name)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assert_visible_change_kept(result)

    def test_list_documents_on_version_hides_old_and_new_values(self):
        result = self.list_documents(
            "Version", fields=["name", "data"], filters={"ref_doctype": "ToDo", "docname": self.todo.name}
        )

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assert_visible_change_kept(result)

    def test_fetch_on_version_hides_old_and_new_values(self):
        result = ChatGPTFetch().execute({"id": f"Version/{self.version_name}"})

        self.assert_marker_absent(result)
        self.assert_visible_change_kept(result)

    def test_get_document_on_deleted_document_hides_value(self):
        deleted_document, _deleted_name, visible_sender = self.create_deleted_todo()

        result = self.get_document("Deleted Document", deleted_document)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assertIn(visible_sender, serialise(result))

    def test_list_documents_on_deleted_document_hides_value(self):
        deleted_document, deleted_name, visible_sender = self.create_deleted_todo()

        result = self.list_documents(
            "Deleted Document",
            fields=["name", "data"],
            filters={"deleted_doctype": "ToDo", "deleted_name": deleted_name},
        )

        self.assertTrue(result.get("success"), result)
        self.assertEqual([row["name"] for row in result["data"]], [deleted_document])
        self.assert_marker_absent(result)
        self.assertIn(visible_sender, serialise(result))


class TestVersionListRenamingRefDoctype(CopiesTestCase):
    def setUp(self):
        super().setUp()
        self.note = self.create_test_note(content=f"{self.marker}old", public=0)
        self.note.content = f"{self.marker}new"
        self.note.public = 1
        # frappe skips Versions while tests run unless asked for one
        self.note.save(ignore_permissions=True, ignore_version=False)
        self.version_filters = {"ref_doctype": "Note", "docname": self.note.name}
        self.assertTrue(
            frappe.db.exists("Version", self.version_filters),
            "Note tracks changes, so saving it should write a Version",
        )

    def list_versions(self, fields, filters=None):
        return self.list_documents("Version", fields=fields, filters=filters or self.version_filters)

    def test_renamed_ref_doctype_never_returns_hidden_note_values(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        for fields in VERSION_FIELD_LISTS_RENAMING_REF_DOCTYPE:
            with self.subTest(fields=fields):
                result = self.list_versions(fields)

                self.assert_hidden_or_refused(result)

    def test_renamed_ref_doctype_never_returns_hidden_contact_values(self):
        contact = self.create_test_contact([])
        self.create_version(
            "Contact",
            contact.name,
            {"changed": [["company_name", f"{self.marker}old", f"{self.marker}new"]]},
        )
        self.declare_sensitive_fields({"Contact": ["company_name"]})

        for fields in VERSION_FIELD_LISTS_RENAMING_REF_DOCTYPE:
            with self.subTest(fields=fields):
                result = self.list_versions(fields, {"ref_doctype": "Contact", "docname": contact.name})

                self.assert_hidden_or_refused(result)

    def test_plain_field_lists_still_work_and_stay_masked(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        for fields in (["data"], ["data", "ref_doctype"], ["*"]):
            with self.subTest(fields=fields):
                result = self.list_versions(fields)

                self.assertTrue(result.get("success"), result)
                self.assertEqual(len(result["data"]), 1)
                self.assert_marker_absent(result)
                # the change to a field nobody declared stays readable
                self.assertIn("public", serialise(result))


class TestDeletedDocumentListRenamingDeletedDoctype(CopiesTestCase):
    def setUp(self):
        super().setUp()
        self.note = self.create_test_note()
        frappe.delete_doc("Note", self.note.name, ignore_permissions=True, force=True)
        self.deleted_filters = {"deleted_doctype": "Note", "deleted_name": self.note.name}
        self.assertTrue(frappe.db.exists("Deleted Document", self.deleted_filters))
        self.declare_sensitive_fields({"Note": ["content"]})

    def list_deleted_documents(self, fields):
        return self.list_documents("Deleted Document", fields=fields, filters=self.deleted_filters)

    def test_renamed_deleted_doctype_never_returns_hidden_values(self):
        for fields in DELETED_DOCUMENT_FIELD_LISTS_RENAMING_DELETED_DOCTYPE:
            with self.subTest(fields=fields):
                result = self.list_deleted_documents(fields)

                self.assert_hidden_or_refused(result)

    def test_plain_field_lists_still_work_and_stay_masked(self):
        for fields in (["data"], ["data", "deleted_doctype"], ["*"]):
            with self.subTest(fields=fields):
                result = self.list_deleted_documents(fields)

                self.assertTrue(result.get("success"), result)
                self.assertEqual(len(result["data"]), 1)
                self.assert_marker_absent(result)
                self.assertIn(self.note.title, serialise(result))


class TestVersionChildTableChanges(CopiesTestCase):
    """Coverage: the three shapes a Version stores for child-table rows."""

    def setUp(self):
        super().setUp()
        self.contact = self.create_test_contact([])
        self.version = self.create_version(
            "Contact",
            self.contact.name,
            {
                "changed": [["first_name", "Before", "After"]],
                "row_changed": [
                    [
                        "email_ids",
                        0,
                        "row-changed",
                        [
                            ["email_id", f"{self.marker}old@example.com", f"{self.marker}new@example.com"],
                            ["is_primary", 0, 1],
                        ],
                    ]
                ],
                "added": [["email_ids", self.get_email_row("row-added", "added")]],
                "removed": [["email_ids", self.get_email_row("row-removed", "removed")]],
            },
        )
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

    def get_email_row(self, name, label):
        return {
            "doctype": "Contact Email",
            "name": name,
            "email_id": f"{self.marker}{label}@example.com",
            "is_primary": 0,
        }

    def assert_child_changes_masked(self, result):
        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        text = serialise(result)
        for visible in ("first_name", "After", "is_primary", "row-changed", "row-added", "row-removed"):
            self.assertIn(visible, text)

    def test_get_document_masks_row_changed_added_and_removed(self):
        result = self.get_document("Version", self.version.name)

        self.assert_child_changes_masked(result)

    def test_list_documents_masks_row_changed_added_and_removed(self):
        result = self.list_documents(
            "Version", fields=["name", "data", "ref_doctype"], filters={"name": self.version.name}
        )

        self.assert_child_changes_masked(result)


class TestDeletedDocumentOfMissingDoctype(CopiesTestCase):
    """
    A DocType can be renamed or removed after its documents were deleted. Nothing then
    tells which declaration covers the stored document, so every declared field is hidden.
    """

    MISSING_DOCTYPE = "Old Name XYZ"

    def setUp(self):
        super().setUp()
        self.assertFalse(frappe.db.exists("DocType", self.MISSING_DOCTYPE))
        self.deleted_name = f"FAC deleted {frappe.generate_hash(length=8)}"
        deleted_document = frappe.new_doc("Deleted Document")
        deleted_document.update(
            {
                "deleted_doctype": self.MISSING_DOCTYPE,
                "deleted_name": self.deleted_name,
                "data": frappe.as_json(
                    {"doctype": self.MISSING_DOCTYPE, "name": self.deleted_name, "content": self.marker}
                ),
            }
        )
        deleted_document.insert(ignore_permissions=True)
        self.deleted_document = deleted_document.name

    def list_deleted_documents(self, fields):
        return self.list_documents(
            "Deleted Document", fields=fields, filters={"deleted_name": self.deleted_name}
        )

    def test_get_document_hides_field_declared_for_another_doctype(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.get_document("Deleted Document", self.deleted_document)

        self.assert_hidden_or_refused(result)

    def test_list_documents_hides_field_declared_for_another_doctype(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        for fields in (["data"], ["name", "data", "deleted_doctype"]):
            with self.subTest(fields=fields):
                result = self.list_deleted_documents(fields)

                self.assert_hidden_or_refused(result)

    def test_without_hook_the_stored_document_is_returned(self):
        self.declare_no_sensitive_fields()

        get_result = self.get_document("Deleted Document", self.deleted_document)
        list_result = self.list_deleted_documents(["data"])

        self.assertIn(self.marker, serialise(get_result))
        self.assertIn(self.marker, serialise(list_result))


class TestDeclarationReadOncePerList(CopiesTestCase):
    """Coverage: masking a list of copies reads the hook for the call, not for each row."""

    ROW_COUNT = 200
    MOST_HOOK_READS = 5

    def test_listing_versions_reads_the_hook_a_constant_number_of_times(self):
        docname = f"FAC versioned {frappe.generate_hash(length=8)}"
        for _position in range(self.ROW_COUNT):
            self.create_version("ToDo", docname, {"changed": [["description", "old", self.marker]]})
        self.declare_sensitive_fields({"ToDo": ["description"]})

        with patch("frappe.get_hooks", side_effect=frappe.get_hooks) as get_hooks:
            result = self.list_documents(
                "Version",
                fields=["name", "data", "ref_doctype"],
                filters={"ref_doctype": "ToDo", "docname": docname},
                limit=self.ROW_COUNT,
            )

        self.assertTrue(result.get("success"), result)
        self.assertEqual(len(result["data"]), self.ROW_COUNT)
        self.assert_marker_absent(result)
        hook_reads = [
            call
            for call in get_hooks.call_args_list
            if HOOK_NAME in (*call.args[:1], call.kwargs.get("hook"))
        ]
        self.assertLessEqual(len(hook_reads), self.MOST_HOOK_READS)
