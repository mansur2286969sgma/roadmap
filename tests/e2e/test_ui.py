"""Browser smoke test of every view. Runs only when E2E_BASE_URL points to a live server.

CI starts the app with ADMIN_TOKEN=e2e-token and seeded synthetic data.
Locally:  pip install playwright && playwright install chromium
          E2E_BASE_URL=http://localhost:8000 E2E_ADMIN_TOKEN=... pytest tests/e2e
"""

import json
import os

import pytest

BASE = os.getenv("E2E_BASE_URL")
TOKEN = os.getenv("E2E_ADMIN_TOKEN", "e2e-token")  # E2E_CHROMIUM: optional browser binary
pytestmark = pytest.mark.skipif(not BASE, reason="Set E2E_BASE_URL to run browser tests")

FAKE_DETECTION = {
    "status": "success",
    "detected_count": 1,
    "annotated_image": None,
    "defects": [
        {
            "defect_type": "pothole",
            "raw_class": "pothole",
            "severity": 4,
            "confidence": 0.88,
            "bbox": {"x": 1, "y": 2, "width": 120, "height": 60},
        }
    ],
}


@pytest.fixture
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("E2E_CHROMIUM") or None)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900}, accept_downloads=True
        )
        context.route("https://tile.openstreetmap.org/**", lambda route: route.abort())
        context.route(
            "**/detect/preview",
            lambda route: route.fulfill(
                status=200, content_type="application/json", body=json.dumps(FAKE_DETECTION)
            ),
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept(TOKEN))
        page.goto(BASE)
        page.wait_for_selector(".urgent-item")
        yield page
        assert errors == []
        browser.close()


def go(page, view):
    page.evaluate(f"location.hash = '{view}'")
    page.wait_for_selector(f"#view-{view}.active")


def test_map_and_defect_card(page):
    assert "на карте" in page.text_content("#map-count")
    page.click("[data-kind=pothole]")
    page.click("[data-layer=heat]")
    assert page.locator(".heat-legend").count() == 1
    page.click("[data-layer=points]")
    page.click(".urgent-item >> nth=0")
    page.wait_for_selector("#defect-detail h2")
    assert "#" in page.text_content("#defect-detail h2")


def test_registry_search_sort_and_export_link(page):
    go(page, "priorities")
    page.fill("#table-search", "1")
    assert int(page.text_content("#table-count")) > 0
    page.click("[data-sort=estimated_cost]")
    assert page.get_attribute("th:has([data-sort=estimated_cost])", "aria-sort") == "descending"
    page.select_option("#table-status", "new")
    assert page.get_attribute("#export-csv", "href") == "/defects/export.csv?status=new"


def test_planner_experiments_and_scenarios(page):
    go(page, "planner")
    page.click("#plan-form button[type=submit]")
    page.wait_for_selector(".plan-metric")
    with page.expect_download() as download:
        page.click("[data-plan-csv=main]")
    assert download.value.suggested_filename.endswith(".csv")
    page.click("#sensitivity-form button[type=submit]")
    page.wait_for_selector("#sensitivity-result .scenario")
    page.click("#comparison-form button[type=submit]")
    page.wait_for_selector("#comparison-result .comparison-plan")
    page.click("[data-scenario=severity]")
    assert "Серьёзность" in page.text_content("#scenario-caption")
    page.fill("#scenario-name", "E2E")
    page.click("#save-personal-scenario")
    assert page.locator(".saved-scenario").count() >= 1
    page.click("#plan-form button[type=submit]")
    page.click("[data-map-plan=main]")
    page.wait_for_selector("#map-plan-banner:not([hidden])")


def test_analytics(page):
    go(page, "analytics")
    page.wait_for_selector("#analytics-kpis .stat-card")
    assert page.locator("#chart-weekly .column").count() == 12
    page.hover("#chart-weekly .column >> nth=3")
    assert page.is_visible(".chart-tooltip")


def test_report_and_scanner_save(page):
    go(page, "report")
    page.click("#report-map", position={"x": 300, "y": 300})
    page.click("#report-form button[type=submit]")
    page.wait_for_selector("#report-result:has-text('принято')")
    go(page, "scanner")
    page.click("#btn-sample-img")
    page.wait_for_selector("#btn-scan:not([disabled])")
    page.click("#btn-scan")
    page.wait_for_selector("#scanner-save-section:not([hidden])")
    page.click("#btn-save-detected")
    page.wait_for_selector("#scan-save-msg:has-text('Сохранено')")


def test_status_change_asks_admin_token(page):
    go(page, "priorities")
    page.select_option("#table-status", "new")
    page.click("#priority-table .row-detail >> nth=0")
    page.wait_for_selector("#status-form")
    page.click("#status-form button[type=submit]")
    page.wait_for_selector(".history-list li")


def test_theme_toggle_is_remembered(page):
    page.click("#theme-toggle")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
