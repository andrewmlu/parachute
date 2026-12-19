"""The scripts Parachute runs in pages parse as JavaScript (with node, when it is installed; no browser)."""

import shutil
import subprocess

import pytest

from parachute import browser


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_every_page_script_parses(tmp_path):
    scripts = {"observe": browser.OBSERVE_JS, "find": browser.FIND_JS, "point": browser.POINT_JS,
               "same_tab": browser.SAME_TAB_JS, "quiet": browser.QUIET_JS, "wait_text": browser.WAIT_TEXT_JS, "find_any": browser.FIND_ANY_JS, "mask": browser.MASK_JS, "scroll_box": browser.SCROLL_BOX_JS, "pressed": browser.PRESSED_JS,
               "geometry": "(() => {" + browser.GEOMETRY_JS + "})"}
    for name, js in scripts.items():
        path = tmp_path / f"{name}.js"
        path.write_text(f"const f = {js};\n")
        check = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True)
        assert check.returncode == 0, f"{name}: {check.stderr}"


def node(js: str) -> str:
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_field_s_autocomplete_names_a_secret_before_any_label_word():
    # "Credit, debit, or gift card number" with autocomplete=cc-number is a card number, whatever "gift" says.
    js = "const window = {};" + browser.SECRET_JS + """;
    const f = (o) => window.__pcSecret({tagName: 'INPUT', type: o.type || 'text', name: '', id: '', placeholder: '',
      getAttribute: (k) => k === 'autocomplete' ? (o.ac || null) : null, labels: o.label ? [{innerText: o.label}] : []});
    console.log(JSON.stringify([f({ac: 'cc-number', label: 'Credit, debit, or gift card number'}),
      f({ac: 'one-time-code', label: 'Promo code'}), f({label: 'Gift card number'}), f({label: 'Promo code'}),
      f({label: 'Card number'}), f({type: 'password'})]));"""
    assert node(js) == '["card-number","one-time-code","","","card-number","password"]'


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_focused_element_is_found_inside_frames_and_shadow_roots():
    js = "const window = {}; const document = {};" + """
    const field = {tagName: 'INPUT'};
    const host = {tagName: 'X-FORM', shadowRoot: {activeElement: field}};
    const frame = {tagName: 'IFRAME', contentDocument: {activeElement: host}};
    document.activeElement = frame;
    const focused = (() => {""" + browser.GEOMETRY_JS + """; return focused; })();
    console.log(focused() === field);"""
    assert node(js) == "true"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_enter_in_a_field_names_the_forms_submit_button_even_one_outside_the_form():
    js = "const window = {}; const document = {};" + """
    const send = {tagName: 'BUTTON', innerText: 'Post', matches: (q) => q.includes('button[type=submit]')};
    const field = {tagName: 'TEXTAREA', isContentEditable: false, matches: () => false, form: {elements: [field0(), send]}};
    function field0() { return {tagName: 'INPUT', matches: () => false}; }
    const box = {tagName: 'DIV', isContentEditable: true, matches: () => false, form: null};
    const press = """ + browser.PRESSED_JS + """;
    document.activeElement = box;
    console.log(JSON.stringify([press(null), (document.activeElement = field, press(null))]));"""
    assert node(js) == ('[{"label":"","editable":true,"form":false},{"label":"Post","editable":true,"form":true}]')


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_waiting_for_a_text_finds_it_inside_a_same_origin_frame():
    js = """const frameDoc = {body: {innerText: 'Order placed, thank you'}, querySelectorAll: () => []};
    const document = {body: {innerText: 'Checkout'}, querySelectorAll: () => [{contentDocument: frameDoc}]};
    (""" + browser.WAIT_TEXT_JS + """)('order placed', 100).then((ok) => console.log(ok));"""
    assert node(js) == "true"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_box_to_scroll_is_found_through_a_shadow_root_with_its_own_styles():
    js = """const window = {}; const innerHeight = 800;
    const style = (o) => ({overflowY: o});
    const view = {getComputedStyle: (el) => style(el.overflow)};
    const doc = {defaultView: view};
    const box = {tagName: 'DIV', overflow: 'auto', scrollHeight: 900, clientHeight: 240, ownerDocument: doc,
                 parentElement: null};
    const host = {tagName: 'CHAT-PANE', overflow: 'visible', scrollHeight: 240, clientHeight: 240, ownerDocument: doc,
                  parentElement: null, getRootNode: () => ({})};
    const msg = {tagName: 'P', overflow: 'visible', scrollHeight: 20, clientHeight: 20, ownerDocument: doc,
                 parentElement: null, getRootNode: () => ({host: box})};
    const document = {documentElement: {}, elementFromPoint: () => msg};
    console.log((""" + browser.SCROLL_BOX_JS + """)(10, 10));"""
    assert node(js) == "240"


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_a_picture_is_last_to_match_a_name_a_link_also_has():
    # Pictures with alt text are numbered so one can be hovered by number; a click by name still goes to the link.
    js = """const innerHeight = 800, window = {}, document = {querySelector: () => null};
    const el = (tag, text, alt) => ({tagName: tag, innerText: text, alt, isConnected: true, labels: null,
      ownerDocument: {defaultView: {}}, getAttribute: () => null, getBoundingClientRect: () => ({top: 0, bottom: 10})});
    window.__pc = [el('IMG', '', 'View profile'), el('A', 'View profile'), el('IMG', '', 'User Avatar')];
    const find = """ + browser.FIND_JS + """;
    console.log(JSON.stringify([find('View profile', 'any'), find('User Avatar', 'any'), find('View', 'exact'),
      find('View', 'any')]));"""
    assert node(js) == "[1,2,-1,1]"
