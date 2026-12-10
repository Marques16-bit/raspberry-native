# SPDX-License-Identifier: GPL-3.0-or-later
"""The local menu server: who may talk to it, and what its endpoints do."""
import http.client
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import nxwrite as w  # noqa: E402
import programs  # noqa: E402
from raspberry.web import make_server  # noqa: E402
from raspberry.workspace import Workspace  # noqa: E402


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Web(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Workspace(Path(self.tmp.name) / "RaspBerry")
        self.ws.ensure()
        n, p, _ = programs.arithmetic_program()
        programs.write_exefs(self.ws.games / "My Game", n, p)
        self.port = free_port()
        self.srv, self.app = make_server(self.ws, self.port)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.env = mock.patch.dict("os.environ", {"RB_SDK_DIR": self.tmp.name})
        self.env.start()
        (Path(self.tmp.name) / "home").mkdir()
        self.home = mock.patch.object(Path, "home", return_value=Path(self.tmp.name) / "home")    # not the real ~/.switch of whoever runs this
        self.home.start()

    def tearDown(self):
        self.home.stop()
        self.env.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, token=True, host=None, ctype="application/json"):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        if token:
            h["X-RB-Token"] = self.app.token
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            h["Content-Type"] = ctype
        c.request(method, path, data, h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def j(self, *a, **k):
        st, raw = self.call(*a, **k)
        return st, json.loads(raw)

    # ---- who may talk to it
    def test_page_carries_the_token_and_nothing_else_does(self):
        st, raw = self.call("GET", "/", token=False)
        self.assertEqual(st, 200)
        self.assertIn(self.app.token, raw.decode())
        self.assertNotIn("__RB_TOKEN__", raw.decode())
        self.assertEqual(self.call("GET", "/api/state", token=False)[0], 403)
        self.assertEqual(self.call("POST", "/api/settings", {"reserve_gb": 9}, token=False)[0], 403)

    def test_foreign_host_header_is_refused(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1"):
            self.assertEqual(self.call("GET", "/", host=host)[0], 403, host)
            self.assertEqual(self.call("GET", "/api/state", host=host)[0], 403, host)

    def test_post_needs_json_and_a_sane_body(self):
        self.assertEqual(self.call("POST", "/api/settings", b"reserve_gb=9", ctype="application/x-www-form-urlencoded")[0], 415)
        self.assertEqual(self.call("POST", "/api/settings", b"{nope")[0], 400)
        self.assertEqual(self.call("POST", "/api/settings", b"[1,2]")[0], 400)
        self.assertEqual(self.call("POST", "/api/nothing", {})[0], 404)

    # ---- what it does
    def test_state_lists_games_options_space_and_toolchain(self):
        st, s = self.j("GET", "/api/state")
        self.assertEqual(st, 200)
        self.assertEqual([g["id"] for g in s["games"]], ["my-game"])
        self.assertEqual(s["games"][0]["title_id"], "0100000000001000")      # a string: a u64 does not survive JSON in a browser
        keys = {o["key"] for o in s["settings"]}
        self.assertIn("reserve_gb", keys)
        self.assertFalse(keys & {"gpu_backend", "resolution_scale", "cpu_accuracy"})
        self.assertTrue(any("crt1.o" in m for m in s["toolchain_missing"]))
        self.assertGreater(s["storage"]["free"], 0)

    def test_settings_validate_and_translate_labels(self):
        self.assertEqual(self.j("POST", "/api/settings", {"reserve_gb": 8, "storage_mode": "max"})[0], 200)
        _, s = self.j("GET", "/api/state")
        by = {o["key"]: o for o in s["settings"]}
        self.assertEqual((by["reserve_gb"]["value"], by["storage_mode"]["value"]), (8, "max"))
        st, e = self.j("POST", "/api/settings", {"reserve_gb": 0})
        self.assertEqual(st, 400)
        self.assertIn("reserve_gb", e["error"])
        st, e = self.j("POST", "/api/settings", {"gpu_backend": "vulkan"})
        self.assertEqual(st, 400)                                              # an emulator option cannot be set from the menu
        self.j("POST", "/api/settings", {"language": "pt-BR"})
        _, s = self.j("GET", "/api/state")
        self.assertEqual({o["key"]: o for o in s["settings"]}["reserve_gb"]["label"], "Espaço livre a manter (GB)")

    def test_game_list_add_edit_remove(self):
        g = {"name": "Some Game", "tier": "switch1", "title_id": "0100AAAA00001000", "match_names": ["Other Name", ""], "status": "untested"}
        st, r = self.j("POST", "/api/catalog", {"game": g})
        self.assertEqual((st, r["id"]), (200, "some-game"))
        _, s = self.j("GET", "/api/state")
        got = [c for c in s["catalog"] if c["id"] == "some-game"][0]
        self.assertEqual(got["match_names"], ["Other Name"])
        st, e = self.j("POST", "/api/catalog", {"game": {**g, "title_id": "xyz"}})
        self.assertEqual(st, 400)
        self.assertEqual(self.j("POST", "/api/catalog", {"action": "remove", "id": "some-game"})[1], {"ok": True})
        self.assertEqual(self.j("POST", "/api/catalog", {"action": "remove", "id": "some-game"})[1], {"ok": False})

    def test_only_user_entries_are_written_to_the_users_file(self):
        self.j("POST", "/api/catalog", {"game": {"name": "Mine", "tier": "switch1"}})
        written = json.loads(self.ws.catalog_path.read_text())["games"]
        self.assertEqual([g["id"] for g in written], ["mine"])                  # the shipped SpongeBob entry is not copied into it

    def wait_job(self, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            _, j = self.j("GET", "/api/job?since=0")
            if not j["running"] and j["result"]:
                return j
            time.sleep(0.1)
        self.fail("the build did not finish")

    def test_build_runs_in_the_background_and_reports(self):
        st, _ = self.j("POST", "/api/build", {"game_id": "no-such"})
        self.assertEqual(st, 404)
        st, r = self.j("POST", "/api/build", {"game_id": "my-game"})
        self.assertEqual((st, r), (202, {"started": "my-game"}))
        j = self.wait_job()
        self.assertEqual(j["result"]["status"], "translated")                    # no PS4 toolchain here, so no package
        self.assertEqual(j["game_id"], "my-game")
        self.assertTrue(any("accepted" in x for x in j["lines"]))
        _, s = self.j("GET", "/api/state")
        self.assertEqual(s["games"][0]["last"]["status"], "translated")
        _, j2 = self.j("GET", f"/api/job?since={j['next']}")
        self.assertEqual(j2["lines"], [])

    def test_state_has_keys_and_firmware_and_never_a_key(self):
        _, s = self.j("GET", "/api/state")
        self.assertEqual((s["keys"]["files"], s["keys"]["header_key"], s["firmware"]["present"]), ([], False, False))
        k = w.Keys()
        (self.ws.keys_dir / "prod.keys").write_text(k.prod_keys())
        w.firmware_folder(k, self.ws.firmware_dir, (20, 0, 0))
        st, raw = self.call("GET", "/api/state")
        s = json.loads(raw)
        self.assertEqual((s["keys"]["header_key"], s["firmware"]["version"]), (True, "20.0.0"))
        self.assertNotIn(k.header_key.hex().encode(), raw)
        self.assertNotIn(k.master[0].hex().encode(), raw)

    def test_a_game_file_dropped_in_games_is_built_from_the_menu(self):
        k = w.Keys()
        (self.ws.keys_dir / "prod.keys").write_text(k.prod_keys())
        nso, npdm, _ = programs.arithmetic_program()
        d = w.Dump(k, [("main", nso), ("main.npdm", npdm)], {"a": b"data"}, titles={0: ("Menu Game", "Someone")})
        (self.ws.games / "menu game.nsp").write_bytes(d.nsp())
        _, s = self.j("GET", "/api/state")
        g = {x["id"]: x for x in s["games"]}["menu-game"]
        self.assertEqual((g["kind"], g["name"], g["title_id"]), ("nsp", "Menu Game", "0100aaaa00001000"))
        self.assertEqual(self.j("POST", "/api/build", {"game_id": "menu-game"})[0], 202)
        j = self.wait_job()
        self.assertEqual(j["result"]["status"], "translated", j["result"]["message"])
        self.assertTrue(any("reading the code from menu game.nsp" in x for x in j["lines"]))

    def test_second_build_while_one_runs_is_refused(self):
        j = self.app.job
        with j.lock:
            j.running = True
        st, e = self.j("POST", "/api/build", {"game_id": "my-game"})
        self.assertEqual(st, 409)
        with j.lock:
            j.running = False

    def test_assets_and_page_headers(self):
        st, raw = self.call("GET", "/mark.svg", token=False)
        self.assertEqual(st, 200)
        self.assertTrue(raw.startswith(b"<svg"))
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        c.request("GET", "/", headers={"Host": f"127.0.0.1:{self.port}"})
        r = c.getresponse()
        r.read()
        self.assertIn("default-src 'self'", r.getheader("Content-Security-Policy"))
        self.assertEqual(r.getheader("Cache-Control"), "no-store")


if __name__ == "__main__":
    unittest.main()
