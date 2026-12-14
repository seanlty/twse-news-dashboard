import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.request import urlopen

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import main as main_module  # noqa: E402
from main import (  # noqa: E402
    CATEGORY_FINANCIAL_SELF_REPORT,
    DEFAULT_OUTPUT_PATH,
    DEFAULT_PREVIOUS_OUTPUT_PATH,
    MODE_RECENT_FINANCIAL,
    TAB_FINANCIAL_REPORT,
    TAB_MATERIAL_INFO,
    TAB_MONTHLY_REVENUE,
    UPDATE_TOKEN_ENV,
    DashboardServer,
    build_handler,
    fetch_finmind_trading_dates,
    last_completed_market_close_date,
    is_update_request_authorized,
    split_records_by_market_reaction,
)
from mops_crawler import save_records  # noqa: E402


class FakeCrawler:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def fetch_latest_incremental(self, existing_records, *, max_items=0, market):
        return {
            "market": market, "summary_ok": True,
            "records": self.fetch_latest_with_details(max_items=max_items, market=market),
            "errors": [], "fetched_details": 0, "reused_details": 0, "pending_details": 0,
        }

    def fetch_latest_with_details(self, max_items: int = 0, market: str = "all") -> list[dict]:
        self.calls.append({"max_items": max_items, "market": market})
        records_by_market = {
            "sii": [
                {
                    "company_id": "2017",
                    "company_name": "官田鋼",
                    "spoke_date": "2026-06-29",
                    "spoke_time": "14:46:58",
                    "subject": "公告本公司115年5月自結合併損益",
                    "detail_payload": {"TYPEK": "sii"},
                    "detail": {
                        "fields": {},
                        "description": """
期間              (月)                 (累計)
                  115年05月            115年1-5月
每股盈餘           -0.05               -0.19
""",
                    },
                },
                {
                    "company_id": "1529",
                    "company_name": "樂事綠能",
                    "spoke_date": "2026-06-29",
                    "spoke_time": "14:41:41",
                    "subject": "公告本公司115年05月自結合併損益",
                    "detail_payload": {"TYPEK": "sii"},
                    "detail": {
                        "fields": {},
                        "description": "合併營業損益 25,022 48,966\n合併稅前損益 50,579 91,808",
                    },
                },
                {
                    "company_id": "3036",
                    "company_name": "文曄",
                    "spoke_date": "2026-06-29",
                    "spoke_time": "14:45:00",
                    "subject": "本公司115年5月份自結合併營收約新台幣1,830億元",
                    "detail_payload": {"TYPEK": "sii"},
                    "detail": {
                        "fields": {},
                        "description": "115年5月份自結合併營收約新台幣1,830億元",
                    },
                },
            ],
            "otc": [
                {
                    "company_id": "3163",
                    "company_name": "波若威",
                    "spoke_date": "2026-06-26",
                    "spoke_time": "16:06:00",
                    "subject": "公告本公司115年5月份自結合併損益",
                    "detail_payload": {"TYPEK": "otc"},
                    "detail": {
                        "fields": {},
                        "description": """
期間              (月)                 (季)              (最近四季累計)
                  115年05月            115年第1季         114年第2季至115年第1季
每股盈餘           0.02      102.33%    3.03    64.76%    5.52
""",
                    },
                },
                {
                    "company_id": "4716",
                    "company_name": "大立",
                    "spoke_date": "2026-06-29",
                    "spoke_time": "15:02:29",
                    "subject": "公司有價證券近期多次達公布注意交易資訊標準，故公告相關訊息",
                    "detail_payload": {"TYPEK": "otc"},
                    "detail": {
                        "fields": {},
                        "description": """
3.財務業務資訊:
單月 (115/05) (114/05)
每股盈餘(元) -0.03 -0.37
""",
                    },
                }
            ],
        }
        return records_by_market.get(market, records_by_market["otc"])


class FailingCrawler:
    def fetch_latest_with_details(self, max_items: int = 0, market: str = "all") -> list[dict]:
        raise AssertionError("monthly revenue tab should not fetch material information")


class FakeMonthlyRevenueCrawler:
    def fetch_monthly_revenue_summary_with_fallbacks(self, **kwargs) -> dict:
        records = [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上市月營收彙總",
                "event_type": "monthly_revenue",
                "company_id": "4739",
                "company_name": "康普",
                "title": "4739 康普 115/04 月營收",
                "detected_at": "2026-05-07T16:00:00+08:00",
                "event_time": "2026-05-07T16:00:00+08:00",
                "data_month": "115/04",
                "monthly_revenue": "1026888",
                "estimated_eps": "1.234",
                "previous_quarter_eps": "0.567",
                "estimated_eps_qoq_percent": "117.64",
                "previous_month_revenue": "900000",
                "mom_percent": "14.10",
                "yoy_percent": "96.24",
                "ytd_yoy_percent": "115.46",
                "note": "本月營收及累計營收較去年同期增加。",
                "detail": {
                    "fields": {
                        "本月": "1,026,888",
                        "MOM%": "14.10",
                        "YOY%": "96.24",
                        "累計YOY%": "115.46",
                        "備註 / 營收變化原因說明": "本月營收及累計營收較去年同期增加。",
                    },
                    "description": "本月: 1,026,888",
                },
            }
        ]
        return {
            "records": records,
            "market_results": [
                {
                    "market": "sii",
                    "market_label": "上市",
                    "source": "mops_t21sc04_ifrs",
                    "ok": True,
                    "fallback": False,
                    "record_count": len(records),
                }
            ],
        }

    def fetch_dashboard_records(self, **kwargs) -> list[dict]:
        return [
            {
                "source_type": "company_monthly_revenue",
                "source_label": "個股月營收",
                "event_type": "monthly_revenue",
                "company_id": "4739",
                "company_name": "康普",
                "title": "4739 康普 115/04 月營收",
                "detected_at": "2026-05-07T16:00:00+08:00",
                "event_time": "2026-05-07T16:00:00+08:00",
                "data_month": "115/04",
                "monthly_revenue": "1026888",
                "yoy_percent": "96.24",
                "ytd_yoy_percent": "115.46",
                "detail": {
                    "fields": {
                        "本月": "1,026,888",
                        "本月增減百分比": "96.24",
                        "累計增減百分比": "115.46",
                        "備註 / 營收變化原因說明": "本月營收及累計營收較去年同期增加。",
                    },
                    "description": "本月: 1,026,888",
                },
            },
            {
                "source_type": "historical_material_info",
                "source_label": "財務報告",
                "event_type": "financial_report",
                "company_id": "4739",
                "company_name": "康普",
                "title": "本公司董事會通過115年第一季合併財務報告",
                "subject": "本公司董事會通過115年第一季合併財務報告",
                "announced_at": "2026-05-07T15:16:29",
                "event_time": "2026-05-07T15:16:29",
                "detail_payload": {"TYPEK": "sii"},
                "metrics": {
                    "operating_revenue": "2370728",
                    "gross_profit": "424988",
                    "operating_income": "313521",
                    "pre_tax_income": "283927",
                    "parent_net_income": "186025",
                    "eps": "1.51",
                },
                "detail": {
                    "description": (
                        "4.1月1日累計至本期止營業收入(仟元):2,370,728\n"
                        "10.1月1日累計至本期止基本每股盈餘(損失) (元):1.51"
                    )
                },
            }
        ]


