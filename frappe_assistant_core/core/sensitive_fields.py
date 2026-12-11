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
Fields hidden from the assistant through the `assistant_sensitive_fields` hook.

What tools use to keep a declared field out of what they return, accept and report:
masking a document, refusing a write payload, and withholding the error of a failed write.
"""

from typing import AbstractSet, Any, Dict, List, Optional

import frappe

from frappe_assistant_core.core.sensitive_field_copies import mask_document_and_copies
from frappe_assistant_core.core.sensitive_field_declarations import (  # noqa: F401
    ALL_DOCTYPES_KEY,
    RESTRICTED_VALUE,
    SENSITIVE_FIELDS_HOOK,
    DeclaredSensitiveFields,
    get_declared_fieldnames,
    get_declared_sensitive_fields,
    get_hook_sensitive_fields,
    get_normalised_declarations,
    get_table_field_doctypes,
    mask_child_row,
    mask_fields,
)


def mask_hook_sensitive_fields(
    doc_dict: Dict[str, Any],
    doctype: str,
    declared_sensitive_fields: Optional[DeclaredSensitiveFields] = None,
) -> Dict[str, Any]:
    """
    Mask the fields that apps declared in the `assistant_sensitive_fields` hook.

    Child-table rows are masked by the declarations for the child DocType of their table
    field, not by those for the parent. The copies of field values that Version and
    Deleted Document keep are masked inside their `data`.

    Args:
        doc_dict: Document data as dictionary
        doctype: DocType name
        declared_sensitive_fields: Result of get_declared_sensitive_fields(), for callers
            that already read the hook

    Returns:
        Copy of the document with the declared fields masked
    """
    declared = declared_sensitive_fields
    if declared is None:
        declared = get_declared_sensitive_fields()
    if not declared:
        return doc_dict.copy()
    if not isinstance(declared, DeclaredSensitiveFields):
        declared = get_normalised_declarations(declared)
    return mask_document_and_copies(doc_dict, doctype, declared)


def get_hook_sensitive_fields_in_data(doctype: str, data: Dict[str, Any]) -> List[str]:
    """
    List the hook-declared sensitive fields that a write payload sets.

    Args:
        doctype: DocType the payload is written to
        data: Field values to write, child-table rows included

    Returns:
        Field paths as they appear in the payload, e.g. ["salary", "items.rate"]
    """
    declared = get_declared_sensitive_fields()
    if not declared:
        return []

    sensitive_fields = get_hook_sensitive_fields(doctype, declared)
    fields_in_data = [fieldname for fieldname in data if str(fieldname).casefold() in sensitive_fields]

    table_field_doctypes = get_table_field_doctypes(doctype)
    for fieldname, rows in data.items():
        if fieldname not in table_field_doctypes or not isinstance(rows, list):
            continue
        child_sensitive_fields = get_hook_sensitive_fields(table_field_doctypes[fieldname], declared)
        for row in rows:
            if not isinstance(row, dict):
                continue
            for child_fieldname in row:
                field_path = f"{fieldname}.{child_fieldname}"
                is_sensitive = str(child_fieldname).casefold() in child_sensitive_fields
                if is_sensitive and field_path not in fields_in_data:
                    fields_in_data.append(field_path)

    return fields_in_data


def holds_hook_sensitive_value(doc: Any, sensitive_fields: Optional[AbstractSet[str]] = None) -> bool:
    """
    Whether a document, or one of its child-table rows, holds a value in a hook-declared field.

    Args:
        doc: The Document or child-table row
        sensitive_fields: Result of get_hook_sensitive_fields() for its DocType, for callers
            that check many rows

    Returns:
        True if a declared field is not empty
    """
    declared = None
    if sensitive_fields is None:
        declared = get_declared_sensitive_fields()
        if not declared:
            return False
        sensitive_fields = get_hook_sensitive_fields(doc.doctype, declared)
    if any(
        doc.get(field.fieldname)
        for field in doc.meta.fields
        if field.fieldname.casefold() in sensitive_fields
    ):
        return True
    return any(
        holds_hook_sensitive_value(row, get_hook_sensitive_fields(table_field.options, declared))
        for table_field in doc.meta.get_table_fields()
        for row in doc.get(table_field.fieldname) or []
    )


def get_withheld_error(doc: Any, exception: Exception, held_hidden_value: bool = False) -> Optional[str]:
    """
    Get the error a write tool returns in place of the exception's own text.

    Args:
        doc: The Document being written, or None if it was never loaded
        exception: What the write raised
        held_hidden_value: Result of holds_hook_sensitive_value() from before the write;
            validation clears some rejected values (an invalid link) before raising

    Returns:
        A text naming only the exception class when the document holds a value in a
        hook-declared field, None when it holds none and the exception's own text can be
        returned. If the hook cannot be read, the error saying so.
    """
    try:
        if not (held_hidden_value or (doc is not None and holds_hook_sensitive_value(doc))):
            return None
    except frappe.ValidationError as hook_error:
        return str(hook_error)
    except Exception:
        # A document too damaged to be read may hold a hidden value: withhold the details
        pass
    # The text is fixed because masking only the hidden value inside the error would be an
    # oracle: a caller pads the payload with guesses and sees which one comes back masked.
    return f"{type(exception).__name__}: details withheld because the document has restricted fields."
