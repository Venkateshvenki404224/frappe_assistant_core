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
Sensitive field references in list queries.

A list query can reach a field without naming it plainly: through an alias, a backticked
or `tabDocType`-qualified name, a function, a child-table or link-field path, a filter or
a sort order. This module resolves each of those to the DocType and field it reads, so a
field declared in the `assistant_sensitive_fields` hook stays hidden on every route.
"""

import re
from typing import Any, Dict, List, Optional, Set, Tuple

import frappe
from frappe.database.utils import DefaultOrderBy
from frappe.model import child_table_fields, default_fields, optional_fields, table_fields

from frappe_assistant_core.core.sensitive_field_copies import COPY_DOCTYPES, COPY_FIELD, COPY_SOURCE_FIELDS
from frappe_assistant_core.core.sensitive_field_declarations import (
    ALL_DOCTYPES_KEY,
    get_declared_sensitive_fields,
)

# An identifier, optionally qualified (`tabDocType`.`field`, link_field.field), with the
# context that tells a column apart from an alias ("... as alias") or a function ("name(").
FIELD_REFERENCE = re.compile(
    r"(?P<alias_keyword>\bas\s+)?"
    r"(?P<qualifier_or_field>`[^`]+`|\w+)"
    r"(?:\s*\.\s*(?P<qualified_field>`[^`]+`|\w+|\*))?"
    r"(?P<function_call>\s*\()?",
    flags=re.IGNORECASE,
)
# The rule frappe uses to read "name, status" as two fields while keeping "ifnull(a, b)" whole.
FIELD_SEPARATOR = re.compile(r",\s*(?![^()]*\))")
STANDARD_FIELDS = frozenset((*default_fields, *optional_fields, *child_table_fields))


class SensitiveFieldReferences:
    """
    Finds the hook-declared sensitive fields that the arguments of a list query refer to.

    References are reported as "DocType.fieldname". Names are compared casefolded: matching
    a name in any case can only hide more, never less. Anything that cannot be resolved
    to one DocType (a table alias, a DocType without meta) is checked against every
    declaration, so an unusual expression is refused rather than let through.
    """

    def __init__(self, doctype: str):
        self.doctype = doctype
        self.metas: Dict[str, Any] = {}
        self.declared_sensitive_fields = get_declared_sensitive_fields()
        self.sensitive_fields: Dict[str, Set[str]] = {}
        for declared_doctype, fieldnames in self.declared_sensitive_fields.items():
            self.sensitive_fields.setdefault(declared_doctype.casefold(), set()).update(fieldnames)
        # Version and Deleted Document keep copies of other documents' values in `data`. Its
        # content is masked when read plainly, which a filter, a sort or an expression over
        # it would get around.
        self.masks_copy_content = bool(self.sensitive_fields) and doctype in COPY_DOCTYPES
        if self.masks_copy_content:
            self.sensitive_fields.setdefault(doctype.casefold(), set()).add(COPY_FIELD)

    def has_sensitive_fields(self) -> bool:
        """Whether any installed app declares the hook at all."""
        return bool(self.sensitive_fields)

    def remove_sensitive_fields(self, fields: Any) -> Tuple[List[Any], List[str]]:
        """
        Drop every requested field that reads a sensitive field.

        Args:
            fields: The `fields` argument of the list query

        Returns:
            The fields that are safe to query, and the sensitive references that were dropped
        """
        allowed_fields: List[Any] = []
        removed_references: List[str] = []
        for field in self.get_field_items(fields):
            if self.masks_copy_content and field == COPY_FIELD:
                allowed_fields.append(field)
                continue
            if self.renames_copy_source(field):
                removed_references.append(self.get_copy_source_reference())
                continue
            references = self.get_argument_references(field, self.doctype)
            if isinstance(field, (list, tuple)):
                # frappe reads a list given in place of a field as a filter condition
                references += self.get_nested_filter_references(field)
            if references:
                removed_references.extend(references)
            else:
                allowed_fields.append(field)
        return allowed_fields, list(dict.fromkeys(removed_references))

    def get_filter_references(self, filters: Any) -> List[str]:
        """List the sensitive fields the `filters` argument of the list query refers to."""
        references = self.get_nested_filter_references(filters)
        if isinstance(filters, (list, tuple)) and len(filters) > 1 and isinstance(filters[0], str):
            # frappe swaps a flat list of strings given as filters into `fields`,
            # so every entry of it can select a column
            for item in filters:
                references += self.get_argument_references(item, self.doctype)
                if self.renames_copy_source(item):
                    references.append(self.get_copy_source_reference())
        return list(dict.fromkeys(references))

    def get_order_by_references(self, order_by: Any) -> List[str]:
        """
        List the sensitive fields the `order_by` argument of the list query refers to.

        Without an `order_by`, frappe sorts by the DocType's own sort field, so that one is resolved.
        """
        if not order_by or order_by == DefaultOrderBy:
            order_by = getattr(self.get_meta(self.doctype), "sort_field", None)
        if not isinstance(order_by, str):
            return []
        return list(dict.fromkeys(self.get_expression_references(order_by, self.doctype)))

    def renames_copy_source(self, field: Any) -> bool:
        """
        Whether a field item names the column that tells which DocType a copy belongs to
        in any way but plainly.

        The copy in `data` is masked by the declarations for that DocType, so an alias
        putting another column under its name would choose which declarations apply.
        """
        if not self.masks_copy_content:
            return False
        source_field = COPY_SOURCE_FIELDS[self.doctype]
        item = str(field).replace("`", "").strip().casefold()
        plain_items = (source_field, f"tab{self.doctype}.{source_field}".casefold())
        return source_field in item and item not in plain_items

    def get_copy_source_reference(self) -> str:
        return f"{self.doctype}.{COPY_SOURCE_FIELDS[self.doctype]}"

    def get_field_items(self, fields: Any) -> List[Any]:
        if isinstance(fields, str):
            fields = [fields]
        if not isinstance(fields, (list, tuple, set)):
            return [fields] if fields else []

        field_items: List[Any] = []
        for field in fields:
            if isinstance(field, str):
                field_items.extend(part.strip() for part in FIELD_SEPARATOR.split(field) if part.strip())
            else:
                field_items.append(field)
        return field_items

    def get_nested_filter_references(self, filters: Any) -> List[str]:
        if isinstance(filters, str):
            return self.get_expression_references(filters, self.doctype)
        if isinstance(filters, dict):
            return [
                reference
                for fieldname in filters
                for reference in self.get_expression_references(str(fieldname), self.doctype)
            ]
        if not isinstance(filters, (list, tuple)) or not filters:
            return []
        if isinstance(filters[0], str):
            return self.get_condition_references(filters)
        return [reference for item in filters for reference in self.get_nested_filter_references(item)]

    def get_condition_references(self, condition: Any) -> List[str]:
        """Resolve [field, operator, value] and [doctype, field, operator, value]."""
        if len(condition) < 4 or not isinstance(condition[1], str):
            return self.get_expression_references(condition[0], self.doctype)

        # The first of four elements names a DocType (or a join alias), never a field
        filter_doctype, field = condition[0], condition[1]
        references = self.get_expression_references(field, filter_doctype)
        if "." in field and filter_doctype != self.doctype:
            # frappe follows a link-field path from the queried DocType, whichever DocType is named
            references += self.get_expression_references(field, self.doctype)
        return references

    def get_argument_references(self, argument: Any, doctype: str) -> List[str]:
        """Resolve a field item: a string, a function or child-query dict, or a list of those."""
        if isinstance(argument, str):
            return self.get_expression_references(argument, doctype)
        if isinstance(argument, (list, tuple, set)):
            return [
                reference for item in argument for reference in self.get_argument_references(item, doctype)
            ]
        if not isinstance(argument, dict):
            return []

        references: List[str] = []
        for key, value in argument.items():
            if str(key).casefold() == "as":
                continue
            references += self.get_expression_references(str(key), doctype)
            # {"table_fieldname": [child fields]} reads the fields of the child DocType
            references += self.get_argument_references(
                value, self.get_linked_doctype(doctype, key) or doctype
            )
        return references

    def get_expression_references(self, expression: str, doctype: str) -> List[str]:
        """Resolve every column named in a field, sort or raw condition expression."""
        # Quoted text is searched too: where a string literal ends depends on the SQL mode, and
        # a double quote can quote an identifier, so both are read as possible column names.
        references: List[str] = []
        for match in FIELD_REFERENCE.finditer(expression.replace('"', "`")):
            if match["alias_keyword"]:
                continue
            name = match["qualifier_or_field"].strip("` ")
            qualified_field = match["qualified_field"]
            if qualified_field:
                references += self.get_qualified_references(doctype, name, qualified_field.strip("` "))
            elif not match["function_call"] and not name.isdigit():
                references += self.get_field_references(doctype, name)
        return references

    def get_field_references(self, doctype: str, fieldname: str) -> List[str]:
        meta = self.get_meta(doctype)
        if not meta:
            return self.get_undetermined_references(fieldname)
        references = self.get_doctype_references(doctype, fieldname)
        if fieldname not in STANDARD_FIELDS and not meta.has_field(fieldname):
            # frappe looks up a field the DocType does not have in its child tables
            for table_field in meta.get_table_fields():
                references += self.get_doctype_references(table_field.options, fieldname)
        return references

    def get_qualified_references(self, doctype: str, qualifier: str, fieldname: str) -> List[str]:
        references: List[str] = []
        linked_doctype = self.get_linked_doctype(doctype, qualifier)
        if linked_doctype:
            references += self.get_field_references(doctype, qualifier)
            references += self.get_doctype_references(linked_doctype, fieldname)
        table_doctype = qualifier[3:] if qualifier.casefold().startswith("tab") else None
        if table_doctype and self.get_meta(table_doctype):
            references += self.get_doctype_references(table_doctype, fieldname)
        elif table_doctype or not linked_doctype:
            # Also the alias frappe joins a linked table under, which names no DocType
            references += self.get_undetermined_references(fieldname)
        return references

    def get_doctype_references(self, doctype: str, fieldname: str) -> List[str]:
        if fieldname == "*":
            # The DocType's own "*" comes back under the real fieldnames, which are masked by
            # name afterwards; another DocType's columns would not be recognised there.
            reads_other_doctype = str(doctype).casefold() != self.doctype.casefold()
            if reads_other_doctype and self.get_sensitive_fields(doctype):
                return [f"{doctype}.*"]
            return []
        if fieldname.casefold() in self.get_sensitive_fields(doctype):
            return [f"{doctype}.{fieldname}"]
        return []

    def get_undetermined_references(self, fieldname: str) -> List[str]:
        """Check a field whose DocType cannot be told against every declaration."""
        every_sensitive_field = set().union(*self.sensitive_fields.values())
        if fieldname == "*" or fieldname.casefold() in every_sensitive_field:
            return [fieldname]
        return []

    def get_sensitive_fields(self, doctype: str) -> Set[str]:
        return self.sensitive_fields.get(str(doctype).casefold(), set()) | self.sensitive_fields.get(
            ALL_DOCTYPES_KEY, set()
        )

    def get_linked_doctype(self, doctype: str, fieldname: Any) -> Optional[str]:
        """The DocType a Link or table field of `doctype` points to, if `fieldname` is one."""
        meta = self.get_meta(doctype)
        field = meta.get_field(fieldname) if meta and isinstance(fieldname, str) else None
        if field and field.options and field.fieldtype in ("Link", *table_fields):
            return field.options
        return None

    def get_meta(self, doctype: str) -> Any:
        if doctype not in self.metas:
            try:
                self.metas[doctype] = frappe.get_meta(doctype)
            except frappe.DoesNotExistError:
                self.metas[doctype] = None
        return self.metas[doctype]
