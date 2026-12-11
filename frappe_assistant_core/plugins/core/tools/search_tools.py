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

from typing import Any, Dict, List, Optional

import frappe
from frappe import _
from frappe.desk.search import search_widget

from frappe_assistant_core.core.sensitive_field_references import SensitiveFieldReferences
from frappe_assistant_core.core.sensitive_fields import get_hook_sensitive_fields


class SearchTools:
    """assistant tools for Frappe search operations"""

    @staticmethod
    def get_tools() -> List[Dict]:
        """Return list of search-related assistant tools"""
        return [
            {
                "name": "search_documents",
                "description": "Global search across all accessible documents",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query"},
                        "limit": {"type": "integer", "default": 20, "description": "Maximum results"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "search_doctype",
                "description": "Search within a specific DocType",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "doctype": {"type": "string", "description": "DocType to search in"},
                        "query": {"type": "string", "description": "Search query"},
                        "limit": {"type": "integer", "default": 20, "description": "Maximum results"},
                    },
                    "required": ["doctype", "query"],
                },
            },
            {
                "name": "search_link",
                "description": "Search for link field options",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "doctype": {"type": "string", "description": "Target DocType for link"},
                        "query": {"type": "string", "description": "Search query"},
                        "filters": {"type": "object", "default": {}, "description": "Additional filters"},
                    },
                    "required": ["doctype", "query"],
                },
            },
        ]

    @staticmethod
    def execute_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a search tool with given arguments"""
        if tool_name == "search_documents":
            return SearchTools.global_search(**arguments)
        elif tool_name == "search_doctype":
            return SearchTools.search_doctype(**arguments)
        elif tool_name == "search_link":
            return SearchTools.search_link(**arguments)
        else:
            raise Exception(f"Unknown search tool: {tool_name}")

    @staticmethod
    def global_search(query: str, limit: int = 20) -> Dict[str, Any]:
        """Global search across all accessible documents"""
        try:
            results = []

            # Search across common DocTypes that users typically have access to
            common_doctypes = [
                "User",
                "DocType",
                "Contact",
                "Customer",
                "Supplier",
                "Item",
                "Company",
                "Employee",
                "Task",
                "Project",
            ]

            for doctype in common_doctypes:
                try:
                    # Check if doctype exists and user has permission
                    if not frappe.db.exists("DocType", doctype):
                        continue
                    if not frappe.has_permission(doctype, "read"):
                        continue

                    # Simple search using name field
                    doctype_results = frappe.get_all(
                        doctype,
                        filters={"name": ["like", f"%{query}%"]},
                        fields=["name"],
                        limit=5,  # Limit per doctype
                    )

                    # Add doctype info to results
                    for result in doctype_results:
                        result["doctype"] = doctype
                        results.append(result)

                except Exception:
                    # Skip doctype if there's an error
                    continue

            # Limit total results
            limited_results = results[:limit]

            return {
                "success": True,
                "query": query,
                "results": limited_results,
                "count": len(limited_results),
                "total_found": len(results),
                "searched_doctypes": [
                    dt
                    for dt in common_doctypes
                    if frappe.db.exists("DocType", dt) and frappe.has_permission(dt, "read")
                ],
            }

        except Exception as e:
            frappe.log_error(f"assistant Global Search Error: {str(e)}")
            return {"success": False, "error": str(e)}

    @staticmethod
    def search_doctype(doctype: str, query: str, limit: int = 20) -> Dict[str, Any]:
        """Search within a specific DocType"""
        try:
            if not frappe.db.exists("DocType", doctype):
                return {"success": False, "error": f"DocType '{doctype}' not found"}

            if not frappe.has_permission(doctype, "read"):
                return {"success": False, "error": f"No read permission for DocType '{doctype}'"}

            # Get DocType meta to identify search fields
            meta = frappe.get_meta(doctype)
            search_fields = []

            # Add title field and other searchable fields
            if meta.title_field:
                search_fields.append(meta.title_field)

            # Add common searchable fields
            for field in meta.fields:
                if field.fieldtype in ["Data", "Text", "Small Text"] and not field.hidden:
                    search_fields.append(field.fieldname)

            # Fields an app declared in the assistant_sensitive_fields hook are neither searched nor returned
            hook_sensitive_fields = get_hook_sensitive_fields(doctype)
            search_fields = [
                field for field in search_fields if field.casefold() not in hook_sensitive_fields
            ]

            # Limit search fields to avoid too complex queries
            search_fields = search_fields[:5]

            if not search_fields:
                search_fields = ["name"]

            # Build search filters
            filters = []
            for field in search_fields:
                filters.append([doctype, field, "like", f"%{query}%"])

            # Execute search
            results = frappe.get_all(
                doctype,
                or_filters=filters,
                fields=["name"] + search_fields,
                limit=limit,
                order_by="modified desc",
            )

            return {
                "success": True,
                "doctype": doctype,
                "query": query,
                "results": results,
                "count": len(results),
                "search_fields": search_fields,
            }

        except Exception as e:
            frappe.log_error(f"assistant DocType Search Error: {str(e)}")
            return {"success": False, "error": str(e)}

    @staticmethod
    def search_link(doctype: str, query: str, filters: Dict[str, Any] = None) -> Dict[str, Any]:
        """Search for link field options"""
        try:
            if not frappe.db.exists("DocType", doctype):
                return {"success": False, "error": f"DocType '{doctype}' not found"}

            if not frappe.has_permission(doctype, "read"):
                return {"success": False, "error": f"No read permission for DocType '{doctype}'"}

            refusal = SearchTools.get_link_search_refusal(doctype, filters)
            if refusal:
                return {"success": False, "error": refusal}

            # Use Frappe's link search functionality
            from frappe.desk.search import search_link

            results = search_link(doctype=doctype, txt=query, filters=filters or {})

            return {
                "success": True,
                "doctype": doctype,
                "query": query,
                "results": results,
                "count": len(results),
                "filters_applied": filters or {},
            }

        except Exception as e:
            frappe.log_error(f"assistant Link Search Error: {str(e)}")
            return {"success": False, "error": str(e)}

    @staticmethod
    def get_link_search_refusal(doctype: str, filters: Any) -> Optional[str]:
        """
        Explain why a link search would read fields hidden from the assistant.

        Frappe's link search matches, orders and describes records by the DocType's title,
        search and sort fields, or hands the search to a `standard_queries` method that
        reads whatever it likes. This tool cannot narrow any of that, so the search is
        refused when it reads, or may read, a field declared in the
        `assistant_sensitive_fields` hook.

        Returns:
            The refusal message, or None when the search reads no hidden field
        """
        sensitive_references = SensitiveFieldReferences(doctype)
        if not sensitive_references.has_sensitive_fields():
            return None

        searched_fields_refusal = SearchTools.get_searched_fields_refusal(doctype, sensitive_references)
        if searched_fields_refusal:
            return searched_fields_refusal

        # A filter can reach a hidden field of another DocType through a link or child-table
        # path, so filters are checked even when the searched DocType hides nothing itself.
        filter_references = sensitive_references.get_filter_references(filters)
        if filter_references:
            return f"Cannot filter by fields hidden from the assistant: {', '.join(filter_references)}."
        return None

    @staticmethod
    def get_searched_fields_refusal(
        doctype: str, sensitive_references: SensitiveFieldReferences
    ) -> Optional[str]:
        """Explain which hidden fields of the DocType itself a link search would read."""
        hook_sensitive_fields = get_hook_sensitive_fields(
            doctype, sensitive_references.declared_sensitive_fields
        )
        if not hook_sensitive_fields:
            return None

        meta = frappe.get_meta(doctype)
        searched_fields = [meta.title_field, *meta.get_search_fields()]
        sensitive_searched_fields = sorted(
            {field for field in searched_fields if field and field.casefold() in hook_sensitive_fields}
            | set(sensitive_references.get_order_by_references(None))
        )
        if sensitive_searched_fields:
            return (
                f"Link search on {doctype} reads fields hidden from the assistant: "
                f"{', '.join(sensitive_searched_fields)}. Use search_doctype or list_documents instead."
            )

        if doctype in (frappe.get_hooks("standard_queries") or {}):
            return (
                f"Link search on {doctype} runs a custom query that may read fields hidden "
                f"from the assistant. Use search_doctype or list_documents instead."
            )

        return None
