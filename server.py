import os
import sqlite3
import time
import json
from urllib.request import urlopen
from contextlib import asynccontextmanager, contextmanager
from decimal import Decimal
from pathlib import Path
from typing import Generator

from fastapi import FastAPI, HTTPException, status
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


PROJECT_DIR = Path(__file__).resolve().parent
SITE_DIR = PROJECT_DIR / "site"


class NewAccount(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(max_digits=14, decimal_places=2, allow_inf_nan=False)
    currency: str = Field(default="UAH", pattern=r"^(UAH|USD|EUR)$")
    account_type: str = Field(default="Карта", max_length=30)
    icon: str = Field(default="💳", max_length=10)
    color: str = Field(default="from-slate-800 to-black", max_length=80)
    card_number: str = Field(default="", max_length=19)
    account_label: str = Field(default="", max_length=80)


class UpdateAccount(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(max_digits=14, decimal_places=2, allow_inf_nan=False)
    currency: str = Field(pattern=r"^(UAH|USD|EUR)$")
    account_type: str = Field(default="Карта", max_length=30)
    icon: str = Field(default="💳", max_length=10)
    color: str = Field(default="from-slate-800 to-black", max_length=80)
    card_number: str = Field(default="", max_length=19)
    account_label: str = Field(default="", max_length=80)


class NewTransaction(BaseModel):
    kind: str = Field(pattern=r"^(income|expense|transfer)$")
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
    currency: str = Field(default="UAH", pattern=r"^(UAH|USD|EUR)$")
    category: str = Field(min_length=1, max_length=80)
    account_id: int | None = None
    to_account_id: int | None = None
    converted_amount: Decimal | None = Field(default=None, max_digits=14, decimal_places=2)
    note: str = Field(default="", max_length=200)
    happened_at: str = Field(min_length=10, max_length=20)


class ExchangeRatesInput(BaseModel):
    usd: Decimal = Field(gt=0, max_digits=10, decimal_places=4)
    eur: Decimal = Field(gt=0, max_digits=10, decimal_places=4)


class BackupAccount(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=80)
    amount: Decimal = Field(max_digits=14, decimal_places=2, allow_inf_nan=False)
    currency: str = Field(pattern=r"^(UAH|USD|EUR)$")
    account_type: str = Field(default="Карта", max_length=30)
    icon: str = Field(default="💳", max_length=10)
    color: str = Field(default="from-slate-800 to-black", max_length=80)
    card_number: str = Field(default="", max_length=19)
    account_label: str = Field(default="", max_length=80)


class BackupTransaction(NewTransaction):
    pass


class BackupInput(BaseModel):
    accounts: list[BackupAccount] = Field(default_factory=list)
    transactions: list[BackupTransaction] = Field(default_factory=list)


class NewBudget(BaseModel):
    category: str = Field(min_length=1, max_length=80)
    limit_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="UAH", pattern=r"^(UAH|USD|EUR)$")


class NewGoal(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    target_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    saved_amount: Decimal = Field(default=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="UAH", pattern=r"^(UAH|USD|EUR)$")
    due_date: str | None = None


class NewRecurring(BaseModel):
    kind: str = Field(pattern=r"^(income|expense)$")
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="UAH", pattern=r"^(UAH|USD|EUR)$")
    category: str = Field(min_length=1, max_length=80)
    account_id: int | None = None
    next_date: str = Field(min_length=10, max_length=10)
    interval_days: int = Field(default=30, ge=1, le=365)


def create_app(database_path: Path | None = None) -> FastAPI:
    db_path = Path(
        database_path
        or os.environ.get("DATABASE_PATH", PROJECT_DIR / "data" / "mefinance.sqlite3")
    )

    @contextmanager
    def connect_database() -> Generator[sqlite3.Connection, None, None]:
        connection = sqlite3.connect(db_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize_database() -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with connect_database() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash BLOB PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'UAH',
                    account_type TEXT NOT NULL DEFAULT 'Карта',
                    icon TEXT NOT NULL DEFAULT '💳',
                    color TEXT NOT NULL DEFAULT 'from-slate-800 to-black',
                    card_number TEXT NOT NULL DEFAULT '',
                    account_label TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
                    to_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
                    kind TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    category TEXT NOT NULL,
                    converted_amount TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    happened_at TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS budgets (
                    id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    limit_amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS goals (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    target_amount TEXT NOT NULL,
                    saved_amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    due_date TEXT,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS recurring (
                    id INTEGER PRIMARY KEY,
                    kind TEXT NOT NULL,
                    amount TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    category TEXT NOT NULL,
                    account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
                    next_date TEXT NOT NULL,
                    interval_days INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON sessions(expires_at);
                CREATE INDEX IF NOT EXISTS accounts_user_idx ON accounts(user_id, id);
                CREATE INDEX IF NOT EXISTS transactions_user_date_idx ON transactions(user_id, happened_at);
                """
            )
            account_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(accounts)").fetchall()
            }
            if "currency" not in account_columns:
                connection.execute(
                    "ALTER TABLE accounts ADD COLUMN currency TEXT NOT NULL DEFAULT 'UAH'"
                )
            for column, definition in (
                ("account_type", "TEXT NOT NULL DEFAULT 'Карта'"),
                ("icon", "TEXT NOT NULL DEFAULT '💳'"),
                ("color", "TEXT NOT NULL DEFAULT 'from-slate-800 to-black'"),
                ("card_number", "TEXT NOT NULL DEFAULT ''"),
                ("account_label", "TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in account_columns:
                    connection.execute(f"ALTER TABLE accounts ADD COLUMN {column} {definition}")

            transaction_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(transactions)").fetchall()
            }
            for column, definition in (
                ("to_account_id", "INTEGER REFERENCES accounts(id) ON DELETE SET NULL"),
                ("converted_amount", "TEXT"),
                ("note", "TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in transaction_columns:
                    connection.execute(
                        f"ALTER TABLE transactions ADD COLUMN {column} {definition}"
                    )
            user_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "pin_salt" not in user_columns:
                connection.execute("ALTER TABLE users ADD COLUMN pin_salt BLOB")
            if "pin_hash" not in user_columns:
                connection.execute("ALTER TABLE users ADD COLUMN pin_hash BLOB")
            connection.execute(
                """
                INSERT OR IGNORE INTO users
                    (id, email, password_salt, password_hash, created_at)
                VALUES (0, 'shared@mefinance.local', ?, ?, ?)
                """,
                (b"", b"", int(time.time())),
            )
            connection.execute("UPDATE accounts SET user_id = 0")
            connection.execute("UPDATE transactions SET user_id = 0")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        initialize_database()
        yield

    app = FastAPI(title="MeFinance", lifespan=lifespan)

    @app.get("/healthz")
    def health_check() -> dict[str, str]:
        return {"status": "ok"}

    exchange_rate_cache: dict[str, object] = {}

    def get_exchange_rates() -> dict[str, str]:
        now = time.time()
        cached_until = exchange_rate_cache.get("until", 0)
        if now < float(cached_until):
            return dict(exchange_rate_cache["rates"])  # type: ignore[arg-type]

        rates = {"UAH": "1", "USD": "41.50", "EUR": "48.30"}
        with connect_database() as connection:
            manual_usd = connection.execute(
                "SELECT value FROM settings WHERE key = 'manual_usd'"
            ).fetchone()
            manual_eur = connection.execute(
                "SELECT value FROM settings WHERE key = 'manual_eur'"
            ).fetchone()
        if manual_usd is not None and manual_eur is not None:
            rates["USD"] = str(manual_usd["value"])
            rates["EUR"] = str(manual_eur["value"])
            exchange_rate_cache["rates"] = rates
            exchange_rate_cache["until"] = now + 6 * 60 * 60
            return rates

        date = time.strftime("%Y%m%d", time.gmtime())
        try:
            for code in ("USD", "EUR"):
                with urlopen(
                    f"https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange"
                    f"?valcode={code}&date={date}&json",
                    timeout=8,
                ) as response:
                    records = json.loads(response.read().decode("utf-8"))
                if records:
                    rates[code] = str(records[0]["rate"])
        except Exception:
            pass

        exchange_rate_cache["rates"] = rates
        exchange_rate_cache["until"] = now + 6 * 60 * 60
        return rates

    @app.get("/api/exchange-rates")
    def exchange_rates() -> dict[str, object]:
        rates = get_exchange_rates()
        return {
            "base": "UAH",
            "rates": rates,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    @app.post("/api/rates")
    def save_exchange_rates(rates: ExchangeRatesInput) -> dict[str, object]:
        with connect_database() as connection:
            connection.execute(
                "INSERT INTO settings (key, value) VALUES ('manual_usd', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (format(rates.usd, "f"),),
            )
            connection.execute(
                "INSERT INTO settings (key, value) VALUES ('manual_eur', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (format(rates.eur, "f"),),
            )
        exchange_rate_cache.clear()
        return {
            "base": "UAH",
            "rates": get_exchange_rates(),
            "source": "manual",
        }

    @app.get("/api/budgets")
    def get_budgets() -> list[dict[str, object]]:
        with connect_database() as connection:
            rows = connection.execute(
                "SELECT id, category, limit_amount, currency FROM budgets ORDER BY id"
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "category": str(row["category"]),
                "limit_amount": str(row["limit_amount"]),
                "currency": str(row["currency"]),
            }
            for row in rows
        ]

    @app.post("/api/budgets", status_code=status.HTTP_201_CREATED)
    def add_budget(budget: NewBudget) -> dict[str, object]:
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO budgets (category, limit_amount, currency, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    budget.category.strip(),
                    format(budget.limit_amount, "f"),
                    budget.currency,
                    int(time.time()),
                ),
            )
        return {
            "id": int(cursor.lastrowid),
            "category": budget.category.strip(),
            "limit_amount": format(budget.limit_amount, "f"),
            "currency": budget.currency,
        }

    @app.delete("/api/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_budget(budget_id: int) -> None:
        with connect_database() as connection:
            if connection.execute("DELETE FROM budgets WHERE id = ?", (budget_id,)).rowcount == 0:
                raise HTTPException(status_code=404, detail="Бюджет не найден.")

    @app.get("/api/goals")
    def get_goals() -> list[dict[str, object]]:
        with connect_database() as connection:
            rows = connection.execute(
                """
                SELECT id, name, target_amount, saved_amount, currency, due_date
                FROM goals ORDER BY id
                """,
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "target_amount": str(row["target_amount"]),
                "saved_amount": str(row["saved_amount"]),
                "currency": str(row["currency"]),
                "due_date": row["due_date"],
            }
            for row in rows
        ]

    @app.post("/api/goals", status_code=status.HTTP_201_CREATED)
    def add_goal(goal: NewGoal) -> dict[str, object]:
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO goals
                    (name, target_amount, saved_amount, currency, due_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    goal.name.strip(),
                    format(goal.target_amount, "f"),
                    format(goal.saved_amount, "f"),
                    goal.currency,
                    goal.due_date,
                    int(time.time()),
                ),
            )
        return {
            "id": int(cursor.lastrowid),
            "name": goal.name.strip(),
            "target_amount": format(goal.target_amount, "f"),
            "saved_amount": format(goal.saved_amount, "f"),
            "currency": goal.currency,
            "due_date": goal.due_date,
        }

    @app.delete("/api/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_goal(goal_id: int) -> None:
        with connect_database() as connection:
            if connection.execute("DELETE FROM goals WHERE id = ?", (goal_id,)).rowcount == 0:
                raise HTTPException(status_code=404, detail="Цель не найдена.")

    @app.get("/api/recurring")
    def get_recurring() -> list[dict[str, object]]:
        with connect_database() as connection:
            rows = connection.execute(
                """
                SELECT id, kind, amount, currency, category, account_id,
                       next_date, interval_days
                FROM recurring ORDER BY next_date, id
                """,
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "kind": str(row["kind"]),
                "amount": str(row["amount"]),
                "currency": str(row["currency"]),
                "category": str(row["category"]),
                "account_id": row["account_id"],
                "next_date": str(row["next_date"]),
                "interval_days": int(row["interval_days"]),
            }
            for row in rows
        ]

    @app.post("/api/recurring", status_code=status.HTTP_201_CREATED)
    def add_recurring(recurring: NewRecurring) -> dict[str, object]:
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO recurring
                    (kind, amount, currency, category, account_id, next_date,
                     interval_days, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    recurring.kind,
                    format(recurring.amount, "f"),
                    recurring.currency,
                    recurring.category.strip(),
                    recurring.account_id,
                    recurring.next_date,
                    recurring.interval_days,
                    int(time.time()),
                ),
            )
        return {
            "id": int(cursor.lastrowid),
            "kind": recurring.kind,
            "amount": format(recurring.amount, "f"),
            "currency": recurring.currency,
            "category": recurring.category.strip(),
            "account_id": recurring.account_id,
            "next_date": recurring.next_date,
            "interval_days": recurring.interval_days,
        }

    @app.delete("/api/recurring/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_recurring(recurring_id: int) -> None:
        with connect_database() as connection:
            if connection.execute("DELETE FROM recurring WHERE id = ?", (recurring_id,)).rowcount == 0:
                raise HTTPException(status_code=404, detail="Повторяющаяся операция не найдена.")

    @app.get("/api/accounts")
    def get_accounts() -> dict[str, object]:
        rates = get_exchange_rates()
        with connect_database() as connection:
            rows = connection.execute(
                """
                SELECT id, name, amount, currency, account_type, icon, color, card_number, account_label
                FROM accounts ORDER BY id
                """,
            ).fetchall()
        accounts = []
        total = Decimal("0")
        for row in rows:
            amount = Decimal(str(row["amount"]))
            currency = str(row["currency"])
            uah_amount = amount * Decimal(rates[currency])
            total += uah_amount
            accounts.append({
                "id": int(row["id"]),
                "name": str(row["name"]),
                "amount": str(amount),
                "currency": currency,
                "account_type": str(row["account_type"]),
                "icon": str(row["icon"]),
                "color": str(row["color"]),
                "card_number": str(row["card_number"]),
                "account_label": str(row["account_label"]),
                "uah_amount": str(uah_amount),
            })
        return {"accounts": accounts, "total": str(total), "currency": "UAH", "rates": rates}

    @app.post("/api/accounts", status_code=status.HTTP_201_CREATED)
    def add_account(
        account: NewAccount,
    ) -> dict[str, object]:
        name = account.name.strip()
        if not name:
            raise HTTPException(
                status_code=422, detail="Введите название счёта."
            )
        amount = format(account.amount, "f")
        currency = account.currency
        with connect_database() as connection:
            cursor = connection.execute(
                """
                INSERT INTO accounts
                    (user_id, name, amount, currency, account_type, icon, color, card_number, account_label, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    0,
                    name,
                    amount,
                    currency,
                    account.account_type,
                    account.icon,
                    account.color,
                    account.card_number.strip(),
                    account.account_label.strip(),
                    int(time.time()),
                ),
            )
        return {
            "id": int(cursor.lastrowid),
            "name": name,
            "amount": amount,
            "currency": currency,
            "account_type": account.account_type,
            "icon": account.icon,
            "color": account.color,
            "card_number": account.card_number.strip(),
            "account_label": account.account_label.strip(),
            "account_label": account.account_label.strip(),
        }

    @app.put("/api/accounts/{account_id}")
    def update_account(account_id: int, account: UpdateAccount) -> dict[str, object]:
        name = account.name.strip()
        if not name:
            raise HTTPException(status_code=422, detail="Введите название счёта.")
        with connect_database() as connection:
            cursor = connection.execute(
                """
                UPDATE accounts
                SET name = ?, amount = ?, currency = ?, account_type = ?,
                    icon = ?, color = ?, card_number = ?, account_label = ?
                WHERE id = ?
                """,
                (
                    name,
                    format(account.amount, "f"),
                    account.currency,
                    account.account_type,
                    account.icon,
                    account.color,
                    account.card_number.strip(),
                    account.account_label.strip(),
                    account_id,
                ),
            )
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Счёт не найден.")
        return {
            "id": account_id,
            "name": name,
            "amount": format(account.amount, "f"),
            "currency": account.currency,
            "account_type": account.account_type,
            "icon": account.icon,
            "color": account.color,
            "card_number": account.card_number.strip(),
        }

    @app.delete("/api/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_account(account_id: int) -> None:
        with connect_database() as connection:
            cursor = connection.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Счёт не найден.")

    @app.get("/api/transactions")
    def get_transactions() -> dict[str, object]:
        rates = get_exchange_rates()
        with connect_database() as connection:
            rows = connection.execute(
                """
                SELECT id, account_id, to_account_id, kind, amount, currency,
                       category, converted_amount, note, happened_at
                FROM transactions
                ORDER BY happened_at DESC, id DESC
                LIMIT 200
                """
            ).fetchall()
        transactions = []
        income = Decimal("0")
        expense = Decimal("0")
        for row in rows:
            amount = Decimal(str(row["amount"]))
            currency = str(row["currency"])
            uah_amount = amount * Decimal(rates[currency])
            item = {
                "id": int(row["id"]),
                "account_id": row["account_id"] if row["account_id"] is not None else None,
                "to_account_id": row["to_account_id"] if row["to_account_id"] is not None else None,
                "kind": str(row["kind"]),
                "amount": str(amount),
                "currency": currency,
                "category": str(row["category"]),
                "converted_amount": str(row["converted_amount"]) if row["converted_amount"] is not None else None,
                "note": str(row["note"]),
                "happened_at": str(row["happened_at"]),
                "uah_amount": str(uah_amount),
            }
            transactions.append(item)
            if item["kind"] == "income":
                income += uah_amount
            elif item["kind"] == "expense":
                expense += uah_amount
        return {
            "transactions": transactions,
            "income": str(income),
            "expense": str(expense),
            "net": str(income - expense),
            "rates": rates,
        }

    @app.post("/api/transactions", status_code=status.HTTP_201_CREATED)
    def add_transaction(
        transaction: NewTransaction,
    ) -> dict[str, object]:
        category = transaction.category.strip()
        if not category:
            raise HTTPException(status_code=422, detail="Введите категорию.")
        amount = format(transaction.amount, "f")
        converted_amount = transaction.converted_amount
        with connect_database() as connection:
            if transaction.account_id is not None:
                account = connection.execute(
                    "SELECT id, amount, currency FROM accounts WHERE id = ?",
                    (transaction.account_id,),
                ).fetchone()
                if account is None:
                    raise HTTPException(status_code=404, detail="Счёт не найден.")
                if transaction.kind == "transfer":
                    if transaction.to_account_id is None:
                        raise HTTPException(status_code=422, detail="Выберите счет получателя.")
                    to_account = connection.execute(
                        "SELECT id, amount, currency FROM accounts WHERE id = ?",
                        (transaction.to_account_id,),
                    ).fetchone()
                    if to_account is None:
                        raise HTTPException(status_code=404, detail="Счёт получателя не найден.")
                    if transaction.to_account_id == transaction.account_id:
                        raise HTTPException(status_code=422, detail="Выберите разные счета.")
                    account_amount = Decimal(str(account["amount"])) - transaction.amount
                    if converted_amount is None:
                        converted_amount = transaction.amount
                    to_amount = Decimal(str(to_account["amount"])) + converted_amount
                    connection.execute(
                        "UPDATE accounts SET amount = ? WHERE id = ?",
                        (format(account_amount, "f"), transaction.account_id),
                    )
                    connection.execute(
                        "UPDATE accounts SET amount = ? WHERE id = ?",
                        (format(to_amount, "f"), transaction.to_account_id),
                    )
                else:
                    if str(account["currency"]) != transaction.currency:
                        raise HTTPException(
                            status_code=422,
                            detail="Валюта операции должна совпадать с валютой счёта.",
                        )
                    account_amount = Decimal(str(account["amount"]))
                    if transaction.kind == "income":
                        account_amount += transaction.amount
                    else:
                        account_amount -= transaction.amount
                    connection.execute(
                        "UPDATE accounts SET amount = ? WHERE id = ?",
                        (format(account_amount, "f"), transaction.account_id),
                    )
            cursor = connection.execute(
                """
                INSERT INTO transactions
                    (user_id, account_id, to_account_id, kind, amount, currency,
                     category, converted_amount, note, happened_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    0,
                    transaction.account_id,
                    transaction.to_account_id,
                    transaction.kind,
                    amount,
                    transaction.currency,
                    "Перевод" if transaction.kind == "transfer" else category,
                    format(converted_amount, "f") if converted_amount is not None else None,
                    transaction.note.strip(),
                    transaction.happened_at,
                    int(time.time()),
                ),
            )
        return {
            "id": int(cursor.lastrowid),
            "kind": transaction.kind,
            "amount": amount,
            "currency": transaction.currency,
            "category": category,
            "converted_amount": format(converted_amount, "f") if converted_amount is not None else None,
            "note": transaction.note.strip(),
            "happened_at": transaction.happened_at,
            "account_id": transaction.account_id,
            "to_account_id": transaction.to_account_id,
        }

    @app.delete("/api/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_transaction(transaction_id: int) -> None:
        with connect_database() as connection:
            row = connection.execute(
                """
                SELECT account_id, to_account_id, kind, amount, currency,
                       converted_amount
                FROM transactions WHERE id = ?
                """,
                (transaction_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Операция не найдена.")
            amount = Decimal(str(row["amount"]))
            if row["kind"] == "transfer":
                if row["account_id"] is not None:
                    account = connection.execute(
                        "SELECT amount FROM accounts WHERE id = ?", (row["account_id"],)
                    ).fetchone()
                    if account is not None:
                        connection.execute(
                            "UPDATE accounts SET amount = ? WHERE id = ?",
                            (format(Decimal(str(account["amount"])) + amount, "f"),
                             row["account_id"]),
                        )
                if row["to_account_id"] is not None:
                    to_account = connection.execute(
                        "SELECT amount FROM accounts WHERE id = ?", (row["to_account_id"],)
                    ).fetchone()
                    converted = Decimal(
                        str(row["converted_amount"] or row["amount"])
                    )
                    if to_account is not None:
                        connection.execute(
                            "UPDATE accounts SET amount = ? WHERE id = ?",
                            (format(Decimal(str(to_account["amount"])) - converted, "f"),
                             row["to_account_id"]),
                        )
            elif row["account_id"] is not None:
                account = connection.execute(
                    "SELECT amount FROM accounts WHERE id = ?", (row["account_id"],)
                ).fetchone()
                if account is not None:
                    current = Decimal(str(account["amount"]))
                    reversed_amount = current - amount if row["kind"] == "income" else current + amount
                    connection.execute(
                        "UPDATE accounts SET amount = ? WHERE id = ?",
                        (format(reversed_amount, "f"), row["account_id"]),
                    )
            connection.execute("DELETE FROM transactions WHERE id = ?", (transaction_id,))

    @app.put("/api/transactions/{transaction_id}")
    def update_transaction(
        transaction_id: int,
        transaction: NewTransaction,
    ) -> dict[str, object]:
        delete_transaction(transaction_id)
        return add_transaction(transaction)

    @app.post("/api/import")
    def import_backup(backup: BackupInput) -> dict[str, object]:
        with connect_database() as connection:
            connection.execute("DELETE FROM transactions")
            connection.execute("DELETE FROM accounts")

        account_id_map: dict[int, int] = {}
        for account in backup.accounts:
            with connect_database() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO accounts
                        (user_id, name, amount, currency, account_type, icon, color, card_number, account_label, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        0,
                        account.name.strip(),
                        format(account.amount, "f"),
                        account.currency,
                        account.account_type,
                        account.icon,
                        account.color,
                        getattr(account, "card_number", ""),
                        getattr(account, "account_label", ""),
                        int(time.time()),
                    ),
                )
                old_account_id = account.id if account.id is not None else int(cursor.lastrowid)
                account_id_map[old_account_id] = int(cursor.lastrowid)

        for transaction in backup.transactions:
            remapped_account_id = None
            remapped_to_account_id = None
            if transaction.account_id is not None:
                remapped_account_id = account_id_map.get(transaction.account_id)
            if transaction.to_account_id is not None:
                remapped_to_account_id = account_id_map.get(transaction.to_account_id)
            add_transaction(
                NewTransaction(
                    kind=transaction.kind,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    category=transaction.category,
                    account_id=remapped_account_id,
                    to_account_id=remapped_to_account_id,
                    converted_amount=transaction.converted_amount,
                    note=transaction.note,
                    happened_at=transaction.happened_at,
                )
            )

        return {
            "accounts": len(backup.accounts),
            "transactions": len(backup.transactions),
        }

    app.mount("/", StaticFiles(directory=SITE_DIR, html=True), name="site")
    return app


app = create_app()
