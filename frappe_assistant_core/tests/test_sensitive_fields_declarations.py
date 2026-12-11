# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests for reading the assistant_sensitive_fields hook and masking a document with it.

Covers:
- `get_hook_sensitive_fields` resolution (doctype + "*" union, several apps, undeclared).
- `filter_sensitive_fields` masking for every role, copies and child-table rows.
- Child rows masked by the table field's child DocType, never by a "doctype" key they carry.
- Normalising the declaration (case, tuples, malformed entries), read from the hook or
  passed to the masking functions as a plain dict.
- DocType names in the declaration matched in any case, and declarations for DocTypes the
  site does not have.
"""

import frappe

from frappe_assistant_core.core import sensitive_fields
from frappe_assistant_core.core.security_config import filter_sensitive_fields
from frappe_assistant_core.plugins.core.tools.chatgpt_fetch import ChatGPTFetch
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    HOOK_NAME,
    MASK,
    SensitiveFieldsHookTestCase,
    SensitiveFieldsRoutesTestCase,
    refusal_text,
    serialise,
)


class TestGetHookSensitiveFields(SensitiveFieldsHookTestCase):
    """get_hook_sensitive_fields(doctype) -> set[str]"""

    def hook_sensitive_fields(self, doctype):
        helper = getattr(sensitive_fields, "get_hook_sensitive_fields", None)
        self.assertIsNotNone(helper, "sensitive_fields.get_hook_sensitive_fields is not implemented")
        return helper(doctype)

    def test_returns_union_of_doctype_and_wildcard_fields(self):
        self.declare_sensitive_fields({"ToDo": ["description", "color"], "*": ["priority"]})

        self.assertEqual(self.hook_sensitive_fields("ToDo"), {"description", "color", "priority"})

    def test_wildcard_fields_apply_to_doctype_without_its_own_entry(self):
        self.declare_sensitive_fields({"ToDo": ["description"], "*": ["priority"]})

        self.assertEqual(self.hook_sensitive_fields("Note"), {"priority"})

    def test_doctype_without_entry_and_without_wildcard_has_no_hook_fields(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        self.assertEqual(self.hook_sensitive_fields("Note"), set())

    def test_merges_declarations_from_several_apps(self):
        merged_hooks = {}
        first_app = {"ToDo": ["description"], "*": ["color"]}
        second_app = {"ToDo": ["status", "description"], "Note": ["content"], "*": ["priority"]}
        for app_declaration in (first_app, second_app):
            # frappe.append_hook is what frappe.get_hooks uses to merge each app's hooks.py
            frappe.append_hook(merged_hooks, HOOK_NAME, app_declaration)
        self.declare_sensitive_fields(merged_hooks[HOOK_NAME])

        self.assertEqual(self.hook_sensitive_fields("ToDo"), {"description", "status", "color", "priority"})
        self.assertEqual(self.hook_sensitive_fields("Note"), {"content", "color", "priority"})
        self.assertEqual(self.hook_sensitive_fields("Contact"), {"color", "priority"})

    def test_empty_set_when_no_app_declares_the_hook(self):
        self.declare_no_sensitive_fields()

        self.assertEqual(self.hook_sensitive_fields("ToDo"), set())


class TestFilterSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    """filter_sensitive_fields(doc_dict, doctype, user_role) with the hook declared."""

    def test_system_manager_hook_field_is_masked(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        todo = {"doctype": "ToDo", "name": "TODO-1", "description": self.marker, "status": "Open"}

        filtered = filter_sensitive_fields(todo, "ToDo", "System Manager")

        self.assertEqual(filtered["description"], MASK)
        self.assertEqual(filtered["status"], "Open")
        self.assertEqual(filtered["name"], "TODO-1")

    def test_wildcard_hook_field_is_masked_for_system_manager(self):
        self.declare_sensitive_fields({"*": ["description"]})
        todo = {"doctype": "ToDo", "name": "TODO-1", "description": self.marker}

        filtered = filter_sensitive_fields(todo, "ToDo", "System Manager")

        self.assertEqual(filtered["description"], MASK)

    def test_hook_field_is_masked_for_every_other_role(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        for user_role in ("Assistant Admin", "Assistant User", "Default"):
            with self.subTest(user_role=user_role):
                todo = {"doctype": "ToDo", "name": "TODO-1", "description": self.marker, "status": "Open"}

                filtered = filter_sensitive_fields(todo, "ToDo", user_role)

                self.assertEqual(filtered["description"], MASK)
                self.assertEqual(filtered["status"], "Open")

    def test_system_manager_gets_a_copy_and_input_is_not_mutated(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        todo = {"doctype": "ToDo", "name": "TODO-1", "description": self.marker}

        filtered = filter_sensitive_fields(todo, "ToDo", "System Manager")

        self.assertIsNot(filtered, todo)
        self.assertEqual(todo["description"], self.marker)

    def test_child_rows_are_masked_with_the_row_doctype_rules(self):
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_id": "parent@example.com",
            "email_ids": [
                {"doctype": "Contact Email", "name": "row-1", "email_id": f"{self.marker}@example.com"},
                {"doctype": "Contact Email", "name": "row-2", "email_id": "other@example.com"},
            ],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "System Manager")

        self.assertEqual([row["email_id"] for row in filtered["email_ids"]], [MASK, MASK])
        self.assertEqual([row["name"] for row in filtered["email_ids"]], ["row-1", "row-2"])
        # "Contact" itself declares nothing, so the parent's own field of the same name stays
        self.assertEqual(filtered["email_id"], "parent@example.com")

    def test_parent_doctype_rules_are_not_applied_to_child_rows(self):
        self.declare_sensitive_fields({"Contact": ["email_id"]})
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_id": f"{self.marker}@example.com",
            "email_ids": [{"doctype": "Contact Email", "name": "row-1", "email_id": "row@example.com"}],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "System Manager")

        self.assertEqual(filtered["email_id"], MASK)
        self.assertEqual(filtered["email_ids"][0]["email_id"], "row@example.com")

    def test_wildcard_hook_field_is_masked_in_child_rows(self):
        self.declare_sensitive_fields({"*": ["email_id"]})
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_ids": [
                {"doctype": "Contact Email", "name": "row-1", "email_id": f"{self.marker}@example.com"}
            ],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "Assistant User")

        self.assertEqual(filtered["email_ids"][0]["email_id"], MASK)

    def test_child_rows_of_the_input_are_not_mutated(self):
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})
        secret_email = f"{self.marker}@example.com"
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_ids": [{"doctype": "Contact Email", "name": "row-1", "email_id": secret_email}],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "System Manager")

        self.assertEqual(filtered["email_ids"][0]["email_id"], MASK)
        self.assertEqual(contact["email_ids"][0]["email_id"], secret_email)

    def test_system_manager_still_sees_built_in_sensitive_fields(self):
        self.declare_sensitive_fields({"User": ["phone"]})
        user = {"doctype": "User", "name": "someone@example.com", "api_key": "key-123", "phone": self.marker}

        filtered = filter_sensitive_fields(user, "User", "System Manager")

        self.assertEqual(filtered["api_key"], "key-123")
        self.assertEqual(filtered["phone"], MASK)

    def test_assistant_user_built_in_masking_is_kept_alongside_hook_fields(self):
        self.declare_sensitive_fields({"User": ["phone"]})
        user = {
            "doctype": "User",
            "name": "someone@example.com",
            "api_key": "key-123",
            "owner": "Administrator",
            "phone": self.marker,
            "full_name": "Some One",
        }

        filtered = filter_sensitive_fields(user, "User", "Assistant User")

        self.assertEqual(filtered["api_key"], MASK)
        self.assertEqual(filtered["owner"], MASK)
        self.assertEqual(filtered["phone"], MASK)
        self.assertEqual(filtered["full_name"], "Some One")

    def test_without_hook_system_manager_sees_every_field(self):
        self.declare_no_sensitive_fields()
        user = {"doctype": "User", "name": "someone@example.com", "api_key": "key-123", "phone": "12345"}

        filtered = filter_sensitive_fields(user, "User", "System Manager")

        self.assertEqual(filtered, user)

    def test_without_hook_assistant_user_masking_is_unchanged(self):
        self.declare_no_sensitive_fields()
        user = {"doctype": "User", "name": "someone@example.com", "api_key": "key-123", "phone": "12345"}

        filtered = filter_sensitive_fields(user, "User", "Assistant User")

        self.assertEqual(filtered["api_key"], MASK)
        self.assertEqual(filtered["phone"], "12345")


class TestForgedChildRowDoctype(SensitiveFieldsRoutesTestCase):
    """Child rows are masked by the table field's child DocType, never by a "doctype" key they carry."""

    def setUp(self):
        super().setUp()
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

    def test_child_query_aliasing_a_column_as_doctype_never_returns_hook_field(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])

        result = self.list_documents(
            "Contact",
            fields=["name", {"email_ids": ["*", {"IFNULL": ["parenttype", "''"], "as": "doctype"}]}],
            filters={"name": contact.name},
        )

        self.assert_marker_absent(result)

    def test_child_rows_with_a_wrong_doctype_key_are_masked_by_the_table_child_doctype(self):
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_ids": [
                {"doctype": "Contact", "name": "row-1", "email_id": f"{self.marker}1@example.com"},
                {"doctype": "Contact Email", "name": "row-2", "email_id": f"{self.marker}2@example.com"},
            ],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "System Manager")

        self.assertEqual([row["email_id"] for row in filtered["email_ids"]], [MASK, MASK])

    def test_child_rows_without_a_doctype_key_are_masked_by_the_table_child_doctype(self):
        contact = {
            "doctype": "Contact",
            "name": "CONTACT-1",
            "email_ids": [{"name": "row-1", "email_id": f"{self.marker}@example.com"}],
        }

        filtered = filter_sensitive_fields(contact, "Contact", "System Manager")

        self.assertEqual(filtered["email_ids"][0]["email_id"], MASK)


