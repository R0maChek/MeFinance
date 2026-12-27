import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from server import create_app


class SharedFinanceTests(unittest.TestCase):
    def test_adding_account_does_not_create_income_or_expense(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                account = client.post(
                    "/api/accounts",
                    json={
                        "name": "PayPal",
                        "amount": "100",
                        "currency": "USD",
                        "account_type": "Накопления",
                        "color": "paypal",
                        "account_label": "main@example.com",
                        "card_number": "",
                    },
                )
                self.assertEqual(account.status_code, 201)
                stats = client.get("/api/transactions").json()
                self.assertEqual(stats["transactions"], [])
                self.assertEqual(stats["income"], "0")
                self.assertEqual(stats["expense"], "0")

    def test_data_is_shared_and_survives_server_restart(self) -> None:
        with TemporaryDirectory() as directory:
            database_path = Path(directory) / "mefinance.sqlite3"
            with TestClient(create_app(database_path)) as first_client:
                added = first_client.post(
                    "/api/accounts",
                    json={"name": "Основная карта", "amount": "1250.50", "currency": "UAH"},
                )
                self.assertEqual(added.status_code, 201)

            with TestClient(create_app(database_path)) as restarted_client:
                accounts = restarted_client.get("/api/accounts")
                self.assertEqual(accounts.status_code, 200)
                self.assertEqual(accounts.json()["total"], "1250.50")
                self.assertEqual(accounts.json()["accounts"][0]["name"], "Основная карта")

    def test_money_precision_is_validated(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                invalid_amount = client.post(
                    "/api/accounts",
                    json={"name": "Карта", "amount": "1.234"},
                )
                self.assertEqual(invalid_amount.status_code, 422)

    def test_currency_and_transactions_update_statistics(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                account = client.post(
                    "/api/accounts",
                    json={
                        "name": "Долларовая карта",
                        "amount": "100",
                        "currency": "USD",
                        "card_number": "5375 4141 2372 2372",
                        "color": "monobank-dark",
                    },
                )
                self.assertEqual(account.status_code, 201)
                self.assertEqual(
                    account.json()["card_number"],
                    "5375 4141 2372 2372",
                )
                account_id = account.json()["id"]

                expense = client.post(
                    "/api/transactions",
                    json={
                        "kind": "expense",
                        "amount": "25",
                        "currency": "USD",
                        "category": "Продукты",
                        "account_id": account_id,
                        "happened_at": "2026-12-27",
                    },
                )
                self.assertEqual(expense.status_code, 201)

                accounts = client.get("/api/accounts").json()
                dollar_account = next(
                    item for item in accounts["accounts"] if item["id"] == account_id
                )
                self.assertEqual(dollar_account["amount"], "75")
                stats = client.get("/api/transactions").json()
                self.assertEqual(stats["transactions"][0]["category"], "Продукты")
                self.assertEqual(stats["transactions"][0]["kind"], "expense")

    def test_account_edit_delete_transfer_and_manual_rates(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                source = client.post(
                    "/api/accounts",
                    json={
                        "name": "Доллар",
                        "amount": "100",
                        "currency": "USD",
                        "account_type": "Кошелёк",
                        "icon": "🌍",
                        "color": "from-blue-600 to-indigo-950",
                    },
                )
                target = client.post(
                    "/api/accounts",
                    json={"name": "Гривна", "amount": "500", "currency": "UAH"},
                )
                self.assertEqual(source.status_code, 201)
                self.assertEqual(target.status_code, 201)

                edited = client.put(
                    f"/api/accounts/{source.json()['id']}",
                    json={
                        "name": "USD Кошелёк",
                        "amount": "90",
                        "currency": "USD",
                        "account_type": "Кошелёк",
                        "icon": "💰",
                        "color": "from-amber-500 to-orange-900",
                    },
                )
                self.assertEqual(edited.status_code, 200)
                self.assertEqual(edited.json()["name"], "USD Кошелёк")

                transfer = client.post(
                    "/api/transactions",
                    json={
                        "kind": "transfer",
                        "amount": "10",
                        "currency": "USD",
                        "category": "Перевод",
                        "account_id": source.json()["id"],
                        "to_account_id": target.json()["id"],
                        "converted_amount": "450",
                        "note": "На карту",
                        "happened_at": "2026-12-27T12:30",
                    },
                )
                self.assertEqual(transfer.status_code, 201)
                accounts = client.get("/api/accounts").json()["accounts"]
                source_now = next(a for a in accounts if a["id"] == source.json()["id"])
                target_now = next(a for a in accounts if a["id"] == target.json()["id"])
                self.assertEqual(source_now["amount"], "80")
                self.assertEqual(target_now["amount"], "950")
                stats = client.get("/api/transactions").json()
                self.assertEqual(stats["expense"], "0")
                self.assertEqual(stats["transactions"][0]["kind"], "transfer")

                delete = client.delete(f"/api/transactions/{transfer.json()['id']}")
                self.assertEqual(delete.status_code, 204)

                rates = client.post(
                    "/api/rates",
                    json={"usd": "42.25", "eur": "49.10"},
                )
                self.assertEqual(rates.status_code, 200)
                self.assertEqual(rates.json()["rates"]["USD"], "42.25")

    def test_edit_transaction_and_import_backup(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                account = client.post(
                    "/api/accounts",
                    json={"name": "Карта", "amount": "100", "currency": "UAH"},
                )
                account_id = account.json()["id"]
                transaction = client.post(
                    "/api/transactions",
                    json={
                        "kind": "expense",
                        "amount": "20",
                        "currency": "UAH",
                        "category": "Еда",
                        "account_id": account_id,
                        "note": "Обед",
                        "happened_at": "2026-12-27",
                    },
                )
                self.assertEqual(transaction.status_code, 201)
                transaction_id = transaction.json()["id"]

                edited = client.put(
                    f"/api/transactions/{transaction_id}",
                    json={
                        "kind": "expense",
                        "amount": "35",
                        "currency": "UAH",
                        "category": "Продукты",
                        "account_id": account_id,
                        "note": "Супермаркет",
                        "happened_at": "2026-12-27",
                    },
                )
                self.assertEqual(edited.status_code, 200)
                accounts = client.get("/api/accounts").json()["accounts"]
                self.assertEqual(accounts[0]["amount"], "65")

                restored = client.post(
                    "/api/import",
                    json={
                        "accounts": [
                            {
                                "id": 500,
                                "name": "Импорт",
                                "amount": "200",
                                "currency": "USD",
                                "account_type": "Кошелёк",
                                "icon": "🌍",
                                "color": "blue",
                            }
                        ],
                        "transactions": [
                            {
                                "kind": "income",
                                "amount": "10",
                                "currency": "USD",
                                "category": "YouTube",
                                "account_id": 500,
                                "to_account_id": None,
                                "converted_amount": None,
                                "note": "Импорт",
                                "happened_at": "2026-12-27",
                            }
                        ],
                    },
                )
                self.assertEqual(restored.status_code, 200)
                self.assertEqual(restored.json(), {"accounts": 1, "transactions": 1})
                imported = client.get("/api/accounts").json()["accounts"]
                self.assertEqual(imported[0]["amount"], "210")

    def test_budgets_goals_and_recurring(self) -> None:
        with TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / "mefinance.sqlite3")) as client:
                budget = client.post(
                    "/api/budgets",
                    json={"category": "Еда", "limit_amount": "5000", "currency": "UAH"},
                )
                self.assertEqual(budget.status_code, 201)
                goal = client.post(
                    "/api/goals",
                    json={
                        "name": "Ноутбук",
                        "target_amount": "50000",
                        "saved_amount": "12000",
                        "currency": "UAH",
                        "due_date": "2026-12-31",
                    },
                )
                self.assertEqual(goal.status_code, 201)
                recurring = client.post(
                    "/api/recurring",
                    json={
                        "kind": "expense",
                        "amount": "900",
                        "currency": "UAH",
                        "category": "Аренда",
                        "account_id": None,
                        "next_date": "2027-01-01",
                        "interval_days": 30,
                    },
                )
                self.assertEqual(recurring.status_code, 201)
                self.assertEqual(len(client.get("/api/budgets").json()), 1)
                self.assertEqual(len(client.get("/api/goals").json()), 1)
                self.assertEqual(len(client.get("/api/recurring").json()), 1)


if __name__ == "__main__":
    unittest.main()
