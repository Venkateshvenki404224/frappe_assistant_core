# External App Tool Development Guide

## Overview

This guide provides step-by-step instructions for creating tools in your custom Frappe apps that integrate seamlessly with Frappe Assistant Core. External app tools are the **recommended approach** for adding custom functionality while keeping your business logic separate from the core system.

## Why Use External App Tools?

### Benefits

- **🔄 No Core Modifications**: Keep your tools with your business logic
- **🚀 Easy Deployment**: Tools deploy with your app
- **⚙️ App-Specific Config**: Configure tools per your app's needs
- **🔒 Isolated Development**: Changes don't affect core system
- **📦 Version Control**: Tools follow your app's versioning
- **🎯 Business Focus**: Tools can be domain-specific

### Architecture

```
Your Frappe App
├── your_app/
│   ├── hooks.py                    # Register tools here
│   ├── assistant_tools/            # Tool directory
│   │   ├── __init__.py
│   │   ├── sales_analyzer.py       # Example tool
│   │   ├── inventory_manager.py    # Example tool
│   │   └── report_generator.py     # Example tool
│   └── config/
│       └── assistant_tools.json   # Optional: Tool configurations
```

## Step-by-Step Implementation

### Step 1: Create Tool Directory Structure

```bash
# Navigate to your app directory
cd apps/your_app

# Create the assistant tools directory
mkdir -p your_app/assistant_tools
touch your_app/assistant_tools/__init__.py
```

### Step 2: Create Your First Tool

Create `your_app/assistant_tools/sales_analyzer.py`:

