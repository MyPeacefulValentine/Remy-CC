import base64
import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import Page

REMY_SRC = Path(__file__).resolve().parent.parent / "remy-src"
spec_config = importlib.util.spec_from_file_location("remy_config", REMY_SRC / "remy_config.py")
assert spec_config and spec_config.loader
remy_config = importlib.util.module_from_spec(spec_config)
sys.modules["remy_config"] = remy_config
spec_config.loader.exec_module(remy_config)

spec = importlib.util.spec_from_file_location("config_ui", REMY_SRC / "config_ui.py")
assert spec and spec.loader
config_ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config_ui)

FAKE_SECRET = "browser-test-secret-marker"


class _UpstreamHandler(BaseHTTPRequestHandler):
    response_status = 200
    response_body = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
    requests = []
    release_response: threading.Event | None = None

    def log_message(self, format, *args):
        _ = format, args

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        type(self).requests.append({"headers": dict(self.headers), "body": body})
        release_response = _UpstreamHandler.release_response
        if release_response is not None:
            release_response.wait(5)
        self.send_response(type(self).response_status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(type(self).response_body)))
        self.end_headers()
        self.wfile.write(type(self).response_body)


@pytest.fixture
def app_servers(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.delenv('REMY_CC_HOME', raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home if cls else home))
    monkeypatch.setattr(config_ui.Path, "home", classmethod(lambda cls: home if cls else home))
    for key in remy_config.FIELD_SPECS:
        monkeypatch.delenv(key, raising=False)
    remy_config.save_config(
        home / ".claude" / "remy-config.json",
        {"REMY_LANG": "en"},
    )

    _UpstreamHandler.requests = []
    _UpstreamHandler.release_response = None
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), _UpstreamHandler)
    upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    upstream_thread.start()

    config_ui.ConfigHandler.html_path = REMY_SRC / "config_ui.html"
    config_ui.ConfigHandler.mode = "global"
    config_ui.ConfigHandler.target_path = None
    config_ui.ConfigHandler.project_root = None
    config_ui.ConfigHandler.session_token = "browser-session-token"
    config_ui.ConfigHandler.test_lock = threading.Lock()
    with config_ui.ConfigHandler.activity_lock:
        config_ui.ConfigHandler.active_requests = 0
    app = ThreadingHTTPServer(("127.0.0.1", 0), config_ui.ConfigHandler)
    app_port = app.server_address[1]
    config_ui.ConfigHandler.server_ref = app
    config_ui.ConfigHandler.expected_authority = f"127.0.0.1:{app_port}"
    config_ui.ConfigHandler.expected_origin = f"http://127.0.0.1:{app_port}"
    app_thread = threading.Thread(target=app.serve_forever, daemon=True)
    app_thread.start()

    yield {
        "app_url": f"http://127.0.0.1:{app_port}",
        "upstream_url": f"http://127.0.0.1:{upstream.server_address[1]}/v1/chat/completions",
        "home": home,
    }

    app.shutdown()
    app.server_close()
    app_thread.join(5)
    upstream.shutdown()
    upstream.server_close()
    upstream_thread.join(5)


def _open_sidebar_page(page, *, mode="global", read_only=False):
    # No server, home directory or installed CLI: render the page against synthetic responses.
    config = {"registry": config_ui.PARAM_REGISTRY, "groups": config_ui.GROUPS,
              "mode": mode, "lang": "en", "read_only": read_only}
    mock = """<script>
      window.calls=[];
      window.state={enabled:false,available:true,reason:""};
      window.fetch=async function(path,options){
        if(path==="/api/config")return {ok:true,json:async()=>(CONFIG)};
        if(path==="/api/heartbeat")return {ok:true};
        const payload=JSON.parse(options.body);
        window.calls.push([path,payload,options.headers["X-Remy-Session"]]);
        if(path==="/api/sidebar"){
          if(window.fail)return {ok:false,json:async()=>({status:"error",message:"private-detail"})};
          window.state={enabled:payload.enabled,available:false,reason:"missing_python"};
        }
        return {ok:true,json:async()=>({status:"ok",...window.state})};
      };
    </script>""".replace("CONFIG", json.dumps(config))
    html = (REMY_SRC / "config_ui.html").read_text(encoding="utf-8")
    html = html.replace(config_ui.SESSION_TOKEN_PLACEHOLDER, '"sidebar-test"')
    html = html.replace("<body>", "<body>" + mock)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("data:text/html;charset=utf-8;base64," + base64.b64encode(html.encode()).decode())
    assert not errors


