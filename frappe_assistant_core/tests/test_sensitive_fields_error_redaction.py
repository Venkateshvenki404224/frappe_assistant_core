# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

"""
Tests that a failed write never tells the assistant anything about a field declared in the
assistant_sensitive_fields hook.

Masking a hidden value inside an error text is an oracle: which part comes back masked
tells a caller whether a value they typed is the stored one. So when a write tool fails on
a document that holds a hidden value, the tool returns a fixed error instead: the exception
class and a note that the details are withheld. It is the same whatever the caller sent and
whatever the document stores.

Covers:
- update_document, create_document, delete_document, submit_document and run_workflow
  returning that fixed error.
- The error being byte-identical for a right guess, a wrong guess, a list of candidates and
  no guess, and for payloads padded with junk keys.
- Frappe's own error text passing through unchanged when the document holds no hidden
  value, or no app declares the hook.
- What the tools hand to the error log.
"""

from unittest.mock import patch

import frappe
from frappe.desk.doctype.todo.todo import ToDo
from frappe.model.workflow import apply_workflow

from frappe_assistant_core.plugins.core.tools.create_document import DocumentCreate
from frappe_assistant_core.plugins.core.tools.delete_document import DocumentDelete
from frappe_assistant_core.plugins.core.tools.run_workflow import RunWorkflow
from frappe_assistant_core.plugins.core.tools.submit_document import DocumentSubmit
from frappe_assistant_core.tests.sensitive_fields_test_utils import (
    MASK,
    SensitiveFieldsRoutesTestCase,
    patch_sensitive_fields_hook,
    serialise,
)

MINIMUM_FRAGMENT_LENGTH = 12


class WriteErrorTestCase(SensitiveFieldsRoutesTestCase):
    def setUp(self):
        super().setUp()
        self.wrong_guess = f"facwrong{frappe.generate_hash(length=16)}"
        self.other_guess = f"facother{frappe.generate_hash(length=16)}"

    def store_without_validation(self, todo, fieldname, value):
        frappe.db.set_value("ToDo", todo.name, fieldname, value, update_modified=False)

    def get_frappe_error(self, action):
        """The exception Frappe itself raises for a write, with no tool in between."""
        try:
            action()
        except Exception as error:
            return error
        finally:
            frappe.clear_messages()
        self.fail("Frappe accepted a write the test expects it to reject")

    def save_directly(self, todo, data):
        document = frappe.get_doc("ToDo", todo.name)
        document.update(data)
        document.save()

    def get_message_fragments(self, message, *values):
        """The wording of a Frappe error, without the values it quotes."""
        for value in values:
            message = message.replace(str(value), "\n")
        fragments = [fragment.strip() for fragment in message.split("\n")]
        return [fragment for fragment in fragments if len(fragment) >= MINIMUM_FRAGMENT_LENGTH]

    def failed_errors(self, results):
        for result in results:
            self.assertFalse(result.get("success"), result)
        return [result["error"] for result in results]

    def assert_details_withheld(self, result, frappe_error, withheld=()):
        self.assertFalse(result.get("success"), result)
        error = result["error"]
        self.assertIn(type(frappe_error).__name__, error)
        self.assertIn("withheld", error.casefold())
        self.assertIn("restricted", error.casefold())
        self.assertNotIn(MASK, error)
        fragments = self.get_message_fragments(str(frappe_error), self.marker, *withheld)
        self.assertTrue(fragments, f"No wording left to look for in: {frappe_error}")
        returned_text = " ".join(str(value) for value in result.values())
        for text in (self.marker, *withheld, *fragments):
            self.assertNotIn(str(text), returned_text)
        self.assertNotIn(self.marker, self.logged_text())

    def logged_text(self):
        # frappe.log_error is the mock the base class puts in place for every test
        return repr(frappe.log_error.call_args_list)


