"""One-computer first run: setup opens at the AI step when Ollama is on this machine
(Sonnet's customer track, step 2, 2026-11-30).

The setup wizard opened with "WHERE IS YOUR AI RUNNING? SCAN MY NETWORK", which is a cluster
owner's first question. Most customers have one computer with Ollama on it, and the installers
already wrote a "Local" node. onboard_start_step() skips the machines step only when this machine
really answers as Ollama AND the config names it; "My AI runs on another machine" goes back. An
explicit ?step=N is honoured (the vault page links to /onboard?step=3, which used to land on step 1).
"""
import re, sys, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

LOCAL = {"name": "Local", "ip": "localhost", "ollama_port": 11434, "role": "primary"}
OTHER = {"name": "Desk", "ip": "192.168.1.50", "ollama_port": 11434, "role": "primary"}


class StartStep(unittest.TestCase):
    def test_one_computer_with_ollama_skips_the_machines_step(self):
        self.assertEqual(main.onboard_start_step({"nodes": [LOCAL]}, True), (2, True))

    def test_127_0_0_1_counts_as_this_machine(self):
        self.assertEqual(main.onboard_start_step({"nodes": [dict(LOCAL, ip="127.0.0.1")]}, True), (2, True))

    def test_ollama_not_running_keeps_step_one(self):
        self.assertEqual(main.onboard_start_step({"nodes": [LOCAL]}, False), (1, False))

    def test_only_a_remote_node_keeps_step_one(self):
        self.assertEqual(main.onboard_start_step({"nodes": [OTHER]}, True), (1, False))

    def test_no_nodes_or_no_config_keeps_step_one(self):
        self.assertEqual(main.onboard_start_step({}, True), (1, False))
        self.assertEqual(main.onboard_start_step(None, True), (1, False))

    def test_a_local_node_among_others_still_skips(self):
        self.assertEqual(main.onboard_start_step({"nodes": [OTHER, LOCAL]}, True), (2, True))

    def test_explicit_step_is_honoured_and_is_not_a_skip(self):
        self.assertEqual(main.onboard_start_step({"nodes": [LOCAL]}, True, 3), (3, False))
        self.assertEqual(main.onboard_start_step({"nodes": [LOCAL]}, True, 1), (1, False))
        self.assertEqual(main.onboard_start_step({"nodes": [LOCAL]}, True, 9), (2, True))   # nonsense falls back


def first_step(html):
    m = re.search(r"if \(SKIPPED_NODES\)[^\n]*\ngoStep\((\d)\);", html)
    assert m, "the page's opening goStep call was not found"
    return int(m.group(1))


class Page(unittest.TestCase):
    def get(self, config, ollama_here, query=""):
        async def here():
            return ollama_here
        prior = main.app.dependency_overrides.get(main.require_auth)
        main.app.dependency_overrides[main.require_auth] = lambda: True
        try:
            with mock.patch.object(main.cl, "load_kin_config_raw", return_value=config), \
                 mock.patch.object(main, "_ollama_on_this_machine", here):
                r = TestClient(main.app, raise_server_exceptions=False).get("/onboard" + query)
        finally:
            if prior is None:
                main.app.dependency_overrides.pop(main.require_auth, None)
            else:
                main.app.dependency_overrides[main.require_auth] = prior
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r.text

    def test_page_opens_at_the_ai_step_with_the_way_back(self):
        h = self.get({"nodes": [LOCAL]}, True)
        self.assertEqual(first_step(h), 2)
        self.assertIn("const SKIPPED_NODES = true;", h)
        self.assertIn("Ollama is running on this computer, so your AI will live here.", h)
        self.assertIn("My AI runs on another machine", h)

    def test_page_opens_at_step_one_when_it_cannot_skip(self):
        h = self.get({"nodes": [LOCAL]}, False)
        self.assertEqual(first_step(h), 1)
        self.assertIn("const SKIPPED_NODES = false;", h)
        self.assertNotIn("Ollama is running on this computer", h)

    def test_vault_link_opens_step_three(self):
        self.assertEqual(first_step(self.get({"nodes": [LOCAL]}, True, "?step=3")), 3)

    def test_the_machine_picker_comes_back_when_the_way_back_is_used(self):
        h = self.get({"nodes": [LOCAL]}, True)
        m = re.search(r"function useAnotherMachine\(\) \{(.*?)\n\}", h, re.S)
        self.assertTrue(m)
        self.assertIn("style.display = ''", m.group(1)); self.assertIn("goStep(1)", m.group(1))


if __name__ == "__main__":
    unittest.main()