```python
"""
Sales Analyzer Tool - Analyze sales data and generate insights
"""

import frappe
from frappe import _
from typing import Dict, Any, List
from frappe_assistant_core.core.base_tool import BaseTool


class SalesAnalyzer(BaseTool):
    """
    Tool for analyzing sales data and generating business insights.

    This tool provides comprehensive sales analysis including:
    - Revenue trends and patterns
    - Customer segmentation analysis
    - Product performance metrics
    - Sales forecasting
    """

    def __init__(self):
        super().__init__()
        self.name = "sales_analyzer"
        self.description = self._get_description()
        self.category = "Sales & Analytics"
        self.source_app = "your_app"  # Replace with your actual app name

        # Declare dependencies (optional)
        self.dependencies = ["pandas", "numpy"]

        # Set permission requirements (optional)
        self.requires_permission = "Sales Order"  # User needs Sales Order access

        # Define default configuration
        self.default_config = {
            "default_period": "monthly",
            "max_records": 10000,
            "include_cancelled": False,
            "cache_results": True,
            "export_formats": ["json", "excel", "pdf"]
        }

        # Define input schema for validation
        self.inputSchema = {
            "type": "object",
            "properties": {
                "analysis_type": {
                    "type": "string",
                    "enum": ["revenue", "customers", "products", "forecast"],
                    "description": "Type of sales analysis to perform"
                },
                "date_range": {
                    "type": "object",
                    "properties": {
                        "from_date": {
                            "type": "string",
                            "format": "date",
                            "description": "Start date for analysis (YYYY-MM-DD)"
                        },
                        "to_date": {
                            "type": "string",
                            "format": "date",
                            "description": "End date for analysis (YYYY-MM-DD)"
                        }
                    },
                    "required": ["from_date", "to_date"]
                },
                "filters": {
                    "type": "object",
                    "properties": {
                        "customer_group": {"type": "string"},
                        "territory": {"type": "string"},
                        "item_group": {"type": "string"},
                        "sales_person": {"type": "string"}
                    },
                    "description": "Optional filters for analysis"
                },
                "options": {
                    "type": "object",
                    "properties": {
                        "format": {
                            "type": "string",
                            "enum": ["json", "excel", "pdf"],
                            "default": "json"
                        },
                        "include_charts": {"type": "boolean", "default": True},
                        "detailed_breakdown": {"type": "boolean", "default": False}
                    }
                }
            },
            "required": ["analysis_type", "date_range"]
        }

    def _get_description(self) -> str:
        """Get rich formatted tool description"""
        return """Analyze sales data and generate comprehensive business insights.

📊 **ANALYSIS TYPES:**
• Revenue - Revenue trends, growth rates, and patterns
• Customers - Customer segmentation and behavior analysis
• Products - Product performance and profitability analysis
• Forecast - Sales forecasting and trend prediction

📅 **DATE RANGES:**
• Flexible date range selection
• Automatic period detection (daily, weekly, monthly, quarterly)
• Year-over-year and period-over-period comparisons

🎯 **FILTERS:**
• Customer Group, Territory, Item Group filtering
• Sales Person performance analysis
• Multi-dimensional data slicing

📈 **OUTPUT FORMATS:**
• JSON data for API integration
• Excel reports with charts and tables
• PDF executive summaries with visualizations"""

    def execute(self, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the sales analysis"""
        analysis_type = arguments.get("analysis_type")
        date_range = arguments.get("date_range", {})
        filters = arguments.get("filters", {})
        options = arguments.get("options", {})

        # Get effective configuration
        config = self.get_config()

        try:
            # Validate date range
            from_date = date_range.get("from_date")
            to_date = date_range.get("to_date")

            if not from_date or not to_date:
                return {
                    "success": False,
                    "error": "Both from_date and to_date are required"
                }

            # Route to specific analysis method
            if analysis_type == "revenue":
                result = self._analyze_revenue(from_date, to_date, filters, options, config)
            elif analysis_type == "customers":
                result = self._analyze_customers(from_date, to_date, filters, options, config)
            elif analysis_type == "products":
                result = self._analyze_products(from_date, to_date, filters, options, config)
            elif analysis_type == "forecast":
                result = self._generate_forecast(from_date, to_date, filters, options, config)
            else:
                return {
                    "success": False,
                    "error": f"Unknown analysis type: {analysis_type}"
                }

            # Format output based on requested format
            output_format = options.get("format", "json")
            formatted_result = self._format_output(result, output_format, options)

            return {
                "success": True,
                "analysis_type": analysis_type,
                "date_range": date_range,
                "filters_applied": filters,
                "result": formatted_result
            }

        except Exception as e:
            frappe.log_error(
                title=_("Sales Analysis Error"),
                message=f"Error in sales analysis: {str(e)}"
            )

            return {
                "success": False,
                "error": str(e)
            }

    def _analyze_revenue(self, from_date: str, to_date: str, filters: Dict,
                        options: Dict, config: Dict) -> Dict[str, Any]:
        """Analyze revenue trends and patterns"""
        # Build the base query
        conditions = self._build_conditions(filters)

        # Execute revenue analysis query
        revenue_data = frappe.db.sql(f"""
            SELECT
                DATE(posting_date) as date,
                SUM(base_grand_total) as revenue,
                COUNT(*) as order_count,
                AVG(base_grand_total) as avg_order_value
            FROM `tabSales Order`
            WHERE posting_date BETWEEN %s AND %s
            AND docstatus = 1
            {conditions}
            GROUP BY DATE(posting_date)
            ORDER BY posting_date
        """, (from_date, to_date), as_dict=True)

        # Calculate summary metrics
        total_revenue = sum(row['revenue'] for row in revenue_data)
        total_orders = sum(row['order_count'] for row in revenue_data)
        avg_daily_revenue = total_revenue / len(revenue_data) if revenue_data else 0

        return {
            "summary": {
                "total_revenue": total_revenue,
                "total_orders": total_orders,
                "avg_daily_revenue": avg_daily_revenue,
                "avg_order_value": total_revenue / total_orders if total_orders else 0
            },
            "daily_data": revenue_data,
            "period": f"{from_date} to {to_date}"
        }

    def _analyze_customers(self, from_date: str, to_date: str, filters: Dict,
                          options: Dict, config: Dict) -> Dict[str, Any]:
        """Analyze customer behavior and segmentation"""
        conditions = self._build_conditions(filters)

        customer_data = frappe.db.sql(f"""
            SELECT
                customer,
                customer_name,
                SUM(base_grand_total) as total_revenue,
                COUNT(*) as order_count,
                AVG(base_grand_total) as avg_order_value,
                MIN(posting_date) as first_order,
                MAX(posting_date) as last_order
            FROM `tabSales Order`
            WHERE posting_date BETWEEN %s AND %s
            AND docstatus = 1
            {conditions}
            GROUP BY customer
            ORDER BY total_revenue DESC
            LIMIT %s
        """, (from_date, to_date, config.get("max_records", 1000)), as_dict=True)

        # Customer segmentation
        if customer_data:
            revenue_values = [c['total_revenue'] for c in customer_data]
            revenue_values.sort(reverse=True)

            # Simple segmentation (top 20%, middle 60%, bottom 20%)
            total_customers = len(customer_data)
            top_20_idx = int(total_customers * 0.2)
            top_80_idx = int(total_customers * 0.8)

            segments = {
                "high_value": customer_data[:top_20_idx],
                "medium_value": customer_data[top_20_idx:top_80_idx],
                "low_value": customer_data[top_80_idx:]
            }
        else:
            segments = {"high_value": [], "medium_value": [], "low_value": []}

        return {
            "total_customers": len(customer_data),
            "segments": {
                "high_value": {
                    "count": len(segments["high_value"]),
                    "customers": segments["high_value"][:10]  # Top 10 for display
                },
                "medium_value": {
                    "count": len(segments["medium_value"]),
                    "avg_revenue": sum(c['total_revenue'] for c in segments["medium_value"]) / len(segments["medium_value"]) if segments["medium_value"] else 0
                },
                "low_value": {
                    "count": len(segments["low_value"]),
                    "avg_revenue": sum(c['total_revenue'] for c in segments["low_value"]) / len(segments["low_value"]) if segments["low_value"] else 0
                }
            },
            "top_customers": customer_data[:10],
            "period": f"{from_date} to {to_date}"
        }

    def _analyze_products(self, from_date: str, to_date: str, filters: Dict,
                         options: Dict, config: Dict) -> Dict[str, Any]:
        """Analyze product performance and profitability"""
        conditions = self._build_conditions(filters)

        product_data = frappe.db.sql(f"""
            SELECT
                soi.item_code,
                soi.item_name,
                soi.item_group,
                SUM(soi.amount) as total_revenue,
                SUM(soi.qty) as total_quantity,
                AVG(soi.rate) as avg_rate,
                COUNT(DISTINCT so.name) as order_count
            FROM `tabSales Order Item` soi
            JOIN `tabSales Order` so ON soi.parent = so.name
            WHERE so.posting_date BETWEEN %s AND %s
            AND so.docstatus = 1
            {conditions.replace('WHERE', 'AND') if conditions else ''}
            GROUP BY soi.item_code
            ORDER BY total_revenue DESC
            LIMIT %s
        """, (from_date, to_date, config.get("max_records", 1000)), as_dict=True)

        # Calculate totals for percentage calculations
        total_revenue = sum(item['total_revenue'] for item in product_data)
        total_quantity = sum(item['total_quantity'] for item in product_data)

        # Add percentage calculations
        for item in product_data:
            item['revenue_percentage'] = (item['total_revenue'] / total_revenue * 100) if total_revenue else 0
            item['quantity_percentage'] = (item['total_quantity'] / total_quantity * 100) if total_quantity else 0

        return {
            "total_products": len(product_data),
            "total_revenue": total_revenue,
            "total_quantity": total_quantity,
            "top_products_by_revenue": product_data[:10],
            "product_summary": product_data,
            "period": f"{from_date} to {to_date}"
        }

    def _generate_forecast(self, from_date: str, to_date: str, filters: Dict,
                          options: Dict, config: Dict) -> Dict[str, Any]:
        """Generate sales forecast based on historical data"""
        # This is a simplified forecast - in production you might use more sophisticated models
        conditions = self._build_conditions(filters)

        # Get historical monthly data for trend analysis
        historical_data = frappe.db.sql(f"""
            SELECT
                YEAR(posting_date) as year,
                MONTH(posting_date) as month,
                SUM(base_grand_total) as revenue,
                COUNT(*) as order_count
            FROM `tabSales Order`
            WHERE posting_date BETWEEN DATE_SUB(%s, INTERVAL 12 MONTH) AND %s
            AND docstatus = 1
            {conditions}
            GROUP BY YEAR(posting_date), MONTH(posting_date)
            ORDER BY year, month
        """, (from_date, to_date), as_dict=True)

        if len(historical_data) >= 3:  # Need at least 3 months for basic trend
            # Simple linear trend calculation
            revenues = [row['revenue'] for row in historical_data]
            months = list(range(len(revenues)))

            # Calculate simple trend (linear regression would be better)
            if len(revenues) >= 2:
                recent_avg = sum(revenues[-3:]) / 3  # Last 3 months average
                older_avg = sum(revenues[-6:-3]) / 3 if len(revenues) >= 6 else revenues[0]  # Previous 3 months
                growth_rate = ((recent_avg - older_avg) / older_avg * 100) if older_avg else 0
            else:
                growth_rate = 0
                recent_avg = revenues[-1] if revenues else 0

            # Project next 3 months
            next_month_forecast = recent_avg * (1 + growth_rate / 100)

            forecast_data = {
                "historical_trend": historical_data,
                "growth_rate_percent": round(growth_rate, 2),
                "next_month_forecast": round(next_month_forecast, 2),
                "confidence_level": "medium" if len(historical_data) >= 6 else "low"
            }
        else:
            forecast_data = {
                "error": "Insufficient historical data for forecasting (minimum 3 months required)",
                "historical_data_points": len(historical_data)
            }

        return forecast_data

    def _build_conditions(self, filters: Dict) -> str:
        """Build SQL WHERE conditions from filters"""
        conditions = []

        if filters.get("customer_group"):
            conditions.append(f"customer_group = '{filters['customer_group']}'")

        if filters.get("territory"):
            conditions.append(f"territory = '{filters['territory']}'")

        if filters.get("sales_person"):
            conditions.append(f"EXISTS (SELECT 1 FROM `tabSales Team` st WHERE st.parent = name AND st.sales_person = '{filters['sales_person']}')")

        return "AND " + " AND ".join(conditions) if conditions else ""

    def _format_output(self, result: Dict, output_format: str, options: Dict) -> Any:
        """Format the analysis result based on requested output format"""
        if output_format == "json":
            return result
        elif output_format == "excel":
            return self._create_excel_report(result, options)
        elif output_format == "pdf":
            return self._create_pdf_report(result, options)
        else:
            return result

    def _create_excel_report(self, result: Dict, options: Dict) -> Dict[str, str]:
        """Create Excel report from analysis result"""
        # In a real implementation, you would use openpyxl or xlsxwriter
        # to create an actual Excel file and return the file path/URL
        return {
            "format": "excel",
            "message": "Excel report generation would be implemented here",
            "data": result
        }

    def _create_pdf_report(self, result: Dict, options: Dict) -> Dict[str, str]:
        """Create PDF report from analysis result"""
        # In a real implementation, you would use reportlab or weasyprint
        # to create an actual PDF file and return the file path/URL
        return {
            "format": "pdf",
            "message": "PDF report generation would be implemented here",
            "data": result
        }


# Export the tool class for discovery
__all__ = ["SalesAnalyzer"]
```

