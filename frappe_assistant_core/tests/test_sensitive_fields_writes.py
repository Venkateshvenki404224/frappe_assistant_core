# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that no tool writes, drops or moves a field declared in the assistant_sensitive_fields hook.

Covers:
- update_document and create_document refusing a payload that names a hidden field, on
  the document or in a child-table row.
- update_document replacing a child table or deleting a row that holds a hidden value,
  and moving a row to another parent or table.
- delete_document on a child-table row that holds a hidden value.
- create_document warnings never repeating a child row's hidden values.
- Payload keys that are attributes of the document object rather than fields.
- Unchanged behaviour when no app declares the hook.
"""

from unittest.mock import patch

import frappe

from frappe_assistant_core.plugins.core.tools.create_document import DocumentCreate
from frappe_assistant_core.plugins.core.tools.delete_document import DocumentDelete
from frappe_assistant_core.plugins.core.tools.update_document import DocumentUpdate
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    SensitiveFieldsHookTestCase,
    SensitiveFieldsRoutesTestCase,
    patch_sensitive_fields_hook,
    refusal_text,
    serialise,
)

# Attributes every document object has, with a value a caller could send for each
KEYS_THAT_ARE_NOT_FIELDS = {
    "__dict__": {"injected": 1},
    "flags": {"ignore_permissions": 1},
    "meta": "injected",
    "_doc_before_save": "injected",
}


class TestUpdateDocumentSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    def update_document(self, doctype, name, data):
        return DocumentUpdate().execute({"doctype": doctype, "name": name, "data": data})

    def test_administrator_cannot_write_hook_field(self):
        note = self.create_test_note(content="original content")
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.update_document("Note", note.name, {"content": self.marker})

        self.assert_refused_naming_field(result, "content")
        self.assertEqual(frappe.db.get_value("Note", note.name, "content"), "original content")

    def test_administrator_cannot_write_wildcard_hook_field(self):
        note = self.create_test_note(content="original content")
        self.declare_sensitive_fields({"*": ["content"]})

        result = self.update_document("Note", note.name, {"content": self.marker})

        self.assert_refused_naming_field(result, "content")
        self.assertEqual(frappe.db.get_value("Note", note.name, "content"), "original content")

    def test_payload_mixing_hook_field_and_allowed_field_saves_nothing(self):
        note = self.create_test_note(content="original content", public=0)
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.update_document("Note", note.name, {"public": 1, "content": self.marker})

        self.assert_refused_naming_field(result, "content")
        saved = frappe.db.get_value("Note", note.name, ["public", "content"], as_dict=True)
        self.assertEqual((saved.public, saved.content), (0, "original content"))

    def test_administrator_cannot_write_child_row_hook_field(self):
        original_email = f"original{frappe.generate_hash(length=8)}@example.com"
        contact = self.create_test_contact([original_email])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.update_document(
            "Contact",
            contact.name,
            {"email_ids": [{"email_id": f"{self.marker}@example.com", "is_primary": 1}]},
        )

        self.assert_refused_naming_field(result, "email_id")
        saved_emails = frappe.get_all(
            "Contact Email", filters={"parent": contact.name, "parenttype": "Contact"}, pluck="email_id"
        )
        self.assertEqual(saved_emails, [original_email])

    def test_other_fields_can_still_be_written_when_hook_is_declared(self):
        note = self.create_test_note(content="original content", public=0)
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.update_document("Note", note.name, {"public": 1})

        self.assertTrue(result.get("success"), result)
        saved = frappe.db.get_value("Note", note.name, ["public", "content"], as_dict=True)
        self.assertEqual((saved.public, saved.content), (1, "original content"))

    def test_without_hook_field_is_written(self):
        note = self.create_test_note(content="original content")
        self.declare_no_sensitive_fields()

        result = self.update_document("Note", note.name, {"content": self.marker})

        self.assertTrue(result.get("success"), result)
        self.assertEqual(frappe.db.get_value("Note", note.name, "content"), self.marker)


class TestCreateDocumentSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    def setUp(self):
        super().setUp()
        self.note_title = f"FAC sensitive created note {frappe.generate_hash(length=8)}"

    def create_document(self, doctype, data):
        return DocumentCreate().execute({"doctype": doctype, "data": data})

    def test_administrator_cannot_write_hook_field(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.create_document("Note", {"title": self.note_title, "content": self.marker})

        self.assert_refused_naming_field(result, "content")
        self.assertFalse(frappe.db.exists("Note", {"title": self.note_title}))

    def test_administrator_cannot_write_wildcard_hook_field(self):
        self.declare_sensitive_fields({"*": ["content"]})

        result = self.create_document("Note", {"title": self.note_title, "content": self.marker})

        self.assert_refused_naming_field(result, "content")
        self.assertFalse(frappe.db.exists("Note", {"title": self.note_title}))

    def test_administrator_cannot_write_child_row_hook_field(self):
        first_name = f"Facfirst{frappe.generate_hash(length=8)}"
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.create_document(
            "Contact",
            {
                "first_name": first_name,
                "email_ids": [{"email_id": f"{self.marker}@example.com", "is_primary": 1}],
            },
        )

        self.assert_refused_naming_field(result, "email_id")
        self.assertFalse(frappe.db.exists("Contact", {"first_name": first_name}))

    def test_document_without_hook_field_can_still_be_created(self):
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.create_document("Note", {"title": self.note_title})

        self.assertTrue(result.get("success"), result)
        self.assertTrue(frappe.db.exists("Note", {"title": self.note_title}))

    def test_without_hook_field_is_written(self):
        self.declare_no_sensitive_fields()

        result = self.create_document("Note", {"title": self.note_title, "content": self.marker})

        self.assertTrue(result.get("success"), result)
        self.assertEqual(frappe.db.get_value("Note", result["name"], "content"), self.marker)


class TestUpdateDocumentChildRowsWithHiddenValues(SensitiveFieldsRoutesTestCase):
    """
    Replace mode clears a child table and deleting a row drops it: both destroy hidden values
    the assistant cannot see, so they are refused once a row holds one. Rows are edited by name.
    """

    def create_contact_with_two_emails(self):
        visible_email = f"visible{frappe.generate_hash(length=8)}@example.com"
        return self.create_test_contact([visible_email, f"{self.marker}@example.com"])

    def test_replace_mode_on_table_with_hidden_values_is_refused(self):
        contact = self.create_contact_with_two_emails()
        rows_before = self.get_contact_email_rows(contact)
        self.declare_sensitive_fields({"Contact Email": ["is_primary"]})

        result = self.update_document(
            "Contact",
            contact.name,
            {"email_ids": [{"email_id": f"new{frappe.generate_hash(length=8)}@example.com"}]},
        )

        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertIn("name", refusal_text(result).lower())
        self.assertEqual(self.get_contact_email_rows(contact), rows_before)

    def test_replace_mode_on_empty_table_still_works(self):
        contact = self.create_test_contact([])
        self.declare_sensitive_fields({"Contact Email": ["is_primary"]})
        new_email = f"new{frappe.generate_hash(length=8)}@example.com"

        result = self.update_document("Contact", contact.name, {"email_ids": [{"email_id": new_email}]})

        self.assertTrue(result.get("success"), result)
        self.assertEqual([row.email_id for row in self.get_contact_email_rows(contact)], [new_email])

    def test_deleting_row_whose_hidden_field_holds_a_value_is_refused(self):
        contact = self.create_contact_with_two_emails()
        rows_before = self.get_contact_email_rows(contact)
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.update_document(
            "Contact", contact.name, {"email_ids": [{"name": rows_before[1].name, "_delete": True}]}
        )

        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assert_marker_absent(result)
        self.assertEqual(self.get_contact_email_rows(contact), rows_before)

    def test_patching_visible_fields_of_rows_by_name_still_works(self):
        contact = self.create_contact_with_two_emails()
        first_row, second_row = self.get_contact_email_rows(contact)
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.update_document(
            "Contact",
            contact.name,
            {
                "email_ids": [
                    {"name": first_row.name, "is_primary": 0},
                    {"name": second_row.name, "is_primary": 1},
                ]
            },
        )

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        rows_after = self.get_contact_email_rows(contact)
        self.assertEqual([row.name for row in rows_after], [first_row.name, second_row.name])
        self.assertEqual([row.email_id for row in rows_after], [first_row.email_id, second_row.email_id])
        self.assertEqual([row.is_primary for row in rows_after], [0, 1])


class TestDeleteChildRowWithHiddenValue(SensitiveFieldsRoutesTestCase):
    """Deleting a child row directly destroys a hidden value just like `_delete` on the parent does."""

    def setUp(self):
        super().setUp()
        # delete_document commits on success, which would keep this test's documents
        commit_patcher = patch.object(frappe.db, "commit")
        commit_patcher.start()
        self.addCleanup(commit_patcher.stop)
        visible_email = f"visible{frappe.generate_hash(length=8)}@example.com"
        self.contact = self.create_test_contact([visible_email, f"{self.marker}@example.com"])
        self.rows_before = self.get_contact_email_rows(self.contact)
        self.second_row = self.rows_before[1].name

    def delete_document(self, doctype, name, **arguments):
        return DocumentDelete().execute({"doctype": doctype, "name": name, **arguments})

    def assert_delete_refused_and_row_kept(self, result):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assert_marker_absent(result)
        self.assertEqual(self.get_contact_email_rows(self.contact), self.rows_before)

    def test_deleting_row_whose_hidden_field_holds_a_value_is_refused(self):
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.delete_document("Contact Email", self.second_row)

        self.assert_delete_refused_and_row_kept(result)

    def test_force_deleting_row_whose_hidden_field_holds_a_value_is_refused(self):
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.delete_document("Contact Email", self.second_row, force=True)

        self.assert_delete_refused_and_row_kept(result)

    def test_deleting_row_whose_hidden_fields_are_empty_still_works(self):
        # is_primary is 0 on the second row
        self.declare_sensitive_fields({"Contact Email": ["is_primary"]})

        result = self.delete_document("Contact Email", self.second_row)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(self.get_contact_email_rows(self.contact), self.rows_before[:1])

    def test_without_hook_child_row_is_deleted(self):
        self.declare_no_sensitive_fields()

        result = self.delete_document("Contact Email", self.second_row)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(self.get_contact_email_rows(self.contact), self.rows_before[:1])


class TestUpdateDocumentCannotMoveChildRows(SensitiveFieldsRoutesTestCase):
    """
    A row's parent, parentfield, parenttype and doctype say where it is attached. Rewriting
    them moves a row, hidden values included, out of the table it was written to.
    """

    ATTACHMENT_COLUMNS = ("parent", "parentfield", "parenttype")

    def get_attachment(self, row_name):
        return frappe.db.get_value("Contact Email", row_name, self.ATTACHMENT_COLUMNS, as_dict=True)

    def test_row_carrying_an_attachment_key_is_refused_and_stays_attached(self):
        other_contact = self.create_test_contact([])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})
        attachment_keys = {
            "parentfield": "phone_nos",
            "parent": other_contact.name,
            "parenttype": "ToDo",
            "doctype": "Contact Phone",
        }

        for key, value in attachment_keys.items():
            with self.subTest(key=key):
                # a contact of its own, so one key's outcome cannot change the next one's
                contact = self.create_test_contact([f"{self.marker}{key}@example.com"])
                row_name = self.get_contact_email_rows(contact)[0].name
                attachment_before = self.get_attachment(row_name)

                result = self.update_document(
                    "Contact", contact.name, {"email_ids": [{"name": row_name, key: value}]}
                )

                self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
                self.assert_marker_absent(result)
                self.assertEqual(self.get_attachment(row_name), attachment_before)


class TestCreateDocumentWarnings(SensitiveFieldsHookTestCase):
    """create_document reports each child-row value that was saved differently from the payload."""

    def create_contact(self, **data):
        self.first_name = f"Facfirst{frappe.generate_hash(length=8)}"
        return DocumentCreate().execute(
            {"doctype": "Contact", "data": {"first_name": self.first_name, **data}}
        )

    def test_row_key_that_is_not_a_field_never_returns_the_row_attributes(self):
        self.declare_sensitive_fields({"Dynamic Link": ["link_title"], "Contact Email": ["is_primary"]})

        result = self.create_contact(
            links=[{"link_doctype": "User", "link_name": "Administrator", "__dict__": 1}],
            email_ids=[{"email_id": f"{self.marker}@example.com", "__dict__": 1}],
        )

        # Either outcome is fine: the key is refused, or the document is created without that warning
        returned_text = serialise(result)
        for hidden_attribute in ("link_title': 'Administrator", "link_title': ", "is_primary': "):
            self.assertNotIn(hidden_attribute, returned_text)
        self.assertNotIn("__dict__", [warning["field"] for warning in result.get("warnings") or []])

    def test_hidden_row_field_is_never_compared_in_a_warning(self):
        # Contact makes the only address the primary one, whatever the payload says
        self.declare_sensitive_fields({"Contact Email": ["is_primary"]})

        result = self.create_contact(email_ids=[{"email_id": f"{self.marker}@example.com", "is_primary": 0}])

        self.assertNotIn("is_primary", [warning["field"] for warning in result.get("warnings") or []])
        self.assert_refused_naming_field(result, "is_primary")
        self.assertFalse(frappe.db.exists("Contact", {"first_name": self.first_name}))


class TestKeysThatAreNotFields(SensitiveFieldsRoutesTestCase):
    """
    The tools set every payload key as an attribute. A key that is no field reaches the
    document object itself, where it can switch off checks or be read back in a warning.
    """

    def execute(self, tool, doctype, data, name=None):
        try:
            return tool().execute({"doctype": doctype, "name": name, "data": data})
        except Exception as error:
            self.fail(f"{tool.__name__} raised instead of returning an error: {error!r}")
        finally:
            frappe.clear_messages()

    def update_todo(self, key, value):
        todo = self.create_test_todo(description="original description")
        result = self.execute(DocumentUpdate, "ToDo", {"description": "changed", key: value}, todo.name)
        return result, frappe.db.get_value("ToDo", todo.name, "description") == "original description"

    def update_contact_row(self, key, value):
        contact = self.create_test_contact([f"{frappe.generate_hash(length=8)}@example.com"])
        row_name = self.get_contact_email_rows(contact)[0].name
        data = {"email_ids": [{"name": row_name, key: value}], "last_name": "Changed"}
        result = self.execute(DocumentUpdate, "Contact", data, contact.name)
        return result, not frappe.db.get_value("Contact", contact.name, "last_name")

    def create_todo(self, key, value):
        description = f"FAC created {frappe.generate_hash(length=8)}"
        result = self.execute(DocumentCreate, "ToDo", {"description": description, key: value})
        return result, not frappe.db.exists("ToDo", {"description": description})

    def create_contact_row(self, key, value):
        first_name = f"Facfirst{frappe.generate_hash(length=8)}"
        row = {"email_id": f"{frappe.generate_hash(length=8)}@example.com", key: value}
        result = self.execute(DocumentCreate, "Contact", {"first_name": first_name, "email_ids": [row]})
        return result, not frappe.db.exists("Contact", {"first_name": first_name})

    def assert_every_key_refused(self, declared, write):
        self.declare_sensitive_fields(declared)
        for key, value in KEYS_THAT_ARE_NOT_FIELDS.items():
            with self.subTest(key=key):
                result, nothing_written = write(key, value)

                self.assert_refused_naming_field(result, key)
                self.assertTrue(nothing_written, f"'{key}' was refused after the document was written")

    def test_update_document_refuses_them_on_the_document(self):
        self.assert_every_key_refused({"ToDo": ["color"]}, self.update_todo)

    def test_update_document_refuses_them_in_child_rows(self):
        self.assert_every_key_refused({"Contact Email": ["is_primary"]}, self.update_contact_row)

    def test_create_document_refuses_them_on_the_document(self):
        self.assert_every_key_refused({"ToDo": ["color"]}, self.create_todo)

    def test_create_document_refuses_them_in_child_rows(self):
        self.assert_every_key_refused({"Contact Email": ["is_primary"]}, self.create_contact_row)

    def test_without_a_declaration_for_the_doctype_the_outcome_is_unchanged(self):
        writes = (self.update_todo, self.update_contact_row, self.create_todo, self.create_contact_row)
        for key, value in KEYS_THAT_ARE_NOT_FIELDS.items():
            for write in writes:
                with self.subTest(key=key, write=write.__name__):
                    with patch_sensitive_fields_hook(None):
                        without_hook, nothing_written_without_hook = write(key, value)
                    with patch_sensitive_fields_hook({"Note": ["content"]}):
                        other_doctype_declared, nothing_written_when_declared = write(key, value)

                    self.assertEqual(without_hook.get("error_type"), "not_a_field")
                    self.assert_refused_naming_field(without_hook, key)
                    self.assertTrue(nothing_written_without_hook, f"'{key}' was written with no hook")
                    self.assertTrue(nothing_written_when_declared, f"'{key}' was written with a hook")
                    self.assertEqual(other_doctype_declared, without_hook)


class TestStandardPayloadKeys(SensitiveFieldsRoutesTestCase):
    """Keys Frappe itself defines on every document stay writable; only object attributes are refused."""

    # A harmless value for each key, so a refusal can only come from the key check
    ACCEPTED_KEYS = {
        "docstatus": 0,
        "owner": "Administrator",
        "naming_series": "FAC-",
        "idx": 1,
        "junk": "not a field of any doctype",
        "_assign": "[]",
        "_user_tags": "",
        "_liked_by": "[]",
        "_seen": "[]",
    }
    WRITE_STATEMENTS = ("INSERT", "UPDATE", "DELETE")

    def execute(self, tool, doctype, data, name=None):
        try:
            return tool().execute({"doctype": doctype, "name": name, "data": data})
        except Exception as error:
            self.fail(f"{tool.__name__} raised instead of returning an error: {error!r}")
        finally:
            frappe.clear_messages()

    def execute_recording_writes(self, tool, doctype, data, name=None):
        """Run the tool on the real database and list the write statements it sent to ToDo or Note."""
        with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
            result = self.execute(tool, doctype, data, name)
        queries = [
            str(call.args[0] if call.args else call.kwargs.get("query")) for call in sql.call_args_list
        ]
        writes = [
            query
            for query in queries
            if query.strip().upper().startswith(self.WRITE_STATEMENTS)
            and ("`tabNote`" in query or "`tabToDo`" in query)
        ]
        return result, writes

    def assert_doctype_key_refused(self, result, writes):
        self.assert_refused_naming_field(result, "doctype")
        self.assertNotIn("1054", serialise(result))
        self.assertNotIn("Unknown column", serialise(result))
        self.assertEqual(writes, [])
        self.assertFalse(frappe.db.exists("Note", {"title": self.marker}))
        self.assert_marker_absent(result)

    def test_create_document_names_a_prompt_named_doctype_with_newname(self):
        self.assertEqual(frappe.get_meta("Email Template").autoname, "Prompt")
        self.declare_no_sensitive_fields()

        data = {"subject": "x", "response": "y", "__newname": self.marker}
        result = self.execute(DocumentCreate, "Email Template", data)

        self.assertNotEqual(result.get("error_type"), "not_a_field", result.get("error"))
        self.assertTrue(result.get("success"), f"Expected the template to be created, got: {result}")
        self.assertEqual(result.get("name"), self.marker)
        self.assertTrue(frappe.db.exists("Email Template", self.marker))

    def test_create_document_refuses_another_doctype_in_the_payload(self):
        self.declare_sensitive_fields({"Note": ["content"]})
        description = f"FAC created {frappe.generate_hash(length=8)}"
        data = {"doctype": "Note", "content": self.marker, "title": self.marker, "description": description}

        result, writes = self.execute_recording_writes(DocumentCreate, "ToDo", data)

        self.assert_doctype_key_refused(result, writes)
        self.assertFalse(frappe.db.exists("ToDo", {"description": description}))

    def test_update_document_refuses_another_doctype_in_the_payload(self):
        todo = self.create_test_todo(description="original description")
        self.declare_sensitive_fields({"Note": ["content"]})
        data = {"doctype": "Note", "content": self.marker, "title": self.marker, "description": "changed"}

        result, writes = self.execute_recording_writes(DocumentUpdate, "ToDo", data, todo.name)

        self.assert_doctype_key_refused(result, writes)
        self.assertEqual(frappe.db.get_value("ToDo", todo.name, "description"), "original description")

    def test_payload_doctype_equal_to_the_target_is_accepted_in_any_case(self):
        self.declare_sensitive_fields({"Note": ["content"]})
        for payload_doctype in ("ToDo", "todo", "TODO"):
            with self.subTest(tool="create_document", payload_doctype=payload_doctype):
                description = f"FAC created {frappe.generate_hash(length=8)}"
                data = {"doctype": payload_doctype, "description": description}

                result = self.execute(DocumentCreate, "ToDo", data)

                self.assertTrue(result.get("success"), f"Expected the ToDo to be created, got: {result}")
                self.assertEqual(frappe.db.get_value("ToDo", result.get("name"), "description"), description)

            with self.subTest(tool="update_document", payload_doctype=payload_doctype):
                todo = self.create_test_todo(description="original description")
                data = {"doctype": payload_doctype, "description": "changed"}

                result = self.execute(DocumentUpdate, "ToDo", data, todo.name)

                self.assertTrue(result.get("success"), f"Expected the ToDo to be updated, got: {result}")
                self.assertEqual(frappe.db.get_value("ToDo", todo.name, "description"), "changed")

    def test_standard_keys_are_not_refused_by_the_key_check(self):
        self.declare_no_sensitive_fields()
        for key, value in self.ACCEPTED_KEYS.items():
            with self.subTest(tool="create_document", key=key):
                description = f"FAC created {frappe.generate_hash(length=8)}"
                result = self.execute(DocumentCreate, "ToDo", {"description": description, key: value})
                self.assertNotEqual(result.get("error_type"), "not_a_field", result.get("error"))

            with self.subTest(tool="update_document", key=key):
                todo = self.create_test_todo(description="original description")
                result = self.execute(
                    DocumentUpdate, "ToDo", {"description": "changed", key: value}, todo.name
                )
                self.assertNotEqual(result.get("error_type"), "not_a_field", result.get("error"))

    def test_child_row_delete_key_is_not_refused_by_the_key_check(self):
        self.declare_no_sensitive_fields()
        contact = self.create_test_contact([f"{frappe.generate_hash(length=8)}@example.com"])
        row_name = self.get_contact_email_rows(contact)[0].name

        data = {"email_ids": [{"name": row_name, "_delete": 1}]}
        result = self.execute(DocumentUpdate, "Contact", data, contact.name)

        self.assertNotEqual(result.get("error_type"), "not_a_field", result.get("error"))
        self.assertTrue(result.get("success"), f"Expected the row to be deleted, got: {result}")
        self.assertEqual(self.get_contact_email_rows(contact), [])

    def test_refused_key_returns_not_a_field_naming_the_key(self):
        self.declare_no_sensitive_fields()
        todo = self.create_test_todo(description="original description")
        description = f"FAC created {frappe.generate_hash(length=8)}"
        flags = {"ignore_permissions": 1}
        results = {
            "create_document": self.execute(
                DocumentCreate, "ToDo", {"description": description, "flags": flags}
            ),
            "update_document": self.execute(
                DocumentUpdate, "ToDo", {"description": "changed", "flags": flags}, todo.name
            ),
        }

        for tool, result in results.items():
            with self.subTest(tool=tool):
                self.assertIs(result.get("success"), False)
                self.assertEqual(result.get("error_type"), "not_a_field")
                self.assertIn("flags", result.get("error"))
        self.assertFalse(frappe.db.exists("ToDo", {"description": description}))
        self.assertEqual(frappe.db.get_value("ToDo", todo.name, "description"), "original description")