class FallbackMonthlyRevenueCrawler:
    def fetch_monthly_revenue_summary_with_fallbacks(self, **kwargs) -> dict:
        records = [
            {
                "source_type": "tpex_openapi_monthly_revenue",
                "source_label": "上櫃月營收OpenAPI",
                "event_type": "monthly_revenue",
                "market": "otc",
                "company_id": "4739",
                "company_name": "康普",
                "title": "4739 康普 115/05 月營收",
                "detected_at": "2026-06-28T20:05:00+08:00",
                "event_time": "2026-06-28T20:05:00+08:00",
                "data_month": "115/05",
                "monthly_revenue": "900000",
            },
            {
                "source_type": "tpex_openapi_monthly_revenue",
                "source_label": "上櫃月營收OpenAPI",
                "event_type": "monthly_revenue",
                "market": "otc",
                "company_id": "9999",
                "company_name": "測試",
                "title": "9999 測試 115/05 月營收",
                "detected_at": "2026-06-28T20:05:00+08:00",
                "event_time": "2026-06-28T20:05:00+08:00",
                "data_month": "115/05",
                "monthly_revenue": "123000",
            },
        ]
        return {
            "records": records,
            "market_results": [
                {
                    "market": "otc",
                    "market_label": "上櫃",
                    "source": "tpex_openapi_mopsfin_t187ap05_O",
                    "ok": True,
                    "fallback": True,
                    "record_count": len(records),
                    "primary_error": "mops otc unavailable",
                }
            ],
        }


class CapturingMonthlyRevenueCrawler:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def fetch_monthly_revenue_summary_with_fallbacks(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        return {"records": [], "market_results": []}


class FailingMonthlyRevenueCrawler:
    def fetch_monthly_revenue_summary_with_fallbacks(self, **kwargs) -> dict:
        raise RuntimeError("monthly source unavailable")


FINANCIAL_REPORT_DETAIL = """
1.提報董事會或經董事會決議日期:115/05/14
2.審計委員會通過日期:115/05/14
3.財務報告或年度自結財務資訊報導期間
起訖日期(XXX/XX/XX~XXX/XX/XX):115/01/01~115/03/31
4.1月1日累計至本期止營業收入(仟元):2,370,728
5.1月1日累計至本期止營業毛利(毛損) (仟元):424,988
6.1月1日累計至本期止營業利益(損失) (仟元):313,521
7.1月1日累計至本期止稅前淨利(淨損) (仟元):283,927
8.1月1日累計至本期止本期淨利(淨損) (仟元):186,025
9.1月1日累計至本期止歸屬於母公司業主淨利(損) (仟元):186,025
10.1月1日累計至本期止基本每股盈餘(損失) (元):1.51
"""


class FakeFinancialReportCrawler:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def fetch_previous_day_summaries(self, target_date=None, market: str = "all") -> list[dict]:
        self.calls.append({"target_date": target_date, "market": market})
        return [
            {
                "company_id": "4739",
                "company_name": "康普",
                "spoke_date_roc": "115/05/14",
                "spoke_date": "2026-05-14",
                "spoke_time": "17:30:33",
                "subject": "公告本公司董事會通過115年第一季合併財務報告",
                "detail_payload": {"TYPEK": "sii"},
                "detail_preview": {"description": FINANCIAL_REPORT_DETAIL},
            }
        ]


class FailingFinancialReportCrawler:
    def fetch_previous_day_summaries(self, target_date=None, market: str = "all") -> list[dict]:
        raise RuntimeError("financial source unavailable")


def make_dashboard(
    range_cache_file: Path | None = None,
    crawler: object | None = None,
    monthly_revenue_crawler: object | None = None,
    monthly_revenue_output_path: Path | None = None,
    monthly_revenue_company_ids: list[str] | None = None,
    monthly_revenue_roc_year: int | None = None,
    monthly_revenue_month: int | None = None,
    financial_report_output_path: Path | None = None,
    financial_report_target_quarter: str | None = None,
    financial_report_lookback_days: int = 3,
    financial_report_finlab_enabled: bool = False,
) -> DashboardServer:
    return DashboardServer(
        crawler=crawler or FakeCrawler(),
        max_items=0,
        refresh_seconds=180,
        output_path=DEFAULT_OUTPUT_PATH,
        previous_output_path=DEFAULT_PREVIOUS_OUTPUT_PATH,
        mode=MODE_RECENT_FINANCIAL,
        category=CATEGORY_FINANCIAL_SELF_REPORT,
        range_cache_file=range_cache_file,
        update_min_interval_seconds=300,
        monthly_revenue_crawler=monthly_revenue_crawler,
        monthly_revenue_output_path=monthly_revenue_output_path or DEFAULT_OUTPUT_PATH,
        monthly_revenue_company_ids=monthly_revenue_company_ids,
        monthly_revenue_roc_year=monthly_revenue_roc_year,
        monthly_revenue_month=monthly_revenue_month,
        financial_report_output_path=financial_report_output_path or (Path("__missing_financial_report_cache__.json")),
        financial_report_target_quarter=financial_report_target_quarter,
        financial_report_lookback_days=financial_report_lookback_days,
        financial_report_finlab_enabled=financial_report_finlab_enabled,
    )


def fetch_dashboard_html(dashboard: DashboardServer, path: str) -> str:
    server = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(dashboard))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}{path}"
        with urlopen(url, timeout=5) as response:
            return response.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def assert_meta_strip_item(html: str, label: str, value: str) -> None:
    assert f'<span class="meta-label">{label}</span>' in html
    assert f'<span class="meta-value">{value}</span>' in html


def save_renderable_range_cache(cache_file: Path) -> None:
    save_records(
        [
            {
                "company_id": "3163",
                "company_name": "波若威",
                "spoke_date": "2026-06-26",
                "spoke_time": "16:06:00",
                "subject": "公告本公司115年5月份自結合併損益",
                "detail_payload": {"TYPEK": "otc"},
                "detail": {
                    "fields": {},
                    "description": "每股盈餘 0.02 0.01",
                },
                "category": CATEGORY_FINANCIAL_SELF_REPORT,
                "is_financial_self_report": True,
                "eps_metrics": {
                    "period": "5月",
                    "month_eps": "0.02",
                    "last_year_month_eps": "0.01",
                    "quarter": "1Q",
                    "quarter_eps_div3": "1.01",
                    "quarter_eps": "3.03",
                    "has_eps": True,
                },
            }
        ],
        cache_file,
    )