### Step 3: Register Tool in App Hooks

Update your `your_app/hooks.py`:

```python
# your_app/hooks.py

# ... existing hooks ...

# Register tools with Frappe Assistant Core
assistant_tools = [
    "your_app.assistant_tools.sales_analyzer.SalesAnalyzer",
    # Add more tools here as you create them
    # "your_app.assistant_tools.inventory_manager.InventoryManager",
    # "your_app.assistant_tools.report_generator.ReportGenerator",
]

# Optional: App-level tool configuration overrides
assistant_tool_configs = {
    "sales_analyzer": {
        "max_records": 5000,  # Override default of 10000
        "default_period": "quarterly",  # Override default of "monthly"
        "cache_results": True,
        "export_formats": ["json", "excel"]  # Remove PDF if not needed
    }
}
```

### Step 4: Add Site-Level Configuration (Optional)

In your `sites/your_site/site_config.json`, you can override configurations:

```json
{
  "assistant_tools": {
    "sales_analyzer": {
      "max_records": 15000,
      "include_cancelled": true,
      "cache_results": false
    }
  }
}
```

### Step 5: Test Your Tool

Create a test file `your_app/tests/test_sales_analyzer.py`:

```python
import frappe
import unittest
from datetime import datetime, timedelta
from frappe_assistant_core.core.tool_registry import get_tool_registry


class TestSalesAnalyzer(unittest.TestCase):
    """Test the sales analyzer tool"""

    def setUp(self):
        """Set up test environment"""
        self.registry = get_tool_registry()
        self.tool_name = "sales_analyzer"

    def test_tool_discovery(self):
        """Test that the tool is discovered correctly"""
        tools = self.registry.get_all_tools()
        self.assertIn(self.tool_name, tools)

        tool = self.registry.get_tool(self.tool_name)
        self.assertIsNotNone(tool)
        self.assertEqual(tool.source_app, "your_app")
        self.assertEqual(tool.category, "Sales & Analytics")

    def test_tool_execution_revenue_analysis(self):
        """Test revenue analysis execution"""
        tool = self.registry.get_tool(self.tool_name)

        # Test with valid date range
        from_date = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        to_date = datetime.now().strftime("%Y-%m-%d")

        result = tool.execute({
            "analysis_type": "revenue",
            "date_range": {
                "from_date": from_date,
                "to_date": to_date
            }
        })

        self.assertTrue(result.get("success"))
        self.assertIn("result", result)
        self.assertIn("summary", result["result"])

    def test_tool_execution_invalid_date(self):
        """Test tool handles invalid date gracefully"""
        tool = self.registry.get_tool(self.tool_name)

        result = tool.execute({
            "analysis_type": "revenue",
            "date_range": {
                "from_date": "invalid-date",
                "to_date": "2024-01-01"
            }
        })

        self.assertFalse(result.get("success"))
        self.assertIn("error", result)

    def test_configuration_hierarchy(self):
        """Test configuration hierarchy works"""
        tool = self.registry.get_tool(self.tool_name)
        config = tool.get_config()

        # Should include all configuration levels
        self.assertIn("max_records", config)
        self.assertIn("default_period", config)
        self.assertIn("cache_results", config)


if __name__ == "__main__":
    unittest.main()
```

