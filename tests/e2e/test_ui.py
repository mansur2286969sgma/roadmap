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
    "detected_count": 2,
    "annotated_image": None,
    "agreement": True,
    "defects": [
        {
            "defect_type": "pothole",
            "raw_class": "pothole",
            "severity": 4,
            "severity_source": "vision",
            "reason": "Глубокая яма на половину полосы <b>x</b>",
            "scale_reference": "бордюр",
            "confidence": 0.88,
            "area_m2": 1.8,
            "bbox": {"x": 300, "y": 450, "width": 240, "height": 180},
        },
        {
            "defect_type": "pothole",
            "raw_class": "pothole",
            "severity": 3,
            "severity_source": "size",
            "confidence": 0.7,
            "bbox": {"x": 900, "y": 225, "width": 120, "height": 90},
        },
    ],
}


@pytest.fixture
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("E2E_CHROMIUM") or None)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900}, accept_downloads=True, locale="ru-RU"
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


def test_popup_stays_whole_after_zooming_out(page):
    page.click("#urgent-list .urgent-item")
    defect = page.text_content("#defect-detail h2").split("#")[1]
    page.click("#close-dialog")
    page.evaluate(
        """async (id) => {
            const { focusDefect } = await import("/static/js/views/map.js");
            await focusDefect(id);
        }""",
        int(defect),
    )
    page.wait_for_selector(".leaflet-popup")
    for _ in range(4):
        page.click(".leaflet-control-zoom-out")
        page.wait_for_timeout(450)
    popup = page.locator(".leaflet-popup-content-wrapper").bounding_box()
    city = page.locator("#city-map").bounding_box()
    assert popup["y"] >= city["y"] and popup["x"] >= city["x"]
    assert page.text_content("#map-count").endswith("на карте")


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


def photo_with_gps(path):
    from PIL import Image

    image = Image.new("RGB", (1200, 900), (95, 92, 85))
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (54.0, 52.0, 24.0)
    gps[3], gps[4] = "E", (69.0, 8.0, 60.0)
    image.save(path, "JPEG", exif=exif)
    return str(path)


def test_report_with_photo_gps_ai_and_tracking(page, tmp_path):
    go(page, "report")
    page.set_input_files("#photo-input", photo_with_gps(tmp_path / "road.jpg"))
    page.wait_for_selector("#ai-panel .detected-item")
    assert page.input_value("#report-lat").startswith("54.8733")
    assert page.input_value("#report-lon").startswith("69.15")
    assert "GPS" in page.text_content("#location-source")
    assert page.input_value("#severity") == "4"  # suggested by the (mocked) model
    assert "половину полосы <b>x</b>" in page.text_content(".detected-reason")  # escaped
    assert "бордюр" in page.text_content("#ai-status")
    assert "без оценки" in page.text_content("#ai-detections [data-box='1']")
    # Number 2 in the list is the pit outlined with number 2, at its place on the photo.
    assert page.locator("#photo-boxes .box-number").all_text_contents() == ["1", "2"]
    photo = page.locator("#photo-preview").bounding_box()
    outline = page.locator("#photo-boxes [data-box='1']").bounding_box()
    centre = (outline["x"] + outline["width"] / 2 - photo["x"]) / photo["width"]
    assert abs(centre - 0.75) < 0.01  # x = 900 of 1200
    page.hover("#ai-detections [data-box='1']")
    page.wait_for_selector("#photo-boxes .active[data-box='1']")
    page.fill("textarea[name=description]", "E2E: яма у остановки")
    # A slow server: "show on the map" must work before the map data is refreshed.
    page.evaluate(
        """() => {
            const real = window.fetch;
            window.fetch = async (url, options) => {
                if (String(url).includes("/road-condition"))
                    await new Promise((done) => setTimeout(done, 1500));
                return real(url, options);
            };
        }"""
    )
    page.click("#report-form button[type=submit]")
    page.wait_for_selector("#report-result:has-text('Фото прикреплено')")
    link = page.get_attribute("[data-copy-link]", "data-copy-link")
    # The next step: an appeal with the photo and the address typed by the person.
    page.fill("#sent-appeal [data-appeal-address]", "ул. Абая, 12 $&")
    page.press("#sent-appeal [data-appeal-address]", "Enter")  # must not send the report again
    appeal = page.input_value("#sent-appeal [data-appeal-text]")
    assert "Адрес: ул. Абая, 12 $&\n" in appeal and "4 из 5" in appeal
    assert "#track/" in link
    page.wait_for_selector("#my-reports li")
    page.click("[data-focus-defect]")
    page.wait_for_selector("#view-map.active .leaflet-popup .popup-photo")
    page.goto(BASE)
    page.wait_for_selector(".urgent-item")

    page.goto(link)
    page.wait_for_selector(".status-steps .current")
    assert page.locator("#track-body .photo-tile").count() >= 1
    assert "E2E: яма у остановки" in page.text_content("#track-body")
    page.click("#track-body [data-defect]")
    page.wait_for_selector("#defect-detail .photo-tile")