def test_default_page_renders_material_info_tab(tmp_path: Path) -> None:
    cache_file = tmp_path / "range-cache.json"
    save_renderable_range_cache(cache_file)
    dashboard = make_dashboard(range_cache_file=cache_file)

    html = fetch_dashboard_html(dashboard, "/")

    assert f'tab={TAB_MATERIAL_INFO}' in html
    assert 'aria-current="page">自結</a>' in html
    assert "EPS年增差" in html
    assert "3163" in html
    assert "topbar-actions" in html
    assert "panel-title-line" in html
    assert "panel-meta-strip" in html
    assert "top-info-card" not in html
    assert "panel-info-card" not in html
    assert "dashboard-footer" in html
    assert "資料來源：" in html
    assert "頁面時間：" in html
    assert_meta_strip_item(html, "最新公告", "06-26 16:06:00")
    assert "data-sortable-table" in html
    assert 'class="sort-button"' in html
    assert "月營收資料抓取功能待補" not in html


def test_monthly_revenue_tab_renders_records(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "source_type": "mops_material_financial_report",
                "source_label": "重大訊息-財報",
                "event_type": "financial_report",
                "company_id": "4739",
                "company_name": "康普",
                "title": "本公司董事會通過115年第一季合併財務報告",
                "subject": "本公司董事會通過115年第一季合併財務報告",
                "quarter": "2026Q1",
                "announced_at": "2026-05-14T17:30:33",
                "event_time": "2026-05-14T17:30:33",
                "detected_at": "2026-05-14T17:31:00+08:00",
                "detail_payload": {"TYPEK": "sii"},
                "single_quarter_gross_margin_pct": 18.5,
                "previous_quarter_gross_margin_pct": 16.4,
                "gross_margin_pct": 17.93,
                "metrics": {
                    "quarter": "2026Q1",
                    "gross_margin_pct": 17.93,
                },
                "detail": {"description": FINANCIAL_REPORT_DETAIL},
            }
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        monthly_revenue_crawler=FakeMonthlyRevenueCrawler(),
        monthly_revenue_output_path=monthly_cache,
        monthly_revenue_company_ids=["4739"],
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q1",
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_MONTHLY_REVENUE}")

    assert 'aria-current="page">月營收</a>' in html
    assert "4739" in html
    assert "康普" in html
    assert "1,026.9" in html
    assert "EPS(估)" in html
    assert "1.23" in html
    assert "0.57" in html
    assert 'data-sort-value="1.23400000"' in html
    assert 'data-sort-value="0.56700000"' in html
    assert "117.64%" in html
    assert "當季毛利率" in html
    assert "前季毛利率" in html
    assert "18.50%" in html
    assert "16.40%" in html
    assert "monthly-filter-bar" in html
    assert "monthly-filter-operator" in html
    assert 'data-monthly-filter-operator data-operator="gt"' in html
    assert 'data-monthly-filter="revenueMillions"' in html
    assert 'data-monthly-filter="epsQoq"' in html
    assert 'data-monthly-filter="ytdYoy"' in html
    assert 'data-monthly-filter-check="grossMarginAbovePrevious"' in html
    assert 'data-revenue-millions="1026.88800000"' in html
    assert 'data-eps-qoq="117.64000000"' in html
    assert 'data-current-gross-margin="18.50000000"' in html
    assert 'data-previous-gross-margin="16.40000000"' in html
    assert 'data-mom="14.10000000"' in html
    assert 'data-yoy="96.24000000"' in html
    assert 'data-ytd-yoy="115.46000000"' in html
    assert "96.24%" in html
    assert "115.46%" in html
    assert "本月營收及累計營收較去年同期增加。" in html
    assert "topbar-actions" in html
    assert "panel-title-line" in html
    assert "panel-meta-strip" in html
    assert "top-info-card" not in html
    assert "panel-info-card" not in html
    assert "dashboard-footer" in html
    assert "資料來源：" in html
    assert "頁面時間：" in html
    assert "營收月份：2026/04" in html
    assert "最新偵測：05-07 16:00:00" in html
    assert_meta_strip_item(html, "營收期間", "2026/04")
    assert_meta_strip_item(html, "已申報", "1 家")
    assert_meta_strip_item(html, "最新申報", "05-07 16:00:00")
    assert "data-sortable-table" in html
    assert 'data-sort-type="number"' in html
    assert '<span class="time-note">' not in html
    assert 'class="detail-toggle"' not in html
    assert "monthly-detail-panel" not in html
    assert "本公司董事會通過115年第一季合併財務報告" not in html
    assert "1.51" not in html
    assert "EPS年增差" not in html
    assert 'name="q"' in html


