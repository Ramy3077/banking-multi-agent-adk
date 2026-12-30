"""Customer-scoped data access for the guarded tools, on either backend.

Every read takes the customer ID of the signed-in customer and filters on it in the SQL. Both BigQuery and SQLite
accept @name parameters, so there is one copy of each query. Writes reuse the by-ID functions of the active backend.
"""

import os

from .. import backend

MAX_ROWS = 50  # shown; one more is fetched so that a cut-off list can be reported


def _tables() -> dict:
    names = ("customers", "accounts", "transactions", "complaints")
    if backend.USE_SQLITE:
        return {n: n for n in names}
    from .. import tools

    prefix = f"{tools.GOOGLE_CLOUD_PROJECT_ID}.{tools.BQ_DATASET}"
    configured = (
        tools.BQ_CUSTOMER_TABLE,
        tools.BQ_ACCOUNTS_TABLE,
        tools.BQ_TRANSACTIONS_TABLE,
        os.environ.get("BQ_COMPLAINTS_TABLE", "complaints"),
    )
    return {n: f"`{prefix}.{t}`" for n, t in zip(names, configured)}


def _select(sql: str, dates: tuple = (), **params) -> list[dict]:
    """Run one parameterised SELECT. Only table names, which come from configuration, are formatted in."""
    sql = sql.format(**_tables()) + f" LIMIT {MAX_ROWS + 1}"
    if backend.USE_SQLITE:
        from ..demo_backend import tools as demo

        with demo._db(read_only=True) as conn:
            return [dict(r) for r in conn.execute(sql, params)]
    from .. import tools

    bigquery = tools.bigquery
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter(k, "DATE" if k in dates else "STRING", v) for k, v in params.items()
        ]
    )
    client = bigquery.Client(project=tools.GOOGLE_CLOUD_PROJECT_ID)
    return [dict(r) for r in client.query(sql, job_config=job_config).result()]


def customer(customer_id: str) -> dict | None:
    rows = _select(
        "SELECT customer_id, name, email, phone, address FROM {customers} WHERE customer_id = @cid", cid=customer_id
    )
    return rows[0] if len(rows) == 1 else None


def accounts(customer_id: str) -> list[dict]:
    return _select(
        "SELECT account_id, account_type, balance, currency FROM {accounts} WHERE customer_id = @cid"
        " ORDER BY account_id",
        cid=customer_id,
    )


def transactions(customer_id: str, start_date: str, end_date: str) -> list[dict]:
    return _select(
        "SELECT t.transaction_id, t.account_id, t.transaction_date, t.merchant, t.category, t.amount"
        " FROM {transactions} t JOIN {accounts} a ON a.account_id = t.account_id"
        " WHERE a.customer_id = @cid AND t.transaction_date BETWEEN @start_date AND @end_date"
        " ORDER BY t.transaction_date DESC, t.transaction_id DESC",
        dates=("start_date", "end_date"),
        cid=customer_id,
        start_date=start_date,
        end_date=end_date,
    )


def transaction(customer_id: str, transaction_id: str) -> dict | None:
    rows = _select(
        "SELECT t.transaction_id, t.transaction_date, t.merchant, t.amount"
        " FROM {transactions} t JOIN {accounts} a ON a.account_id = t.account_id"
        " WHERE a.customer_id = @cid AND t.transaction_id = @tid",
        cid=customer_id,
        tid=transaction_id,
    )
    return rows[0] if rows else None


def complaints(customer_id: str) -> list[dict]:
    return _select(
        "SELECT complaint_id, transaction_id, complaint_date, category, description, status, resolution_notes"
        " FROM {complaints} WHERE customer_id = @cid ORDER BY complaint_date DESC, complaint_id",
        cid=customer_id,
    )


def complaint(customer_id: str, complaint_id: str) -> dict | None:
    rows = _select(
        "SELECT complaint_id, category, description, status, resolution_notes FROM {complaints}"
        " WHERE customer_id = @cid AND complaint_id = @complaint_id",
        cid=customer_id,
        complaint_id=complaint_id,
    )
    return rows[0] if rows else None


def set_phone(customer_id: str, phone: str) -> str:
    if backend.USE_SQLITE:
        from ..demo_backend import tools as impl
    else:
        from .. import tools as impl
    return impl.bq_update_customer_phone_number(customer_id, phone)


def _complaint_tools():
    if backend.USE_SQLITE:
        from ..demo_backend import tools as impl
    else:
        from ..complaints_agent import tools as impl
    return impl


def create_complaint(customer_id: str, category: str, description: str, transaction_id: str | None) -> str:
    return _complaint_tools().create_complaint(customer_id, category, description, transaction_id)


def update_complaint(complaint_id: str, status: str | None, resolution_notes: str | None) -> str:
    return _complaint_tools().update_complaint(complaint_id, status, resolution_notes)