def test_without_a_grade_the_form_does_not_invent_one(page, tmp_path):
    answers = [
        {
            **FAKE_DETECTION,
            "agreement": None,
            "vision_error": "сервис Google перегружен (503)",
            "defects": [{**FAKE_DETECTION["defects"][1], "severity": 5}],
        },
        FAKE_DETECTION,
    ]
    page.route(
        "**/detect/preview",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(answers.pop(0))
        ),
    )
    go(page, "report")
    page.set_input_files("#photo-input", photo_with_gps(tmp_path / "road.jpg"))
    page.wait_for_selector("#ai-status:has-text('503')")
    assert "без оценки" in page.text_content("#ai-detections")
    assert page.input_value("#severity") == "3" and page.is_hidden("#ai-severity-hint")
    page.click("[data-ai-retry]")
    page.wait_for_selector("#ai-detections:has-text('4/5')")
    assert page.input_value("#severity") == "4"


def test_status_change_asks_admin_token(page):
    go(page, "priorities")
    page.select_option("#table-status", "new")
    page.click("#priority-table .row-detail >> nth=0")
    page.wait_for_selector("#status-form")
    page.click("#status-form button[type=submit]")
    page.wait_for_selector(".history-list li")


def test_repair_check_and_appeal(page, tmp_path):
    """Before photo from a resident, after photo from the admin, AI verdict, appeal text."""
    road = photo_with_gps(tmp_path / "road.jpg")
    with open(road, "rb") as source:
        road_bytes = source.read()
    admin = {"X-Admin-Token": TOKEN}
    api = page.request
    body = {"lat": 54.901, "lon": 69.201, "defect_type": "bump", "severity": 3}
    created = api.post(f"{BASE}/reports", data={**body, "road_class": "local"}).json()
    defect = created["defect_id"]
    upload = {"name": "a.jpg", "mimeType": "image/jpeg", "buffer": road_bytes}
    api.post(
        f"{BASE}/reports/{created['id']}/photo",
        multipart={"file": upload, "token": created["tracking_token"]},
    )
    page.goto(f"{BASE}/#defect/{defect}")
    page.click(".appeal summary")
    text = page.input_value(".appeal [data-appeal-text]")
    assert "54.90100, 69.20100" in text and "3 из 5" in text and "[улица" in text

    for status in ("confirmed", "in_progress"):
        api.patch(f"{BASE}/defects/{defect}/status", data={"status": status}, headers=admin)
    checked = []

    def check(route):
        checked.append(route.request.url)
        route.fulfill(status=200, content_type="application/json", body="{}")

    def card(route):
        answer = route.fetch()
        detail = answer.json()
        for photo in detail["photos"]:
            if photo["kind"] == "after" and checked:
                photo.update(verdict="fixed", verdict_note="Ровная <b>заплатка</b>")
        route.fulfill(response=answer, json=detail)

    page.route("**/photos/*/check", check)
    page.route(f"**/defects/{defect}", card)
    page.evaluate("t => localStorage.setItem('road-priority.admin-token', t)", TOKEN)
    page.goto("about:blank")
    page.goto(f"{BASE}/#defect/{defect}")
    page.set_input_files("#after-photo-form input[type=file]", road)
    page.click("#after-photo-form button")
    page.wait_for_selector(".repair-check.good")
    assert "Ровная <b>заплатка</b>" in page.text_content(".repair-check")
    assert len(checked) == 1