class TestUpdateDocumentErrorDoesNotConfirmGuesses(WriteErrorTestCase):
    """Both ways a caller turned a masked error text into a yes/no answer about a hidden value."""

    def test_guesses_typed_into_a_rejected_field_get_the_same_error(self):
        todo = self.create_test_todo(description="visible description")
        self.store_without_validation(todo, "color", self.marker)
        self.declare_sensitive_fields({"ToDo": ["color"]})
        candidates = f"c1{self.wrong_guess}-c2{self.marker}-c3{self.other_guess}, ok@example.com"

        results = [
            self.update_document("ToDo", todo.name, {"sender": sender})
            for sender in (f" {self.marker} ", f" {self.wrong_guess} ", candidates, "not an address")
        ]

        errors = self.failed_errors(results)
        self.assertEqual(errors, [errors[0]] * 4)
        self.assert_marker_absent(results)

    def test_guesses_sent_beside_a_quoted_hidden_value_get_the_same_error(self):
        todo = self.create_test_todo(description="visible description")
        self.store_without_validation(todo, "sender", self.marker)
        self.declare_sensitive_fields({"ToDo": ["sender"]})
        guesses = (
            {"g2": self.marker},
            {"g1": self.wrong_guess},
            {"g1": self.wrong_guess, "g2": self.marker, "g3": self.other_guess},
            {},
        )

        results = [
            self.update_document("ToDo", todo.name, {"priority": "High", **guess}) for guess in guesses
        ]

        errors = self.failed_errors(results)
        self.assertEqual(errors, [errors[0]] * 4)
        self.assert_marker_absent(results)

    def test_junk_keys_do_not_change_the_error(self):
        stored_number = "54321"
        todo = self.create_test_todo(description="visible description")
        self.declare_sensitive_fields({"ToDo": ["sender"]})
        # Built on demand: a failing test prints its local variables, 100,000 numbers included
        junk_by_stored_value = {
            self.marker: lambda: {"deep": [self.wrong_guess, {"deeper": self.marker}]},
            stored_number: lambda: list(range(1, 100001)),
        }

        for stored_value, build_junk in junk_by_stored_value.items():
            with self.subTest(stored_value=stored_value):
                self.store_without_validation(todo, "sender", stored_value)

                plain = self.update_document("ToDo", todo.name, {"priority": "High"})
                padded = self.update_document("ToDo", todo.name, {"priority": "High", "junk": build_junk()})

                plain_error, padded_error = self.failed_errors([plain, padded])
                self.assertEqual(padded_error, plain_error)
                self.assertNotIn(stored_value, padded_error)


class TestUpdateDocumentErrorWithholdsDetails(WriteErrorTestCase):
    def test_error_about_a_stored_hidden_value_names_only_the_exception_class(self):
        invalid_stored_values = {
            "reference_type": self.marker,  # Link to a DocType that does not exist
            "status": self.marker,  # Select value outside its options
            "sender": self.marker,  # Email-validated Data field
        }

        for fieldname, stored_value in invalid_stored_values.items():
            with self.subTest(field=fieldname):
                todo = self.create_test_todo(description="visible description", priority="Medium")
                self.store_without_validation(todo, fieldname, stored_value)
                frappe_error = self.get_frappe_error(lambda: self.save_directly(todo, {"priority": "High"}))
                self.assertIn(self.marker, str(frappe_error))
                with patch_sensitive_fields_hook({"ToDo": [fieldname]}):
                    result = self.update_document("ToDo", todo.name, {"priority": "High"})

                self.assert_details_withheld(result, frappe_error)

    def test_error_about_a_submitted_value_is_withheld_when_a_hidden_field_is_filled(self):
        todo = self.create_test_todo(description="visible description")
        self.store_without_validation(todo, "color", self.marker)
        data = {"sender": self.wrong_guess}
        frappe_error = self.get_frappe_error(lambda: self.save_directly(todo, data))
        self.assertIn(self.wrong_guess, str(frappe_error))
        self.declare_sensitive_fields({"ToDo": ["color"]})

        result = self.update_document("ToDo", todo.name, data)

        self.assert_details_withheld(result, frappe_error, withheld=[self.wrong_guess])

    def test_error_is_withheld_when_only_a_child_row_holds_a_hidden_value(self):
        contact = self.create_test_contact([f"{self.marker}@example.com"])
        self.declare_sensitive_fields({"Contact Email": ["email_id"]})

        result = self.update_document("Contact", contact.name, {"gender": self.wrong_guess})

        self.assertFalse(result.get("success"), result)
        self.assertRegex(result["error"], "^LinkValidationError: details withheld .*restricted")
        self.assertNotIn(self.wrong_guess, serialise(result))
        self.assert_marker_absent(result)


