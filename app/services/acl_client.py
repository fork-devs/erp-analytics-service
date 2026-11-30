import concurrent.futures
import json
import os
import urllib.request
from typing import Any, Dict, List, Optional
from uuid import UUID


def _fetch_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 5.0) -> Any:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


class AnalyticsAclClient:
    """Anti-Corruption Layer for fetching live user-scoped dashboard items across microservices."""

    def __init__(self) -> None:
        self._work_order_url = os.getenv("WORK_ORDER_SERVICE_URL", "http://erp-work-order-service:8086")
        self._fleet_url = os.getenv("FLEET_SERVICE_URL", "http://erp-fleet-service:8083")
        self._billing_url = os.getenv("BILLING_SERVICE_URL", "http://erp-billing-service:8087")
        self._tenant_url = os.getenv("TENANT_SERVICE_URL", "http://erp-tenant-service:8082")

    def fetch_customer_dashboard(self, auth_header: Optional[str], customer_id: UUID) -> Dict[str, Any]:
        headers = {"Authorization": auth_header} if auth_header else {}
        work_orders = _fetch_json(f"{self._work_order_url}/api/v1/work-orders/me", headers=headers) or []
        quotes = _fetch_json(f"{self._billing_url}/api/v1/quotes/me", headers=headers) or []
        appointments = _fetch_json(
            f"{self._fleet_url}/api/v1/appointments?customerId={customer_id}", headers=headers
        ) or []
        vehicles = _fetch_json(
            f"{self._fleet_url}/api/v1/vehicles?customerId={customer_id}", headers=headers
        ) or []
        pending_quotes = [q for q in quotes if str(q.get("status", "")).upper() == "DRAFT"]
        return {
            "vehiclesCount": len(vehicles) if isinstance(vehicles, list) else 0,
            "appointments": appointments if isinstance(appointments, list) else [],
            "workOrders": work_orders if isinstance(work_orders, list) else [],
            "pendingQuotes": pending_quotes,
        }

    def fetch_employee_dashboard(self, auth_header: Optional[str], tenant_id: UUID, employee_id: UUID) -> Dict[str, Any]:
        headers = {"Authorization": auth_header} if auth_header else {}
        work_orders = _fetch_json(f"{self._work_order_url}/api/v1/work-orders", headers=headers) or []
        branches = _fetch_json(
            f"{self._tenant_url}/api/v1/branches?workshopId={tenant_id}", headers=headers
        ) or []
        emp_id_str = str(employee_id)
        active_orders = [
            w for w in work_orders
            if isinstance(w, dict) and str(w.get("status", "")).upper() not in {"CANCELLED", "CANCELED", "REJECTED"}
        ] if isinstance(work_orders, list) else []

        def _fetch_tasks(order: Dict[str, Any]) -> List[Dict[str, Any]]:
            order_id = order.get("orderId")
            if not order_id:
                return []
            tasks = _fetch_json(f"{self._work_order_url}/api/v1/work-orders/{order_id}/tasks", headers=headers)
            return tasks if isinstance(tasks, list) else []

        tasks_by_index: List[List[Dict[str, Any]]] = []
        if active_orders:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
                tasks_by_index = list(executor.map(_fetch_tasks, active_orders))

        assigned_orders: List[Dict[str, Any]] = []
        assigned_tasks: List[Dict[str, Any]] = []
        pending_count = 0
        doing_count = 0
        completed_count = 0

        for order, tasks in zip(active_orders, tasks_by_index):
            emp_tasks = [
                t for t in tasks
                if isinstance(t, dict) and str(t.get("assignedMechanicId", "")) == emp_id_str
            ]
            is_header_mechanic = str(order.get("mechanicId", "")) == emp_id_str
            if is_header_mechanic or emp_tasks:
                enriched_order = dict(order)
                enriched_order["assignedTasks"] = emp_tasks
                assigned_orders.append(enriched_order)
                for t in emp_tasks:
                    st = str(t.get("status", "")).upper()
                    if st == "PENDING":
                        pending_count += 1
                    elif st == "DOING":
                        doing_count += 1
                    elif st == "COMPLETED":
                        completed_count += 1
                    task_summary = dict(t)
                    task_summary["workOrderNumber"] = order.get("number")
                    task_summary["workOrderTitle"] = order.get("title")
                    assigned_tasks.append(task_summary)

        branch_ids = [
            b.get("id") for b in branches if isinstance(b, dict) and b.get("id")
        ] if isinstance(branches, list) else []
        return {
            "branchIds": branch_ids,
            "assignedWorkOrders": assigned_orders,
            "assignedTasks": assigned_tasks,
            "pendingTasksCount": pending_count,
            "doingTasksCount": doing_count,
            "completedTasksCount": completed_count,
        }
