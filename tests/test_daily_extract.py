"""The daily extraction with a small SQLite shop, a fake MongoDB and a fake weather answer."""
import json
import sys
from pathlib import Path

import pandas as pd
import pymongo
import pytest
import requests
from sqlalchemy import create_engine

sys.path.append(str(Path(__file__).parents[1] / "scripts"))


@pytest.fixture
def extract(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "raw").mkdir()
    import daily_extract
    return daily_extract


def test_orders_are_complete_when_read_in_chunks(extract, monkeypatch):
    engine = create_engine("sqlite:///shop.db")
    pd.DataFrame({"customer_id": [1, 2]}).to_sql("customers", engine, index=False)
    pd.DataFrame({"order_id": [3, 1, 5, 2, 4], "amount": [30, 10, 50, 20, 40]}).to_sql("orders", engine, index=False)
    monkeypatch.setattr(extract, "CHUNK_SIZE", 2)
    extract.extract_postgres("sqlite:///shop.db")
    orders = pd.read_parquet(f"raw/orders_{extract.today}.parquet")
    assert orders["order_id"].tolist() == [1, 2, 3, 4, 5] and orders["amount"].sum() == 150
    assert len(pd.read_parquet(f"raw/customers_{extract.today}.parquet")) == 2


def test_nested_app_orders_are_kept_as_they_are(extract, monkeypatch):
    docs = [{"order_id": 1, "customer": {"city": "Lahore"}}, {"order_id": 2, "customer": {"city": "Karachi"}}]

    class Orders:
        def find(self, query, fields):
            return iter(docs)
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **k: {"shop": {"orders": Orders()}})
    extract.extract_mongo("mongodb://test")
    assert json.loads(Path(f"raw/mongo_orders_{extract.today}.json").read_text()) == docs


def test_weather_is_saved_for_every_city(extract, monkeypatch):
    class Answer:
        def raise_for_status(self): pass
        def json(self): return {"daily": {"time": ["2026-01-01"], "temperature_2m_max": [20.5], "precipitation_sum": [0.0]}}
    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer())
    extract.extract_weather()
    assert len(list(Path("raw").glob("weather_*.csv"))) == 3


def test_a_failed_weather_request_stops_the_run(extract, monkeypatch):
    class Answer:
        def raise_for_status(self): raise requests.HTTPError("503")
    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer())
    with pytest.raises(requests.HTTPError):
        extract.extract_weather()
