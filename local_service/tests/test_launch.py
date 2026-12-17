import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
import launch  # noqa: E402


CLOUDFLARED_OUTPUT = """
2026-12-17T10:00:00Z INF Thank you for trying Cloudflare Tunnel.
2026-12-17T10:00:01Z INF +--------------------------------------------------------------+
2026-12-17T10:00:01Z INF |  Your quick Tunnel has been created! Visit it at:            |
2026-12-17T10:00:01Z INF |  https://calm-river-maple-1234.trycloudflare.com             |
2026-12-17T10:00:01Z INF +--------------------------------------------------------------+
2026-12-17T10:00:02Z INF Registered tunnel connection
""".strip().splitlines()


class ExtractUrlTests(unittest.TestCase):
    def test_finds_trycloudflare_url(self):
        line = "INF |  https://calm-river-maple-1234.trycloudflare.com  |"
        self.assertEqual(
            launch.extract_tunnel_url(line),
            "https://calm-river-maple-1234.trycloudflare.com",
        )

    def test_none_when_absent(self):
        self.assertIsNone(launch.extract_tunnel_url("INF Registered tunnel connection"))

    def test_ignores_non_trycloudflare(self):
        self.assertIsNone(launch.extract_tunnel_url("visit https://example.com now"))


class BuildCmdTests(unittest.TestCase):
    def test_builds_quick_tunnel_command(self):
        cmd = launch.build_cloudflared_cmd(9900)
        self.assertEqual(cmd[0], "cloudflared")
        self.assertIn("tunnel", cmd)
        self.assertIn("--url", cmd)
        self.assertIn("http://127.0.0.1:9900", cmd)
        self.assertIn("--no-autoupdate", cmd)

    def test_custom_path_and_host(self):
        cmd = launch.build_cloudflared_cmd(8000, cloudflared="C:/cf/cloudflared.exe", local_host="localhost")
        self.assertEqual(cmd[0], "C:/cf/cloudflared.exe")
        self.assertIn("http://localhost:8000", cmd)


class UrlHolderTests(unittest.TestCase):
    def test_starts_empty_then_holds(self):
        h = launch.UrlHolder()
        self.assertIsNone(h.get())
        h.set("https://x.trycloudflare.com")
        self.assertEqual(h.get(), "https://x.trycloudflare.com")


class ScanLinesTests(unittest.TestCase):
    def test_sets_holder_and_notifies_once(self):
        h = launch.UrlHolder()
        seen = []
        launch.scan_lines(CLOUDFLARED_OUTPUT, h, on_url=seen.append)
        self.assertEqual(h.get(), "https://calm-river-maple-1234.trycloudflare.com")
        self.assertEqual(seen, ["https://calm-river-maple-1234.trycloudflare.com"])

    def test_notifies_again_only_on_change(self):
        h = launch.UrlHolder()
        seen = []
        lines = [
            "https://aaa.trycloudflare.com",
            "noise",
            "https://aaa.trycloudflare.com",   # same - ignored
            "https://bbb.trycloudflare.com",   # changed (tunnel restarted) - notify
        ]
        launch.scan_lines(lines, h, on_url=seen.append)
        self.assertEqual(seen, ["https://aaa.trycloudflare.com", "https://bbb.trycloudflare.com"])
        self.assertEqual(h.get(), "https://bbb.trycloudflare.com")


if __name__ == "__main__":
    unittest.main()