def test_sidebar_toggle_preserves_draft_and_handles_unavailable(page: Page):
    _open_sidebar_page(page)
    page.locator("#p-REMY_LLM_MODEL").fill("unsaved-model")
    assert page.evaluate("window.calls") == []
    page.locator('#group-nav [data-group="system"]').click()
    switch = page.locator("#sidebar-switch")
    switch.wait_for()
    assert page.locator("#sidebar-control label").inner_text() == "Session Sidebar (Preview)"
    assert "locally" in page.locator("#sidebar-desc").inner_text()
    switch.click()
    assert switch.get_attribute("aria-checked") == "true" and switch.is_enabled()
    assert "Python" in page.locator("#sidebar-note").inner_text()
    page.locator("#lang-btn").click()
    assert "下次启动 Claude Code" in page.locator("#sidebar-desc").inner_text()
    switch.click()
    assert switch.get_attribute("aria-checked") == "false" and switch.is_disabled()
    assert page.evaluate("window.calls") == [
        ["/api/sidebar/status", {}, "sidebar-test"],
        ["/api/sidebar", {"enabled": True}, "sidebar-test"],
        ["/api/sidebar", {"enabled": False}, "sidebar-test"],
    ]
    page.locator('#group-nav [data-group="llm_api"]').click()
    assert page.locator("#p-REMY_LLM_MODEL").input_value() == "unsaved-model"
    page.locator("#save-btn").click()
    assert page.evaluate("window.calls.slice(3)") == [[
        "/api/save", {"values": {"REMY_LLM_MODEL": "unsaved-model"}, "clear_secrets": [], "reset_mode": "none"},
        "sidebar-test",
    ]]


def test_sidebar_failed_change_rechecks_without_replay(page: Page):
    _open_sidebar_page(page)
    page.locator("#search-input").fill("会话侧栏")
    page.evaluate("window.fail=true")
    page.locator("#sidebar-switch").click()
    assert "Could not confirm" in page.locator("#sidebar-note").inner_text()
    assert "private-detail" not in page.locator("#sidebar-control").inner_text()
    page.locator("#sidebar-refresh").click()
    assert page.locator("#sidebar-switch").is_enabled()
    assert page.evaluate("window.calls.map(c=>c[0])") == ["/api/sidebar/status", "/api/sidebar", "/api/sidebar/status"]
    assert page.locator("#save-btn").is_disabled()


@pytest.mark.parametrize("mode", ["global", "project"])
def test_sidebar_not_writable_outside_editable_global(page: Page, mode):
    _open_sidebar_page(page, mode=mode, read_only=mode == "global")
    page.locator('#group-nav [data-group="system"]').click()
    if mode == "project":
        assert page.locator("#sidebar-control").count() == 0
        assert page.evaluate("window.calls") == []
    else:
        page.locator("#sidebar-switch").wait_for()
        assert page.locator("#sidebar-switch").is_disabled()


def test_global_connection_ui_preserves_draft_and_reports_success(page: Page, app_servers):
    unexpected_requests = []
    page.on("request", lambda request: unexpected_requests.append(request.url) if not request.url.startswith("http://127.0.0.1:") else None)
    page_errors = []
    console_errors = []
    page.on("pageerror", lambda error: page_errors.append(str(error)))
    page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)

    response = page.goto(app_servers["app_url"])
    assert response is not None
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]

    page.locator("#p-REMY_LLM_API_KEY").fill(FAKE_SECRET)
    page.locator("#p-REMY_LLM_BASE_URL").fill(app_servers["upstream_url"])
    page.locator("#p-REMY_LLM_MODEL").fill("browser-model")
    assert page.locator("#save-btn").is_enabled()

    page.locator("#llm-test-btn").click()
    page.locator("#llm-test-result.success").wait_for()
    assert page.locator("#llm-test-result").get_attribute("role") == "status"
    assert page.locator("#llm-test-result").get_attribute("aria-live") == "polite"
    assert "Connection succeeded" in page.locator("#llm-test-result").inner_text()
    assert page.locator("#p-REMY_LLM_API_KEY").input_value() == FAKE_SECRET
    assert page.locator("#p-REMY_LLM_BASE_URL").input_value() == app_servers["upstream_url"]
    assert page.locator("#p-REMY_LLM_MODEL").input_value() == "browser-model"
    assert page.locator("#save-btn").is_enabled()
    assert _UpstreamHandler.requests[0]["headers"]["Authorization"] == "Bearer " + FAKE_SECRET
    assert FAKE_SECRET not in _UpstreamHandler.requests[0]["body"].decode("utf-8")

    page.locator("#p-REMY_LLM_MODEL").fill("changed-model")
    assert page.locator("#llm-test-result").inner_text() == ""
    assert page_errors == []
    assert console_errors == []
    assert unexpected_requests == []


