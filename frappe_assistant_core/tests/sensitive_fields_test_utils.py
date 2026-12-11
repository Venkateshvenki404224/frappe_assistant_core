# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Shared helpers for the assistant_sensitive_fields hook tests.

An app declares in hooks.py:

    assistant_sensitive_fields = {"<DocType>": ["fieldname", ...], "*": ["fieldname", ...]}

The helpers declare the hook for one test, create the documents the tests read and write,
and hold the assertions the test modules share.
"""

import copy
import json
from unittest.mock import patch

import frappe

from frappe_assistant_core.plugins.core.tools.get_document import DocumentGet
from frappe_assistant_core.plugins.core.tools.list_documents import DocumentList
from frappe_assistant_core.plugins.core.tools.update_document import DocumentUpdate
from frappe_assistant_core.tests.base_test import BaseAssistantTest

HOOK_NAME = "assistant_sensitive_fields"


REPORTS_ALLOWED_HOOK_NAME = "assistant_sensitive_reports_allowed"


MASK = "***RESTRICTED***"


def patch_sensitive_fields_hook(declared):
    """
    Patch frappe.get_hooks so only "assistant_sensitive_fields" is controlled by the test.

    ``declared`` is the mapping frappe.get_hooks returns after merging every app's
    declaration (a dict of lists), or None for "no app declares the hook". All other
    hook lookups fall through to the real implementation, because Frappe itself calls
    get_hooks during document and query handling.
    """
    real_get_hooks = frappe.get_hooks

    def fake_get_hooks(hook=None, *args, **kwargs):
        if hook == HOOK_NAME:
            if declared:
                return copy.deepcopy(declared)
            default = args[0] if args else kwargs.get("default", "_KEEP_DEFAULT_LIST")
            return [] if default == "_KEEP_DEFAULT_LIST" else default

        hooks = real_get_hooks(hook, *args, **kwargs)
        if hook is None:
            hooks = frappe._dict(hooks)
            hooks.pop(HOOK_NAME, None)
            if declared:
                hooks[HOOK_NAME] = copy.deepcopy(declared)
        return hooks

    return patch("frappe.get_hooks", side_effect=fake_get_hooks)


def patch_hook_value(hook_name, value):
    """
    Patch frappe.get_hooks so `hook_name` returns `value`; every other hook falls through to
    whatever frappe.get_hooks is at patch time, so it stacks on patch_sensitive_fields_hook.
    """
    current_get_hooks = frappe.get_hooks

    def fake_get_hooks(hook=None, *args, **kwargs):
        if hook == hook_name:
            return copy.deepcopy(value)
        hooks = current_get_hooks(hook, *args, **kwargs)
        if hook is None:
            hooks = frappe._dict(hooks)
            hooks[hook_name] = copy.deepcopy(value)
        return hooks

    return patch("frappe.get_hooks", side_effect=fake_get_hooks)


def serialise(result):
    return json.dumps(result, default=str)


def refusal_text(result):
    return " ".join(str(result.get(key) or "") for key in ("error", "message"))


class SensitiveFieldsHookTestCase(BaseAssistantTest):
    """Real documents on the test site, rolled back after every test."""

    def setUp(self):
        super().setUp()
        self.addCleanup(frappe.db.rollback)
        # Error Log is a MyISAM table: a row written by a tool's except-branch survives the
        # rollback and would pile up on the test site.
        error_log_patcher = patch("frappe.log_error")
        error_log_patcher.start()
        self.addCleanup(error_log_patcher.stop)
        self.marker = f"facsecret{frappe.generate_hash(length=16)}"
        # A like-pattern / search term that matches the marker without repeating it in full,
        # so an echoed query or filter can never be mistaken for a leaked value.
        self.marker_prefix = self.marker[:-6]

    def tearDown(self):
        # BaseAssistantTest.tearDown commits; discard this test's documents first.
        frappe.db.rollback()
        super().tearDown()

    def declare_sensitive_fields(self, declared):
        patcher = patch_sensitive_fields_hook(declared)
        patcher.start()
        self.addCleanup(patcher.stop)

    def declare_no_sensitive_fields(self):
        self.declare_sensitive_fields(None)

    def allow_sensitive_reports(self, report_names):
        """An app allow-lists reports through the assistant_sensitive_reports_allowed hook."""
        patcher = patch_hook_value(REPORTS_ALLOWED_HOOK_NAME, list(report_names))
        patcher.start()
        self.addCleanup(patcher.stop)

    def create_test_todo(self, description=None, **kwargs):
        todo = frappe.new_doc("ToDo")
        todo.update({"description": description or self.marker, **kwargs})
        todo.insert(ignore_permissions=True)
        return todo

    def create_test_note(self, content=None, **kwargs):
        note = frappe.new_doc("Note")
        note.update(
            {
                "title": f"FAC sensitive note {frappe.generate_hash(length=8)}",
                "content": content or self.marker,
                **kwargs,
            }
        )
        note.insert(ignore_permissions=True)
        return note

    def create_test_contact(self, email_ids, **kwargs):
        contact = frappe.new_doc("Contact")
        contact.update({"first_name": f"Facfirst{frappe.generate_hash(length=8)}", **kwargs})
        for position, email_id in enumerate(email_ids):
            contact.append("email_ids", {"email_id": email_id, "is_primary": 1 if position == 0 else 0})
        contact.insert(ignore_permissions=True)
        return contact

    def create_test_role(self, **kwargs):
        role = frappe.new_doc("Role")
        role.update({"role_name": f"FAC Sensitive Role {frappe.generate_hash(length=8)}", **kwargs})
        role.insert(ignore_permissions=True)
        return role

    def create_test_todo_report(self, query, columns=None):
        report = frappe.new_doc("Report")
        report.update(
            {
                "report_name": f"FAC Sensitive ToDo Report {frappe.generate_hash(length=8)}",
                "ref_doctype": "ToDo",
                "report_type": "Query Report",
                "is_standard": "No",
                "query": query,
            }
        )
        for column in columns or []:
            report.append("columns", column)
        report.insert(ignore_permissions=True)
        return report

    def assert_marker_absent(self, result):
        self.assertNotIn(self.marker, serialise(result))

    def assert_refused_naming_field(self, result, fieldname):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertIn(fieldname, refusal_text(result))


class SensitiveFieldsRoutesTestCase(SensitiveFieldsHookTestCase):
    def list_documents(self, doctype, **arguments):
        return DocumentList().execute({"doctype": doctype, **arguments})

    def get_document(self, doctype, name):
        return DocumentGet().execute({"doctype": doctype, "name": name})

    def update_document(self, doctype, name, data):
        return DocumentUpdate().execute({"doctype": doctype, "name": name, "data": data})

    def assert_refused_without_rows_or_counts(self, result):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertNotIn("count", result)
        self.assertNotIn("total_count", result)
        self.assertFalse(result.get("data"))
        self.assert_marker_absent(result)

    def get_contact_email_rows(self, contact):
        return frappe.get_all(
            "Contact Email",
            filters={"parent": contact.name, "parenttype": "Contact"},
            fields=["name", "email_id", "is_primary"],
            order_by="idx asc",
        )
