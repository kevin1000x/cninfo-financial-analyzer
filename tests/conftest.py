"""API tests use a separate directory stub; StockCatalog tests keep real fixtures."""

import pytest


@pytest.fixture(autouse=True)
def offline_api_company_names(monkeypatch):
    from api.main import stock_catalog
    monkeypatch.setattr(stock_catalog, "names", lambda codes: {})
