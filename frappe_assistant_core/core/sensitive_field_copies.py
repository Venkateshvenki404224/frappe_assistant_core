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
Copies of sensitive field values kept by other DocTypes.

Version stores the old and new value of every changed field, and Deleted Document stores
the whole deleted document, both as JSON in their `data` field. This module masks the
fields declared in the `assistant_sensitive_fields` hook inside that JSON, so the history
of a document stays readable without giving away what the document itself hides.
"""

import json
from typing import AbstractSet, Any, Dict, Optional

import frappe

from frappe_assistant_core.core.sensitive_field_declarations import (
    RESTRICTED_VALUE,
    DeclaredSensitiveFields,
    get_existing_doctypes,
    get_hook_sensitive_fields,
    get_table_field_doctypes,
    mask_declared_fields,
    mask_fields,
)

VERSION_DOCTYPE = "Version"
DELETED_DOCUMENT_DOCTYPE = "Deleted Document"
COPY_FIELD = "data"
# The column of each DocType that says which DocType its copy belongs to
COPY_SOURCE_FIELDS = {VERSION_DOCTYPE: "ref_doctype", DELETED_DOCUMENT_DOCTYPE: "deleted_doctype"}
COPY_DOCTYPES = frozenset(COPY_SOURCE_FIELDS)


def mask_document_and_copies(
    doc_dict: Dict[str, Any], doctype: str, declared_sensitive_fields: DeclaredSensitiveFields
) -> Dict[str, Any]:
    """
    Mask the hook-declared fields of a document, and inside the copies it keeps of others.

    Args:
        doc_dict: Document data as dictionary
        doctype: DocType name
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        Copy of the document with the declared fields masked
    """
    masked_doc = mask_declared_fields(doc_dict, doctype, declared_sensitive_fields)
    return mask_sensitive_field_copies(masked_doc, doctype, declared_sensitive_fields)


def mask_sensitive_field_copies(
    doc_dict: Dict[str, Any], doctype: str, declared_sensitive_fields: DeclaredSensitiveFields
) -> Dict[str, Any]:
    """
    Mask the hook-declared fields inside the `data` of a Version or Deleted Document.

    Args:
        doc_dict: Document data as dictionary
        doctype: DocType name
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        The document, with `data` masked if it is one of those two DocTypes
    """
    data = doc_dict.get(COPY_FIELD)
    if doctype not in COPY_DOCTYPES or not data or data == RESTRICTED_VALUE:
        return doc_dict

    masked_doc = doc_dict.copy()
    masked_doc[COPY_FIELD] = mask_copy(data, doc_dict, doctype, declared_sensitive_fields)
    return masked_doc


def mask_copy(
    data: Any, doc_dict: Dict[str, Any], doctype: str, declared_sensitive_fields: DeclaredSensitiveFields
) -> Any:
    """
    Mask the hook-declared fields in the JSON a Version or Deleted Document stores.

    Returns:
        `data` in the form it came in (JSON text or dictionary); the mask itself if it
        cannot be read, because unreadable content cannot be searched for hidden values
    """
    try:
        content = json.loads(data) if isinstance(data, str) else data
    except ValueError:
        return RESTRICTED_VALUE
    if not isinstance(content, dict):
        return RESTRICTED_VALUE

    source_doctype = doc_dict.get(COPY_SOURCE_FIELDS[doctype])
    if doctype == VERSION_DOCTYPE:
        masked_content = VersionChanges(source_doctype, declared_sensitive_fields).mask(content)
    else:
        masked_content = mask_deleted_document(content, source_doctype, declared_sensitive_fields)

    if masked_content == content:
        return data
    return frappe.as_json(masked_content) if isinstance(data, str) else masked_content


def mask_deleted_document(
    document: Dict[str, Any], deleted_doctype: Any, declared_sensitive_fields: DeclaredSensitiveFields
) -> Any:
    """
    Mask the hook-declared fields of the document a Deleted Document stores.

    Args:
        document: The deleted document, child-table rows included
        deleted_doctype: The Deleted Document's `deleted_doctype`, if the caller fetched it
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        Copy of the document with the declared fields masked; the mask itself if nothing
        tells which DocType it was
    """
    # The stored document names its own DocType. A list query may leave `deleted_doctype`
    # out, or put another column under that name.
    doctype = document.get("doctype") or deleted_doctype
    if not doctype or not isinstance(doctype, str):
        return RESTRICTED_VALUE
    if doctype.casefold() not in get_existing_doctypes():
        # A DocType renamed or removed since the deletion matches no declaration by name
        return mask_every_declared_field(document, declared_sensitive_fields)
    return mask_document_and_copies(document, doctype, declared_sensitive_fields)


def mask_every_declared_field(
    document: Dict[str, Any], declared_sensitive_fields: DeclaredSensitiveFields
) -> Dict[str, Any]:
    """
    Mask every field declared for any DocType, in a document and in its child-table rows.

    Args:
        document: Document data as dictionary, of a DocType that cannot be told
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        Copy of the document with those fields masked
    """
    every_field = declared_sensitive_fields.get_every_field()
    masked_document = mask_fields(document, every_field)
    for fieldname, rows in masked_document.items():
        if isinstance(rows, list):
            masked_document[fieldname] = [
                mask_fields(row, every_field) if isinstance(row, dict) else row for row in rows
            ]
    return masked_document


class VersionChanges:
    """
    Masks the hook-declared fields in the changes a Version stores.

    A Version's `data` holds "changed" ([fieldname, old, new]), "row_changed"
    ([table fieldname, row index, row name, changes]) and "added" / "removed"
    ([table fieldname, row]). Where the DocType of a change cannot be told, the change is
    checked against every declaration.
    """

    def __init__(self, ref_doctype: Any, declared_sensitive_fields: DeclaredSensitiveFields):
        self.declared_sensitive_fields = declared_sensitive_fields
        self.every_sensitive_field = declared_sensitive_fields.get_every_field()
        # A list query may leave `ref_doctype` out of the row
        self.ref_doctype: Optional[str] = ref_doctype if isinstance(ref_doctype, str) else None
        self.table_field_doctypes = get_table_field_doctypes(self.ref_doctype) if self.ref_doctype else {}
        self.sensitive_fields = self.get_sensitive_fields(self.ref_doctype)

    def mask(self, changes: Dict[str, Any]) -> Dict[str, Any]:
        """Return a copy of the Version's `data` with the changes to declared fields masked."""
        masked_changes = dict(changes)
        entry_masks = {
            "changed": lambda entry: self.mask_field_change(entry, self.sensitive_fields),
            "row_changed": self.mask_row_change,
            "added": self.mask_row,
            "removed": self.mask_row,
        }
        for key, mask_entry in entry_masks.items():
            if key not in changes:
                continue
            entries = changes[key]
            masked_changes[key] = (
                [mask_entry(entry) for entry in entries] if isinstance(entries, list) else RESTRICTED_VALUE
            )
        return masked_changes

    def mask_field_change(self, change: Any, sensitive_fields: AbstractSet[str]) -> Any:
        """Mask the old and new value of [fieldname, old, new] if the field is declared."""
        if not isinstance(change, (list, tuple)) or not change:
            return RESTRICTED_VALUE
        if str(change[0]).casefold() not in sensitive_fields:
            return change
        return [change[0], *[RESTRICTED_VALUE for _value in change[1:]]]

    def mask_row_change(self, row_change: Any) -> Any:
        """Mask [table fieldname, row index, row name, [[fieldname, old, new], ...]]."""
        if not isinstance(row_change, (list, tuple)) or len(row_change) < 4:
            return RESTRICTED_VALUE
        table_fieldname, field_changes = row_change[0], row_change[3]
        if self.is_sensitive_table(table_fieldname) or not isinstance(field_changes, list):
            return [*row_change[:3], RESTRICTED_VALUE]
        row_sensitive_fields = self.get_row_sensitive_fields(table_fieldname)
        masked_field_changes = [
            self.mask_field_change(change, row_sensitive_fields) for change in field_changes
        ]
        return [*row_change[:3], masked_field_changes, *row_change[4:]]

    def mask_row(self, row_entry: Any) -> Any:
        """Mask the row of an added or removed [table fieldname, row]."""
        if not isinstance(row_entry, (list, tuple)) or len(row_entry) < 2:
            return RESTRICTED_VALUE
        table_fieldname, row = row_entry[0], row_entry[1]
        if self.is_sensitive_table(table_fieldname) or not isinstance(row, dict):
            return [table_fieldname, RESTRICTED_VALUE]
        return [table_fieldname, mask_fields(row, self.get_row_sensitive_fields(table_fieldname))]

    def is_sensitive_table(self, table_fieldname: Any) -> bool:
        return str(table_fieldname).casefold() in self.sensitive_fields

    def get_row_sensitive_fields(self, table_fieldname: Any) -> AbstractSet[str]:
        if not isinstance(table_fieldname, str):
            return self.every_sensitive_field
        return self.get_sensitive_fields(self.table_field_doctypes.get(table_fieldname))

    def get_sensitive_fields(self, doctype: Optional[str]) -> AbstractSet[str]:
        if not doctype:
            return self.every_sensitive_field
        return get_hook_sensitive_fields(doctype, self.declared_sensitive_fields)