def test_error_state_uses_alert_and_keeps_draft(page: Page, app_servers):
    _UpstreamHandler.response_status = 401
    try:
        page.goto(app_servers["app_url"])
        page.locator("#p-REMY_LLM_API_KEY").fill(FAKE_SECRET)
        page.locator("#p-REMY_LLM_BASE_URL").fill(app_servers["upstream_url"])
        page.locator("#p-REMY_LLM_MODEL").fill("browser-model")
        page.locator("#llm-test-btn").click()
        result = page.locator("#llm-test-result.error")
        result.wait_for()
        assert result.get_attribute("role") == "alert"
        assert result.get_attribute("aria-live") == "polite"
        assert "Authentication failed" in result.inner_text()
        assert "HTTP 401" in result.inner_text()
        assert page.locator("#p-REMY_LLM_API_KEY").input_value() == FAKE_SECRET
    finally:
        _UpstreamHandler.response_status = 200


def test_project_mode_has_no_connection_test(page: Page, app_servers):
    config_ui.ConfigHandler.mode = "project"
    page.set_viewport_size({"width": 1024, "height": 768})
    page.goto(app_servers["app_url"])
    assert page.locator("#llm-test-btn").count() == 0
    assert page.locator("#p-REMY_LLM_API_KEY").count() == 0
    header_spacing = page.evaluate(
        """() => {
            const pill = document.querySelector('.scope-pill').getBoundingClientRect();
            const title = document.querySelector('h1').getBoundingClientRect();
            const mode = document.querySelector('#mode-tag').getBoundingClientRect();
            return [pill.left - title.right, mode.left - pill.right];
        }"""
    )
    assert min(header_spacing) >= 8
    field = page.locator('.param[data-key="REMY_LLM_BASE_URL"]')
    switch = field.locator('[role="switch"]')
    switch_box = switch.bounding_box()
    assert switch_box is not None and switch_box["width"] >= 44 and switch_box["height"] >= 44
    assert switch.get_attribute("aria-checked") == "false"
    assert page.locator("#p-REMY_LLM_BASE_URL").is_disabled()
    switch.press("Space")
    assert switch.get_attribute("aria-checked") == "true"
    assert page.locator("#p-REMY_LLM_BASE_URL").is_enabled()
    assert page.locator("#save-btn").is_enabled()


def test_reduced_motion_disables_spinner_animation(page: Page, app_servers):
    page.emulate_media(reduced_motion="reduce")
    page.goto(app_servers["app_url"])
    page.locator("#p-REMY_LLM_API_KEY").fill(FAKE_SECRET)
    page.locator("#p-REMY_LLM_BASE_URL").fill(app_servers["upstream_url"])
    page.locator("#p-REMY_LLM_MODEL").fill("browser-model")
    release_response = threading.Event()
    _UpstreamHandler.release_response = release_response
    page.locator("#llm-test-btn").click()
    page.locator(".llm-test-spinner").wait_for()
    for selector in (
        "#save-btn", "#reset-btn", "#clear-all-btn", "#exit-btn", "#lang-btn",
        "#llm-test-btn", "#p-REMY_LLM_API_KEY", "#p-REMY_LLM_BASE_URL", "#p-REMY_LLM_MODEL",
    ):
        assert page.locator(selector).is_disabled()
    assert page.locator("#llm-test-result").get_attribute("role") == "status"
    assert page.locator("#llm-test-result").get_attribute("aria-live") == "polite"
    animation = page.locator(".llm-test-spinner").evaluate("element => getComputedStyle(element).animationName")
    assert animation == "none"
    release_response.set()
    page.locator("#llm-test-result.success").wait_for()
    _UpstreamHandler.release_response = None


def test_reduced_motion_disables_decorative_transforms(page: Page, app_servers):
    page.emulate_media(reduced_motion="reduce")
    page.goto(app_servers["app_url"])
    page.locator("#p-REMY_LLM_MODEL").fill("reduced-motion-model")
    save = page.locator("#save-btn")
    box = save.bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] - 2, box["y"] + box["height"] / 2)
    assert save.evaluate("el => getComputedStyle(el).transform") == "none"
    assert save.evaluate("el => getComputedStyle(el).getPropertyValue('--mx')") == ""
    save.evaluate("el => el.classList.add('is-busy')")
    shimmer = save.evaluate(
        """el => {
            const style = getComputedStyle(el, '::after');
            return [style.animationName, style.opacity];
        }"""
    )
    assert shimmer == ["none", "0"]

    page.locator('#group-nav button[data-group="system"]').click()
    select = page.locator('.param[data-key="REMY_LANG"] .sel-btn')
    select.click()
    assert page.locator('.param[data-key="REMY_LANG"] .sel-list').evaluate(
        "el => getComputedStyle(el).transform"
    ) == "none"