### Step 6: Run Tests

```bash
# Run the specific test
bench run-tests --app your_app --module your_app.tests.test_sales_analyzer

# Or run all tests for your app
bench run-tests --app your_app
```

## Advanced Features

### Configuration Management

Tools support a three-level configuration hierarchy:

1. **Tool Defaults** (in tool code)
2. **App-Level Overrides** (in hooks.py)
3. **Site-Level Overrides** (in site_config.json)

```python
# In your tool's execute method
config = self.get_config()
max_records = config.get("max_records", 1000)  # Gets resolved value
```

### Dependency Management

Declare dependencies for automatic validation:

```python
class MyTool(BaseTool):
    def __init__(self):
        super().__init__()
        self.dependencies = [
            "pandas",           # Required for data processing
            "numpy",            # Required for calculations
            "matplotlib",       # Optional for charts
            "your_custom_lib"   # Your custom modules
        ]
```

### Permission Integration

Control tool access based on Frappe permissions:

```python
class MyTool(BaseTool):
    def __init__(self):
        super().__init__()
        # Require specific DocType permission
        self.requires_permission = "Sales Order"

        # Or check custom permissions in execute method

    def execute(self, arguments):
        # Custom permission check
        if not frappe.has_permission("Customer", "read"):
            return {"success": False, "error": "Insufficient permissions"}

        # Tool logic...
```

