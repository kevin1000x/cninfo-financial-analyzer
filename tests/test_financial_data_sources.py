from __future__ import annotations

import pandas as pd
import pytest


def test_akshare_provider_normalizes_annual_roa_and_operating_cash_flow():
    from src.financial_data_sources import AKShareFinancialProvider

    raw = pd.DataFrame(
        {
            "日期": ["2020-03-31", "2020-12-31", "2021-12-31"],
            "总资产净利润率(%)": [1.0, 2.5, 3.5],
            "经营现金净流量(元)": [100.0, 200.0, 300.0],
        }
    )
    provider = AKShareFinancialProvider(fetch_frame=lambda **_: raw)

    actual = provider.fetch(company_codes=["600000"], years=[2020, 2021])

    assert actual.to_dict("records") == [
        {"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0},
        {"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0},
    ]


def test_akshare_provider_uses_financial_abstract_for_missing_operating_cash_flow():
    from src.financial_data_sources import AKShareFinancialProvider

    indicators = pd.DataFrame(
        {
            "日期": ["2020-12-31", "2021-12-31"],
            "总资产净利润率(%)": [2.5, 3.5],
        }
    )
    abstract = pd.DataFrame(
        {
            "指标": ["营业收入", "经营现金流量净额"],
            "20201231": [1000.0, 200.0],
            "20211231": [1100.0, 300.0],
        }
    )
    provider = AKShareFinancialProvider(
        fetch_frame=lambda **_: indicators,
        fetch_abstract=lambda **_: abstract,
    )

    actual = provider.fetch(company_codes=["600000"], years=[2020, 2021])

    assert actual.to_dict("records") == [
        {"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0},
        {"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0},
    ]


def test_cached_provider_fetches_the_prior_year_needed_for_performance_change():
    from src.financial_data_sources import CachedFinancialDataProvider

    class Store:
        def load_metrics(self, company_codes, years):
            assert company_codes == ["600000"]
            assert years == [2020, 2021]
            return pd.DataFrame(
                [{"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0}]
            )

        def upsert_metrics(self, metrics):
            self.saved = metrics.copy()

    class Source:
        def __init__(self):
            self.calls = []

        def fetch(self, company_codes, years):
            self.calls.append((company_codes, years))
            return pd.DataFrame(
                [{"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0}]
            )

    store = Store()
    source = Source()
    provider = CachedFinancialDataProvider(store=store, source=source)

    actual = provider.load(company_codes=["600000"], years=[2021])

    assert source.calls == [(["600000"], [2020, 2021])]
    assert actual.to_dict("records") == [
        {"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0},
        {"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0},
    ]
    assert store.saved.to_dict("records") == [
        {"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0}
    ]


def test_supabase_store_is_disabled_without_server_credentials(monkeypatch):
    from src.financial_data_sources import SupabaseFinancialMetricsStore

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    assert SupabaseFinancialMetricsStore.from_env() is None


@pytest.mark.parametrize("years", [[2023, 2021, 2023], [2021, 2022, 2023]])
def test_provider_fetches_each_calendar_baseline_before_calculating_tni(years):
    from src.financial_data_sources import AKShareFinancialProvider, CachedFinancialDataProvider
    from src.metrics import MetricsCalculator

    raw = pd.DataFrame({
        "日期": ["2020-12-31", "2021-12-31", "2022-12-31", "2023-12-31"],
        "总资产净利润率(%)": [1.0, 2.0, 10.0, 13.0],
        "经营现金净流量(元)": [100.0, 200.0, 300.0, 400.0],
    })

    class Store:
        def load_metrics(self, company_codes, requested):
            assert company_codes == ["600000"]
            assert requested == [2020, 2021, 2022, 2023]
            # The previous implementation would regard these cached years as
            # complete for [2021, 2023] and never fetch the missing 2022 baseline.
            return pd.DataFrame({
                "stock_code": ["600000"] * 3, "year": [2020, 2021, 2023],
                "roa": [1.0, 2.0, 13.0], "ocf": [100.0, 200.0, 400.0],
            })

        def upsert_metrics(self, metrics):
            self.saved = metrics.copy()

    fetched = []

    def indicators(**kwargs):
        fetched.append(kwargs)
        return raw

    store = Store()
    original_years = list(years)
    financial = CachedFinancialDataProvider(
        store, AKShareFinancialProvider(fetch_frame=indicators),
    ).load(["600000"], years)
    assert years == original_years
    assert fetched == [{"symbol": "600000", "start_year": "2020"}]
    assert store.saved["year"].tolist() == [2020, 2021, 2022, 2023]
    targets = sorted(set(years))
    tone = pd.DataFrame({"stock_code": ["600000"] * len(targets), "year": targets,
                         "tone_raw": [0.1 * (index + 1) for index in range(len(targets))]})
    result = MetricsCalculator({"metrics": {}}).calculate_all_metrics(tone, financial).set_index("year")
    assert result["perf_score"].to_dict() == {year: {2021: 1.0, 2022: 8.0, 2023: 3.0}[year] for year in targets}
    assert result["tni"].notna().all()


@pytest.mark.parametrize(("source", "csv"), [
    ("none", None), ("none", "examples/financial_data.csv"), ("akshare", "examples/financial_data.csv"),
])
def test_none_and_explicit_csv_do_not_fetch_financial_baselines(monkeypatch, source, csv):
    from api.runner import JobSpec, _resolve_financial_data_csv
    from src.financial_data_sources import CachedFinancialDataProvider

    def unexpected_fetch(*args, **kwargs):
        pytest.fail("none/explicit CSV must not request AKShare or financial cache data")

    monkeypatch.setattr(CachedFinancialDataProvider, "load", unexpected_fetch)
    spec = JobSpec(["600000"], [2021, 2023], financial_data_source=source, financial_data_csv=csv)
    assert _resolve_financial_data_csv(spec) == csv


def test_cached_provider_falls_back_to_akshare_when_supabase_is_unavailable():
    from src.financial_data_sources import CachedFinancialDataProvider

    class FailingStore:
        def load_metrics(self, company_codes, years):
            raise RuntimeError("Supabase is paused")

        def upsert_metrics(self, metrics):
            raise RuntimeError("Supabase is paused")

    class Source:
        def fetch(self, company_codes, years):
            return pd.DataFrame(
                [{"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0}]
            )

    actual = CachedFinancialDataProvider(
        store=FailingStore(),
        source=Source(),
    ).load(company_codes=["600000"], years=[2020])

    assert actual.to_dict("records") == [
        {"stock_code": "600000", "year": 2020, "roa": 2.5, "ocf": 200.0}
    ]


def test_supabase_store_upserts_with_the_metric_primary_key():
    from src.financial_data_sources import SupabaseFinancialMetricsStore

    class Query:
        def __init__(self):
            self.payload = None
            self.on_conflict = None

        def upsert(self, payload, on_conflict):
            self.payload = payload
            self.on_conflict = on_conflict
            return self

        def execute(self):
            return None

    class Client:
        def __init__(self):
            self.query = Query()

        def table(self, name):
            assert name == "financial_metrics"
            return self.query

    client = Client()
    store = SupabaseFinancialMetricsStore(client=client)
    store.upsert_metrics(
        pd.DataFrame(
            [{"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0}]
        )
    )

    assert client.query.on_conflict == "stock_code,year"
    assert client.query.payload == [
        {"stock_code": "600000", "year": 2021, "roa": 3.5, "ocf": 300.0}
    ]