def test_desktop_search_navigation_and_advanced_folding(page: Page, app_servers):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(app_servers["app_url"])

    assert page.locator("#group-nav").is_visible()
    assert not page.locator("#drawer-btn").is_visible()
    assert page.locator('#group-nav button[data-group="llm_api"]').get_attribute("aria-current") == "page"
    assert page.locator("#p-REMY_LLM_API_KEY").count() == 1
    assert page.locator("#p-REMY_LANG").count() == 0
    assert page.locator("#p-REMY_LLM_RETRY_LIMIT").count() == 0

    page.locator('.group[data-group="llm_api"] .btn-advanced').click()
    assert page.locator("#p-REMY_LLM_RETRY_LIMIT").count() == 1
    page.locator('.group[data-group="llm_api"] .btn-advanced').click()
    assert page.locator("#p-REMY_LLM_RETRY_LIMIT").count() == 0

    page.locator("#search-input").fill("Interface Language")
    assert page.locator("#p-REMY_LANG").count() == 1
    assert page.locator('.group[data-group="search-results"]').count() == 1
    assert page.locator("#search-count").inner_text() != ""

    page.locator("#search-input").fill("zzz-no-match-query")
    assert page.locator("#search-empty.show").count() == 1
    assert "zzz-no-match-query" in page.locator("#search-empty-msg").inner_text()
    page.locator("#search-clear-btn").click()
    assert page.locator("#search-empty.show").count() == 0
    assert page.evaluate("document.activeElement.id") == "search-input"
    assert page.locator("#p-REMY_LANG").count() == 0
    assert page.locator("#p-REMY_LLM_API_KEY").count() == 1

    page.locator("#search-input").fill("timeline")
    assert page.locator("#p-REMY_TIMELINE_INJECT_MODE").count() == 1
    page.locator("#search-input").press("Escape")
    assert page.locator("#search-input").input_value() == ""
    assert page.evaluate("document.activeElement.id") == "search-input"

    page.locator('#group-nav button[data-group="system"]').click()
    assert page.locator('#group-nav button[data-group="system"]').get_attribute("aria-current") == "page"
    assert page.locator("#p-REMY_LANG").count() == 1
    assert page.locator("#p-REMY_LLM_API_KEY").count() == 0


def test_desktop_shell_geometry_is_stable_at_page_bottom(page: Page, app_servers):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(app_servers["app_url"])

    def geometry():
        return page.evaluate(
            """() => {
                const nav = document.querySelector('#group-nav').getBoundingClientRect();
                const bar = document.querySelector('#actionbar').getBoundingClientRect();
                const main = document.querySelector('.config-main').getBoundingClientRect();
                const pill = document.querySelector('.scope-pill').getBoundingClientRect();
                const header = document.querySelector('header').getBoundingClientRect();
                const badge = document.querySelector('.logo-badge').getBoundingClientRect();
                const logo = document.querySelector('#logo').getBoundingClientRect();
                return {
                    navTop: nav.top,
                    navBottom: nav.bottom,
                    barTop: bar.top,
                    navRight: nav.right,
                    mainLeft: main.left,
                    mainWidth: main.width,
                    pillCenter: pill.left + pill.width / 2,
                    headerCenter: header.left + header.width / 2,
                    badgeSize: [badge.width, badge.height],
                    logoSize: [logo.width, logo.height],
                    navPosition: getComputedStyle(document.querySelector('#group-nav')).position,
                    exitBackground: getComputedStyle(document.querySelector('#exit-btn')).backgroundColor,
                };
            }"""
        )

    top = geometry()
    assert top["navPosition"] == "fixed"
    assert abs(top["pillCenter"] - top["headerCenter"]) <= 1
    assert 11 <= top["barTop"] - top["navBottom"] <= 13
    assert top["mainLeft"] >= top["navRight"]
    assert 800 <= top["mainWidth"] <= 860
    assert top["badgeSize"] == [30, 30]
    assert top["logoSize"] == [28, 28]
    assert top["exitBackground"] != "rgba(0, 0, 0, 0)"
    assert page.locator(".card-title").count() == 0

    page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
    page.wait_for_function("window.scrollY > 0")
    bottom = geometry()
    assert abs(bottom["navTop"] - 74) <= 1
    assert 11 <= bottom["barTop"] - bottom["navBottom"] <= 13
    assert bottom["mainLeft"] >= bottom["navRight"]