def test_monthly_revenue_uses_financial_record_with_current_gross_margin(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上櫃月營收彙總",
                "event_type": "monthly_revenue",
                "market": "otc",
                "company_id": "5351",
                "company_name": "鈺創",
                "title": "5351 鈺創 115/08 月營收",
                "detected_at": "2026-09-07T17:27:28+08:00",
                "event_time": "2026-09-07T17:27:28+08:00",
                "data_month": "115/08",
                "monthly_revenue": "2125000",
                "mom_percent": "12.34",
                "yoy_percent": "591.00",
                "ytd_yoy_percent": "210.00",
            }
        ],
        monthly_cache,
    )
    save_records(
        [
            {
                "source_type": "mops_material_financial_report",
                "source_label": "重大訊息-財報",
                "event_type": "financial_report",
                "company_id": "5351",
                "company_name": "鈺創",
                "title": "本公司有價證券近期多次達公布注意交易資訊標準",
                "subject": "本公司有價證券近期多次達公布注意交易資訊標準",
                "quarter": "2026Q2",
                "announced_at": "2026-08-13T21:00:00",
                "event_time": "2026-08-13T21:00:00",
                "detected_at": "2026-08-13T22:53:30+08:00",
                "detail_payload": {"TYPEK": "otc"},
                "single_quarter_gross_margin_pct": None,
                "previous_quarter_gross_margin_pct": 36.65,
                "single_quarter_eps": 0.44,
                "detail": {"description": "注意交易資訊揭露單月與單季 EPS，未揭露營業毛利。"},
            },
            {
                "source_type": "mops_material_financial_report",
                "source_label": "重大訊息-財報",
                "event_type": "financial_report",
                "company_id": "5351",
                "company_name": "鈺創",
                "title": "公告本公司董事會通過115年度第二季財務報告",
                "subject": "公告本公司董事會通過115年度第二季財務報告",
                "quarter": "2026Q2",
                "announced_at": "2026-08-02T21:00:00",
                "event_time": "2026-08-02T21:00:00",
                "detected_at": "2026-08-02T22:17:44+08:00",
                "detail_payload": {"TYPEK": "otc"},
                "single_quarter_gross_margin_pct": 52.16,
                "previous_quarter_gross_margin_pct": 36.65,
                "gross_margin_pct": 46.6,
                "detail": {"description": "正式財報揭露營業收入與營業毛利。"},
            },
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        monthly_revenue_output_path=monthly_cache,
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q2",
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_MONTHLY_REVENUE}&q=5351")

    assert "5351" in html
    assert "鈺創" in html
    assert "52.16%" in html
    assert "36.65%" in html
    assert 'data-current-gross-margin="52.16000000"' in html
    assert 'data-previous-gross-margin="36.65000000"' in html


def test_monthly_revenue_tab_only_displays_latest_data_month_from_cache(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    save_records(
        [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上市月營收彙總",
                "event_type": "monthly_revenue",
                "market": "sii",
                "company_id": "1111",
                "company_name": "舊資料",
                "title": "1111 舊資料 115/05 月營收",
                "detected_at": "2026-06-12T19:04:29+08:00",
                "event_time": "2026-06-12T19:04:29+08:00",
                "data_month": "115/05",
                "monthly_revenue": "100000",
            },
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上市月營收彙總",
                "event_type": "monthly_revenue",
                "market": "sii",
                "company_id": "2222",
                "company_name": "新資料",
                "title": "2222 新資料 115/06 月營收",
                "detected_at": "2026-07-03T09:05:06+08:00",
                "event_time": "2026-07-03T09:05:06+08:00",
                "data_month": "115/06",
                "monthly_revenue": "200000",
            },
        ],
        monthly_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        monthly_revenue_output_path=monthly_cache,
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_MONTHLY_REVENUE}")

    assert "新資料" in html
    assert "舊資料" not in html
    assert_meta_strip_item(html, "營收期間", "2026/06")
    assert_meta_strip_item(html, "已申報", "1 家")
    assert_meta_strip_item(html, "最新申報", "07-03 09:05:06")


def test_monthly_revenue_tab_formats_utc_detected_at_as_taiwan_time(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    save_records(
        [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上市月營收彙總",
                "event_type": "monthly_revenue",
                "market": "sii",
                "company_id": "2402",
                "company_name": "毅嘉",
                "title": "2402 毅嘉 115/06 月營收",
                "detected_at": "2026-07-01T10:56:15+0000",
                "event_time": "2026-07-01T10:56:15+0000",
                "data_month": "115/06",
                "monthly_revenue": "1134829",
            },
        ],
        monthly_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        monthly_revenue_output_path=monthly_cache,
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_MONTHLY_REVENUE}")

    assert_meta_strip_item(html, "最新申報", "07-01 18:56:15")
    assert "最新偵測：07-01 18:56:15" in html
    assert ">07-01 18:56</td>" in html
    assert "07-01 10:56" not in html


def test_monthly_revenue_market_reaction_uses_latest_completed_trading_day() -> None:
    records = [
        {
            "company_id": "7839",
            "company_name": "達人網",
            "event_type": "monthly_revenue",
            "detected_at": "2026-06-12T19:04:29+08:00",
            "event_time": "2026-06-12T19:04:29+08:00",
            "data_month": "115/05",
        }
    ]

    cutoff_date, market_unreacted, historical = split_records_by_market_reaction(
        records,
        now=datetime(2026, 6, 28, 10, 0),
        trading_dates=[date(2026, 6, 26)],
    )

    assert cutoff_date == date(2026, 6, 26)
    assert market_unreacted == []
    assert historical == records


def test_market_reaction_converts_utc_detected_at_to_taiwan_time() -> None:
    records = [
        {
            "company_id": "2402",
            "company_name": "毅嘉",
            "event_type": "monthly_revenue",
            "detected_at": "2026-07-01T10:56:15+00:00",
            "event_time": "2026-07-01T10:56:15+00:00",
            "data_month": "115/06",
        }
    ]

    cutoff_date, market_unreacted, historical = split_records_by_market_reaction(
        records,
        now=datetime(2026, 7, 1, 20, 0),
        trading_dates=[date(2026, 7, 1)],
    )

    assert cutoff_date == date(2026, 7, 1)
    assert market_unreacted == records
    assert historical == []


def test_market_reaction_treats_records_after_cutoff_date_as_unreacted() -> None:
    records = [
        {
            "company_id": "3008",
            "company_name": "大立光",
            "event_type": "monthly_revenue",
            "detected_at": "2026-07-05T08:06:19+08:00",
            "event_time": "2026-07-05T08:06:19+08:00",
            "data_month": "115/06",
        },
        {
            "company_id": "8147",
            "company_name": "正淩",
            "event_type": "monthly_revenue",
            "detected_at": "2026-07-04T14:40:50+08:00",
            "event_time": "2026-07-04T14:40:50+08:00",
            "data_month": "115/06",
        },
    ]

    cutoff_date, market_unreacted, historical = split_records_by_market_reaction(
        records,
        now=datetime(2026, 7, 5, 11, 0),
        trading_dates=[date(2026, 7, 3)],
    )

    assert cutoff_date == date(2026, 7, 3)
    assert market_unreacted == records
    assert historical == []


def test_last_completed_market_close_date_uses_trading_calendar() -> None:
    trading_dates = [date(2026, 6, 26), date(2026, 6, 29)]

    assert (
        last_completed_market_close_date(
            datetime(2026, 6, 29, 12, 0),
            trading_dates=trading_dates,
        )
        == date(2026, 6, 26)
    )
    assert (
        last_completed_market_close_date(
            datetime(2026, 6, 29, 14, 0),
            trading_dates=trading_dates,
        )
        == date(2026, 6, 29)
    )


def test_fetch_finmind_trading_dates_uses_taiwan_stock_trading_date(monkeypatch) -> None:
    captured = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "data": [
                    {"date": "2026-06-25", "is_trading_day": False},
                    {"date": "2026-06-26"},
                    {"date": "invalid"},
                ]
            }

    def fake_get(url: str, params: dict, timeout: int) -> FakeResponse:
        captured["url"] = url
        captured["params"] = params
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(main_module.requests, "get", fake_get)

    result = fetch_finmind_trading_dates(
        date(2026, 6, 20),
        date(2026, 6, 28),
        token="test-token",
    )

    assert result == [date(2026, 6, 26)]
    assert captured["url"] == main_module.FINMIND_DATA_API_URL
    assert captured["params"]["dataset"] == "TaiwanStockTradingDate"
    assert captured["params"]["start_date"] == "2026-06-20"
    assert captured["params"]["end_date"] == "2026-06-28"
    assert captured["params"]["token"] == "test-token"
    assert captured["timeout"] == 10