class TestDeclarationNormalisation(SensitiveFieldsRoutesTestCase):
    def declare_through_hooks_merge(self, app_declaration):
        """Merge one app's declaration the way frappe.get_hooks merges hooks.py values."""
        merged_hooks = {}
        frappe.append_hook(merged_hooks, HOOK_NAME, app_declaration)
        self.declare_sensitive_fields(merged_hooks[HOOK_NAME])

    def test_fieldname_declared_in_another_case_still_masks_child_rows(self):
        # A primary email is copied to the parent Contact, which this declaration leaves visible.
        primary_email = f"primary{frappe.generate_hash(length=8)}@example.com"
        contact = self.create_test_contact([primary_email, f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["Email_ID"]})

        get_result = self.get_document("Contact", contact.name)
        list_result = self.list_documents(
            "Contact", fields=["name", {"email_ids": ["*"]}], filters={"name": contact.name}
        )

        self.assertTrue(get_result.get("success"), get_result)
        self.assert_marker_absent(get_result)
        self.assertTrue(list_result.get("success"), list_result)
        self.assert_marker_absent(list_result)

    def test_tuple_declaration_masks_every_field_in_it(self):
        todo = self.create_test_todo(description=f"{self.marker}d", sender=f"{self.marker}@example.com")
        self.declare_through_hooks_merge({"ToDo": ("description", "sender")})

        get_result = self.get_document("ToDo", todo.name)
        list_result = self.list_documents(
            "ToDo", fields=["name", "description", "sender"], filters={"name": todo.name}
        )

        self.assertTrue(get_result.get("success"), get_result)
        self.assertEqual((get_result["data"]["description"], get_result["data"]["sender"]), (MASK, MASK))
        self.assertTrue(list_result.get("success"), list_result)
        self.assert_marker_absent(list_result)

    def test_malformed_declaration_is_refused_naming_the_hook(self):
        todo = self.create_test_todo(description="visible description")
        self.declare_through_hooks_merge({"ToDo": [{"field": "description"}], "Note": 5})
        tool_calls = {
            "list_documents": lambda: self.list_documents(
                "ToDo", fields=["name"], filters={"name": todo.name}
            ),
            "get_document": lambda: self.get_document("ToDo", todo.name),
        }

        for tool_name, call_tool in tool_calls.items():
            with self.subTest(tool=tool_name):
                result = call_tool()

                # Skipping a declaration that cannot be read would leave its fields visible
                self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
                self.assertFalse(result.get("data"))
                self.assertIn(HOOK_NAME, refusal_text(result))