def test_reset_actions_are_separate_from_save(page: Page, app_servers):
    page.goto(app_servers["app_url"])
    assert not page.locator("#clear-all-btn").is_visible()
    page.locator("#reset-label").click()
    assert page.locator("#clear-all-btn").is_visible()
    page.locator("#search-input").click()
    assert not page.locator("#reset-btn").is_visible()


def test_rendered_controls_have_labels_and_text_contrast(page: Page, app_servers):
    page.goto(app_servers["app_url"])
    nav_items = page.locator("#group-nav .nav-item")
    for index in range(nav_items.count()):
        nav_items.nth(index).click()
        controls = page.locator("#groups input[id], #groups select[id]")
        for control_index in range(controls.count()):
            control_id = controls.nth(control_index).get_attribute("id")
            assert control_id
            assert page.locator(f'label[for="{control_id}"]').count() == 1

    contrast = page.evaluate(
        """() => {
            const root = getComputedStyle(document.documentElement);
            const parse = value => {
                const hex = value.trim().replace('#', '');
                return [0, 2, 4].map(i => parseInt(hex.slice(i, i + 2), 16) / 255);
            };
            const luminance = value => {
                const rgb = parse(value).map(c => c <= .04045 ? c / 12.92 : Math.pow((c + .055) / 1.055, 2.4));
                return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2];
            };
            const foreground = luminance(root.getPropertyValue('--c-txt4'));
            const background = luminance(root.getPropertyValue('--c-pri-soft'));
            return (Math.max(foreground, background) + .05) / (Math.min(foreground, background) + .05);
        }"""
    )
    assert contrast >= 4.5


def test_custom_select_layers_above_next_field(page: Page, app_servers):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(app_servers["app_url"])
    page.locator('#group-nav button[data-group="system"]').click()

    field = page.locator('.param[data-key="REMY_LANG"]')
    button = field.locator(".sel-btn")
    button.click()
    page.wait_for_timeout(250)
    listbox = field.locator(".sel-list")
    next_field = page.locator('.param[data-key="REMY_LANG"] + .param')
    list_box = listbox.bounding_box()
    next_box = next_field.bounding_box()
    assert list_box is not None and next_box is not None
    overlap_top = max(list_box["y"], next_box["y"])
    overlap_bottom = min(list_box["y"] + list_box["height"], next_box["y"] + next_box["height"])
    assert overlap_bottom > overlap_top
    top_is_listbox = page.evaluate(
        """([x, y]) => {
            const top = document.elementsFromPoint(x, y)[0];
            return Boolean(top && top.closest('.sel-list'));
        }""",
        [list_box["x"] + list_box["width"] / 2, (overlap_top + overlap_bottom) / 2],
    )
    assert top_is_listbox
    assert listbox.evaluate("el => getComputedStyle(el).backgroundColor") == "rgb(255, 255, 255)"
    assert button.get_attribute("aria-expanded") == "true"
    button.press("Escape")
    assert button.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement === document.querySelector('.param[data-key=\"REMY_LANG\"] .sel-btn')")


def test_mobile_viewport_uses_drawer(page: Page, app_servers):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(app_servers["app_url"])
    assert not page.locator("#group-nav").is_visible()
    assert page.locator("#drawer-btn").is_visible()
    page.locator("#drawer-btn").click()
    assert page.locator("#group-nav").is_visible()
    assert page.locator("#drawer-btn").get_attribute("aria-expanded") == "true"
    assert page.evaluate("document.activeElement.id") == "search-input"
    nav_box = page.locator("#group-nav").bounding_box()
    bar_box = page.locator("#actionbar").bounding_box()
    assert nav_box is not None and bar_box is not None
    assert bar_box["y"] - (nav_box["y"] + nav_box["height"]) >= 11
    for selector in ("#drawer-btn", "#lang-btn", "#exit-btn", "#search-input", ".nav-item.active", "#save-btn"):
        box = page.locator(selector).bounding_box()
        assert box is not None and box["height"] >= 44
    page.locator('#group-nav button[data-group="system"]').click()
    assert not page.locator("#group-nav").is_visible()
    assert page.locator("#drawer-btn").get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement.id") == "drawer-btn"
    assert page.locator("#p-REMY_LANG").count() == 1