class TestUpdateDocumentErrorWithoutHiddenValues(WriteErrorTestCase):
    """With nothing to hide, the caller needs Frappe's own words to fix the payload."""

    def test_empty_hidden_fields_leave_frappe_error_unchanged(self):
        todo = self.create_test_todo(description="visible description")
        self.assertFalse(todo.reference_name or todo.color)
        data = {"status": "None Such Status"}
        frappe_error = self.get_frappe_error(lambda: self.save_directly(todo, data))
        self.declare_sensitive_fields({"ToDo": ["reference_name", "color"]})

        result = self.update_document("ToDo", todo.name, data)

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], str(frappe_error))
        self.assertIn("None Such Status", result["error"])

    def test_zero_hidden_numbers_leave_frappe_error_unchanged(self):
        note = self.create_test_note(content="visible content")
        self.assertEqual((note.public, note.notify_on_login), (0, 0))
        data = {"expire_notification_on": "None Such Date"}
        self.declare_no_sensitive_fields()
        error_without_hook = self.update_document("Note", note.name, data)["error"]
        self.declare_sensitive_fields({"Note": ["public", "notify_on_login"]})

        result = self.update_document("Note", note.name, data)

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], error_without_hook)
        self.assertIn("None Such Date", result["error"])

    def test_without_hook_error_is_frappe_error(self):
        todo = self.create_test_todo(description="visible description")
        self.store_without_validation(todo, "sender", self.marker)
        frappe_error = self.get_frappe_error(lambda: self.save_directly(todo, {"priority": "High"}))
        self.declare_no_sensitive_fields()

        result = self.update_document("ToDo", todo.name, {"priority": "High"})

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], str(frappe_error))
        self.assertIn(self.marker, result["error"])


class TestCreateDocumentErrorText(WriteErrorTestCase):
    """A default can put a value into a hidden field that the caller never sent or saw."""

    def default_todo_field_to(self, fieldname, value):
        # In-process only: the cached ToDo meta defaults the field for this test, no DB write.
        # frappe keeps a template of each new document, so it is dropped before and after.
        field = frappe.get_meta("ToDo").get_field(fieldname)
        default_patcher = patch.object(field, "default", value)
        default_patcher.start()
        self.addCleanup(self.forget_new_todo_template)
        self.addCleanup(default_patcher.stop)
        self.forget_new_todo_template()

    def forget_new_todo_template(self):
        getattr(frappe.local, "new_doc_templates", {}).pop("ToDo", None)

    def create_todo(self, **data):
        return DocumentCreate().execute(
            {"doctype": "ToDo", "data": {"description": "created by the test", **data}}
        )

    def insert_directly(self, **data):
        todo = frappe.new_doc("ToDo")
        todo.update({"description": "created by the test", **data})
        todo.insert()

    def assert_defaulted_hidden_value_is_withheld(self, fieldname):
        self.default_todo_field_to(fieldname, self.marker)
        frappe_error = self.get_frappe_error(self.insert_directly)
        self.assertIn(self.marker, str(frappe_error))
        self.declare_sensitive_fields({"ToDo": [fieldname]})

        result = self.create_todo()

        self.assert_details_withheld(result, frappe_error)

    def test_error_about_a_defaulted_hidden_select_value_names_only_the_exception_class(self):
        self.assert_defaulted_hidden_value_is_withheld("status")

    def test_error_about_a_defaulted_hidden_link_value_names_only_the_exception_class(self):
        # frappe clears an invalid link on the document before raising the error that quotes it
        self.assert_defaulted_hidden_value_is_withheld("reference_type")

    def test_error_is_the_same_whatever_the_payload_holds(self):
        self.default_todo_field_to("status", self.marker)
        self.declare_sensitive_fields({"ToDo": ["status"]})
        payloads = ({}, {"g1": self.marker}, {"g1": self.wrong_guess}, {"junk": {"deep": [self.marker]}})

        results = [self.create_todo(**payload) for payload in payloads]

        errors = self.failed_errors(results)
        self.assertEqual(errors, [errors[0]] * 4)
        self.assert_marker_absent(results)

    def test_missing_required_fields_are_still_listed_without_the_hidden_ones(self):
        # status defaults to "Open", so the new document holds a hidden value before any is sent
        required_patcher = patch.object(frappe.get_meta("ToDo").get_field("reference_name"), "reqd", 1)
        required_patcher.start()
        self.addCleanup(required_patcher.stop)
        self.declare_no_sensitive_fields()
        without_hook = DocumentCreate().execute({"doctype": "ToDo", "data": {}})
        self.assertCountEqual(without_hook["missing_fields"], ["description", "reference_name"])
        self.declare_sensitive_fields({"ToDo": ["status", "reference_name"]})

        result = DocumentCreate().execute({"doctype": "ToDo", "data": {}})

        self.assertFalse(result.get("success"), result)
        self.assertRegex(result["error"], "^MandatoryError: details withheld .*restricted")
        self.assertEqual(result.get("missing_fields"), ["description"])

    def test_declared_fields_left_empty_leave_frappe_error_unchanged(self):
        frappe_error = self.get_frappe_error(lambda: self.insert_directly(status="None Such Status"))
        self.declare_sensitive_fields({"ToDo": ["reference_name", "color"]})

        result = self.create_todo(status="None Such Status")

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], str(frappe_error))

    def test_without_hook_error_is_frappe_error(self):
        self.default_todo_field_to("status", self.marker)
        frappe_error = self.get_frappe_error(self.insert_directly)
        self.declare_no_sensitive_fields()

        result = self.create_todo()

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], str(frappe_error))
        self.assertIn(self.marker, result["error"])


