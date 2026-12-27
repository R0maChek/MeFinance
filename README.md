# MeFinance

MeFinance is a shared website backed by a cloud API. Accounts and transactions are stored in a single SQLite database and synchronize across every browser and device. No registration or login is required.

The interface is designed like a mobile finance app: balance overview, account cards, quick income/expense/transfer actions, operation search and filters, category statistics, privacy mode, currency display switching, and live USD/EUR rates.

## Run on a development PC

```powershell
python -m pip install -r requirements.txt
python -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in a browser. This local development mode depends on the PC and is not the cloud setup.

## Cloud deployment

`render.yaml` is a Render Blueprint for the API and website, with a persistent 1 GB disk for the database. In Render, create a new Blueprint from this project/repository and wait for its HTTPS deployment URL. The Blueprint uses Render's paid Starter instance because the free instance does not provide persistent SQLite storage. Review the current price in Render before deploying.

The cloud server and its persistent disk remain online independently of the home PC. Open the HTTPS site on any supported browser to use the shared finances.

**Do not publish the project root as website files.** Deploy through the server (`server.py`), which serves only `site/` and the API. Make regular backups of the server's database disk.
