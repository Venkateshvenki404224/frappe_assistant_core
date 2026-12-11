# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that search_doctype and search_link never find or describe a record by a field
declared in the assistant_sensitive_fields hook.

Covers:
- search_doctype leaving the field out of the searched and the returned fields.
- search_link on DocTypes whose title, search or sort field, or standard query, reads a
  hidden field.
- search_link filters that reach a hidden field of another DocType through a child-table
  or link-field path.
"""

from unittest.mock import patch

import frappe

from frappe_assistant_core.plugins.core.tools.search_doctype import SearchDoctype
from frappe_assistant_core.plugins.core.tools.search_link import SearchLink
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    SensitiveFieldsHookTestCase,
    SensitiveFieldsRoutesTestCase,
    refusal_text,
)


class TestSearchDoctypeSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    def search(self, doctype, query):
        return SearchDoctype().execute({"doctype": doctype, "query": query})

    def test_record_is_not_found_through_its_hook_field(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.search("ToDo", self.marker_prefix)

        self.assert_marker_absent(result)
        self.assertNotIn("description", result.get("search_fields", []))
        self.assertNotIn(todo.name, [row.get("name") for row in result.get("results", [])])

    def test_record_found_through_another_field_comes_back_without_the_hook_field(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact": ["email_id"]})

        result = self.search("Contact", contact.first_name)

        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)
        self.assertNotIn("email_id", result["search_fields"])
        self.assertEqual([row["name"] for row in result["results"]], [contact.name])

    def test_wildcard_hook_field_is_not_searched(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"*": ["description"]})

        result = self.search("ToDo", self.marker_prefix)

        self.assert_marker_absent(result)
        self.assertNotIn(todo.name, [row.get("name") for row in result.get("results", [])])

    def test_without_hook_record_is_found_with_its_value(self):
        todo = self.create_test_todo()
        self.declare_no_sensitive_fields()

        result = self.search("ToDo", self.marker_prefix)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["results"], [{"name": todo.name, "description": self.marker}])


class TestSearchLinkHiddenFields(SensitiveFieldsRoutesTestCase):
    """Link search matches, orders and describes records by fields this tool cannot narrow."""

    def search_link(self, doctype, query, filters=None):
        return SearchLink().execute({"doctype": doctype, "query": query, "filters": filters or {}})

    def assert_search_refused(self, result):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertFalse(result.get("results"))
        self.assert_marker_absent(result)

    def test_refused_when_title_or_search_field_is_hidden(self):
        self.create_test_todo()
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.search_link("ToDo", self.marker_prefix)

        self.assert_search_refused(result)
        self.assertIn("description", refusal_text(result))

    def test_allowed_when_no_searched_field_is_hidden(self):
        todo = self.create_test_todo()
        self.declare_sensitive_fields({"ToDo": ["sender"]})

        result = self.search_link("ToDo", todo.name)

        self.assertTrue(result.get("success"), result)
        self.assertIn(todo.name, [row.get("value") for row in result["results"]])

    def test_refused_when_doctype_has_a_standard_query_and_a_hidden_field(self):
        # User's standard query (user_query) matches on middle_name, outside the search fields
        for declared in ({"User": ["middle_name"]}, {"*": ["middle_name"]}):
            with self.subTest(declared=declared):
                self.declare_sensitive_fields(declared)

                result = self.search_link("User", "adm")

                self.assert_search_refused(result)

    def create_roles_sorted_differently_by_home_page(self):
        role_prefix = f"FAC Sort {frappe.generate_hash(length=8)}"
        # Created A, B, C; home_page descending gives A, C, B
        for suffix, home_page in (("A", "/z"), ("B", "/a"), ("C", "/m")):
            self.create_test_role(role_name=f"{role_prefix} {suffix}", home_page=f"{home_page}{self.marker}")
        return role_prefix

    def sort_roles_by_home_page(self):
        # In-process only: the cached Role meta sorts by home_page for this test, no DB write
        return patch.object(frappe.get_meta("Role"), "sort_field", "home_page")

    def test_refused_when_sort_field_is_hidden(self):
        role_prefix = self.create_roles_sorted_differently_by_home_page()
        self.declare_sensitive_fields({"Role": ["home_page"]})

        with self.sort_roles_by_home_page():
            result = self.search_link("Role", role_prefix)

        self.assert_search_refused(result)

    def test_list_documents_default_order_does_not_follow_hidden_sort_field(self):
        role_prefix = self.create_roles_sorted_differently_by_home_page()
        self.declare_sensitive_fields({"Role": ["home_page"]})

        with self.sort_roles_by_home_page():
            result = self.list_documents(
                "Role", fields=["name"], filters=[["name", "like", f"{role_prefix}%"]]
            )

        if result.get("success"):
            returned_order = [row["name"][-1] for row in result["data"]]
            self.assertNotEqual(returned_order, ["A", "C", "B"])
        else:
            self.assert_refused_without_rows_or_counts(result)


class TestSearchLinkFilterThroughAPath(SensitiveFieldsRoutesTestCase):
    """
    A link search filter can name a field of another DocType through a child-table or
    link-field path. The searched DocType having no hidden field of its own does not make
    such a filter safe: it tells whether the hidden value matches a pattern.
    """

    def search_link(self, doctype, filters):
        return SearchLink().execute({"doctype": doctype, "query": "", "filters": filters})

    def assert_refused_without_naming(self, result, record_name):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertFalse(result.get("results"))
        self.assertNotIn(record_name, [row.get("value") for row in result.get("results") or []])
        self.assert_marker_absent(result)

    def create_todo_allocated_to_user_with_hidden_bio(self):
        user = frappe.new_doc("User")
        user.update(
            {
                "email": f"facuser{frappe.generate_hash(length=8)}@example.com",
                "first_name": "Fac Sensitive",
                "send_welcome_email": 0,
                "bio": self.marker,
            }
        )
        user.insert(ignore_permissions=True)
        return self.create_test_todo(description="allocated to a user", allocated_to=user.name)

    def test_filter_through_child_table_path_is_refused(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.search_link("Contact", {"email_ids.email_id": ["like", f"{self.marker_prefix}%"]})

        self.assert_refused_without_naming(result, contact.name)

    def test_filter_naming_the_child_doctype_is_refused(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.search_link(
            "Contact", [["Contact Email", "email_id", "like", f"{self.marker_prefix}%"]]
        )

        self.assert_refused_without_naming(result, contact.name)

    def test_filter_through_link_field_path_is_refused(self):
        todo = self.create_todo_allocated_to_user_with_hidden_bio()
        self.declare_sensitive_fields({"User": ["bio"]})

        result = self.search_link("ToDo", {"allocated_to.bio": ["like", f"{self.marker_prefix}%"]})

        self.assert_refused_without_naming(result, todo.name)

    def test_without_hook_path_filters_find_the_record(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        todo = self.create_todo_allocated_to_user_with_hidden_bio()
        self.declare_no_sensitive_fields()

        contact_result = self.search_link(
            "Contact", {"email_ids.email_id": ["like", f"{self.marker_prefix}%"]}
        )
        todo_result = self.search_link("ToDo", {"allocated_to.bio": ["like", f"{self.marker_prefix}%"]})

        self.assertEqual([row["value"] for row in contact_result["results"]], [contact.name])
        self.assertEqual([row["value"] for row in todo_result["results"]], [todo.name])
