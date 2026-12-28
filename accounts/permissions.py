"""Who may do what. One role per user, optional extra grants, optional location limits."""

from django.core.exceptions import PermissionDenied
from django.db import models


class Role(models.TextChoices):
    WAREHOUSE = "warehouse", "Warehouse staff"
    DISPATCH = "dispatch", "Order and dispatch staff"
    RECALL = "recall", "Recall officer"
    MANAGER = "manager", "Operations manager"
    ADMIN = "admin", "System administrator"
    EXECUTIVE = "executive", "Executive"
    AUDITOR = "auditor", "Auditor"


PERMISSIONS = {
    "records.view": "view products, suppliers and locations",
    "records.edit": "create or change products, suppliers, locations and customers",
    "customers.contact": "view customer contact and delivery details",
    "customers.edit": "create or change customers",
    "stock.view": "view stock",
    "stock.receive": "record receipts",
    "stock.transfer": "send and receive transfers",
    "stock.adjust": "request stock adjustments",
    "stock.approve": "approve stock adjustments",
    "stock.withhold": "quarantine or mark stock damaged",
    "stock.release": "release, dispose of or return withheld stock",
    "stock.move_held": "authorise moving stock that is on hold",
    "stock.resolve": "resolve transfer discrepancies",
    "orders.view": "view orders",
    "orders.edit": "create, confirm, change or cancel orders",
    "orders.dispatch": "record dispatches",
    "orders.return": "record customer returns",
    "recalls.flag": "flag a suspected batch issue",
    "recalls.view": "view recall cases",
    "recalls.decide": "confirm a recall or release a flagged batch",
    "recalls.reverse": "reverse a confirmed recall",
    "trace.view": "trace batches and add investigation notes",
    "reports.view": "view and export reports",
    "reports.recall": "generate and confirm recall reports",
    "archive.view": "view archived reports and notes",
    "archive.delete": "delete (archive) reports and notes",
    "audit.view": "view the system history",
    "users.manage": "manage user accounts",
    "users.grant": "grant record editing to other users",
}

# Decisions the requirements keep for the operations manager (FR-029, FR-030, FR-035, FR-071, FR-092, NFR-S6).
MANAGER_ONLY = {"stock.approve", "stock.release", "stock.move_held", "stock.resolve", "recalls.decide", "recalls.reverse"}

_view = {"records.view", "stock.view", "orders.view", "recalls.view"}
ROLE_PERMISSIONS = {
    Role.WAREHOUSE: _view | {
        "stock.receive", "stock.transfer", "stock.adjust", "stock.withhold", "orders.return", "recalls.flag"},
    Role.DISPATCH: _view | {
        "customers.contact", "customers.edit", "orders.edit", "orders.dispatch", "orders.return", "recalls.flag"},
    Role.RECALL: _view | {
        "customers.contact", "recalls.flag", "trace.view", "reports.view", "reports.recall", "archive.delete"},
    Role.MANAGER: set(PERMISSIONS) - {"users.manage", "archive.view"},
    # Full access to the application, except the manager's own decisions.
    Role.ADMIN: set(PERMISSIONS) - MANAGER_ONLY,
    Role.EXECUTIVE: _view | {"reports.view"},
    Role.AUDITOR: _view | {"reports.view", "archive.view", "audit.view"},
}

# What can be granted on top of a role. The manager's decisions and managing users always follow the role.
GRANTABLE = [
    "records.edit", "customers.contact", "customers.edit", "stock.receive", "stock.transfer", "stock.adjust",
    "orders.edit", "orders.dispatch", "orders.return", "trace.view", "reports.view", "reports.recall",
]


def demand(user, permission, *locations):
    """Refuse unless the user has the permission, and works at each given location."""
    if not user.can(permission):
        raise PermissionDenied(f"Your role ({user.get_role_display()}) isn't allowed to {PERMISSIONS[permission]}.")
    for location in locations:
        if location is not None and not user.works_at(location):
            raise PermissionDenied(f"You aren't assigned to {location}, so you can't do this there.")