def test_dashboard_cache_defaults_use_persistent_data_root(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv(main_module.DATA_ROOT_ENV, raising=False)

    assert main_module.DEFAULT_OUTPUT_PATH.as_posix() == "/data/raw/latest_material_info.json"
    assert main_module.DEFAULT_RANGE_OUTPUT_PATH.as_posix() == "/data/raw/material_info_range.json"
    assert main_module.DEFAULT_RANGE_META_PATH.as_posix() == "/data/raw/material_info_range_meta.json"
    assert (
        main_module.DEFAULT_MONTHLY_REVENUE_OUTPUT_PATH.as_posix()
        == "/data/raw/monthly_revenue_latest.json"
    )
    assert (
        main_module.DEFAULT_MONTHLY_REVENUE_META_PATH.as_posix()
        == "/data/raw/monthly_revenue_latest_meta.json"
    )
    assert (
        main_module.DEFAULT_FINANCIAL_REPORT_OUTPUT_PATH.as_posix()
        == "/data/raw/financial_report_latest.json"
    )
    assert (
        main_module.DEFAULT_FINANCIAL_REPORT_META_PATH.as_posix()
        == "/data/raw/financial_report_latest_meta.json"
    )
    assert (
        main_module.DEFAULT_FINLAB_FINANCIAL_REPORT_CACHE_PATH.as_posix()
        == "/data/raw/finlab_financial_report_inputs.pkl"
    )

    custom_root = tmp_path / "volume"
    monkeypatch.setenv(main_module.DATA_ROOT_ENV, str(custom_root))

    assert main_module.dashboard_raw_data_dir() == custom_root / "raw"
    assert main_module.default_range_output_path() == custom_root / "raw" / "material_info_range.json"
    assert main_module.default_range_meta_path() == custom_root / "raw" / "material_info_range_meta.json"
    assert (
        main_module.default_monthly_revenue_output_path()
        == custom_root / "raw" / "monthly_revenue_latest.json"
    )
    assert (
        main_module.default_monthly_revenue_meta_path()
        == custom_root / "raw" / "monthly_revenue_latest_meta.json"
    )
    assert (
        main_module.default_financial_report_output_path()
        == custom_root / "raw" / "financial_report_latest.json"
    )
    assert (
        main_module.default_financial_report_meta_path()
        == custom_root / "raw" / "financial_report_latest_meta.json"
    )
    assert (
        main_module.default_finlab_financial_report_cache_path()
        == custom_root / "raw" / "finlab_financial_report_inputs.pkl"
    )


def test_seed_persistent_cache_files_promotes_existing_seed_to_active_cache(tmp_path: Path) -> None:
    source_raw = tmp_path / "repo" / "data" / "raw"
    target_raw = tmp_path / "volume" / "raw"
    source_raw.mkdir(parents=True)
    save_records([{"company_id": "1111"}], source_raw / "material_info_2026-06-01_2026-06-27.json")
    save_records([{"company_id": "2222"}], source_raw / "monthly_revenue_latest.json")
    save_records(
        [
            {
                "company_id": "4739",
                "event_type": "financial_report",
                "quarter": "2026Q1",
                "detected_at": "2026-05-14T17:31:00+08:00",
                "detail_payload": {"TYPEK": "sii"},
            }
        ],
        source_raw / "financial_report_latest.json",
    )
    save_records(
        [{"company_id": "3333"}],
        source_raw / "material_info_2026-06-01_2026-06-27_financial_self_report.json",
    )
    target_raw.mkdir(parents=True)
    existing_seed = target_raw / "material_info_2026-06-01_2026-06-27_financial_self_report.json"
    save_records([{"company_id": "live"}], existing_seed)
    existing_monthly = target_raw / "monthly_revenue_latest.json"
    save_records([{"company_id": "existing"}], existing_monthly)

    seeded_paths = main_module.seed_persistent_cache_files(target_raw, source_raw)
    active_cache = target_raw / "material_info_range.json"
    meta_path = target_raw / "material_info_range_meta.json"
    monthly_meta_path = target_raw / "monthly_revenue_latest_meta.json"
    financial_cache = target_raw / "financial_report_latest.json"
    financial_meta_path = target_raw / "financial_report_latest_meta.json"

    assert active_cache in seeded_paths
    assert meta_path in seeded_paths
    assert existing_monthly not in seeded_paths
    assert monthly_meta_path in seeded_paths
    assert financial_cache in seeded_paths
    assert financial_meta_path in seeded_paths
    assert main_module.json.loads(active_cache.read_text(encoding="utf-8")) == [{"company_id": "live"}]
    meta = main_module.json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["cache_file"] == str(active_cache)
    assert meta["seed_file"] == str(existing_seed)
    assert meta["record_count"] == 1
    monthly_meta = main_module.json.loads(monthly_meta_path.read_text(encoding="utf-8"))
    assert monthly_meta["cache_file"] == str(existing_monthly)
    assert monthly_meta["record_count"] == 1
    financial_meta = main_module.json.loads(financial_meta_path.read_text(encoding="utf-8"))
    assert financial_meta["cache_file"] == str(financial_cache)
    assert financial_meta["record_count"] == 1
    assert financial_meta["display_quarter"] == "2026Q1"
    assert main_module.json.loads(existing_monthly.read_text(encoding="utf-8")) == [
        {"company_id": "existing"}
    ]


def test_find_range_cache_file_prefers_active_cache_and_falls_back_to_seed(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    seed_file = raw_dir / "material_info_2026-06-01_2026-06-27_financial_self_report.json"
    save_records([{"company_id": "3163"}], seed_file)
    active_cache = raw_dir / "material_info_range.json"
    save_records([{"company_id": "active"}], active_cache)

    assert main_module.find_range_cache_file(raw_dir) == active_cache
    active_cache.unlink()
    assert main_module.find_range_cache_file(raw_dir) == seed_file


def test_update_monthly_revenue_summary_uses_dynamic_previous_month(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    capturing_crawler = CapturingMonthlyRevenueCrawler()
    dashboard = make_dashboard(
        monthly_revenue_crawler=capturing_crawler,
        monthly_revenue_output_path=monthly_cache,
    )
    monkeypatch.setattr(main_module, "previous_month_parts", lambda: (115, 6))

    result = dashboard.update_monthly_revenue_summary_cache()

    assert capturing_crawler.calls[0]["roc_year"] == 115
    assert capturing_crawler.calls[0]["month"] == 6
    assert result["data_month"] == "115/06"
    assert result["target_display_data_month"] == "2026/06"
    assert result["display_data_month"] == ""


def test_update_monthly_revenue_summary_skips_fallback_when_mops_primary_exists(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    save_records(
        [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上櫃月營收彙總",
                "event_type": "monthly_revenue",
                "market": "otc",
                "company_id": "4739",
                "company_name": "康普",
                "title": "4739 康普 115/05 月營收",
                "detected_at": "2026-06-28T20:00:00+08:00",
                "event_time": "2026-06-28T20:00:00+08:00",
                "data_month": "115/5",
                "monthly_revenue": "1000000",
            }
        ],
        monthly_cache,
    )
    dashboard = make_dashboard(
        monthly_revenue_crawler=FallbackMonthlyRevenueCrawler(),
        monthly_revenue_output_path=monthly_cache,
        monthly_revenue_roc_year=115,
        monthly_revenue_month=5,
    )

    result = dashboard.update_monthly_revenue_summary_cache()
    records = dashboard._load_offline_records(monthly_cache)

    assert result["ok"] is True
    assert result["meta_file"] == str(main_module.monthly_revenue_cache_meta_path(monthly_cache))
    assert result["target_display_data_month"] == "2026/05"
    assert result["display_data_month"] == "2026/05"
    assert "營收月份：2026/05" in result["source"]
    assert result["fallback_skipped_existing_primary_count"] == 1
    assert result["new_count"] == 1
    assert {record["company_id"] for record in records} == {"4739", "9999"}
    assert [
        record
        for record in records
        if record["company_id"] == "4739" and record["source_type"] == "tpex_openapi_monthly_revenue"
    ] == []
    meta = main_module.load_monthly_revenue_cache_meta(monthly_cache)
    assert meta["target_data_month"] == "115/05"
    assert meta["target_display_data_month"] == "2026/05"
    assert meta["display_data_month"] == "2026/05"
    assert meta["display_record_count"] == 2
    assert meta["market_failure_count"] == 0
    assert meta["last_error"] is None
    assert meta["newest_detected_at"].startswith("2026-06-28T20:05:00")


def test_update_monthly_revenue_summary_records_failure_in_meta(tmp_path: Path) -> None:
    monthly_cache = tmp_path / "monthly-cache.json"
    save_records(
        [
            {
                "source_type": "mops_monthly_revenue_summary",
                "source_label": "上市月營收彙總",
                "event_type": "monthly_revenue",
                "market": "sii",
                "company_id": "1111",
                "company_name": "舊資料",
                "title": "1111 舊資料 115/05 月營收",
                "detected_at": "2026-06-12T19:04:29+08:00",
                "event_time": "2026-06-12T19:04:29+08:00",
                "data_month": "115/05",
                "monthly_revenue": "100000",
            }
        ],
        monthly_cache,
    )
    dashboard = make_dashboard(
        monthly_revenue_crawler=FailingMonthlyRevenueCrawler(),
        monthly_revenue_output_path=monthly_cache,
        monthly_revenue_roc_year=115,
        monthly_revenue_month=6,
    )

    with pytest.raises(RuntimeError):
        dashboard.update_monthly_revenue_summary_cache()

    meta = main_module.load_monthly_revenue_cache_meta(monthly_cache)
    assert meta["target_data_month"] == "115/06"
    assert meta["target_display_data_month"] == "2026/06"
    assert meta["display_data_month"] == "2026/05"
    assert meta["display_record_count"] == 1
    assert meta["degraded"] is True
    assert meta["last_error"] == "RuntimeError: monthly source unavailable"
    assert "last_failed_at" in meta
    assert main_module.json.loads(monthly_cache.read_text(encoding="utf-8"))[0]["company_id"] == "1111"


def test_financial_report_tab_renders_financial_records(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "source_type": "mops_material_financial_report",
                "source_label": "重大訊息-財報",
                "event_type": "financial_report",
                "company_id": "4739",
                "company_name": "康普",
                "title": "本公司董事會通過115年第一季合併財務報告",
                "subject": "本公司董事會通過115年第一季合併財務報告",
                "quarter": "2026Q1",
                "announced_at": "2026-05-14T17:30:33",
                "event_time": "2026-05-14T17:30:33",
                "detected_at": "2026-05-14T17:31:00+08:00",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 1.51,
                "previous_quarter": "2025Q4",
                "previous_quarter_eps": -0.33,
                "previous_quarter_gross_margin_pct": 16.4,
                "previous_quarter_operating_margin_pct": 11.2,
                "previous_quarter_non_operating_pct": 3.1,
                "gross_margin_pct": 17.93,
                "operating_margin_pct": 13.23,
                "non_operating_pct": -10.42,
                "metrics": {
                    "quarter": "2026Q1",
                    "revenue_k": 2370728,
                    "gross_margin_pct": 17.93,
                    "operating_margin_pct": 13.23,
                    "non_operating_pct": -10.42,
                    "eps": 1.51,
                },
                "detail": {"description": FINANCIAL_REPORT_DETAIL},
            }
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        financial_report_output_path=financial_cache,
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_FINANCIAL_REPORT}")

    assert 'aria-current="page">財報</a>' in html
    assert "4739" in html
    assert "康普" in html
    assert "本公司董事會通過115年第一季合併財務報告" in html
    assert ">Q1</td>" in html
    assert "1.51" in html
    assert 'data-label="上季"' in html
    assert ">Q4</td>" in html
    assert '<span class="finance-up">1.51</span>' in html
    assert '<span class="finance-down">-0.33</span>' in html
    assert "current-block-start" in html
    assert "previous-block-start" in html
    assert html.index("Q1 EPS") < html.index("上季") < html.index("前季EPS")
    assert "當季EPS" in html
    assert 'data-financial-filter="currentEps"' in html
    assert 'data-current-eps="' in html
    assert "EPS成長率%" in html
    assert "557.58%" in html
    assert 'data-financial-filter="epsGrowthPct"' in html
    assert 'data-eps-growth="' in html
    assert "17.93%" in html
    assert "13.23%" in html
    assert "-10.42%" in html
    assert "毛利率成長率%" in html
    assert "9.33%" in html
    assert 'data-financial-filter="grossMarginGrowthPct"' in html
    assert "grossGrowthPositive" not in html
    assert "top-info-card" not in html
    assert "panel-info-card" not in html
    assert "panel-title-line" in html
    assert "panel-meta-strip" in html
    assert_meta_strip_item(html, "財報季度", "Q1")
    assert "data-sortable-table" in html
    assert 'data-sort-type="time"' in html
    assert "1,026.9" not in html
    assert 'name="q"' in html


def test_financial_report_tab_only_displays_latest_quarter(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "1111",
                "company_name": "舊季",
                "quarter": "2025Q4",
                "event_time": "2026-03-01T16:00:00",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 0.1,
                "detail": {"description": "舊季財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "2222",
                "company_name": "新季",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:30:33",
                "detail_payload": {"TYPEK": "otc"},
                "eps": 1.2,
                "detail": {"description": "新季財務報告"},
            },
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        financial_report_output_path=financial_cache,
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_FINANCIAL_REPORT}")

    assert "新季" in html
    assert "舊季" not in html
    assert_meta_strip_item(html, "財報季度", "Q1")


def test_financial_report_tab_excludes_emerging_market_records(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "2222",
                "company_name": "上市公司",
                "quarter": "2026Q2",
                "event_time": "2026-08-14T17:30:33",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 1.2,
                "detail": {"description": "上市公司財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "3333",
                "company_name": "上櫃公司",
                "quarter": "2026Q2",
                "event_time": "2026-08-14T17:31:33",
                "detail_payload": {"TYPEK": "otc"},
                "eps": 2.3,
                "detail": {"description": "上櫃公司財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "4444",
                "company_name": "興櫃公司",
                "quarter": "2026Q2",
                "event_time": "2026-08-14T17:32:33",
                "detail_payload": {"TYPEK": "rotc"},
                "eps": 3.4,
                "detail": {"description": "興櫃公司財務報告"},
            },
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q2",
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_FINANCIAL_REPORT}")

    assert "上市公司" in html
    assert "上櫃公司" in html
    assert "興櫃公司" not in html
    assert_meta_strip_item(html, "已收錄", "2 筆")


def test_financial_report_tab_falls_back_to_previous_quarter_until_target_arrives(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "1111",
                "company_name": "更舊季",
                "quarter": "2025Q4",
                "event_time": "2026-03-01T16:00:00",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 0.1,
                "detail": {"description": "更舊季財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "2222",
                "company_name": "上一季一",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:30:33",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 1.2,
                "detail": {"description": "上一季一財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "3333",
                "company_name": "上一季二",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:31:33",
                "detail_payload": {"TYPEK": "otc"},
                "eps": 2.3,
                "detail": {"description": "上一季二財務報告"},
            },
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q2",
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_FINANCIAL_REPORT}")

    assert "上一季一" in html
    assert "上一季二" in html
    assert "更舊季" not in html
    assert_meta_strip_item(html, "財報季度", "Q1")


def test_financial_report_tab_switches_to_target_quarter_when_available(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "1111",
                "company_name": "上一季",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:30:33",
                "detail_payload": {"TYPEK": "sii"},
                "eps": 1.2,
                "detail": {"description": "上一季財務報告"},
            },
            {
                "event_type": "financial_report",
                "company_id": "2222",
                "company_name": "目標季",
                "quarter": "2026Q2",
                "event_time": "2026-08-14T17:30:33",
                "detail_payload": {"TYPEK": "otc"},
                "eps": 2.4,
                "detail": {"description": "目標季財務報告"},
            },
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        range_cache_file=tmp_path / "missing-cache.json",
        crawler=FailingCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q2",
    )

    html = fetch_dashboard_html(dashboard, f"/?tab={TAB_FINANCIAL_REPORT}")

    assert "目標季" in html
    assert "上一季" not in html
    assert_meta_strip_item(html, "財報季度", "Q2")


def test_update_financial_report_cache_writes_active_cache_and_meta(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    crawler = FakeFinancialReportCrawler()
    dashboard = make_dashboard(
        crawler=crawler,
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q1",
        financial_report_lookback_days=1,
    )

    result = dashboard.update_financial_report_cache(reference_date=date(2026, 5, 14))
    records = dashboard._load_offline_records(financial_cache)

    assert result["ok"] is True
    assert result["meta_file"] == str(main_module.financial_report_cache_meta_path(financial_cache))
    assert result["target_quarter"] == "2026Q1"
    assert result["display_quarter"] == "2026Q1"
    assert result["query_dates"] == ["2026-05-14"]
    assert result["fetched_count"] == 1
    assert records[0]["company_id"] == "4739"
    assert records[0]["quarter"] == "2026Q1"
    assert records[0]["eps"] == 1.51
    assert records[0]["gross_margin_pct"] == 17.93
    assert records[0]["operating_margin_pct"] == 13.22
    meta = main_module.load_financial_report_cache_meta(financial_cache)
    assert meta["target_quarter"] == "2026Q1"
    assert meta["display_quarter"] == "2026Q1"
    assert meta["display_record_count"] == 1
    assert meta["fetch_error_count"] == 0
    assert meta["last_error"] is None
    assert meta["newest_announced_at"].startswith("2026-05-14T17:30:33")


def test_update_financial_report_cache_persists_only_listed_and_otc_records(tmp_path: Path) -> None:
    class MixedMarketFinancialReportCrawler:
        def fetch_previous_day_summaries(self, target_date=None, market: str = "all") -> list[dict]:
            return [
                {
                    "company_id": "4739",
                    "company_name": "康普",
                    "spoke_date_roc": "115/05/14",
                    "spoke_date": "2026-05-14",
                    "spoke_time": "17:30:33",
                    "subject": "公告本公司董事會通過115年第一季合併財務報告",
                    "detail_payload": {"TYPEK": "sii"},
                    "detail_preview": {"description": FINANCIAL_REPORT_DETAIL},
                },
                {
                    "company_id": "3585",
                    "company_name": "聯致",
                    "spoke_date_roc": "115/05/14",
                    "spoke_date": "2026-05-14",
                    "spoke_time": "17:31:33",
                    "subject": "公告本公司董事會通過115年第一季合併財務報告",
                    "detail_payload": {"TYPEK": "rotc"},
                    "detail_preview": {"description": FINANCIAL_REPORT_DETAIL},
                },
            ]

    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "6867",
                "company_name": "坦德科技",
                "quarter": "2026Q1",
                "event_time": "2026-05-13T17:30:33",
                "detail_payload": {"TYPEK": "rotc"},
                "detail": {"description": "興櫃舊資料"},
            }
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        crawler=MixedMarketFinancialReportCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q1",
        financial_report_lookback_days=1,
    )

    result = dashboard.update_financial_report_cache(reference_date=date(2026, 5, 14))
    records = dashboard._load_offline_records(financial_cache)

    assert result["ok"] is True
    assert result["fetched_count"] == 1
    assert [record["company_id"] for record in records] == ["4739"]
    assert records[0]["detail_payload"]["TYPEK"] == "sii"


def test_update_financial_report_cache_keeps_previous_display_quarter_until_target_arrives(
    tmp_path: Path,
) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "4739",
                "company_name": "康普",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:30:33",
                "detected_at": "2026-05-14T17:31:00+08:00",
                "detail_payload": {"TYPEK": "sii"},
            }
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        crawler=FakeFinancialReportCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q2",
        financial_report_lookback_days=1,
    )

    result = dashboard.update_financial_report_cache(reference_date=date(2026, 5, 14))
    records = dashboard._load_offline_records(financial_cache)
    meta = main_module.load_financial_report_cache_meta(financial_cache)

    assert result["ok"] is True
    assert result["target_quarter"] == "2026Q2"
    assert result["display_quarter"] == "2026Q1"
    assert result["fetched_count"] == 0
    assert meta["target_quarter"] == "2026Q2"
    assert meta["display_quarter"] == "2026Q1"
    assert meta["display_record_count"] == 1
    assert records[0]["quarter"] == "2026Q1"


