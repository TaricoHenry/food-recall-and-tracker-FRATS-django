"""Clicks through a delivery, a sale, a flag, a recall and its report in a real browser.

Run with: docker compose --profile scratch run --rm browser
"""

import os
import re
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE, OUT = "http://scratch:8000", Path("test-results")
OUT.mkdir(exist_ok=True)
# Expected refusals, and Chrome's note that it skips one header on plain http away from localhost (as this test network is).
IGNORED = ("status of 422", "status of 403", "Cross-Origin-Opener-Policy header has been ignored")


def login(browser, who, **options):
    page = browser.new_context(viewport={"width": 1360, "height": 900}, base_url=BASE, **options).new_page()
    # NFR-P5: every step runs on a 10 Mbps connection and must finish within 10 seconds.
    page.set_default_timeout(10_000)
    link = page.context.new_cdp_session(page)
    link.send("Network.enable")
    link.send("Network.emulateNetworkConditions", {
        "offline": False, "latency": 40, "downloadThroughput": 10_000_000 / 8, "uploadThroughput": 10_000_000 / 8})
    page.on("pageerror", lambda e: problems.append(f"{who}: {e}"))
    page.on("console", lambda m: problems.append(f"{who}: {m.text}") if m.type == "error" and not any(x in m.text for x in IGNORED) else None)
    page.goto("/")
    page.get_by_label("User name").fill(who)
    page.get_by_label("Password").fill(os.environ["DEMO_PASSWORD"])
    page.get_by_role("button", name="Log in").click()
    expect(page.get_by_role("heading", level=1)).to_contain_text("Hello")
    return page


def shot(page, name, **kwargs):
    page.screenshot(path=OUT / f"{name}.png", full_page=True, **kwargs)