class TestDeclarationPassedAsPlainDict(SensitiveFieldsHookTestCase):
    """A caller may hand the masking functions a declaration as hooks.py writes it."""

    DECLARATIONS = {
        "DocType name as the site spells it": {"Contact Email": ["email_id"]},
        "fieldnames in a tuple": {"Contact Email": ("email_id",)},
        "fieldname in another case": {"contact email": ["Email_ID"]},
        "one fieldname as a string": {"contact email": "email_id"},
        "every DocType, in another case": {"*": ("EMAIL_ID",)},
    }

    def setUp(self):
        super().setUp()
        self.declare_no_sensitive_fields()
        self.row = {"doctype": "Contact Email", "email_id": f"{self.marker}@example.com", "is_primary": 1}

    def test_mask_hook_sensitive_fields_masks_the_declared_field(self):
        for description, declared in self.DECLARATIONS.items():
            with self.subTest(declaration=description):
                masked = sensitive_fields.mask_hook_sensitive_fields(self.row, "Contact Email", declared)

                self.assertEqual(masked["email_id"], MASK)
                self.assertEqual(masked["is_primary"], 1)

    def test_filter_sensitive_fields_masks_the_declared_field_in_child_rows(self):
        contact = {"doctype": "Contact", "first_name": "Visible", "email_ids": [self.row]}

        for description, declared in self.DECLARATIONS.items():
            with self.subTest(declaration=description):
                filtered = filter_sensitive_fields(contact, "Contact", "System Manager", declared)

                self.assertEqual(filtered["email_ids"][0]["email_id"], MASK)
                self.assertEqual(filtered["first_name"], "Visible")
                self.assert_marker_absent(filtered)


