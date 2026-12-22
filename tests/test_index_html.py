"""index.html 의 데이터 로딩 오류 처리를 Node 에서 가짜 DOM·카카오 SDK 로 돌려 본다."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

INDEX = Path(__file__).resolve().parent.parent / "index.html"

HARNESS = r"""
const vm = require('vm');
const { script, response } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
// 무엇을 읽거나 호출해도 자기 자신을 돌려주는 대역
const stub = new Proxy(function () {}, {
  get: (_t, key) => key === Symbol.toPrimitive ? () => '' : key === 'then' ? undefined : stub,
  apply: () => stub,
  construct: () => stub,
  set: () => true,
});
const status = { style: {}, textContent: '' };
const errors = [];
const kakao = { maps: new Proxy({}, {
  get: (_t, key) => key === 'load' ? cb => cb() : stub,
}) };
const context = {
  kakao, URLSearchParams, navigator: stub, localStorage: stub, history: stub,
  document: new Proxy({}, {
    get: (_t, key) => key === 'getElementById' ? id => id === 'status' ? status : stub : stub,
  }),
  location: { search: '', pathname: '/' },
  getComputedStyle: () => ({ getPropertyValue: () => '' }),
  matchMedia: () => stub, addEventListener() {}, innerWidth: 1000, innerHeight: 800,
  setTimeout() {}, clearTimeout() {}, requestAnimationFrame() {},
  console: { log() {}, warn() {}, error: e => errors.push(String(e)) },
  fetch: () => response === null
    ? Promise.reject(new Error('offline'))
    : Promise.resolve({ ok: true, headers: { get: () => null }, json: async () => response }),
};
context.window = context;
vm.runInNewContext(script, context);
setImmediate(() => console.log(JSON.stringify({ text: status.textContent, errors })));
"""


def _load(response):
    scripts = re.findall(r"<script>(.*?)</script>", INDEX.read_text(encoding="utf-8"), re.S)
    script = next(s for s in scripts if "map_data.json" in s)
    result = subprocess.run(
        ["node", "-e", HARNESS], input=json.dumps({"script": script, "response": response}),
        capture_output=True, text=True, check=True, timeout=30,
    )
    return json.loads(result.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node 가 없음")
def test_load_and_render_errors_are_logged_and_told_apart():
    offline = _load(None)
    assert offline["errors"] == ["Error: offline"]
    assert "데이터를 불러오는 중" in offline["text"]

    broken = _load({"metadata": {}})  # features 가 없어 그리는 중에 TypeError
    assert "TypeError" in broken["errors"][0]
    assert "지도를 표시하는 중" in broken["text"]