def test_narrow_viewport_has_no_horizontal_scroll(page: Page, app_servers):
    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(app_servers["app_url"])
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#drawer-btn").click()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    config_ui.ConfigHandler.mode = "project"
    page.reload()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.locator("#drawer-btn").click()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not page.locator("#clear-all-btn").is_visible()


def test_modal_focus_is_trapped_and_restored(page: Page, app_servers):
    page.goto(app_servers["app_url"])
    page.locator("#reset-label").click()
    clear_button = page.locator("#clear-all-btn")
    clear_button.focus()
    clear_button.click()
    overlay = page.locator("#modal-ov")
    dialog = page.locator("#modal-box")
    assert overlay.get_attribute("aria-hidden") == "false"
    assert dialog.get_attribute("role") == "dialog"
    assert dialog.get_attribute("aria-modal") == "true"
    first = dialog.locator("button").first
    last = dialog.locator("button").last
    assert first.evaluate("el => el === document.activeElement")
    first.press("Shift+Tab")
    assert last.evaluate("el => el === document.activeElement")
    last.press("Tab")
    assert first.evaluate("el => el === document.activeElement")
    first.press("Escape")
    assert overlay.get_attribute("aria-hidden") == "true"
    assert overlay.evaluate("el => getComputedStyle(el).visibility") == "hidden"
    assert page.locator("#reset-label").evaluate("el => el === document.activeElement")


def test_validation_error_uses_assertive_alert(page: Page, app_servers):
    page.goto(app_servers["app_url"])
    page.locator("#p-REMY_LLM_MAX_WORKERS").fill("0")
    page.locator("#save-btn").click()
    status = page.locator("#status.error")
    status.wait_for()
    assert status.get_attribute("role") == "alert"
    assert status.get_attribute("aria-live") == "assertive"
    assert page.locator("#p-REMY_LLM_MAX_WORKERS").input_value() == "0"


def test_single_field_restore_roundtrip(page: Page, app_servers):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(app_servers["app_url"])
    page.locator('#group-nav button[data-group="system"]').click()
    config_path = app_servers["home"] / ".claude" / "remy-config.json"

    field = page.locator('.param[data-key="REMY_LANG"]')
    assert field.locator(".state-tag").inner_text() == "Explicit default"
    restore = field.locator(".btn-restore")
    assert restore.count() == 1
    assert "Restore default" in restore.inner_text()
    restore.click()

    field = page.locator('.param[data-key="REMY_LANG"]')
    assert "Undo restore" in field.locator(".btn-restore").inner_text()
    assert field.locator(".state-tag").inner_text() == "Unsaved"
    assert page.locator("#save-btn").is_enabled()

    page.locator("#p-REMY_LANG").select_option("zh-CN")
    page.locator("#save-btn").click()
    page.locator("#status.success").wait_for()
    assert page.locator("#status").get_attribute("role") == "status"
    assert page.locator("#status").get_attribute("aria-live") == "polite"
    assert remy_config.read_document(config_path)["values"]["REMY_LANG"] == "zh-CN"

    field = page.locator('.param[data-key="REMY_LANG"]')
    assert field.locator(".state-tag").inner_text() == "Custom value"
    assert "Restore default" in field.locator(".btn-restore").inner_text()
    field.locator(".btn-restore").click()
    page.locator("#save-btn").click()
    page.wait_for_function(
        "() => !document.querySelector('.param[data-key=\"REMY_LANG\"] .btn-restore')"
    )

    assert "REMY_LANG" not in remy_config.read_document(config_path)["values"]
    field = page.locator('.param[data-key="REMY_LANG"]')
    assert field.locator(".btn-restore").count() == 0
    assert field.locator(".state-tag").inner_text() == "Default"


def test_hidden_modified_field_is_still_saved(page: Page, app_servers):
    page.set_viewport_size({"width": 1280, "height": 800})
    page.goto(app_servers["app_url"])
    page.locator('#group-nav button[data-group="system"]').click()
    page.locator("#p-REMY_LANG").select_option("zh-CN")
    page.locator("#search-input").fill("concurrent")
    assert page.locator("#p-REMY_LANG").count() == 0
    assert page.locator("#save-btn").is_enabled()
    page.locator("#save-btn").click()
    page.locator("#status.success").wait_for()
    values = remy_config.read_document(
        app_servers["home"] / ".claude" / "remy-config.json"
    )["values"]
    assert values["REMY_LANG"] == "zh-CN"