def test_home_shows_the_last_repair_only_when_there_is_one(page):
    assert page.is_visible("#budget-teaser") and page.is_hidden("#repair-card")
    picture = "/static/sample_pothole.jpg"
    repair = {
        "defect_id": 7,
        "defect_type": "pothole",
        "before_url": picture,
        "after_url": picture,
        "days": 21,
    }

    def stats(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "latest_repair": repair})

    page.route("**/stats", stats)
    page.reload()
    page.wait_for_selector("#repair-card")
    assert page.is_hidden("#budget-teaser")
    assert "Яма #7: отремонтировано за 21 день" in page.text_content("#repair-card")
    page.focus("#repair-card input")
    page.keyboard.press("Home")
    clip = "getComputedStyle(document.querySelector('.repair-after')).clipPath"
    assert page.evaluate(clip) == "inset(0px 0px 0px 0%)"


def test_theme_toggle_is_remembered(page):
    page.click("#theme-toggle")
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    page.reload()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"


def test_coordinates_input_moves_map_and_marker_can_be_dragged(page, tmp_path):
    go(page, "report")
    parsed = page.evaluate(
        """async () => {
            const { parseCoordinates } = await import("/static/js/views/report.js");
            return ["54.8733, 69.15", "54,8733; 69,15", "54.8733° N, 69.15° E", "oops"]
                .map((text) => parseCoordinates(text));
        }"""
    )
    assert parsed[:3] == [{"lat": 54.8733, "lon": 69.15}] * 3
    assert parsed[3] is None

    page.fill("#coords-input", "54.8900, 69.1300")
    page.press("#coords-input", "Enter")
    assert page.input_value("#report-lat") == "54.890000"
    marker = page.locator("#report-map .leaflet-marker-icon")
    box, area = marker.bounding_box(), page.locator("#report-map").bounding_box()
    assert abs(box["x"] + box["width"] / 2 - (area["x"] + area["width"] / 2)) < 3

    page.set_input_files("#photo-input", photo_with_gps(tmp_path / "road.jpg"))
    page.wait_for_selector("#report-map .photo-pin img")
    marker.scroll_into_view_if_needed()
    box = marker.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + 25
    page.mouse.move(x, y)
    page.mouse.down()
    for step in range(1, 11):
        page.mouse.move(x + 12 * step, y + 5 * step)
    page.mouse.up()
    assert "передвинут" in page.text_content("#location-source")
    assert page.input_value("#report-lat") != "54.873333"


def test_cost_preview_and_road_condition(page):
    go(page, "report")
    page.wait_for_selector("#cost-preview:not([hidden])")
    before = page.inner_text("#cost-preview strong")
    page.fill("#report-area", "20")
    page.wait_for_function(
        "old => document.querySelector('#cost-preview strong').textContent !== old", arg=before
    )
    page.select_option("#report-type", "manhole")
    assert not page.is_visible("#report-area")
    go(page, "analytics")
    page.wait_for_selector(".zone-row")
    page.locator(".zone-row").first.click()
    page.wait_for_selector("#city-map .leaflet-popup .grade-badge")
    assert "Участков" in page.inner_text("#map-count")


def attach_photo(page, tmp_path):
    from PIL import Image

    photo = tmp_path / "road.jpg"
    Image.new("RGB", (1200, 900), (90, 90, 90)).save(photo)
    go(page, "report")
    page.set_input_files("#photo-input", str(photo))
    page.wait_for_selector(".detected-item")


def test_another_recognised_defect_can_fill_the_form(page, tmp_path):
    attach_photo(page, tmp_path)
    assert page.input_value("#severity") == "4"
    assert page.input_value("#report-area") == "1.8"
    page.click('[data-pick="1"]')
    assert "№2" in page.text_content("#ai-status")
    assert page.input_value("#severity") == "3"
    assert page.input_value("#report-area") == ""
    page.click('[data-pick="0"]')
    assert page.input_value("#severity") == "4"