class TestRunWorkflowErrorText(WriteErrorTestCase):
    """A workflow action saves the document, so its error can quote a stored hidden value."""

    def setUp(self):
        super().setUp()
        self.action = f"FAC Close {frappe.generate_hash(length=8)}"
        self.create_todo_workflow()
        self.todo = self.create_test_todo(description="visible description")
        # an invalid address, stored without validation, that the next save rejects by quoting it
        self.store_without_validation(self.todo, "sender", self.marker)

    def create_todo_workflow(self):
        """A workflow over ToDo's own status field, so no column is added to the table."""
        # Cleanups run after the rollback in tearDown: the workflow is gone from the database
        # by then, and its name must not stay behind in the cache the site shares.
        self.addCleanup(frappe.clear_cache, doctype="ToDo")
        for state in ("Open", "Closed"):
            if not frappe.db.exists("Workflow State", state):
                frappe.get_doc({"doctype": "Workflow State", "workflow_state_name": state}).insert(
                    ignore_permissions=True
                )
        frappe.get_doc({"doctype": "Workflow Action Master", "workflow_action_name": self.action}).insert(
            ignore_permissions=True
        )
        workflow = frappe.new_doc("Workflow")
        workflow.update(
            {
                "workflow_name": f"FAC Sensitive ToDo Workflow {frappe.generate_hash(length=8)}",
                "document_type": "ToDo",
                "is_active": 1,
                "workflow_state_field": "status",
                "send_email_alert": 0,
            }
        )
        for state in ("Open", "Closed"):
            workflow.append("states", {"state": state, "doc_status": "0", "allow_edit": "System Manager"})
        workflow.append(
            "transitions",
            {
                "state": "Open",
                "action": self.action,
                "next_state": "Closed",
                "allowed": "System Manager",
                "allow_self_approval": 1,
            },
        )
        workflow.insert(ignore_permissions=True)

    def run_workflow(self):
        arguments = {"doctype": "ToDo", "name": self.todo.name, "action": self.action}
        try:
            return RunWorkflow().execute(arguments)
        except Exception as error:
            self.fail(f"run_workflow raised instead of returning an error: {error!r}")

    def apply_workflow_directly(self):
        apply_workflow(frappe.get_doc("ToDo", self.todo.name), self.action)

    def test_error_about_a_stored_hidden_value_names_only_the_exception_class(self):
        frappe_error = self.get_frappe_error(self.apply_workflow_directly)
        self.assertIn(self.marker, str(frappe_error))
        self.declare_sensitive_fields({"ToDo": ["sender"]})

        result = self.run_workflow()

        self.assert_details_withheld(result, frappe_error)
        self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "status"), "Open")

    def test_log_of_a_transition_that_cannot_be_checked_does_not_carry_the_hidden_value(self):
        # The condition fails while the tool lists the transitions, quoting the stored value
        workflow = frappe.get_doc("Workflow", {"document_type": "ToDo", "is_active": 1})
        workflow.transitions[0].condition = "frappe.utils.get_datetime(doc.sender)"
        workflow.save(ignore_permissions=True)
        self.declare_no_sensitive_fields()
        self.run_workflow()
        self.assertIn(self.marker, self.logged_text())
        frappe.log_error.reset_mock()
        self.declare_sensitive_fields({"ToDo": ["sender"]})

        result = self.run_workflow()

        self.assertFalse(result.get("success"), result)
        self.assertTrue(frappe.log_error.called)
        self.assertNotIn(self.marker, self.logged_text())
        self.assert_marker_absent(result)

    def test_empty_hidden_fields_leave_the_error_unchanged(self):
        self.declare_no_sensitive_fields()
        error_without_hook = self.run_workflow()["error"]
        self.declare_sensitive_fields({"ToDo": ["reference_name", "color"]})

        result = self.run_workflow()

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], error_without_hook)
        self.assertIn(self.marker, result["error"])


