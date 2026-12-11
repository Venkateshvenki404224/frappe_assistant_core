# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that reports never return a field declared in the assistant_sensitive_fields hook.

Covers:
- generate_report failing closed on a report whose reference DocType has hidden fields,
  unless an app allow-lists it through the assistant_sensitive_reports_allowed hook.
- An allow-listed report still masking the columns matched by fieldname.
- Every custom Query or Script Report refused once anything is declared.
- report_requirements and the column lookup not running a report generate_report refuses.
"""

from unittest.mock import patch

import frappe
import frappe.desk.query_report

from frappe_assistant_core.plugins.core.tools.generate_report import GenerateReport
from frappe_assistant_core.plugins.core.tools.report_requirements import ReportRequirements
from frappe_assistant_core.plugins.core.tools.report_tools import ReportTools
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    MASK,
    SensitiveFieldsHookTestCase,
    SensitiveFieldsRoutesTestCase,
    refusal_text,
)


class TestGenerateReportSensitiveFieldsHook(SensitiveFieldsHookTestCase):
    """
    A report on a DocType with hook fields runs only when an app allow-lists it through
    the assistant_sensitive_reports_allowed hook; its columns are then masked by fieldname.
    """

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo()

    def generate_report(self, report):
        return GenerateReport().execute({"report_name": report.name})

    def assert_description_column_hidden(self, result):
        self.assert_marker_absent(result)
        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "description": MASK}])

    def test_allow_listed_report_hook_column_from_labelled_query_is_masked_or_removed(self):
        report = self.create_test_todo_report(
            "select name as 'Name:Data:150', description as 'Description:Data:300' "
            f"from `tabToDo` where name = '{self.todo.name}'"
        )
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assert_description_column_hidden(result)

    def test_allow_listed_report_hook_column_from_plain_query_is_masked_or_removed(self):
        report = self.create_test_todo_report(
            f"select name, description from `tabToDo` where name = '{self.todo.name}'"
        )
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assert_description_column_hidden(result)

    def test_allow_listed_report_hook_column_declared_in_report_columns_is_masked_or_removed(self):
        report = self.create_test_todo_report(
            f"select name, description from `tabToDo` where name = '{self.todo.name}'",
            columns=[
                {"fieldname": "name", "label": "ID", "fieldtype": "Data", "width": 150},
                {"fieldname": "description", "label": "What to do", "fieldtype": "Data", "width": 300},
            ],
        )
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assert_description_column_hidden(result)

    def test_allow_listed_report_wildcard_hook_column_is_masked_or_removed(self):
        report = self.create_test_todo_report(
            f"select name, description from `tabToDo` where name = '{self.todo.name}'"
        )
        self.declare_sensitive_fields({"*": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assert_description_column_hidden(result)

    def test_without_hook_report_returns_the_real_value(self):
        report = self.create_test_todo_report(
            f"select name, description from `tabToDo` where name = '{self.todo.name}'"
        )
        self.declare_no_sensitive_fields()

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "description": self.marker}])


class TestGenerateReportFailsClosed(SensitiveFieldsRoutesTestCase):
    """
    A query report can rename any column, so masking by fieldname cannot be trusted: a report
    whose reference DocType has hook fields runs only when an app allow-lists it.
    """

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo()

    def generate_report(self, report):
        return GenerateReport().execute({"report_name": report.name})

    def create_aliased_report(self):
        return self.create_test_todo_report(
            'select name as "Name:Data:150", description as "Notes:Data:300" '
            f"from `tabToDo` where name = '{self.todo.name}'"
        )

    def create_plain_report(self):
        return self.create_test_todo_report(
            f"select name, description from `tabToDo` where name = '{self.todo.name}'"
        )

    def assert_report_refused(self, result, report):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertFalse(result.get("data"))
        self.assert_marker_absent(result)
        self.assertIn(report.name, refusal_text(result))

    def test_report_with_aliased_hook_column_is_refused(self):
        report = self.create_aliased_report()
        self.declare_sensitive_fields({"ToDo": ["description"]})

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_report_on_doctype_with_wildcard_hook_field_is_refused(self):
        report = self.create_plain_report()
        self.declare_sensitive_fields({"*": ["description"]})

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_allow_listing_another_report_does_not_open_this_one(self):
        report = self.create_aliased_report()
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([f"Another report {frappe.generate_hash(length=8)}"])

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_allow_listed_report_with_aliased_column_runs(self):
        report = self.create_aliased_report()
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(len(result["data"]), 1)

    def test_allow_listed_report_still_masks_columns_matched_by_fieldname(self):
        report = self.create_plain_report()
        self.declare_sensitive_fields({"ToDo": ["description"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assert_marker_absent(result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "description": MASK}])

    def test_standard_report_on_doctype_without_hook_fields_runs_as_before(self):
        report = self.create_aliased_report()
        # Once anything is declared a custom Query Report is refused whatever its DocType
        # (TestCustomReportsRefusedOnceAnythingIsDeclared); a report that ships with an app still runs.
        frappe.db.set_value("Report", report.name, "is_standard", "Yes")
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.todo.name, "notes": self.marker}])


class TestCustomReportsRefusedOnceAnythingIsDeclared(SensitiveFieldsRoutesTestCase):
    """
    A custom Query or Script Report reads any table whatever its reference DocType says, so
    the reference DocType having no hidden field proves nothing about what the report returns.
    """

    def setUp(self):
        super().setUp()
        self.note = self.create_test_note()

    def generate_report(self, report):
        return GenerateReport().execute({"report_name": report.name})

    def create_custom_report(self, **report_fields):
        report = frappe.new_doc("Report")
        report.update(
            {
                "report_name": f"FAC Sensitive Custom Report {frappe.generate_hash(length=8)}",
                "ref_doctype": "ToDo",
                "is_standard": "No",
                **report_fields,
            }
        )
        report.insert(ignore_permissions=True)
        return report

    def create_query_report_reading_notes(self):
        return self.create_custom_report(
            report_type="Query Report",
            query=f"select name, content as notes from `tabNote` where name = '{self.note.name}'",
        )

    def create_script_report_reading_notes(self):
        return self.create_custom_report(
            report_type="Script Report",
            report_script=(
                f"result = frappe.get_all('Note', filters={{'name': '{self.note.name}'}}, "
                "fields=['name', 'content as notes'])"
            ),
        )

    def assert_report_refused(self, result, report):
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.assertFalse(result.get("data"))
        self.assert_marker_absent(result)
        self.assertIn(report.name, refusal_text(result))

    def test_custom_query_report_on_doctype_without_hidden_fields_is_refused(self):
        report = self.create_query_report_reading_notes()
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_custom_script_report_on_doctype_without_hidden_fields_is_refused(self):
        report = self.create_script_report_reading_notes()
        self.declare_sensitive_fields({"Note": ["content"]})

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_allow_listing_another_report_does_not_open_this_one(self):
        report = self.create_query_report_reading_notes()
        self.declare_sensitive_fields({"Note": ["content"]})
        self.allow_sensitive_reports([f"Another report {frappe.generate_hash(length=8)}"])

        result = self.generate_report(report)

        self.assert_report_refused(result, report)

    def test_allow_listed_custom_report_runs(self):
        report = self.create_query_report_reading_notes()
        self.declare_sensitive_fields({"Note": ["content"]})
        self.allow_sensitive_reports([report.name])

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assertEqual([row["name"] for row in result["data"]], [self.note.name])

    def test_without_declaration_custom_report_runs_as_before(self):
        report = self.create_query_report_reading_notes()
        self.declare_no_sensitive_fields()

        result = self.generate_report(report)

        self.assertTrue(result.get("success"), result)
        self.assertEqual(result["data"], [{"name": self.note.name, "notes": self.marker}])


class TestReportColumnLookupDoesNotRunRefusedReport(SensitiveFieldsRoutesTestCase):
    """
    report_requirements and the column lookup used to run a Query Report to learn its
    columns. A report generate_report refuses must not have its query executed by them.
    """

    def setUp(self):
        super().setUp()
        self.note = self.create_test_note()
        self.report = self.create_test_todo_report(
            f"select name, content as notes from `tabNote` where name = '{self.note.name}'"
        )
        # the tool imports `run` when it is called, so the module attribute is what it gets
        run_patcher = patch("frappe.desk.query_report.run", wraps=frappe.desk.query_report.run)
        self.run_report = run_patcher.start()
        self.addCleanup(run_patcher.stop)

    def report_requirements(self):
        return ReportRequirements().execute({"report_name": self.report.name})

    def assert_generate_report_refuses(self):
        result = GenerateReport().execute({"report_name": self.report.name})
        self.assertFalse(result.get("success"), f"Expected a refusal, got: {result}")
        self.run_report.assert_not_called()

    def test_report_requirements_does_not_run_a_refused_report(self):
        self.declare_sensitive_fields({"Note": ["content"]})
        self.assert_generate_report_refuses()

        result = self.report_requirements()

        self.assertEqual(self.run_report.call_count, 0, f"The report's query was run: {result}")
        self.assert_marker_absent(result)

    def test_get_report_columns_does_not_run_a_refused_report(self):
        self.declare_sensitive_fields({"Note": ["content"]})
        self.assert_generate_report_refuses()

        result = ReportTools.get_report_columns(self.report.name)

        self.assertEqual(self.run_report.call_count, 0, f"The report's query was run: {result}")
        self.assert_marker_absent(result)

    def test_without_declaration_report_requirements_still_reads_the_columns(self):
        self.declare_no_sensitive_fields()

        result = self.report_requirements()

        self.assertTrue(result.get("success"), result)
        self.assertEqual([column["fieldname"] for column in result["columns"]], ["name", "notes"])
