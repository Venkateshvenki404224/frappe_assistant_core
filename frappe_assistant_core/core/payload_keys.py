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
Payload keys of a write that name an attribute of the document object instead of a field.

A write tool sets every payload key on the document. A key such as `flags`, `meta` or
`__dict__` reaches the object itself, where it can switch off checks or damage the document.
"""

from typing import Any, Dict, List, Optional

import frappe
from frappe.model import child_table_fields, default_fields, optional_fields

from frappe_assistant_core.core.sensitive_field_declarations import get_table_field_doctypes

# `_delete` is how update_document is told to remove a child row, and `__newname` is how
# Frappe is given the name of a document whose DocType is named by prompt
STANDARD_KEYS = frozenset((*default_fields, *child_table_fields, *optional_fields, "_delete", "__newname"))


def is_document_attribute(document: Any, key: Any) -> bool:
    """
    Whether a payload key would be set on the document object without being a field of it.

    Args:
        document: Any Document of the DocType the key is written to
        key: Payload key

    Returns:
        True for a key that is no field and is private or already an attribute of the object
    """
    key = str(key)
    if key in STANDARD_KEYS or document.meta.has_field(key):
        return False
    return key.startswith("_") or hasattr(document, key)


def get_document_attribute_keys(doctype: str, data: Dict[str, Any]) -> List[str]:
    """
    List the keys of a write payload that name an attribute of the document object.

    Args:
        doctype: DocType the payload is written to
        data: Field values to write, child-table rows included

    Returns:
        Key paths as they appear in the payload, e.g. ["flags", "items.__dict__"]
    """
    document = frappe.get_doc({"doctype": doctype})
    attribute_keys = [str(key) for key in data if is_document_attribute(document, key)]

    for fieldname, child_doctype in get_table_field_doctypes(doctype).items():
        rows = data.get(fieldname)
        if not isinstance(rows, list):
            continue
        row_document = frappe.get_doc({"doctype": child_doctype})
        for row in rows:
            for key in row if isinstance(row, dict) else ():
                key_path = f"{fieldname}.{key}"
                if is_document_attribute(row_document, key) and key_path not in attribute_keys:
                    attribute_keys.append(key_path)

    return attribute_keys


def get_attribute_keys_refusal(doctype: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Refuse a write whose payload names an attribute of the document object.

    Args:
        doctype: DocType the payload is written to
        data: Field values to write, child-table rows included

    Returns:
        None when every key can be set, or a structured error dict
    """
    attribute_keys = get_document_attribute_keys(doctype, data)
    if not attribute_keys:
        return None
    return {
        "success": False,
        "error": (
            f"Cannot set keys that are not fields of {doctype}: {', '.join(attribute_keys)}. "
            f"Use get_doctype_info to see its fields. Nothing was written."
        ),
        "error_type": "not_a_field",
    }


def get_doctype_key_refusal(doctype: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Refuse a write whose payload carries a `doctype` key naming another DocType.

    Args:
        doctype: DocType the tool was asked to write
        data: Field values to write

    Returns:
        None when the payload has no `doctype` key or it names the same DocType in any
        case, or a structured error dict
    """
    # The hidden-field check runs against the tool's doctype, so a payload must not
    # switch the document's class
    if "doctype" not in data or str(data["doctype"]).casefold() == doctype.casefold():
        return None
    return {
        "success": False,
        "error": (
            f"Cannot set the 'doctype' key to another DocType than {doctype}. "
            f"Leave it out of the data. Nothing was written."
        ),
        "error_type": "not_a_field",
    }


def remove_doctype_key(data: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a write payload without its `doctype` key, which is never set on the document."""
    return {key: value for key, value in data.items() if key != "doctype"}
