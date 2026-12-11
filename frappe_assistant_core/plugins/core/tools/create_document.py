# Frappe Assistant Core - AI Assistant integration for Frappe Framework
# Copyright (C) 2025 Paul Clinton
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""
Document Creation Tool for Core Plugin.
Creates new Frappe documents with validation and permissions.
"""

from typing import Any, Dict, List

import frappe
from frappe import _

from frappe_assistant_core.core.base_tool import BaseTool
from frappe_assistant_core.core.payload_keys import (
    get_attribute_keys_refusal,
    get_doctype_key_refusal,
    remove_doctype_key,
)
from frappe_assistant_core.core.sensitive_fields import (
    get_declared_sensitive_fields,
    get_hook_sensitive_fields,
    get_hook_sensitive_fields_in_data,
    get_table_field_doctypes,
    get_withheld_error,
    holds_hook_sensitive_value,
)


def get_overridden_row_values(
    doc: Any, table_fields: Dict[str, str], input_child_values: Dict[str, List[Dict[str, Any]]]
) -> List[Dict[str, Any]]:
    """List the child-row field values that were saved differently from the payload."""
    warnings = []
    for table_fieldname, input_rows in input_child_values.items():
        child_meta = frappe.get_meta(table_fields[table_fieldname])
        hidden_fields = get_hook_sensitive_fields(child_meta.name)
        saved_rows = doc.get(table_fieldname) or []
        for row_index, (input_row, saved_row) in enumerate(zip(input_rows, saved_rows)):
            for fieldname, requested_value in input_row.items():
                # A key that is no field would read an attribute of the row object, and a
                # hidden field's saved value must never be returned
                if not child_meta.has_field(fieldname) or fieldname.casefold() in hidden_fields:
                    continue
                saved_value = saved_row.get(fieldname)
                if saved_value is None or is_same_value(saved_value, requested_value):
                    continue
                warnings.append(
                    {
                        "child_table": table_fieldname,
                        "row_idx": row_index,
                        "field": fieldname,
                        "requested": requested_value,
                        "saved": str(saved_value),
                        "reason": "Value was overridden by ERPNext validation logic",
                    }
                )
    return warnings


def is_same_value(saved_value: Any, requested_value: Any) -> bool:
    """Whether two values are equal as text or as numbers (1 and 1.0, 100 and 100.0)."""
    if str(saved_value) == str(requested_value):
        return True
    try:
        return float(str(saved_value)) == float(str(requested_value))
    except (ValueError, TypeError):
        return False


def get_missing_fieldnames(error: frappe.MandatoryError) -> List[str]:
    """Read the fieldnames out of "[<doctype>, <name>]: <fieldname1>, <fieldname2>"."""
    fieldnames = str(error).partition(": ")[2]
    return [fieldname.strip() for fieldname in fieldnames.split(",") if fieldname.strip()]


def get_visible_fieldnames(doctype: str, fieldnames: List[str]) -> List[str]:
    """Drop the fieldnames declared hidden for the DocType or for the rows of its tables."""
    declared = get_declared_sensitive_fields()
    hidden_fields = set(get_hook_sensitive_fields(doctype, declared))
    for child_doctype in get_table_field_doctypes(doctype).values():
        hidden_fields.update(get_hook_sensitive_fields(child_doctype, declared))
    return [fieldname for fieldname in fieldnames if fieldname.casefold() not in hidden_fields]


class DocumentCreate(BaseTool):
    """
    Tool for creating new Frappe documents.

    Provides capabilities for:
    - Creating documents with field validation
    - Checking required fields
    - Handling permissions
    - Optional document submission
    """

    def __init__(self):
        super().__init__()
        self.name = "create_document"
        self.description = "Create new Frappe documents with proper validation and child table support. Supports all DocTypes including those with child tables. WORKFLOW: First use get_doctype_info to understand the DocType structure, identify required fields and child tables, then create the document with proper field values. Child tables must be provided as arrays of objects. Referenced records (customers, items, warehouses, etc.) must already exist in the system. Use exact field names as shown in DocType metadata. Error responses include specific guidance for resolution. Common use cases: creating Sales Orders with line items, Purchase Orders with items and taxes, customer records, inventory transactions."
        self.requires_permission = None  # Permission checked dynamically per DocType

        self.inputSchema = {
            "type": "object",
            "properties": {
                "doctype": {
                    "type": "string",
                    "description": "The Frappe DocType name (e.g., 'Customer', 'Sales Invoice', 'Item', 'User'). Must match exact DocType name in system.",
                },
                "data": {
                    "type": "object",
                    "description": "Document field data as key-value pairs. Include all required fields for the doctype. Example: {'customer_name': 'ABC Corp', 'customer_type': 'Company'}",
                },
                "submit": {
                    "type": "boolean",
                    "default": False,
                    "description": "Whether to submit the document after creation (for submittable doctypes like Sales Invoice). Use true only when explicitly requested.",
                },
                "validate_only": {
                    "type": "boolean",
                    "default": False,
                    "description": "Only validate the document without saving it. Use this to test data format and required fields before actual creation.",
                },
            },
            "required": ["doctype", "data"],
        }

    def execute(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Create a new document"""
        doctype = arguments.get("doctype")
        data = arguments.get("data", {})
        submit = arguments.get("submit", False)
        validate_only = arguments.get("validate_only", False)

        # Import security validation
        from frappe_assistant_core.core.security_config import (
            filter_sensitive_fields,
            validate_document_access,
        )

        # Validate document access with comprehensive permission checking
        validation_result = validate_document_access(
            user=frappe.session.user,
            doctype=doctype,
            name=None,  # No specific document for create operation
            perm_type="create",
        )

        if not validation_result["success"]:
            return validation_result

        user_role = validation_result["role"]
        doc = None
        held_hidden_value = False

        try:
            doctype_key_refusal = get_doctype_key_refusal(doctype, data)
            if doctype_key_refusal:
                return doctype_key_refusal
            data = remove_doctype_key(data)

            # Fields an app declared in the assistant_sensitive_fields hook cannot be set by any role
            hook_sensitive_fields = get_hook_sensitive_fields_in_data(doctype, data)
            if hook_sensitive_fields:
                return {
                    "success": False,
                    "error": (
                        f"Cannot set fields hidden from the assistant: "
                        f"{', '.join(hook_sensitive_fields)}. Nothing was created."
                    ),
                }

            attribute_keys_refusal = get_attribute_keys_refusal(doctype, data)
            if attribute_keys_refusal:
                return attribute_keys_refusal

            # Filter out sensitive fields that user shouldn't be able to set
            from frappe_assistant_core.core.security_config import ADMIN_ONLY_FIELDS, SENSITIVE_FIELDS

            # Get restricted fields for this role and doctype
            restricted_fields = set()
            restricted_fields.update(SENSITIVE_FIELDS.get("all_doctypes", []))
            restricted_fields.update(SENSITIVE_FIELDS.get(doctype, []))

            if user_role == "Assistant User":
                restricted_fields.update(ADMIN_ONLY_FIELDS.get("all_doctypes", []))
                doctype_admin_fields = ADMIN_ONLY_FIELDS.get(doctype, [])
                if doctype_admin_fields != "*":
                    restricted_fields.update(doctype_admin_fields)

            # Check for attempts to set restricted fields
            restricted_fields_attempted = [field for field in data.keys() if field in restricted_fields]
            if restricted_fields_attempted:
                result = {
                    "success": False,
                    "error": f"Cannot set restricted fields: {', '.join(restricted_fields_attempted)}. These fields require higher privileges.",
                }
                return result

            # Enhanced submit permission checking based on user role
            if submit:
                # Check if user has submit permission for this doctype
                if not frappe.has_permission(doctype, "submit"):
                    result = {
                        "success": False,
                        "error": f"Insufficient permissions to submit {doctype} documents. Current user: {frappe.session.user}",
                    }
                    return result

                # Additional role-based restrictions
                if user_role in ["Assistant User", "Default"]:
                    # For basic users, check if they have explicit submit permission
                    # This allows proper role-based access while maintaining security
                    user_roles = frappe.get_roles(frappe.session.user)
                    meta = frappe.get_meta(doctype)

                    # Check if any of the user's roles have submit permission
                    can_submit = False
                    for perm in meta.permissions:
                        if perm.role in user_roles and perm.submit:
                            can_submit = True
                            break

                    if not can_submit:
                        result = {
                            "success": False,
                            "error": f"Your role does not have submit permission for {doctype} documents. Document will be saved as draft.",
                        }
                        # Don't return error, just disable submit
                        submit = False

            # Create document
            doc = frappe.new_doc(doctype)

            # Get DocType metadata for proper field handling
            meta = frappe.get_meta(doctype)
            table_fields = {f.fieldname: f.options for f in meta.fields if f.fieldtype == "Table"}

            # Set field values with proper child table handling
            for field, value in data.items():
                if field in table_fields:
                    # Handle child table fields properly
                    if isinstance(value, list):
                        for row_data in value:
                            if isinstance(row_data, dict):
                                # Frappe versions that honour a row's own `doctype` would build the row
                                # as another child DocType, past the hidden-field check for this table.
                                doc.append(field, remove_doctype_key(row_data))
                            else:
                                raise ValueError(
                                    f"Child table '{field}' requires list of dictionaries, got: {type(row_data)}"
                                )
                    else:
                        raise ValueError(f"Child table '{field}' requires a list, got: {type(value)}")
                else:
                    # Handle regular fields
                    setattr(doc, field, value)

            # Validation clears some rejected values (an invalid link) before the error quotes them
            held_hidden_value = holds_hook_sensitive_value(doc)

            # Required-field checks are deferred to Frappe's own validation pipeline
            # via doc.insert()/doc.run_method("validate"). A pre-flight check here is
            # unreliable: many "reqd" fields (e.g. Quotation.conversion_rate,
            # price_list_currency, plc_conversion_rate) are populated by the
            # doctype controller's set_missing_values() during validate(), which has
            # not yet run when we'd inspect doc.get(f). MandatoryError is caught
            # below and translated into the same structured error shape.

            # Handle validation-only mode
            if validate_only:
                # Run validation without saving
                doc.run_method("validate")

                return {
                    "success": True,
                    "validation_passed": True,
                    "doctype": doctype,
                    "message": f"{doctype} data validation passed successfully",
                    "fields_validated": list(data.keys()),
                    "child_tables": list(table_fields.keys()) if table_fields else [],
                    "next_step": "Use create_document with validate_only=false to actually create the document",
                }

            # Capture input child-table values for post-save comparison (issue #181)
            input_child_values = {}
            for field, value in data.items():
                if field in table_fields and isinstance(value, list):
                    input_child_values[field] = value

            # Save document
            doc.insert()
            warnings = get_overridden_row_values(doc, table_fields, input_child_values)
            # Initialize result with basic information
            result = {
                "success": True,
                "name": doc.name,
                "doctype": doctype,
                "docstatus": doc.docstatus,
                "owner": doc.owner,
                "creation": str(doc.creation),
                "submitted": False,
                "can_submit": False,
            }

            # Submit if requested and allowed
            if submit and doc.docstatus == 0:
                try:
                    doc.submit()
                    result["submitted"] = True
                    result["docstatus"] = 1
                    result["message"] = f"{doctype} '{doc.name}' created and submitted successfully"
                except Exception as e:
                    submit_error = get_withheld_error(doc, e, held_hidden_value) or str(e)
                    result["message"] = (
                        f"{doctype} '{doc.name}' created as draft. Submit failed: {submit_error}"
                    )
                    result["submit_error"] = submit_error
            else:
                result["message"] = f"{doctype} '{doc.name}' created successfully as draft"

            # Check if user can submit this document later
            if doc.docstatus == 0:  # Only for draft documents
                try:
                    result["can_submit"] = frappe.has_permission(doctype, "submit", doc=doc.name)
                except Exception:
                    result["can_submit"] = False

            # Add workflow information if available
            if hasattr(doc, "workflow_state") and doc.workflow_state:
                result["workflow_state"] = doc.workflow_state

            # Add useful next steps information
            if doc.docstatus == 0:
                result["next_steps"] = [
                    "Document is in draft state",
                    "You can update this document using document_update tool",
                    f"Submit permission: {'Available' if result['can_submit'] else 'Not available'}",
                ]
            else:
                result["next_steps"] = [
                    "Document is submitted and cannot be modified",
                    "Use document_get to view the submitted document",
                ]

            # Log successful creation
            # Add warnings if any fields were silently overridden
            if warnings:
                result["warnings"] = warnings

            return result

        except frappe.MandatoryError as e:
            missing = get_missing_fieldnames(e)
            withheld_error = get_withheld_error(doc, e, held_hidden_value)
            if withheld_error:
                return {
                    "success": False,
                    "error": withheld_error,
                    "doctype": doctype,
                    "missing_fields": get_visible_fieldnames(doctype, missing),
                }

            # Frappe raises MandatoryError after set_missing_values() has run, so the
            # missing fieldnames here are genuine — not the false positives we'd see
            # from a pre-flight `reqd`-flag check on the raw input.
            # Don't bind `_` here — `_` is the translation function imported at
            # module scope. Any local `_ = ...` would shadow it for the entire
            # function body, raising UnboundLocalError at the later `_("...")`
            # call inside the generic-Exception branch on paths that route
            # through the function before reaching that local assignment.
            error_msg = str(e)

            return {
                "success": False,
                "error": (
                    f"Missing required fields: {', '.join(missing)}"
                    if missing
                    else f"Missing required fields. Raw error: {error_msg}"
                ),
                "error_type": "missing_required_field",
                "doctype": doctype,
                "missing_fields": missing,
                "provided_fields": list(data.keys()),
                "suggestion": (
                    f"Use get_doctype_info tool with doctype='{doctype}' to see all required "
                    f"fields and supply values for: {', '.join(missing)}."
                    if missing
                    else f"Use get_doctype_info tool with doctype='{doctype}' to see all required fields."
                ),
            }
        except Exception as e:
            error_msg = get_withheld_error(doc, e, held_hidden_value) or str(e)
            frappe.log_error(
                title=_("Document Creation Error"), message=f"Error creating {doctype}: {error_msg}"
            )

            # Provide specific guidance based on error type
            result = {"success": False, "error": error_msg, "doctype": doctype}

            # Add specific guidance for common errors
            if "'dict' object has no attribute 'is_new'" in error_msg:
                result.update(
                    {
                        "error_type": "child_table_handling_error",
                        "guidance": "This error occurs when child table data is not properly formatted. Child tables require lists of dictionaries.",
                        "suggestion": f"1. Use get_doctype_info tool with doctype='{doctype}' to see child table fields\n2. Ensure child table fields are formatted as lists of dictionaries\n3. Example: {{'items': [{{'item_code': 'ITEM001', 'qty': 10}}]}}",
                        "child_tables": list(frappe.get_meta(doctype).get_table_fields()) if doctype else [],
                    }
                )
            elif "does not exist" in error_msg.lower():
                result.update(
                    {
                        "error_type": "validation_error",
                        "guidance": "Referenced record does not exist in the system.",
                        "suggestion": "1. Verify that referenced records (like customers, items, suppliers) exist\n2. Use search_documents tool to find correct record names\n3. Check spelling and exact names",
                    }
                )
            elif "permission" in error_msg.lower():
                result.update(
                    {
                        "error_type": "permission_error",
                        "guidance": "Insufficient permissions for this operation.",
                        "suggestion": "Contact your system administrator to grant necessary permissions for this DocType",
                    }
                )
            else:
                result.update(
                    {
                        "error_type": "general_error",
                        "guidance": "Document creation failed due to validation or system error.",
                        "suggestion": f"1. Use get_doctype_info tool with doctype='{doctype}' to understand field requirements\n2. Verify all field values are valid\n3. Check that referenced records exist",
                    }
                )

            # Log failed creation
            return result


# Make sure class name matches file name for discovery
document_create = DocumentCreate