## Discovery and Hooks Integration

### How Tool Discovery Works

1. **Frappe App Hooks**: Your app declares tools in `hooks.py`
2. **Plugin Manager**: Scans all installed apps for `assistant_tools` hook
3. **Tool Loading**: Imports and instantiates declared tool classes
4. **Registry**: Makes tools available through unified interface

### Hook Configuration

```python
# In your_app/hooks.py

# Basic tool registration
assistant_tools = [
    "your_app.assistant_tools.sales_analyzer.SalesAnalyzer"
]

# Advanced hook with conditional loading
def get_assistant_tools():
    """Dynamically determine which tools to load"""
    tools = ["your_app.assistant_tools.sales_analyzer.SalesAnalyzer"]

    # Conditionally add tools based on app settings
    if frappe.db.get_single_value("Your App Settings", "enable_advanced_analytics"):
        tools.append("your_app.assistant_tools.advanced_analytics.AdvancedAnalytics")

    return tools

assistant_tools = get_assistant_tools
```

### Hiding Sensitive Fields (`assistant_sensitive_fields`)

Frappe permissions decide which documents a user can reach. Use the `assistant_sensitive_fields` hook when a field should stay out of the Core tools' answers for every role, System Manager included, while people keep working with it in Desk.

```python
# In your_app/hooks.py

assistant_sensitive_fields = {
    # Fields of one DocType
    "Employee": ["bank_ac_no", "passport_number"],
    # Child-table rows are matched by the child DocType, not by the parent
    "Salary Detail": ["amount"],
    # "*" applies to every DocType
    "*": ["tax_id"],
}
```