class TestDeleteDocumentErrorText(WriteErrorTestCase):
    """A controller can refuse a delete in on_trash with an error that quotes a stored value."""

    def setUp(self):
        super().setUp()
        # delete_document commits on success, which would keep this test's documents
        commit_patcher = patch.object(frappe.db, "commit")
        commit_patcher.start()
        self.addCleanup(commit_patcher.stop)
        self.todo = self.create_test_todo(description=self.marker)

    def delete_refused_by_controller(self, error):
        with patch.object(ToDo, "on_trash", side_effect=error):
            result = DocumentDelete().execute({"doctype": "ToDo", "name": self.todo.name})
        self.assertFalse(result.get("success"), result)
        self.assertTrue(frappe.db.exists("ToDo", self.todo.name))
        return result

    def test_error_quoting_a_hidden_value_names_only_the_exception_class(self):
        self.declare_sensitive_fields({"ToDo": ["description"]})

        for error_class in (frappe.ValidationError, frappe.PermissionError):
            with self.subTest(error=error_class.__name__):
                result = self.delete_refused_by_controller(error_class(f"Cannot delete {self.marker}"))

                self.assertRegex(result["error"], f"{error_class.__name__}: details withheld .*restricted")
                self.assert_marker_absent(result)
                self.assertNotIn(self.marker, self.logged_text())

    def test_empty_hidden_fields_or_no_hook_leave_the_error_unchanged(self):
        error = frappe.ValidationError(f"Cannot delete {self.marker}")

        for declared in (None, {"ToDo": ["reference_name", "color"]}):
            with self.subTest(declared=declared), patch_sensitive_fields_hook(declared):
                result = self.delete_refused_by_controller(error)

                self.assertEqual(result["error"], str(error))


class TestSubmitDocumentErrorText(WriteErrorTestCase):
    """No DocType of the framework can be submitted, so ToDo is made submittable in-process."""

    def setUp(self):
        super().setUp()
        # In-process only: the cached ToDo meta, no DB write and no DDL (every table has docstatus)
        submittable_patcher = patch.object(frappe.get_meta("ToDo"), "is_submittable", 1)
        submittable_patcher.start()
        self.addCleanup(submittable_patcher.stop)
        self.todo = self.create_test_todo(description="visible description")
        self.store_without_validation(self.todo, "sender", self.marker)

    def submit_document(self):
        return DocumentSubmit().execute({"doctype": "ToDo", "name": self.todo.name})

    def submit_directly(self):
        frappe.get_doc("ToDo", self.todo.name).submit()

    def test_error_about_a_stored_hidden_value_names_only_the_exception_class(self):
        frappe_error = self.get_frappe_error(self.submit_directly)
        self.assertIn(self.marker, str(frappe_error))
        self.declare_sensitive_fields({"ToDo": ["sender"]})

        result = self.submit_document()

        self.assert_details_withheld(result, frappe_error)
        self.assertEqual(frappe.db.get_value("ToDo", self.todo.name, "docstatus"), 0)

    def test_without_hook_error_is_frappe_error(self):
        frappe_error = self.get_frappe_error(self.submit_directly)
        self.declare_no_sensitive_fields()

        result = self.submit_document()

        self.assertFalse(result.get("success"), result)
        self.assertEqual(result["error"], str(frappe_error))


class TestErrorLogOfFailedWrites(WriteErrorTestCase):
    """The tools write their error to the Error Log, which the assistant can be allowed to read."""

    def setUp(self):
        super().setUp()
        self.todo = self.create_test_todo(description="visible description")
        self.store_without_validation(self.todo, "sender", self.marker)

    def test_log_does_not_carry_a_hidden_value_the_payload_repeats(self):
        self.declare_sensitive_fields({"ToDo": ["sender"]})

        result = self.update_document("ToDo", self.todo.name, {"priority": "High", "g2": self.marker})

        self.assertFalse(result.get("success"), result)
        self.assertNotIn(self.marker, self.logged_text())

    def test_without_hook_log_carries_frappe_error(self):
        self.declare_no_sensitive_fields()

        result = self.update_document("ToDo", self.todo.name, {"priority": "High"})

        self.assertFalse(result.get("success"), result)
        self.assertIn(self.marker, self.logged_text())
