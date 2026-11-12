import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from monthly_revenue_eps import (  # noqa: E402
    FinlabMonthlyRevenueInputs,
    enrich_latest_monthly_revenue_eps,
)


def test_enrich_latest_monthly_revenue_eps_uses_crawler_latest_month() -> None:
    inputs = FinlabMonthlyRevenueInputs(
        monthly_revenue_billion=pd.DataFrame(
            {
                "2330": [1.0, 2.0, None],
            },
            index=pd.to_datetime(["2026-05-10", "2026-06-10", "2026-07-10"]),
        ),
        previous_eps=pd.DataFrame({"2330": [0.6]}, index=["2026-Q1"]),
        capital_billion=pd.DataFrame({"2330": [10.0]}, index=["2026-Q1"]),
        net_margin_percent=pd.DataFrame({"2330": [20.0]}, index=["2026-Q1"]),
        par_value=pd.DataFrame({"普通股每股面額": [10.0]}, index=["2330"]),
        fetched_at="2026-07-03T00:00:00+00:00",
    )
    records = [
        {
            "event_type": "monthly_revenue",
            "company_id": "2330",
            "company_name": "台積電",
            "data_month": "115/06",
            "monthly_revenue": "300000",
        }
    ]

    result = enrich_latest_monthly_revenue_eps(records, inputs)

    assert result["enriched_count"] == 1
    assert records[0]["estimated_eps"] == "1.200"
    assert records[0]["previous_quarter_eps"] == "0.600"
    assert records[0]["estimated_eps_qoq_percent"] == "100.00"
    assert records[0]["eps_estimate_meta"]["target_quarter"] == "2026Q2"
    assert records[0]["eps_estimate_meta"]["previous_quarter"] == "2026-Q1"
    assert records[0]["eps_estimate_meta"]["ratio"] == "1.000"
    assert records[0]["eps_estimate_meta"]["par_value"] == "10.0000"


def test_enrich_latest_monthly_revenue_eps_partial_quarter_ratio() -> None:
    inputs = FinlabMonthlyRevenueInputs(
        monthly_revenue_billion=pd.DataFrame(
            {
                "2330": [1.0, None],
            },
            index=pd.to_datetime(["2026-05-10", "2026-06-10"]),
        ),
        previous_eps=pd.DataFrame({"2330": [0.6]}, index=["2026-Q1"]),
        capital_billion=pd.DataFrame({"2330": [10.0]}, index=["2026-Q1"]),
        net_margin_percent=pd.DataFrame({"2330": [20.0]}, index=["2026-Q1"]),
        par_value=pd.DataFrame({"普通股每股面額": [10.0]}, index=["2330"]),
        fetched_at="2026-07-03T00:00:00+00:00",
    )
    records = [
        {
            "event_type": "monthly_revenue",
            "company_id": "2330",
            "company_name": "台積電",
            "data_month": "115/05",
            "monthly_revenue": "300000",
        }
    ]

    result = enrich_latest_monthly_revenue_eps(records, inputs)

    assert result["enriched_count"] == 1
    assert records[0]["estimated_eps"] == "1.200"
    assert records[0]["eps_estimate_meta"]["target_quarter"] == "2026Q2"
    assert records[0]["eps_estimate_meta"]["ratio"] == "1.500"


def test_enrich_latest_monthly_revenue_eps_uses_company_par_value() -> None:
    inputs = FinlabMonthlyRevenueInputs(
        monthly_revenue_billion=pd.DataFrame(
            {
                "8070": [22.32043],
            },
            index=pd.to_datetime(["2026-08-10"]),
        ),
        previous_eps=pd.DataFrame({"8070": [0.78]}, index=["2026-Q2"]),
        capital_billion=pd.DataFrame({"8070": [7.25648]}, index=["2026-Q2"]),
        net_margin_percent=pd.DataFrame({"8070": [13.629873851667416]}, index=["2026-Q2"]),
        par_value=pd.DataFrame({"普通股每股面額": [1.0]}, index=["8070"]),
        fetched_at="2026-08-13T00:00:00+00:00",
    )
    records = [
        {
            "event_type": "monthly_revenue",
            "company_id": "8070",
            "company_name": "長華",
            "data_month": "115/07",
            "monthly_revenue": "2232043",
        }
    ]

    result = enrich_latest_monthly_revenue_eps(records, inputs)

    assert result["enriched_count"] == 1
    assert records[0]["estimated_eps"] == "1.258"
    assert records[0]["estimated_eps_qoq_percent"] == "61.25"
    assert records[0]["eps_estimate_meta"]["par_value"] == "1.0000"
    assert records[0]["eps_estimate_meta"]["par_value_source"] == (
        "company_basic_info:普通股每股面額"
    )