@pytest.mark.parametrize("width", [390, 1280])
def test_project_permission_inheritance_preview_and_save(page: Page, app_servers, width):
    project = app_servers["home"] / "example"
    target = project / ".claude" / "remy-config.json"
    key = "REMY_PERMISSION_GATE"
    remy_config.save_config(target, {key: "false"}, project=True)
    config_ui.ConfigHandler.mode = "project"
    config_ui.ConfigHandler.project_root = project
    config_ui.ConfigHandler.target_path = target
    page.set_viewport_size({"width": width, "height": 844})
    page.emulate_media(color_scheme="dark" if width == 390 else "light", reduced_motion="reduce")
    page.goto(app_servers["app_url"])
    if width == 390:
        page.locator("#drawer-btn").click()
    page.locator('#group-nav [data-group="permissions"]').click()
    page.locator("#bool-REMY_PERMISSION_GATE-inherit").click()
    assert page.locator("#p-REMY_PERMISSION_GATE").input_value() == "true"
    assert page.locator("#bool-REMY_PERMISSION_GATE-inherit").get_attribute("aria-pressed") == "true"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert remy_config.load_config(project).get(key) is False
    page.locator("#save-btn").click()
    page.locator("#modal-btns button").last.click()
    page.locator("#status.success").wait_for()
    assert remy_config.load_config(project).get(key) is True
    assert key not in remy_config.read_document(target, project=True)["values"]
    page.locator("#policy-path").fill("../outside.txt")
    page.locator(".policy-form select").select_option("Edit")
    page.locator("#policy-path").press("Enter")
    page.locator(".policy-result").filter(has_text="Remy asks for confirmation").wait_for(timeout=4000)


def test_read_directory_is_confirmed_and_draft_survives(page: Page, app_servers):
    project = app_servers["home"] / "example"
    shared = app_servers["home"] / "shared"
    project.mkdir()
    shared.mkdir()
    config_ui.ConfigHandler.mode = "project"
    config_ui.ConfigHandler.project_root = project
    config_ui.ConfigHandler.target_path = project / ".claude" / "remy-config.json"
    page.goto(app_servers["app_url"])
    page.locator('#group-nav [data-group="permissions"]').click()
    assert not page.locator(".access-details").evaluate("el => el.open")
    assert page.locator('[data-key="REMY_PERMISSION_PLANS"]').count() == 0
    assert page.locator(".access-row").count() == 4
    page.locator(".access-details summary").click()
    page.locator("#bool-REMY_PERMISSION_ARTIFACTS-false").click()
    assert page.locator(".access-details").evaluate("el => el.open")
    page.locator("#policy-directory").fill(str(shared))
    page.get_by_role("button", name="Add directory", exact=True).click()
    assert not config_ui.policy.read_grants(project)
    page.locator("#modal-btns button").last.click()
    page.locator(".policy-path").wait_for(timeout=5000)
    assert page.locator("#save-btn").is_enabled()
    assert len(config_ui.policy.read_grants(project)) == 1
    page.locator(".policy-path button").click()
    page.locator("#modal-btns button").last.click()
    page.locator(".policy-path").wait_for(state="detached", timeout=5000)
    assert not config_ui.policy.read_grants(project)


def test_access_overview_and_saved_rules_only(page: Page, app_servers):
    page.goto(app_servers["app_url"])
    page.locator('#group-nav [data-group="permissions"]').click()
    assert "remy-cc config --path ." in page.locator(".access-hint").inner_text()
    assert page.locator("#policy-directory").count() == 0
    assert page.locator(".access-preferences [role=switch]:visible").count() == 1
    project = app_servers['home'] / 'example'
    project.mkdir()
    config_ui.ConfigHandler.mode = 'project'
    config_ui.ConfigHandler.project_root = project
    config_ui.ConfigHandler.target_path = project / '.claude' / 'remy-config.json'
    page.reload()
    page.locator('#group-nav [data-group="permissions"]').click()
    page.get_by_role('button', name='Read source', exact=True).click()
    page.locator('.access-check .policy-result').filter(has_text='Claude Code decides').wait_for(timeout=4000)
    page.get_by_role('button', name='Edit outside project', exact=True).click()
    page.locator('.access-check .policy-result').filter(has_text='Remy asks').wait_for(timeout=4000)
    page.locator('#bool-REMY_PERMISSION_GATE-false').click()
    assert page.locator('#policy-path').input_value() == '../example.txt'
    assert 'Paused' in page.locator('.access-details summary').inner_text()
    page.get_by_role('button', name='Update project tree', exact=True).click()
    page.locator('.access-check .policy-result').filter(has_text='Remy can approve').wait_for(timeout=4000)
    page.locator('#policy-path').fill('plans/design.md')
    page.locator('#policy-path').press('Enter')
    page.locator('.access-check .policy-result').filter(has_text='Claude Code decides').wait_for(timeout=4000)
    assert not (project/'plans').exists()