problems = []
with sync_playwright() as p:
    browser = p.chromium.launch()
    staff, clerk, manager, officer = (login(browser, x) for x in ("warehouse", "dispatch", "manager", "recall"))

    # Receive a delivery. Choosing the product fills in its unit.
    staff.get_by_role("link", name="New receipt").first.click()
    staff.locator("#id_supplier").select_option(index=2)
    staff.locator("#id_product").select_option(label="CHK-10 Frozen Chicken 10 kg")
    expect(staff.locator("#id_unit")).to_have_value("cases")
    staff.get_by_label("Supplier batch code").fill("00099")
    staff.get_by_label("Quantity received").fill("30")
    staff.get_by_label("Expiry date").fill((date.today() + timedelta(days=5)).isoformat())
    staff.get_by_label("Delivery reference").fill("DEL-E2E")
    staff.get_by_label("Destination location").select_option(label="Georgetown")
    shot(staff, "receipt-form")
    staff.get_by_role("button", name="Confirm receipt").click()
    expect(staff.locator("#messages")).to_contain_text("added to BATCH")
    batch = re.search(r"BATCH-\d+", staff.locator("#messages").inner_text())[0]

    # Order it. The page shows what is available before confirming. Earliest expiry is reserved first.
    clerk.get_by_role("link", name="Orders", exact=True).click()
    clerk.get_by_role("link", name="New order").click()
    clerk.locator("#id_customer").select_option(index=1)
    clerk.locator("#id_location").select_option(label="Georgetown")
    clerk.locator("#id_requested_date").fill((date.today() + timedelta(days=3)).isoformat())
    clerk.get_by_label("Product").select_option(label="CHK-10 Frozen Chicken 10 kg (cases)")
    expect(clerk.locator(".hint").first).to_contain_text("cases available at Georgetown")
    clerk.get_by_label("Quantity").fill("12")
    clerk.get_by_role("button", name="Add a product").click()
    expect(clerk.locator(".order-line")).to_have_count(2)
    shot(clerk, "order-form")
    clerk.get_by_role("button", name="Confirm order").click()
    expect(clerk.locator("#lines")).to_contain_text(batch)
    order = clerk.get_by_role("heading", level=1).inner_text()
    clerk.get_by_role("link", name="Record dispatch").click()
    clerk.get_by_label(re.compile(f"sent from {batch}")).fill("7")
    shot(clerk, "dispatch-form")
    clerk.get_by_role("button", name="Confirm dispatch").click()
    expect(clerk.locator("#messages")).to_contain_text("recorded")

    # Any staff member flags it, and the rest of the order can't go out.
    staff.get_by_role("link", name="Flag a batch").click()
    staff.get_by_label("Search batches").fill("00099")
    expect(staff.locator("#rows tbody tr")).to_have_count(1)
    staff.locator("#rows").get_by_role("link", name="Flag").click()
    staff.get_by_role("button", name="Flag and hold this batch").click()
    expect(staff.locator("main")).to_contain_text("Choose the location")
    staff.locator("#id_location").select_option(label="Georgetown")
    staff.get_by_label("What is wrong").fill("Broken seals")
    staff.get_by_role("button", name="Flag and hold this batch").click()
    expect(staff.locator("#messages")).to_contain_text("on hold at every location")
    clerk.goto("/orders/?q=" + order)
    clerk.get_by_role("link", name=order).click()
    expect(clerk.locator("main")).to_contain_text("Needs reallocation")
    clerk.get_by_role("link", name="Record dispatch").click()
    expect(clerk.locator("tr.blocked")).to_contain_text("On hold")
    shot(clerk, "dispatch-blocked")

    # The manager is told about it on the page they already had open, and confirms the recall.
    manager.reload()
    expect(manager.get_by_role("link", name="Recall cases").locator(".count")).to_be_visible()
    shot(manager, "dashboard")
    manager.get_by_role("link", name="Recall cases").click()
    shot(manager, "recall-cases")
    manager.get_by_role("row", name=re.compile(batch)).get_by_role("link").first.click()
    manager.get_by_role("link", name="Decide").click()
    manager.get_by_label("Confirm the recall").check()
    manager.get_by_label("Reason").fill("Supplier confirmed")
    manager.get_by_role("button", name="Record decision").click()
    expect(manager.locator("#messages")).to_contain_text("Recall confirmed")
    shot(manager, "recall-case")

    # The recall officer traces it, adds a note, and exports the confirmed report.
    officer.get_by_label("Find a batch").fill("00099")
    officer.get_by_label("Find a batch").press("Enter")
    officer.get_by_role("link", name=batch).click()
    shot(officer, "batch")
    officer.get_by_role("link", name="Trace", exact=True).click()
    officer.get_by_label("Add a note").fill("Customer told to stop using it")
    officer.get_by_role("button", name="Save note").click()
    expect(officer.locator("#notes")).to_contain_text("Customer told")
    officer.get_by_role("button", name="Generate recall report").click()
    expect(officer.locator("#supplied")).to_contain_text(order)
    expect(officer.locator("#outstanding")).to_contain_text(order)
    officer.get_by_role("button", name="Confirm report").click()
    expect(officer.locator("main")).to_contain_text("Confirmed report")
    shot(officer, "recall-report")
    with officer.expect_download() as download:
        officer.get_by_role("link", name="Export PDF").click()
    download.value.save_as(OUT / "recall-report.pdf")
    expect(officer.locator("#messages")).to_contain_text("is ready")

    # A lost connection must not look like success.
    officer.route("**/pdf/", lambda r: r.abort())
    officer.get_by_role("link", name="Export PDF").click()
    expect(officer.locator("#messages")).to_contain_text("Nothing was saved")
    problems[:] = [x for x in problems if "ERR_FAILED" not in x]

    clerk.goto("/orders/?q=" + order)
    clerk.get_by_role("link", name=order).click()
    clerk.get_by_role("button", name="Reallocate stock").click()
    expect(clerk.locator("#messages")).to_contain_text("now uses the stock that is available")

    # Back from the order to the supplier.
    officer.goto("/orders/?q=" + order)
    officer.get_by_role("link", name=order).click()
    officer.get_by_role("link", name="Trace back").click()
    expect(officer.locator("#sources")).to_contain_text("DEL-E2E")
    shot(officer, "order-trace")

    # A draft can be deleted after a confirmation question.
    clerk.goto("/orders/new/")
    clerk.locator("#id_customer").select_option(index=1)
    clerk.locator("#id_location").select_option(label="Georgetown")
    clerk.locator("#id_requested_date").fill((date.today() + timedelta(days=3)).isoformat())
    clerk.get_by_label("Product").select_option(label="CHK-10 Frozen Chicken 10 kg (cases)")
    clerk.get_by_label("Quantity").fill("1")
    clerk.get_by_role("button", name="Save draft").click()
    clerk.once("dialog", lambda d: d.accept())
    clerk.get_by_role("button", name="Delete draft").click()
    expect(clerk.locator("#messages")).to_contain_text("deleted")

    # Save a report with its filter and open it again.
    manager.goto("/reports/stock/")
    manager.get_by_role("link", name="Save report").click()
    manager.get_by_label("Name").fill("Linden stock")
    manager.locator("#id_location").select_option(label="Linden")
    manager.get_by_role("button", name="Save report").click()
    shot(manager, "reports")
    manager.get_by_role("link", name="Linden stock").click()
    expect(manager.locator("main")).to_contain_text("Location: Linden")

    for path, name in (("/stock/", "stock"), ("/history/", "history"), ("/reports/stock/", "report-table"), ("/transfers/", "transfers")):
        manager.goto(path)
        shot(manager, name)
    phone = login(browser, "warehouse", is_mobile=True)
    phone.set_viewport_size({"width": 390, "height": 844})
    phone.goto("/")
    shot(phone, "phone-dashboard")
    phone.goto("/stock/")
    wide = phone.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert wide <= 0, f"the phone page scrolls sideways by {wide}px"
    phone.get_by_text("Menu", exact=True).click()
    expect(phone.get_by_role("link", name="Batches")).to_be_in_viewport()
    phone.screenshot(path=OUT / "phone-menu.png")
    browser.close()
assert not problems, problems
print("Browser journey passed.")