class TestDeclaredDoctypeNameInAnotherCase(SensitiveFieldsRoutesTestCase):
    """The database finds `tabtodo` for "todo", so the declaration has to match it as well."""

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo(priority="High")
        self.declare_sensitive_fields({"todo": ["description"]})

    def test_get_document_hides_the_field(self):
        result = self.get_document("ToDo", self.todo.name)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"]["description"], MASK)
        self.assertEqual(result["data"]["priority"], "High")

    def test_list_documents_hides_the_field(self):
        for fields in (["*"], ["name", "description"]):
            with self.subTest(fields=fields):
                result = self.list_documents("ToDo", fields=fields, filters={"name": self.todo.name})

                self.assertTrue(result.get("success"), result)
                self.assertEqual([row["name"] for row in result["data"]], [self.todo.name])
                self.assert_marker_absent(result)

    def test_fetch_hides_the_field(self):
        result = ChatGPTFetch().execute({"id": f"ToDo/{self.todo.name}"})

        self.assertIn(self.todo.name, serialise(result))
        self.assert_marker_absent(result)

    def test_update_document_refuses_to_write_the_field(self):
        result = self.update_document("ToDo", self.todo.name, {"description": "overwritten"})

        self.assert_refused_naming_field(result, "description")
        self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "description"), self.marker)


class TestDeclarationForMissingDoctype(SensitiveFieldsRoutesTestCase):
    """An app may declare fields of a DocType that belongs to an app this site does not have."""

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo(description="visible description")
        self.declare_sensitive_fields({"No Such DocType XYZ": ["a"]})

    def test_get_document_on_another_doctype_still_works(self):
        result = self.get_document("ToDo", self.todo.name)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"]["description"], "visible description")

    def test_list_documents_on_another_doctype_still_works(self):
        result = self.list_documents("ToDo", fields=["name", "description"], filters={"name": self.todo.name})

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "description": "visible description"}])