Declarations from all installed apps are merged. DocType names and fieldnames are matched without regard to case. Each value must be a list (or tuple) of fieldname strings; any other shape makes every tool that reads the hook fail with an error naming `assistant_sensitive_fields`. A DocType the site does not have is ignored, so an app can declare fields of an app that may not be installed. That also means a mistyped fieldname or DocType name is not detected: the field it was meant to hide stays visible. Check each declaration by reading the field through `get_document`.

**The guarantee.** The Core tools listed below do not return the stored value of a declared field, do not let a query filter or sort by it, and do not write it. It is not a guarantee that the information cannot be learned some other way; read the limits before relying on it.

| Tool | Behaviour |
|---|---|
| `get_document`, `fetch` | The value is returned as `***RESTRICTED***`, in child-table rows too. Rows are matched by the child DocType of their table field |
| `list_documents` | The field is left out of `fields` (also behind an alias, a function, a `tabDocType` qualifier, or a child-table or link-field path) and listed under `restricted_fields`. A `filters` or `order_by` that refers to it is refused, and so is the default ordering when the DocType's sort field is declared. A reference whose DocType cannot be told, such as a join alias, is checked against every declaration |
| `search_doctype` | The field is neither searched nor returned |
| `search_link` | Refused when the DocType's title, search or sort fields include the field, when `filters` refer to it, or when the DocType has any declared field and a `standard_queries` hook (a custom query can read anything) |
| `generate_report` | Refused when the report's reference DocType has a declared field. Once any field is declared, every custom (`is_standard` "No") Query Report or Script Report is refused as well, whatever its reference DocType. An allow-listed report runs (see below) |
| `create_document`, `update_document` | Refused, naming the field, when the payload sets it at the top level or in a child-table row. `update_document` also refuses to replace the rows of a child table, or to delete a row, when the rows affected hold a value in a declared field; edit such rows by `name`. A row passed by `name` cannot carry `parent`, `parentfield`, `parenttype` or `doctype` when its child DocType has a declared field, because those would move the row. Nothing is saved. With or without a declaration, both tools refuse a key, at the top level or in a child-table row, that is not a field and names an attribute of the document object instead: `flags`, `meta`, `__dict__`, a method name, or anything else starting with an underscore (except `_delete`, `__newname` and Frappe's optional columns `_user_tags`, `_assign`, `_liked_by` and `_seen`). A top-level `doctype` key is refused when it names another DocType than the tool's `doctype` argument, and ignored when it names the same one |
| `delete_document` | Refused for a child-table row that holds a value in a declared field, with `force` too. A row whose declared fields are empty is deleted as before |
| `update_document`, `create_document`, `submit_document`, `run_workflow`, `delete_document` | When the call fails on a document that holds a value in a declared field (in a child-table row too, or set by a default on create), the error names only the exception class and says the details are withheld. The same text goes to the Error Log. A `create_document` that misses required fields still lists them under `missing_fields`, without the declared ones. On a document whose declared fields are all empty, the error is Frappe's own |
| `report_requirements` | Does not run a report that `generate_report` refuses; it returns the columns stored on the Report instead |
| `Version`, `Deleted Document` | Read through the tools above, the old and new values of a declared field are masked inside `data`; other changes stay readable. `data` can be selected but not filtered, sorted or used in an expression. In `list_documents`, a field that renames `ref_doctype` or `deleted_doctype`, or puts another column under that name, is left out; without the plain column, `data` is masked by every declaration |

`restricted_fields` in a `list_documents` answer names the requested fields that were left out, as `DocType.fieldname`:

- A field declared under `"*"` is reported under the DocType it was requested from.
- A reference whose DocType could not be told is reported by fieldname alone.
- `fields: ["*"]` on the listed DocType is not reported: its hidden fields come back under their own names as `***RESTRICTED***`.
- A child-table query with a wildcard, such as `{"items": ["*"]}`, is not reported either: its rows come back with their hidden fields as `***RESTRICTED***`.
- A `` `tabDocType`.* `` over another DocType that has declared fields is dropped whole and reported as `DocType.*`, because its columns could not be matched by name afterwards. Request the visible columns by name instead.

#### Reports (`assistant_sensitive_reports_allowed`)

A report builds its own columns, so it can return a declared field under any name. `generate_report` therefore refuses every report whose reference DocType has a declared field. With a `"*"` declaration that is every report.

A custom Query Report or Script Report is written on the site and reads any table, whatever its reference DocType says. Once any app declares a field, all of them are refused. Without a declaration nothing changes.

Allow a report by name once you have checked what it returns:

```python
# In your_app/hooks.py

assistant_sensitive_reports_allowed = ["Employee Birthday", "Monthly Attendance Sheet"]
```

In an allow-listed report, a column whose fieldname matches a field declared for the reference DocType (or for `"*"`) is still returned as `***RESTRICTED***`. A renamed or computed column is not recognised, which is why the list is yours to keep.

#### Limits

- **Derived and copied values.** Only the declared field is hidden. A value copied into another field, such as a document name, a `full_name`, a `fetch_from` field or a parent field filled from a child row, stays visible unless that field is declared too.
- **Standard reports on other DocTypes.** A report that ships with an app is checked by its reference DocType only. On a DocType without declared fields it runs as before, even if its query joins a DocType that has them.
- **People who can write code or fields on the site.** Anyone who can write a Server Script, a Report or a Custom Field can read any field, for example through a script, or a field that fetches the hidden value under another name. The hook does not protect against them; keep those permissions narrow.
- **Mandatory declared fields.** A declared field that is also mandatory and has no default makes `create_document` impossible for that DocType: the tool cannot set the field, and Frappe refuses to save without it.
- **Deleting a document.** Deleting a whole parent document, hidden values and child rows included, is governed by the normal delete permission. Only the deletion of a single child-table row is refused.
- **Other DocTypes that hold copies.** `Version` and `Deleted Document` are masked. Other records can carry a value in free text and are not: `Email Queue`, `Notification Log` (its email content can quote a value), `Assistant Audit Log` (it stores tool arguments and results as returned), `Communication`, `Error Log` (a traceback can quote a value), `Comment`, `Activity Log`, files such as Prepared Report results and other attachments, and any DocType of your own that stores a snapshot. Keep these out of the assistant's reach with role permissions.
- **Error messages.** A failed write on a document that holds a hidden value returns a fixed error: the exception class and a note that the details are withheld. It is the same whatever the payload holds and whatever the document stores, because masking only the hidden value inside the error would let a caller pad the payload with guesses and see which one comes back masked. The cost is that the generic write tools do not explain a failed save on such documents: the caller learns that a validation failed, not which field or why. Read the reason in the Desk form. An empty or zero declared field does not count as a hidden value.
- **Errors about a linked document.** Only the document being written is checked. When it holds no hidden value, an error raised while saving it is returned as raised, and can quote a hidden value of a linked document B, for example when A's validation reads B.
- **Inference.** A tool can still reveal something about a hidden value without returning it. A workflow transition whose condition reads a hidden field tells the caller whether the condition held, a validation that depends on it succeeds or fails, and `update_document` refusing to replace child rows tells that a row holds a hidden value. The withheld error leaves three things readable. The exception class names which validation failed. A caller can add a value to the payload that is certain to fail a later validation, and so learn from the class whether the earlier ones passed; the document is not saved, so probing this way costs nothing. And whether the error is Frappe's own or withheld tells whether any declared field of the document or of its rows is non-empty.
- **Data Science and Visualization plugins.** Every tool of the Data Science plugin (`run_python_code`, `run_database_query`, `analyze_business_data`, `extract_file_content`) and of the Visualization plugin (`create_dashboard`, `create_dashboard_chart`, `list_user_dashboards`) reads data its own way and does not apply the hook. Both plugins must be disabled on a site that relies on it.
- **Tools of other apps.** Tools registered through `assistant_tools` must apply the hook themselves: `filter_sensitive_fields` from `frappe_assistant_core.core.security_config` for a document (it returns a copy for every role and leaves the dictionary it was given unchanged), the helpers in `frappe_assistant_core.core.sensitive_fields` for write payloads and the error of a failed write (`get_withheld_error`), and `SensitiveFieldReferences` from `frappe_assistant_core.core.sensitive_field_references` for the `fields`, `filters` and `order_by` of a list query.

```python
from frappe_assistant_core.core.sensitive_field_references import SensitiveFieldReferences

references = SensitiveFieldReferences(doctype)
if references.has_sensitive_fields():
    refused = references.get_filter_references(filters) + references.get_order_by_references(order_by)
    if refused:
        return {"success": False, "error": f"Cannot filter or sort by: {', '.join(refused)}"}
    fields, restricted_fields = references.remove_sensitive_fields(fields)
```

## Best Practices

### 1. Tool Design

- **Single Responsibility**: Each tool should have one clear purpose
- **Descriptive Names**: Use clear, action-oriented tool names
- **Rich Descriptions**: Provide detailed descriptions with examples
- **Input Validation**: Always validate inputs using JSON schema

### 2. Error Handling

```python
def execute(self, arguments):
    try:
        # Tool logic
        return {"success": True, "result": result}
    except PermissionError as e:
        return {"success": False, "error": "Permission denied", "type": "permission"}
    except ValidationError as e:
        return {"success": False, "error": str(e), "type": "validation"}
    except Exception as e:
        frappe.log_error(title="Tool Error", message=str(e))
        return {"success": False, "error": "Internal error", "type": "system"}
```

### 3. Performance

- **Database Queries**: Use efficient queries with proper indexing
- **Caching**: Cache expensive operations when possible
- **Pagination**: Limit result sets for large datasets
- **Async Operations**: Consider background jobs for long-running tasks

### 4. Security

- **Permission Checks**: Always validate user permissions
- **Input Sanitization**: Sanitize all user inputs
- **SQL Injection**: Use parameterized queries
- **Sensitive Data**: Never log sensitive information

### 5. Testing

- **Unit Tests**: Test individual tool functions
- **Integration Tests**: Test tool discovery and execution
- **Permission Tests**: Verify permission checks work
- **Error Tests**: Test error handling scenarios

## Deployment Checklist

### Pre-Deployment

- [ ] All tools have comprehensive tests
- [ ] Documentation is complete and accurate
- [ ] Permission requirements are clearly defined
- [ ] Configuration options are documented
- [ ] Dependencies are declared and available

### Deployment

```bash
# Install/update your app
bench get-app your_app
bench install-app your_app

# Or if already installed
bench update --pull

# Restart to reload hooks
bench restart

# Verify tool discovery
bench console
>>> from frappe_assistant_core.core.tool_registry import get_tool_registry
>>> registry = get_tool_registry()
>>> tools = registry.get_all_tools()
>>> print([t for t in tools.keys() if 'your_tool_name' in t])
```

### Post-Deployment

- [ ] Verify tools appear in Assistant Core Settings
- [ ] Test tool execution through API
- [ ] Check logs for any errors
- [ ] Verify permissions work correctly
- [ ] Monitor tool performance

## Troubleshooting

### Common Issues

1. **Tool Not Discovered**

   - Check hooks.py syntax
   - Verify import paths are correct
   - Ensure `__init__.py` files exist
   - Check for Python syntax errors in tool files

2. **Permission Errors**

   - Verify user has required DocType permissions
   - Check `requires_permission` setting
   - Test with System Manager role

3. **Import Errors**

   - Check all dependencies are installed
   - Verify import paths in tool files
   - Check for circular imports

4. **Configuration Not Working**
   - Verify JSON syntax in site_config.json
   - Check configuration key names match exactly
   - Test configuration hierarchy

### Debug Mode

Enable detailed logging:

```python
# In your tool
import logging
logger = logging.getLogger("your_app.assistant_tools")
logger.setLevel(logging.DEBUG)

def execute(self, arguments):
    logger.debug(f"Executing {self.name} with arguments: {arguments}")
    # Tool logic...
```

## Support and Resources

- **Core Documentation**: See ARCHITECTURE.md for system overview
- **Tool Templates**: See TOOL_DEVELOPMENT_TEMPLATES.md for more examples
- **Plugin Development**: See PLUGIN_DEVELOPMENT.md for internal plugins
- **Frappe Framework**: [Frappe Documentation](https://frappeframework.com/docs)

This guide provides everything you need to create powerful, production-ready tools in your Frappe apps that integrate seamlessly with Frappe Assistant Core.