def test_update_financial_report_cache_records_failure_in_meta(tmp_path: Path) -> None:
    financial_cache = tmp_path / "financial-report-cache.json"
    save_records(
        [
            {
                "event_type": "financial_report",
                "company_id": "4739",
                "quarter": "2026Q1",
                "event_time": "2026-05-14T17:30:33",
                "detected_at": "2026-05-14T17:31:00+08:00",
                "detail_payload": {"TYPEK": "sii"},
            }
        ],
        financial_cache,
    )
    dashboard = make_dashboard(
        crawler=FailingFinancialReportCrawler(),
        financial_report_output_path=financial_cache,
        financial_report_target_quarter="2026Q1",
        financial_report_lookback_days=1,
    )

    with pytest.raises(RuntimeError):
        dashboard.update_financial_report_cache(reference_date=date(2026, 5, 14))

    meta = main_module.load_financial_report_cache_meta(financial_cache)
    assert meta["target_quarter"] == "2026Q1"
    assert meta["display_quarter"] == "2026Q1"
    assert meta["degraded"] is True
    assert meta["fetch_error_count"] == 1
    assert meta["last_error"].startswith("RuntimeError:")
    assert main_module.json.loads(financial_cache.read_text(encoding="utf-8"))[0]["company_id"] == "4739"


