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
Declarations of the `assistant_sensitive_fields` hook.

Reads what the installed apps declared, and masks the declared fields of a document and of
its child-table rows. The copies other DocTypes keep of those values are masked in
sensitive_field_copies; sensitive_fields is the module tools import from.
"""

from typing import AbstractSet, Any, Dict, FrozenSet, List, Optional

import frappe
from frappe.utils.caching import request_cache

# Hook through which any app declares fields the assistant must never read or write,
# whatever the user's role: {"<DocType>": ["fieldname", ...], "*": ["fieldname", ...]}
SENSITIVE_FIELDS_HOOK = "assistant_sensitive_fields"
ALL_DOCTYPES_KEY = "*"
RESTRICTED_VALUE = "***RESTRICTED***"


class DeclaredSensitiveFields(Dict[str, List[str]]):
    """
    The declared fieldnames by casefolded DocType name ("*" for every DocType).

    A list call masks every row against the same declarations, so the fields of each
    DocType are resolved on first use and kept for the rows that follow.
    """

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.doctype_fields: Dict[str, FrozenSet[str]] = {}
        self.every_field: Optional[FrozenSet[str]] = None

    def get_doctype_fields(self, doctype: str) -> FrozenSet[str]:
        """Fieldnames declared for the DocType itself and for every DocType ("*")."""
        doctype_key = str(doctype).casefold()
        if doctype_key not in self.doctype_fields:
            self.doctype_fields[doctype_key] = frozenset(
                (*self.get(doctype_key, []), *self.get(ALL_DOCTYPES_KEY, []))
            )
        return self.doctype_fields[doctype_key]

    def get_every_field(self) -> FrozenSet[str]:
        """Fieldnames declared for any DocType, for a document whose DocType cannot be told."""
        if self.every_field is None:
            self.every_field = frozenset().union(*self.values())
        return self.every_field


def get_declared_sensitive_fields() -> DeclaredSensitiveFields:
    """
    Get the `assistant_sensitive_fields` declarations of every installed app, merged.

    DocType names and fieldnames come back casefolded: matching a name in any case can only
    hide more, never less. Read the result with get_hook_sensitive_fields(). A DocType the
    site does not have is left out: an app may declare fields of an app that is not installed.

    Returns:
        Mapping of casefolded DocType name (or "*" for every DocType) to the fieldnames
        declared for it

    Raises:
        frappe.ValidationError: If an app declares the hook in another shape. Skipping a
            declaration that cannot be read would leave its fields visible.
    """
    declared = frappe.get_hooks(SENSITIVE_FIELDS_HOOK)
    if not declared:
        return DeclaredSensitiveFields()
    if not isinstance(declared, dict):
        raise frappe.ValidationError(
            f"Hook `{SENSITIVE_FIELDS_HOOK}` must be a dict of DocType name to fieldnames, "
            f"got {type(declared).__name__}. Fix the hooks.py that declares it."
        )

    existing_doctypes = get_existing_doctypes()
    return DeclaredSensitiveFields(
        (doctype_key, fieldnames)
        for doctype_key, fieldnames in get_normalised_declarations(declared).items()
        if doctype_key == ALL_DOCTYPES_KEY or doctype_key in existing_doctypes
    )


def get_normalised_declarations(declared: Dict[str, Any]) -> DeclaredSensitiveFields:
    """
    Casefold the DocType names and fieldnames of declarations written as hooks.py writes them.

    Args:
        declared: Mapping of DocType name (or "*") to a fieldname, or a list or tuple of them

    Returns:
        The declarations, for DocTypes the site has and for those it does not

    Raises:
        frappe.ValidationError: If a fieldname is not a string
    """
    normalised_declarations = DeclaredSensitiveFields()
    for doctype, fieldnames in declared.items():
        declared_fieldnames = get_declared_fieldnames(doctype, fieldnames)
        normalised_declarations.setdefault(str(doctype).casefold(), []).extend(declared_fieldnames)
    return normalised_declarations


@request_cache
def get_existing_doctypes() -> FrozenSet[str]:
    """
    List the DocTypes the site has, for finding one whatever case its name is written in.

    Returns:
        The casefolded names of every DocType
    """
    return frozenset(name.casefold() for name in frappe.get_all("DocType", pluck="name"))


def get_declared_fieldnames(doctype: str, fieldnames: Any) -> List[str]:
    """
    Flatten the fieldnames declared for one DocType into a list of casefolded names.

    Args:
        doctype: DocType name the fieldnames are declared for (or "*")
        fieldnames: A fieldname, or a list or tuple of fieldnames (frappe wraps a tuple in a list)

    Returns:
        Casefolded fieldnames
    """
    if isinstance(fieldnames, str):
        return [fieldnames.casefold()]
    if isinstance(fieldnames, (list, tuple, set)):
        return [name for item in fieldnames for name in get_declared_fieldnames(doctype, item)]
    raise frappe.ValidationError(
        f"Hook `{SENSITIVE_FIELDS_HOOK}` must list fieldnames as strings for '{doctype}', "
        f"got {type(fieldnames).__name__}. Fix the hooks.py that declares it."
    )


def get_hook_sensitive_fields(
    doctype: str, declared_sensitive_fields: Optional[DeclaredSensitiveFields] = None
) -> FrozenSet[str]:
    """
    Get the fields of a DocType that apps declared in the `assistant_sensitive_fields` hook.

    Args:
        doctype: DocType name, in any case
        declared_sensitive_fields: Result of get_declared_sensitive_fields(), for callers
            that already read the hook

    Returns:
        Casefolded fieldnames declared for the DocType itself and for every DocType ("*")
    """
    declared = declared_sensitive_fields
    if declared is None:
        declared = get_declared_sensitive_fields()
    return declared.get_doctype_fields(doctype)


def get_table_field_doctypes(doctype: str) -> Dict[str, str]:
    """
    Map each table field of a DocType to the child DocType of its rows.

    Args:
        doctype: DocType name

    Returns:
        Mapping of table fieldname to child DocType name; empty for an unknown DocType
    """
    try:
        meta = frappe.get_meta(doctype)
    except frappe.DoesNotExistError:
        return {}
    return {field.fieldname: field.options for field in meta.get_table_fields()}


def mask_fields(document: Dict[str, Any], fieldnames: AbstractSet[str]) -> Dict[str, Any]:
    """
    Mask the given fields of a document.

    Args:
        document: Document or child-table row as dictionary
        fieldnames: Casefolded names of the fields whose values to mask

    Returns:
        Copy of the document with the values of those fields masked
    """
    masked_document = document.copy()
    if not fieldnames:
        return masked_document
    for fieldname in masked_document:
        if isinstance(fieldname, str) and fieldname.casefold() in fieldnames:
            masked_document[fieldname] = RESTRICTED_VALUE
    return masked_document


def mask_child_row(
    row: Any, table_child_doctype: Optional[str], declared_sensitive_fields: DeclaredSensitiveFields
) -> Any:
    """
    Mask the hook-declared fields of one child-table row.

    Args:
        row: Child-table row; anything that is not a dictionary is returned as it is
        table_child_doctype: Child DocType of the table field holding the row, if it is one
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        Copy of the row with the declared fields masked
    """
    if not isinstance(row, dict):
        return row
    # A list query can alias any column as "doctype", so the row's own key is only
    # trusted where the parent's meta does not name the child DocType.
    child_doctype = table_child_doctype or row.get("doctype")
    if not isinstance(child_doctype, str):
        # Rows of an unknown DocType still get the declarations made for every DocType
        child_doctype = ALL_DOCTYPES_KEY
    return mask_fields(row, get_hook_sensitive_fields(child_doctype, declared_sensitive_fields))


def mask_declared_fields(
    doc_dict: Dict[str, Any], doctype: str, declared_sensitive_fields: DeclaredSensitiveFields
) -> Dict[str, Any]:
    """
    Mask the hook-declared fields of a document and of its child-table rows.

    Child-table rows are masked by the declarations for the child DocType of their table
    field, not by those for the parent.

    Args:
        doc_dict: Document data as dictionary
        doctype: DocType name
        declared_sensitive_fields: Result of get_declared_sensitive_fields()

    Returns:
        Copy of the document with the declared fields masked
    """
    masked_doc = mask_fields(doc_dict, get_hook_sensitive_fields(doctype, declared_sensitive_fields))
    table_field_doctypes = None

    for fieldname, rows in masked_doc.items():
        if not (isinstance(rows, list) and any(isinstance(row, dict) for row in rows)):
            continue
        if table_field_doctypes is None:
            table_field_doctypes = get_table_field_doctypes(doctype)
        table_child_doctype = table_field_doctypes.get(fieldname)
        masked_doc[fieldname] = [
            mask_child_row(row, table_child_doctype, declared_sensitive_fields) for row in rows
        ]
    return masked_doc