@pytest.mark.parametrize('width', [390, 1280])
def test_shared_directory_flow(page: Page, app_servers, width):
    project, docs, extra = (app_servers['home'] / name for name in ('alpha', 'shared docs', 'local'))
    for folder in (project, docs, extra):
        folder.mkdir()
    policy = config_ui.policy
    policy.change_grant(project, policy.grant_view(project)["revision"], str(extra), 'read')
    page.set_viewport_size({'width':width, 'height':844})
    page.emulate_media(color_scheme='dark' if width == 390 else 'light', reduced_motion='reduce')

    def visit():
        page.goto(app_servers['app_url'])
        if width == 390:
            page.locator('#drawer-btn').click()
        page.locator('#group-nav [data-group="permissions"]').click()
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

    visit()
    page.locator('#shared-directory').fill(str(docs), timeout=4000)
    page.get_by_role('button', name='Add shared folder').click()
    assert 'future project' in page.locator('#modal-msg').inner_text()
    page.locator('#modal-btns button').first.click()
    assert not policy.shared_view()['directories']
    page.get_by_role('button', name='Add shared folder').click()
    page.locator('#modal-btns button').last.click()
    page.locator('.directory-shared .policy-path').wait_for(timeout=4000)
    page.locator('.directory-project summary').click()
    page.locator('.directory-project .policy-path button').click()
    page.locator('#modal-btns button').last.click()
    page.locator('.directory-project').wait_for(state='detached', timeout=4000)
    assert not policy.read_grants(project)
    config_ui.ConfigHandler.mode = 'project'
    config_ui.ConfigHandler.project_root = project
    config_ui.ConfigHandler.target_path = project / '.claude' / 'remy-config.json'
    visit()
    assert not page.locator('#shared-directory').count()
    assert not page.locator('.directory-projects').count()
    for proposed in (True, False):
        page.locator('.directory-shared .policy-path button').click(timeout=4000)
        page.locator('#modal-btns button').last.click()
        page.locator('.directory-shared .directory-source').filter(has_text='Paused' if proposed else 'Inherited').wait_for(timeout=4000)
        assert policy.shared_view(project)['directories'][0]['disabled'] is proposed
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')

def test_two_tabs_save_conflict_preserves_project_permission(page: Page, app_servers):
    project = app_servers['home'] / 'two-tabs'
    project.mkdir()
    config_ui.ConfigHandler.mode = 'project'
    config_ui.ConfigHandler.project_root = project
    config_ui.ConfigHandler.target_path = project / '.claude' / 'remy-config.json'
    other = page.context.new_page()
    try:
        for tab in (page, other):
            tab.set_default_timeout(5000)
            tab.goto(app_servers['app_url'])
            tab.locator('#p-REMY_LLM_MODEL').wait_for()
        page.locator('#group-nav [data-group="permissions"]').click()
        page.locator('#bool-REMY_PERMISSION_GATE-false').click()
        page.locator('#save-btn').click()
        page.locator('#modal-btns button').last.click()
        page.locator('#status.success').wait_for()
        other.locator('#group-nav [data-group="system"]').click()
        other.locator('#bool-REMY_DAEMON_AUTOSTART-false').click()
        other.locator('#save-btn').click()
        other.locator('#status.error').filter(has_text='changed elsewhere').wait_for()
        assert remy_config.load_config(project).get('REMY_PERMISSION_GATE') is False
        assert other.locator('#save-btn').is_enabled()
    finally:
        other.close()


def test_directory_write_blocks_navigation(page: Page, app_servers):
    shared = app_servers['home'] / 'library'
    shared.mkdir()
    page.set_default_timeout(5000)
    page.goto(app_servers['app_url'])
    page.locator('#group-nav [data-group="permissions"]').click()
    page.locator('#shared-directory').fill(str(shared))
    page.get_by_role('button', name='Add shared folder').click()
    held = []
    page.route('**/api/permissions/shared', lambda route: held.append(route))
    page.locator('#modal-btns button').last.click()
    page.wait_for_function('document.getElementById("exit-btn").disabled')
    assert page.locator('#lang-btn').is_disabled()
    assert page.locator('#group-nav [data-group="system"]').is_disabled()
    assert len(held) == 1
    held[0].continue_()
    page.locator('.directory-shared .policy-path').wait_for()
    assert page.locator('#exit-btn').is_enabled()
