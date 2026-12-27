"""Regression tests for NovelForge v0.3.0: Migration Importer & Web Studio HTTP REST API."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from novelforge.engine.importer import import_outline_migration
from novelforge.server import create_studio_server


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_get_json(base_url: str, path: str) -> dict:
    with _NO_PROXY_OPENER.open(f"{base_url}{path}", timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_post_json(base_url: str, path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with _NO_PROXY_OPENER.open(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


class TestNovelForgeV030(unittest.TestCase):
    def test_import_outline_migration_and_web_studio_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projects_root = Path(tmp) / "projects"
            qlc_dir = projects_root / "quota_less_city"

            mig_path = ROOT_DIR / "phase0_results" / "round3" / "AB_原创大纲迁移测试.json"
            imp = import_outline_migration(qlc_dir, mig_path, era_preset="modern")
            self.assertEqual(imp["chapters_planned"], 5)
            self.assertEqual(imp["characters_imported"], 4)
            self.assertEqual(imp["foreshadowings_imported"], 2)

            srv = create_studio_server(projects_root, host="127.0.0.1", port=0)
            port = srv.server_address[1]
            base_url = f"http://127.0.0.1:{port}"
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # 1. HTML index & health
                with _NO_PROXY_OPENER.open(f"{base_url}/", timeout=5) as html_resp:
                    html = html_resp.read().decode("utf-8")
                    self.assertIn("NovelForge Studio", html)

                health = _http_get_json(base_url, "/api/health")
                self.assertTrue(health["ok"])
                self.assertEqual(health["version"], "0.3.0")

                # 2. List projects & project snapshot
                plist = _http_get_json(base_url, "/api/projects")
                self.assertEqual(len(plist["projects"]), 1)
                self.assertEqual(plist["projects"][0]["id"], "quota_less_city")

                snap = _http_get_json(base_url, "/api/projects/quota_less_city")
                self.assertEqual(len(snap["ledger"]["chapter_plans"]), 5)

                # 3. Assemble Chapter 1 Gemini prompt via REST API
                prep = _http_post_json(base_url, "/api/projects/quota_less_city/prepare", {"ch": 1})
                self.assertTrue(prep["ok"])
                self.assertIn("还在扣水", prep["prompt_markdown"])

                # 4. Run 0-token linter & surgical patch preview via REST API
                lint_res = _http_post_json(
                    base_url,
                    "/api/projects/quota_less_city/lint",
                    {
                        "text": "第1章 还在扣水\n\n季潮看着表盘，空气仿佛凝固了。\n\n许穗站在水房门边没有说话。",
                        "min_cjk": 10,
                        "max_cjk": 500,
                    },
                )
                self.assertTrue(lint_res["ok"])
                self.assertFalse(lint_res["report"]["passed"])  # caught '空气仿佛凝固'

                patch_res = _http_post_json(
                    base_url,
                    "/api/projects/quota_less_city/preview-patch",
                    {
                        "text": "第1章 还在扣水\n\n季潮看着表盘，空气仿佛凝固了。\n\n许穗站在水房门边没有说话。",
                        "patches": [
                            {
                                "op_id": "P-01",
                                "anchor": "季潮看着表盘，空气仿佛凝固了。",
                                "replacement": "季潮盯着总表指针，指节在扳手上收紧了。",
                            }
                        ],
                    },
                )
                self.assertTrue(patch_res["ok"])
                self.assertAlmostEqual(patch_res["paragraph_preservation_ratio"], 0.5)

                # 5. FTS5 Search via REST API
                q = urllib.parse.quote("收费凭证")
                s_res = _http_get_json(base_url, f"/api/projects/quota_less_city/search?q={q}")
                self.assertTrue(s_res["ok"])
                self.assertGreater(len(s_res["hits"]), 0)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
