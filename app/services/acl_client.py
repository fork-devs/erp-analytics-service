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
        self._iot_processor_url = os.getenv("IOT_PROCESSOR_URL", "http://erp-iot-processor:8000")

    def fetch_customer_dashboard(self, auth_header: Optional[str], customer_id: UUID) -> Dict[str, Any]:
        headers = {"Authorization": auth_header} if auth_header else {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            f_wo = executor.submit(_fetch_json, f"{self._work_order_url}/api/v1/work-orders/me", headers)
            f_quotes = executor.submit(_fetch_json, f"{self._billing_url}/api/v1/quotes/me", headers)
            f_appts = executor.submit(_fetch_json, f"{self._fleet_url}/api/v1/appointments/me", headers)
            f_vehicles = executor.submit(_fetch_json, f"{self._fleet_url}/api/v1/vehicles/me", headers)
            work_orders = f_wo.result() or []
            quotes = f_quotes.result() or []
            appointments = f_appts.result() or []
            vehicles = f_vehicles.result() or []

        vehicle_list = [v for v in vehicles if isinstance(v, dict)] if isinstance(vehicles, list) else []

        def _fetch_vehicle_dtcs(vehicle: Dict[str, Any]) -> List[Dict[str, Any]]:
            vid = vehicle.get("id") or vehicle.get("vehicleId")
            if not vid:
                return []
            alerts = _fetch_json(f"{self._iot_processor_url}/api/v1/vehicles/{vid}/dtc-alerts", headers=headers)
            return [a for a in alerts if isinstance(a, dict)] if isinstance(alerts, list) else []

        alerts_by_index: List[List[Dict[str, Any]]] = []
        if vehicle_list:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as executor:
                alerts_by_index = list(executor.map(_fetch_vehicle_dtcs, vehicle_list))

        enriched_vehicles: List[Dict[str, Any]] = []
        all_dtc_alerts: List[Dict[str, Any]] = []
        for vehicle, v_alerts in zip(vehicle_list, alerts_by_index):
            v_copy = dict(vehicle)
            v_copy["dtcAlerts"] = v_alerts
            enriched_vehicles.append(v_copy)
            for alert in v_alerts:
                a_copy = dict(alert)
                a_copy.setdefault("plate", vehicle.get("plate"))
                a_copy.setdefault("brand", vehicle.get("brand"))
                a_copy.setdefault("model", vehicle.get("model"))
                all_dtc_alerts.append(a_copy)

        pending_quotes = [q for q in quotes if str(q.get("status", "")).upper() == "DRAFT"]
        return {
            "vehiclesCount": len(enriched_vehicles),
            "vehicles": enriched_vehicles,
            "dtcAlerts": all_dtc_alerts,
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
