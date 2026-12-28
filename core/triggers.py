"""Database-level protection for records that must never change (FR-037, FR-053, FR-096).

`code` is filled in immediately after insert, so tables that have one allow exactly that update.
"""

APPEND_ONLY = {
    "core_auditentry": None,
    "stock_stockmovement": None,
    "stock_restrictiondecision": None,
    "orders_dispatchallocation": None,
    "recalls_recalldecision": None,
    "orders_dispatch": "code",
}


def statements(table, code_column=None):
    message = f"{table} is append-only history"
    allowed = f"OLD.{code_column} IS NULL" if code_column else "FALSE"
    return [
        f"DROP TRIGGER IF EXISTS {table}_no_update",
        f"DROP TRIGGER IF EXISTS {table}_no_delete",
        f"CREATE TRIGGER {table}_no_update BEFORE UPDATE ON {table} FOR EACH ROW "
        f"BEGIN IF NOT ({allowed}) THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{message}'; END IF; END",
        f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} FOR EACH ROW "
        f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = '{message}'",
    ]


def install(connection):
    with connection.cursor() as cursor:
        for table, code_column in APPEND_ONLY.items():
            for sql in statements(table, code_column):
                cursor.execute(sql)


def remove(connection):
    with connection.cursor() as cursor:
        for table in APPEND_ONLY:
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_no_update")
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_no_delete")