def test_uses_financial_report_when_finlab_quarter_is_incomplete() -> None:
    record = {
        "event_type": "monthly_revenue", "company_id": "6770",
        "data_month": "115/10", "monthly_revenue": "8000000",
    }
    report = {
        "company_id": "6770", "quarter": "2026Q3", "single_quarter_eps": 1.3,
        "single_quarter_revenue_k": 20000000, "metrics": {"eps": 5.42, "revenue_k": 52000000},
    }
    frame = pd.DataFrame({"6770": [pd.NA]}, index=["2026-Q3"])
    inputs = FinlabMonthlyRevenueInputs(
        monthly_revenue_billion=pd.DataFrame(), previous_eps=frame.copy(),
        capital_billion=frame.copy(), net_margin_percent=frame.copy(),
        par_value=pd.DataFrame({"普通股每股面額": [10]}, index=["6770"]), fetched_at="",
    )
    result = enrich_latest_monthly_revenue_eps([record], inputs, [report])
    assert result["financial_report_estimate_count"] == 1
    assert record["estimated_eps"] == "1.560"
    assert record["previous_quarter_eps"] == "1.300"
    assert record["estimated_eps_qoq_percent"] == "20.00"
    assert record["eps_estimate_meta"]["finlab_skip_reason"] == "missing_previous_eps"

    inputs.previous_eps.at["2026-Q3", "6770"] = 1.28
    inputs.capital_billion.at["2026-Q3", "6770"] = 400
    inputs.net_margin_percent.at["2026-Q3", "6770"] = 20
    result = enrich_latest_monthly_revenue_eps([record], inputs, [report])
    assert result["financial_report_estimate_count"] == 0
    assert record["estimated_eps"] == "1.200"
    assert record["previous_quarter_eps"] == "1.280"
    assert "finlab_skip_reason" not in record["eps_estimate_meta"]


def test_report_fallback_uses_complete_periods_from_older_caches() -> None:
    record = {
        "event_type": "monthly_revenue", "company_id": "6770", "data_month": "116/02",
        "monthly_revenue": "900", "previous_month_revenue": "700",
    }
    reports = [
        {"company_id": "6770", "quarter": "2026Q4", "single_quarter_eps": 0, "metrics": {"revenue_k": 5000}},
        {"company_id": "6770", "quarter": "2026Q3", "metrics": {"revenue_k": 3000}},
    ]
    enrich_latest_monthly_revenue_eps([record], None, reports)
    assert record["estimated_eps"] == "0.000"
    assert record["estimated_eps_qoq_percent"] == ""
    assert record["eps_estimate_meta"]["previous_quarter_revenue_k"] == 2000
    assert record["eps_estimate_meta"]["estimated_quarter_revenue_billion"] == "0.0240"

    # A prior-year or different company's report cannot fill an incomplete Q4.
    latest = {**record, "data_month": "116/03"}
    for key in ("estimated_eps", "previous_quarter_eps", "estimated_eps_qoq_percent", "eps_estimate_meta"):
        latest.pop(key)
    result = enrich_latest_monthly_revenue_eps([latest], None, reports)
    assert result["skipped_reasons"] == {"missing_quarter_month_revenue": 1}
    january = {**latest, "data_month": "116/01"}
    for wrong_report in (dict(reports[1], quarter="2025Q3"), dict(reports[1], company_id="1234")):
        result = enrich_latest_monthly_revenue_eps([january], None, [reports[0], wrong_report])
        assert result["enriched_count"] == 0
        assert "estimated_eps" not in january