def test_administrator_deletes_spam(page):
    spam = {"lat": 54.95, "lon": 69.3, "defect_type": "bump", "severity": 1, "road_class": "local"}
    created = page.request.post(f"{BASE}/reports", data=spam).json()
    page.evaluate(f"localStorage.setItem('road-priority.admin-token', '{TOKEN}')")
    page.goto("about:blank")
    page.goto(f"{BASE}/#defect/{created['defect_id']}")
    page.click("#delete-defect")
    page.wait_for_selector("#notice.success")
    assert page.request.get(f"{BASE}/defects/{created['defect_id']}").status == 404


def test_phone_layout(page):
    page.set_viewport_size({"width": 360, "height": 740})
    for view in ("map", "report", "priorities", "planner", "analytics"):
        page.click(f'.nav-item[data-view="{view}"]')
        page.wait_for_selector(f"#view-{view}.active")
        page.wait_for_timeout(300)
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        assert wide <= 0, f"{view} is {wide}px wider than the screen"
    page.click(".topbar .about-link")
    page.wait_for_selector("#view-about.active")
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0


def test_about_explains_the_score_with_a_real_defect(page):
    page.click(".about-link")
    page.wait_for_selector("#about-example .factor-row")
    assert page.locator("#about-example .factor-row").count() == 4
    page.click("#about-example [data-defect]")
    page.wait_for_selector("#defect-detail h2")


def test_home_opens_at_the_top(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("about:blank")
    page.goto(f"{BASE}/#map")
    page.wait_for_selector(".urgent-item")
    page.wait_for_timeout(300)
    assert page.evaluate("scrollY") == 0


RUSSIAN_LEFT = """() => {
  const left = new Set(), russian = /[а-яё]/i;
  // What residents wrote and the appeal to the city stay in their language.
  const skip = "[data-original], script, textarea, .report-notes, .detected-item, #ai-status";
  const walker = document.createTreeWalker(document.body, 5);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const element = node.nodeType === 3 ? node.parentElement : node;
    if (element.closest(skip)) continue;
    if (node.nodeType === 3 && russian.test(node.data)) left.add(node.data.trim());
    if (node.nodeType === 1)
      for (const name of ["placeholder", "aria-label", "title", "alt"])
        if (russian.test(node.getAttribute(name) || "")) left.add(node.getAttribute(name));
  }
  if (russian.test(document.title)) left.add(document.title);
  return [...left].filter((text) => !text.includes("SYNTHETIC") && !text.includes("Абая"));
}"""


def test_english_version_has_no_russian_left(page, tmp_path):
    page.click("#lang-toggle")
    page.wait_for_selector("html[lang=en] .urgent-item")
    left = {}

    def check(name):
        page.wait_for_timeout(500)
        if found := page.evaluate(RUSSIAN_LEFT):
            left[name] = found

    assert page.title() == "City map — Road Priority"
    check("map")
    page.click(".urgent-item >> nth=0")
    page.wait_for_selector("#defect-detail h2")
    check("card")
    page.keyboard.press("Escape")
    go(page, "priorities")
    check("priorities")
    go(page, "planner")
    page.click("#plan-form button[type=submit]")
    page.wait_for_selector("#plan-result:not([hidden])")
    page.click("#comparison-form button[type=submit]")
    page.click("#sensitivity-form button[type=submit]")
    check("planner")
    go(page, "analytics")
    check("analytics")
    go(page, "about")
    check("about")
    attach_photo(page, tmp_path)
    check("report")
    page.fill("#coords-input", "51.16, 71.47")  # Astana: an error message of the server
    page.click("#coords-form button")
    page.click("#report-form button[type=submit]")
    page.wait_for_selector("#notice:not([hidden])")
    assert "km from Petropavl" in page.text_content("#notice")
    assert left == {}

    page.click("#lang-toggle")
    page.wait_for_selector("html[lang=ru]")