def test_concurrent_manual_and_scheduled_updates_share_cooldown(tmp_path: Path) -> None:
    started = Event()
    release = Event()
    second_started = Event()

    class BlockingCrawler(FakeCrawler):
        def fetch_latest_incremental(self, existing_records, *, max_items=0, market):
            started.set()
            assert release.wait(timeout=5)
            return super().fetch_latest_incremental(existing_records, max_items=max_items, market=market)

    crawler = BlockingCrawler()
    dashboard = make_dashboard(range_cache_file=tmp_path / "range.json", crawler=crawler)

    def manual_update():
        second_started.set()
        return dashboard.update_latest_cache()

    with ThreadPoolExecutor(max_workers=2) as pool:
        scheduled = pool.submit(dashboard.update_latest_cache)
        try:
            assert started.wait(timeout=5)
            manual = pool.submit(manual_update)
            assert second_started.wait(timeout=5)
        finally:
            release.set()
        assert scheduled.result(timeout=5)["skipped"] is False
        assert manual.result(timeout=5)["reason"] == "cooldown"
    assert len(crawler.calls) == 2  # one fetch per market, not two competing writes


def test_update_latest_cache_merges_and_persists_eps_metrics(tmp_path: Path) -> None:
    cache_file = tmp_path / "range-cache.json"
    save_records(
        [
            {
                "company_id": "1435",
                "company_name": "中福",
                "spoke_date": "2026-06-26",
                "spoke_time": "15:02:00",
                "subject": "公告本公司115年5月份自結合併損益",
                "detail_payload": {"TYPEK": "sii"},
                "detail": {
                    "fields": {},
                    "description": """
期間              (月)                 (季)
                  115年05月            115年第1季
每股盈餘           -0.15               -0.08
""",
                },
            },
            {
                "company_id": "2017",
                "company_name": "官田鋼",
                "spoke_date": "2026-06-29",
                "spoke_time": "14:46:58",
                "subject": "公告本公司115年5月自結合併損益",
                "detail_payload": {"TYPEK": "all"},
                "detail": {
                    "fields": {},
                    "description": """
期間              (月)                 (累計)
                  115年05月            115年1-5月
每股盈餘           -0.05               -0.19
""",
                },
            },
        ],
        cache_file,
    )
    crawler = FakeCrawler()
    dashboard = DashboardServer(
        crawler=crawler,
        max_items=0,
        refresh_seconds=180,
        output_path=DEFAULT_OUTPUT_PATH,
        previous_output_path=DEFAULT_PREVIOUS_OUTPUT_PATH,
        mode=MODE_RECENT_FINANCIAL,
        category=CATEGORY_FINANCIAL_SELF_REPORT,
        range_cache_file=cache_file,
        update_min_interval_seconds=300,
    )

    result = dashboard.update_latest_cache()
    records, source = dashboard._get_recent_financial_records()

    assert result["ok"] is True
    assert result["source"] == "MOPS realtime endpoint (sii+otc)"
    assert result["meta_file"] == str(main_module.range_cache_meta_path(cache_file))
    assert crawler.calls == [
        {"max_items": 0, "market": "sii"},
        {"max_items": 0, "market": "otc"},
    ]
    assert result["new_count"] == 4
    assert {record["company_id"] for record in records} == {"1435", "1529", "2017", "3036", "3163", "4716"}
    record_by_code = {record["company_id"]: record for record in records}
    assert record_by_code["4716"]["financial_signal_kind"] == "attention_financial_eps"
    assert record_by_code["1529"]["financial_signal_kind"] == "self_profit_without_eps"
    assert record_by_code["1529"]["eps_metrics"]["has_eps"] is False
    assert record_by_code["3036"]["financial_signal_kind"] == "monthly_self_revenue"
    assert record_by_code["3036"]["is_monthly_self_revenue"] is True
    saved_records = dashboard._load_offline_records(cache_file)
    saved_2017 = next(record for record in saved_records if record["company_id"] == "2017")
    assert saved_2017["detail_payload"]["TYPEK"] == "sii"
    meta = main_module.load_range_cache_meta(cache_file)
    assert meta["last_error"] is None
    assert meta["last_success_at"] == result["updated_at"]
    assert meta["record_count"] == len(saved_records)
    assert meta["newest_spoke_at"].startswith("2026-06-29T15:02:29")
    assert "MOPS 即時重大訊息 + 持久化快取" in source
    assert "range cache:" not in source


def test_update_request_requires_token_by_default(monkeypatch) -> None:
    monkeypatch.delenv(UPDATE_TOKEN_ENV, raising=False)

    assert is_update_request_authorized({}, {}, "127.0.0.1") is False
    assert (
        is_update_request_authorized(
            {},
            {},
            "127.0.0.1",
            allow_unprotected_local_update=True,
        )
        is True
    )


def test_update_request_accepts_bearer_token(monkeypatch) -> None:
    monkeypatch.setenv(UPDATE_TOKEN_ENV, "secret-token")

    assert (
        is_update_request_authorized(
            {"Authorization": "Bearer secret-token"},
            {},
            "203.0.113.1",
        )
        is True
    )
    assert (
        is_update_request_authorized(
            {"Authorization": "Bearer wrong-token"},
            {},
            "203.0.113.1",
        )
        is False
    )
