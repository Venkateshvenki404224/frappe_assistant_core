# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that get_document and list_documents never return a field declared in the
assistant_sensitive_fields hook.

Covers:
- get_document masking the document and its child-table rows.
- list_documents leaving the field out of the columns, and refusing a filter or an order
  that reads it, in every form frappe accepts (alias, qualified name, function, case).
- list_documents reaching another DocType through a child-table or link-field path, and
  through the join alias of a link field.
- The DocType element of a four-element filter not being taken for a field.
- Unchanged behaviour when no app declares the hook.
"""

import frappe

from frappe_assistant_core.plugins.core.tools.get_document import DocumentGet
from frappe_assistant_core.plugins.core.tools.list_documents import DocumentList
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    MASK,
    SensitiveFieldsHookTestCase,
    SensitiveFieldsRoutesTestCase,
    refusal_text,
)


class TestGetDocumentSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    def get_document(self, doctype, name):
        return DocumentGet().execute({"doctype": doctype, "name": name})

    def test_administrator_gets_hook_field_masked(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.get_document("ToDo", todo.name)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assertEqual(result["data"]["description"], MASK)
        self.assertEqual(result["data"]["name"], todo.name)
        self.assertEqual(result["data"]["status"], "Open")

    def test_administrator_gets_wildcard_hook_field_masked(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"*": ["description"]})

        result = self.get_document("ToDo", todo.name)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assertEqual(result["data"]["description"], MASK)

    def test_administrator_gets_child_table_hook_field_masked(self):
        primary_email = f"primary{frappe.generate_hash(length=8)}@example.com"
        contact = self.create_test_contact([primary_email, f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.get_document("Contact", contact.name)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assertEqual([row["email_id"] for row in result["data"]["email_ids"]], [MASK, MASK])
        self.assertEqual(result["data"]["first_name"], contact.first_name)

    def test_hook_on_another_doctype_does_not_mask_this_one(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"Note": ["description"]})

        result = self.get_document("ToDo", todo.name)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"]["description"], self.marker)

    def test_without_hook_administrator_gets_the_real_value(self):
        todo = self.create_test_todo()
        self.declare_no_sensitive_fields()

        result = self.get_document("ToDo", todo.name)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"]["description"], self.marker)


class TestListDocumentsSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo()

    def list_todos(self, **arguments):
        return DocumentList().execute({"doctype": "ToDo", **arguments})

    def assert_refused_without_rows_or_counts(self, result):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertNotIn("count", result)
        self.assertNotIn("total_count", result)
        self.assertFalse(result.get("data"))
        self.assert_marker_absent(result)

    def test_plainly_requested_hook_field_value_is_never_returned(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.list_todos(fields=["name", "description"], filters={"name": self.todo.name})

        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)
        self.assertEqual([row["name"] for row in result["data"]], [self.todo.name])

    def test_all_fields_request_never_returns_hook_field_value(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.list_todos(fields=["*"], filters={"name": self.todo.name})

        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)
        self.assertEqual([row["name"] for row in result["data"]], [self.todo.name])
        self.assertEqual(result["data"][0]["status"], "Open")

    def test_wildcard_hook_field_value_is_never_returned(self):
        self.declare_sensitive_fields({"*": ["description"]})

        result = self.list_todos(fields=["name", "description"], filters={"name": self.todo.name})

        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)

    def test_aliased_and_qualified_hook_field_value_is_never_returned(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        field_forms = (
            "description as d",
            "`tabToDo`.`description` as d",
            "`tabToDo`.`description`",
            "tabToDo.description",
            "`description`",
        )

        for field_form in field_forms:
            with self.subTest(field=field_form):
                result = self.list_todos(fields=["name", field_form], filters={"name": self.todo.name})

                self.assert_marker_absent(result)

    def assert_left_out_or_refused(self, result):
        """The hook field is either reported as left out of a successful query, or the query is refused."""
        self.assert_marker_absent(result)
        if result.get("success"):
            self.assertTrue(
                result.get("restricted_fields"), f"Hidden field not reported as left out: {result}"
            )
        else:
            self.assertFalse(result.get("data"))
            self.assertNotIn("total_count", result)

    def test_function_over_hook_field_never_returns_its_value(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        # Frappe itself rejects SQL functions written as strings; the outcome is asserted
        # explicitly so these forms stay covered if that check is ever relaxed.
        field_forms = (
            "max(description) as m",
            "ifnull(description, '') as m",
            {"MAX": "description", "as": "m"},
        )

        for field_form in field_forms:
            with self.subTest(field=field_form):
                result = self.list_todos(fields=[field_form], filters={"name": self.todo.name})

                self.assert_left_out_or_refused(result)

    def test_filter_on_hook_field_is_refused(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        pattern = f"{self.marker_prefix}%"
        filter_forms = {
            "dict": {"description": ["like", pattern]},
            "list with doctype": [["ToDo", "description", "like", pattern]],
            "list without doctype": [["description", "like", pattern]],
            "single flat filter": ["description", "like", pattern],
        }

        for label, filters in filter_forms.items():
            with self.subTest(filters=label):
                result = self.list_todos(fields=["name"], filters=filters)

                self.assert_refused_without_rows_or_counts(result)
                # The refusal is the assistant's own, naming the hidden field, not a query error
                self.assertIn("description", refusal_text(result))

    def test_filter_on_wildcard_hook_field_is_refused(self):
        self.declare_sensitive_fields({"*": ["description"]})

        result = self.list_todos(fields=["name"], filters={"description": ["like", f"{self.marker_prefix}%"]})

        self.assert_refused_without_rows_or_counts(result)

    def test_order_by_hook_field_is_refused(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})
        order_by_forms = (
            "description desc",
            "`tabToDo`.`description`",
            "description",
            "creation desc, description asc",
        )

        for order_by in order_by_forms:
            with self.subTest(order_by=order_by):
                result = self.list_todos(fields=["name"], filters={"name": self.todo.name}, order_by=order_by)

                self.assert_refused_without_rows_or_counts(result)

    def test_unrelated_fields_filters_and_order_by_still_work(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.list_todos(
            fields=["name", "status", "priority"],
            filters={"name": self.todo.name, "status": "Open"},
            order_by="modified desc",
        )

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["data"], [{"name": self.todo.name, "status": "Open", "priority": "Medium"}])

    def test_field_whose_name_only_starts_with_a_hook_field_still_works(self):
        self.declare_sensitive_fields({"ToDo": ["assigned_by"]})
        frappe.db.set_value("ToDo", self.todo.name, "assigned_by_full_name", "Fac Assigner")

        result = self.list_todos(
            fields=["name", "assigned_by_full_name"],
            filters={"name": self.todo.name, "assigned_by_full_name": ["like", "Fac Assign%"]},
            order_by="assigned_by_full_name asc",
        )

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "assigned_by_full_name": "Fac Assigner"}])

    def test_without_hook_fields_filters_and_order_by_are_unchanged(self):
        self.declare_no_sensitive_fields()

        result = self.list_todos(
            fields=["name", "description"],
            filters={"description": ["like", f"{self.marker_prefix}%"]},
            order_by="description desc",
        )

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["data"], [{"name": self.todo.name, "description": self.marker}])


class TestListDocumentsReachingOtherDoctypes(SensitiveFieldsHookTestCase):
    """
    list_documents can read another DocType's field through a child-table or link-field
    path ("email_ids.email_id", "role.home_page"). A hook field of that other DocType has
    to stay hidden on this route as well.
    """

    def list_documents(self, doctype, **arguments):
        return DocumentList().execute({"doctype": doctype, **arguments})

    def assert_refused(self, result):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertNotIn("total_count", result)
        self.assertFalse(result.get("data"))

    def create_contact_with_secret_email(self):
        primary_email = f"primary{frappe.generate_hash(length=8)}@example.com"
        return self.create_test_contact([primary_email, f"{self.marker}@example.com"])

    def test_child_table_hook_field_value_is_never_returned(self):
        contact = self.create_contact_with_secret_email()
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})
        field_forms = (
            "email_ids.email_id",
            "email_ids.email_id as e",
            "`tabContact Email`.`email_id`",
        )

        for field_form in field_forms:
            with self.subTest(field=field_form):
                result = self.list_documents(
                    "Contact", fields=["name", field_form], filters={"name": contact.name}
                )

                self.assert_marker_absent(result)

    def test_filter_on_child_table_hook_field_is_refused(self):
        self.create_contact_with_secret_email()
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.list_documents(
            "Contact",
            fields=["name"],
            filters=[["Contact Email", "email_id", "like", f"{self.marker_prefix}%"]],
        )

        self.assert_refused(result)

    def test_order_by_child_table_hook_field_is_refused(self):
        contact = self.create_contact_with_secret_email()
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.list_documents(
            "Contact", fields=["name"], filters={"name": contact.name}, order_by="email_ids.email_id desc"
        )

        self.assert_refused(result)

    def test_linked_doctype_hook_field_value_is_never_returned(self):
        role = self.create_test_role(home_page=f"/{self.marker}")
        todo = self.create_test_todo(description="linked to a role", role=role.name)
        self.declare_sensitive_fields({"Role": ["home_page"]})

        for field_form in ("role.home_page", "role.home_page as h"):
            with self.subTest(field=field_form):
                result = self.list_documents("ToDo", fields=["name", field_form], filters={"name": todo.name})

                self.assert_marker_absent(result)

    def test_filter_on_linked_doctype_hook_field_is_refused(self):
        role = self.create_test_role(home_page=f"/{self.marker}")
        self.create_test_todo(description="linked to a role", role=role.name)
        self.declare_sensitive_fields({"Role": ["home_page"]})

        result = self.list_documents(
            "ToDo", fields=["name"], filters={"role.home_page": ["like", f"/{self.marker_prefix}%"]}
        )

        self.assert_refused(result)


class TestListDocumentsLinkJoinAlias(SensitiveFieldsRoutesTestCase):
    """
    A link-field path ("role.name") makes frappe join the linked table under an alias
    (`tab_Role_1`). Naming that alias must not reach a hook field of the linked DocType.
    """

    def setUp(self):
        super().setUp()
        self.role = self.create_test_role(home_page=f"/{self.marker}")
        self.todo = self.create_test_todo(description="linked to a role", role=self.role.name)
        self.declare_sensitive_fields({"Role": ["home_page"]})

    def test_join_alias_column_never_returns_linked_hook_field(self):
        result = self.list_documents(
            "ToDo",
            fields=["name", "role.name as r", {"IFNULL": ["`tab_Role_1`.`home_page`", "''"], "as": "h"}],
            filters={"name": self.todo.name},
        )

        self.assert_marker_absent(result)

    def test_filter_through_join_alias_is_refused(self):
        pattern = f"/{self.marker_prefix}%"
        filter_forms = {
            "list with alias as doctype": [
                ["role.name", "=", self.role.name],
                ["_Role_1", "home_page", "like", pattern],
            ],
            "dict key with backticked alias": {
                "role.name": self.role.name,
                "`tab_Role_1`.`home_page`": ["like", pattern],
            },
        }

        for label, filters in filter_forms.items():
            with self.subTest(filters=label):
                result = self.list_documents("ToDo", fields=["name", "role.name as r"], filters=filters)

                self.assert_refused_without_rows_or_counts(result)

    def test_order_by_join_alias_is_refused(self):
        result = self.list_documents(
            "ToDo",
            fields=["name", "role.name as r"],
            filters={"name": self.todo.name},
            order_by="`tab_Role_1`.`home_page` desc",
        )

        self.assert_refused_without_rows_or_counts(result)


class TestFilterDoctypeElementIsNotAField(SensitiveFieldsRoutesTestCase):
    """In [doctype, field, operator, value] the first element names a DocType, not a field."""

    def test_doctype_of_the_filtered_list_named_in_filter_is_not_refused(self):
        self.create_test_todo(description="any todo")
        self.declare_sensitive_fields({"*": ["todo"]})

        result = self.list_documents(
            "ToDo", fields=["name"], filters=[["ToDo", "name", "like", "%"]], limit=1
        )

        self.assertTrue(result.get("success"), result)

    def test_child_doctype_named_in_filter_is_not_refused(self):
        self.declare_sensitive_fields({"*": ["email"]})

        result = self.list_documents(
            "Contact", fields=["name"], filters=[["Contact Email", "is_primary", "=", 1]], limit=1
        )

        self.assertTrue(result.get("success"), result)


class TestListDocumentsResolutionCoverage(SensitiveFieldsRoutesTestCase):
    """
    Each form below reaches the hidden value in a raw frappe.get_all (or, where frappe rejects
    it, is answered by the assistant's own refusal), so it fails if its resolution branch goes.
    """

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo()

    def test_case_variant_field_requests_never_return_hook_field(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        for field_form in ("DESCRIPTION", "Description as d", "`DESCRIPTION`"):
            with self.subTest(field=field_form):
                result = self.list_documents(
                    "ToDo", fields=["name", field_form], filters={"name": self.todo.name}
                )

                self.assert_marker_absent(result)
                self.assertTrue(result.get("success"), result)

    def test_unqualified_child_field_is_resolved_through_child_tables(self):
        contact = frappe.new_doc("Contact")
        contact.update({"first_name": f"Facfirst{frappe.generate_hash(length=8)}"})
        # The link title is the ToDo's title, its description, which holds the marker
        contact.append("links", {"link_doctype": "ToDo", "link_name": self.todo.name})
        contact.insert(ignore_permissions=True)
        self.declare_sensitive_fields({"Dynamic Link": ["link_title"]})

        result = self.list_documents("Contact", fields=["name", "link_title"], filters={"name": contact.name})

        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)
        self.assertIn("Dynamic Link.link_title", result.get("restricted_fields", []))

    def test_flat_list_of_strings_as_filters_is_refused(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.list_documents("ToDo", fields=["name"], filters=["name", "description as d"])

        self.assert_refused_without_rows_or_counts(result)

    def test_child_query_dict_never_returns_child_hook_field(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        for child_fields in (["email_id"], ["email_id as e"]):
            with self.subTest(child_fields=child_fields):
                result = self.list_documents(
                    "Contact", fields=["name", {"email_ids": child_fields}], filters={"name": contact.name}
                )

                self.assert_marker_absent(result)
                self.assertTrue(result.get("success"), result)
