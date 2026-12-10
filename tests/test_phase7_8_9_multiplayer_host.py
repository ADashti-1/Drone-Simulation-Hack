"""Phases 7, 8 & 9 Tests: Multiplayer team rooms, web/remote server communication,
CORS, auth hardening, WebSocket protocol, multi-drone fleet code routing, Host Control Panel,
Main Final Arena, and persistent leaderboard.
"""

import asyncio
import os
import sqlite3
import tempfile
import unittest

from aiohttp.test_utils import TestClient, TestServer

from dronesim.competition.database import HackathonDatabase
from dronesim.server.app import APP_DB_KEY, APP_RM_KEY, create_app
from dronesim.server.config import ServerConfig
from dronesim.server.room_manager import FINAL_ARENA_PALETTE


class TestPhase789MultiplayerHostLeaderboard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "test_hack.db")
        self.app = create_app(db_path=self.db_path, enable_camera_render=False)
        self.server = TestServer(self.app)
        self.client = TestClient(self.server)
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self._tmp.cleanup()

    async def _register(self, username, pw="pass123"):
        r = await self.client.post("/api/auth/register", json={"username": username, "password": pw})
        self.assertEqual(r.status, 200)
        return await r.json()

    async def _login(self, username, pw):
        r = await self.client.post("/api/auth/login", json={"username": username, "password": pw})
        self.assertEqual(r.status, 200)
        return await r.json()

    async def test_multiplayer_isolation_host_panel_final_arena_and_persistence(self):
        # 1. Register 3 participants + login default host
        alice = await self._register("alice")
        bob = await self._register("bob")
        charlie = await self._register("charlie")
        host = await self._login("host", "host123")
        self.assertEqual(host["role"], "host")

        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}
        h_charlie = {"Authorization": f"Bearer {charlie['token']}"}
        h_host = {"Authorization": f"Bearer {host['token']}"}

        # 2. Create two teams; Bob joins Team Alpha via invite code
        r_ta = await self.client.post("/api/teams/create", json={"name": "Team Alpha"}, headers=h_alice)
        self.assertEqual(r_ta.status, 200)
        team_a = (await r_ta.json())["team"]

        r_join = await self.client.post("/api/teams/join", json={"invite_code": team_a["invite_code"]}, headers=h_bob)
        self.assertEqual(r_join.status, 200)
        self.assertEqual(len((await r_join.json())["team"]["members"]), 2)

        r_tb = await self.client.post("/api/teams/create", json={"name": "Team Beta"}, headers=h_charlie)
        self.assertEqual(r_tb.status, 200)
        team_b = (await r_tb.json())["team"]

        # 3. Verify strict team isolation & host-only access control
        r_forbid_host = await self.client.get("/api/host/overview", headers=h_alice)
        self.assertEqual(r_forbid_host.status, 403)
        r_forbid_ws = await self.client.get(f"/ws/room/{team_a['team_id']}?token={charlie['token']}")
        self.assertEqual(r_forbid_ws.status, 403)

        # 4. Alice and Bob join the SAME authoritative Team Alpha room via WebSocket
        async with self.client.ws_connect(f"/ws/room/{team_a['team_id']}?token={alice['token']}") as ws_a:
            msg_a = await ws_a.receive_json()
            self.assertEqual(msg_a["type"], "sim_frame")
            self.assertNotIn("host_ground_truth", msg_a["telemetry"])

            async with self.client.ws_connect(f"/ws/room/{team_a['team_id']}?token={bob['token']}") as ws_b:
                msg_b = await ws_b.receive_json()
                self.assertEqual(msg_a["telemetry"]["session_id"], msg_b["telemetry"]["session_id"])
                self.assertIn("alice", msg_b["viewers"])
                self.assertIn("bob", msg_b["viewers"])

                # Start simulation on Team Alpha, verify pause/resume/stop
                r_start = await self.client.post("/api/sim/start", headers=h_alice)
                self.assertEqual(r_start.status, 200)
                await asyncio.sleep(0.25)

                r_pause = await self.client.post("/api/sim/pause", headers=h_bob)
                self.assertEqual(r_pause.status, 200)
                self.assertEqual((await r_pause.json())["status"], "paused")

                r_res = await self.client.post("/api/sim/resume", headers=h_alice)
                self.assertEqual(r_res.status, 200)
                self.assertEqual((await r_res.json())["status"], "running")

                await asyncio.sleep(0.25)
                r_stop = await self.client.post("/api/sim/stop", headers=h_alice)
                self.assertEqual(r_stop.status, 200)

        # 5. Host inspects all teams, configures competition settings, and runs Final Shared Arena with BOTH teams
        r_ov = await self.client.get("/api/host/overview", headers=h_host)
        self.assertEqual(r_ov.status, 200)
        ov = await r_ov.json()
        self.assertEqual(ov["teams_count"], 2)
        self.assertGreaterEqual(ov["users_count"], 4)

        r_insp = await self.client.get(f"/api/host/room/{team_a['team_id']}/inspect", headers=h_host)
        self.assertEqual(r_insp.status, 200)
        insp = await r_insp.json()
        self.assertIn("host_ground_truth", insp["telemetry"])

        r_cfg = await self.client.post(
            "/api/host/settings",
            json={"num_hoops": 5, "duration_s": 90.0, "seed": 314},
            headers=h_host,
        )
        self.assertEqual(r_cfg.status, 200)
        self.assertEqual((await r_cfg.json())["settings"]["num_hoops"], 5)

        # Load BOTH teams simultaneously (with duplicate entry to test deduplication)
        r_fload = await self.client.post(
            "/api/host/final-arena/load",
            json={"team_ids": [team_a["team_id"], team_b["team_id"], team_a["team_id"]]},
            headers=h_host,
        )
        self.assertEqual(r_fload.status, 200)
        fload = await r_fload.json()
        self.assertEqual(fload["participating_teams"], [team_a["team_id"], team_b["team_id"]])
        self.assertEqual(len(fload["telemetry"]["drones"]), 2)

        r_fstart = await self.client.post("/api/host/final-arena/control", json={"action": "start"}, headers=h_host)
        self.assertEqual(r_fstart.status, 200)
        await asyncio.sleep(0.30)
        r_fstop = await self.client.post("/api/host/final-arena/control", json={"action": "stop"}, headers=h_host)
        self.assertEqual(r_fstop.status, 200)

        # 6. Verify Leaderboard sorting & persistence across fresh DB instance
        db_direct: HackathonDatabase = self.app[APP_DB_KEY]
        db_direct.record_result({
            "team_id": team_a["team_id"],
            "team_name": "Team Alpha",
            "username": "alice",
            "track": "track_a",
            "score": 480.0,
            "rank_metric": 480.0,
            "hoops_completed": 3,
            "hoops_total": 5,
            "completion_time_s": 42.0,
            "energy_wh": 2.1,
            "completed": False,
        })
        db_direct.record_result({
            "team_id": team_b["team_id"],
            "team_name": "Team Beta",
            "username": "charlie",
            "track": "track_a",
            "score": 695.0,
            "rank_metric": 695.0,
            "hoops_completed": 5,
            "hoops_total": 5,
            "completion_time_s": 38.5,
            "energy_wh": 1.8,
            "completed": True,
        })

        r_lb = await self.client.get("/api/leaderboard?track=track_a&mode=team")
        self.assertEqual(r_lb.status, 200)
        lb = (await r_lb.json())["leaderboard"]
        self.assertEqual(lb[0]["team_name"], "Team Beta")
        self.assertEqual(lb[0]["rank"], 1)
        self.assertEqual(lb[1]["team_name"], "Team Alpha")

        db_reloaded = HackathonDatabase(self.db_path)
        lb2 = db_reloaded.get_leaderboard(track="track_a", mode="team")
        self.assertEqual(len(lb2), 2)
        self.assertEqual(lb2[0]["team_name"], "Team Beta")

    async def test_web_cors_discovery_headers_and_input_validation(self):
        # CORS preflight
        r_opt = await self.client.options(
            "/api/health",
            headers={"Origin": "https://remote-client.example.com", "Access-Control-Request-Method": "GET"},
        )
        self.assertEqual(r_opt.status, 204)
        self.assertEqual(r_opt.headers.get("Access-Control-Allow-Origin"), "*")
        self.assertIn("Authorization", r_opt.headers.get("Access-Control-Allow-Headers", ""))

        # Enriched /api/health & /api/server/info
        r_h = await self.client.get("/api/health", headers={"Origin": "https://remote-client.example.com"})
        self.assertEqual(r_h.status, 200)
        self.assertEqual(r_h.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(r_h.headers.get("Access-Control-Allow-Origin"), "*")
        h_data = await r_h.json()
        for key in ("status", "version", "track", "camera_render", "max_drones_per_team", "permitted_libraries", "active_rooms", "uptime_s"):
            self.assertIn(key, h_data)

        r_info = await self.client.get("/api/server/info")
        self.assertEqual(r_info.status, 200)
        info = await r_info.json()
        self.assertEqual(info["ws_path"], "/ws/room/{room_id}")
        self.assertTrue(info["cors_enabled"])

        # Favicon returns 204 instead of 404
        r_fav = await self.client.get("/favicon.ico")
        self.assertIn(r_fav.status, (200, 204))

        # Malformed JSON returns clean 400 JSON (not 500)
        r_bad = await self.client.post("/api/auth/login", data="{not-json", headers={"Content-Type": "application/json"})
        self.assertEqual(r_bad.status, 400)
        self.assertIn("error", await r_bad.json())

        # Host validation: out-of-bounds settings & nonexistent team control
        host = await self._login("host", "host123")
        h_host = {"Authorization": f"Bearer {host['token']}"}

        r_bad_set = await self.client.post("/api/host/settings", json={"timestep_s": 0.0}, headers=h_host)
        self.assertEqual(r_bad_set.status, 400)

        r_no_team = await self.client.post("/api/host/room/team_does_not_exist/control", json={"action": "start"}, headers=h_host)
        self.assertEqual(r_no_team.status, 404)

        r_bad_final = await self.client.post("/api/host/final-arena/load", json={"team_ids": ["team_missing"]}, headers=h_host)
        self.assertEqual(r_bad_final.status, 400)

    async def test_auth_scrypt_legacy_upgrade_logout_and_ws_eviction(self):
        # Register stores scrypt hash
        u = await self._register("scrypt_user", "secret123")
        conn = sqlite3.connect(self.db_path)
        pw_hash = conn.execute("SELECT password_hash FROM users WHERE username = 'scrypt_user'").fetchone()[0]
        self.assertTrue(pw_hash.startswith("scrypt$"))

        # Insert legacy SHA-256 hash and confirm login succeeds + upgrades to scrypt
        legacy_hash = HackathonDatabase._legacy_sha256_hash("legacy_pw")
        conn.execute(
            "INSERT INTO users (user_id, username, role, password_hash, team_id, created_at) VALUES (?, ?, 'participant', ?, NULL, 1.0)",
            ("usr_legacy", "legacy_user", legacy_hash),
        )
        conn.commit()

        leg = await self._login("legacy_user", "legacy_pw")
        self.assertTrue(leg["token"])
        upgraded_hash = conn.execute("SELECT password_hash FROM users WHERE username = 'legacy_user'").fetchone()[0]
        conn.close()
        self.assertTrue(upgraded_hash.startswith("scrypt$"))

        # Logout revokes token AND evicts active WS
        headers = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "EvictTeam"}, headers=headers)).json())["team"]

        async with self.client.ws_connect(f"/ws/room/{team['team_id']}?token={u['token']}") as ws:
            first = await ws.receive_json()
            self.assertEqual(first["type"], "sim_frame")
            r_out = await self.client.post("/api/auth/logout", headers=headers)
            self.assertEqual(r_out.status, 200)
            # Token should now be rejected on HTTP
            r_me = await self.client.get("/api/auth/me", headers=headers)
            self.assertEqual(r_me.status, 401)
            # WS should be closed by server
            close_msg = await asyncio.wait_for(ws.receive(), timeout=2.0)
            self.assertIn(close_msg.type.name, ("CLOSE", "CLOSING", "CLOSED"))

    async def test_multi_drone_default_track_code_apply_to_all_and_limits(self):
        host = await self._login("host", "host123")
        h_host = {"Authorization": f"Bearer {host['token']}"}

        # Tighten max_teams=2 and max_drones_per_team=2
        r_set = await self.client.post(
            "/api/host/settings",
            json={"max_teams": 2, "max_drones_per_team": 2, "track": "track_a"},
            headers=h_host,
        )
        self.assertEqual(r_set.status, 200)

        u1 = await self._register("pilot1")
        h1 = {"Authorization": f"Bearer {u1['token']}"}
        r_t1 = await self.client.post("/api/teams/create", json={"name": "FleetOne"}, headers=h1)
        self.assertEqual(r_t1.status, 200)

        # Fetch drone_1 config and add drone_2 with empty code -> MUST receive Track A objective script!
        drones = (await (await self.client.get("/api/team/drones", headers=h1)).json())["drones"]
        self.assertEqual(len(drones), 1)
        cfg2 = dict(drones[0]["config"])
        cfg2["drone_id"] = "drone_2"
        cfg2["name"] = "Wingman 2"

        # Invalid drone_id with '__' rejected with 400
        bad_cfg = dict(cfg2, drone_id="bad__id")
        r_bad_id = await self.client.post("/api/team/drones", json={"config": bad_cfg, "code": ""}, headers=h1)
        self.assertEqual(r_bad_id.status, 400)

        # Valid drone_2 with empty code receives Track A hoop navigation script, NEVER 01_basic_stabilization
        r_add2 = await self.client.post("/api/team/drones", json={"config": cfg2, "code": ""}, headers=h1)
        self.assertEqual(r_add2.status, 200)
        drones2 = (await (await self.client.get("/api/team/drones", headers=h1)).json())["drones"]
        self.assertEqual(len(drones2), 2)
        d2 = next(d for d in drones2 if d["drone_id"] == "drone_2")
        self.assertIn("_detect_hoop", d2["code"])
        self.assertNotIn("Basic Autonomous Takeoff", d2["code"])

        # Adding a 3rd drone exceeds max_drones_per_team=2
        cfg3 = dict(cfg2, drone_id="drone_3", name="Wingman 3")
        r_add3 = await self.client.post("/api/team/drones", json={"config": cfg3, "code": ""}, headers=h1)
        self.assertEqual(r_add3.status, 400)

        # apply_to_all updates both drones atomically
        shared_code = "def step(drone):\n    drone.set_motor_commands(0.5, 0.5, 0.5, 0.5)\n"
        r_all = await self.client.post(
            "/api/team/drones",
            json={"config": drones2[0]["config"], "code": shared_code, "apply_to_all": True},
            headers=h1,
        )
        self.assertEqual(r_all.status, 200)
        all_data = await r_all.json()
        self.assertEqual(set(all_data["updated_drones"]), {"drone_1", "drone_2"})
        drones_after = (await (await self.client.get("/api/team/drones", headers=h1)).json())["drones"]
        self.assertTrue(all(d["code"] == shared_code for d in drones_after))

        # Structured code diagnostics
        r_val = await self.client.post(
            "/api/code/validate",
            json={"code": "import os\ndef step(drone):\n    pass\n"},
            headers=h1,
        )
        self.assertEqual(r_val.status, 200)
        vdata = await r_val.json()
        self.assertFalse(vdata["valid"])
        self.assertGreaterEqual(len(vdata["diagnostics"]), 1)
        self.assertEqual(vdata["diagnostics"][0]["line"], 1)

        # Enforce max_teams=2
        u2 = await self._register("pilot2")
        u3 = await self._register("pilot3")
        r_t2 = await self.client.post("/api/teams/create", json={"name": "FleetTwo"}, headers={"Authorization": f"Bearer {u2['token']}"})
        self.assertEqual(r_t2.status, 200)
        r_t3 = await self.client.post("/api/teams/create", json={"name": "FleetThree"}, headers={"Authorization": f"Bearer {u3['token']}"})
        self.assertEqual(r_t3.status, 400)

    async def test_ws_first_frame_auth_ping_per_client_focus_and_resilience(self):
        u1 = await self._register("ws_alice")
        u2 = await self._register("ws_bob")
        h1 = {"Authorization": f"Bearer {u1['token']}"}
        h2 = {"Authorization": f"Bearer {u2['token']}"}

        team = (await (await self.client.post("/api/teams/create", json={"name": "WSTeam"}, headers=h1)).json())["team"]
        await self.client.post("/api/teams/join", json={"invite_code": team["invite_code"]}, headers=h2)

        # Add a second drone so clients can focus independently
        drones = (await (await self.client.get("/api/team/drones", headers=h1)).json())["drones"]
        cfg2 = dict(drones[0]["config"], drone_id="drone_2", name="Drone Two")
        await self.client.post("/api/team/drones", json={"config": cfg2, "code": ""}, headers=h1)

        # Bad token via first-frame auth gets structured error and closes
        async with self.client.ws_connect(f"/ws/room/{team['team_id']}") as ws_bad:
            await ws_bad.send_json({"type": "auth", "token": "bogus_token"})
            err = await ws_bad.receive_json()
            self.assertEqual(err["type"], "error")
            self.assertEqual(err["code"], "unauthorized")

        # Valid first-frame auth + ping/pong + malformed JSON recovery + per-client focus
        async with self.client.ws_connect(f"/ws/room/{team['team_id']}") as ws1:
            await ws1.send_json({"type": "auth", "token": u1["token"], "view_mode": "third_person"})
            auth_ok = await ws1.receive_json()
            self.assertEqual(auth_ok["type"], "auth_ok")
            init1 = await ws1.receive_json()
            self.assertEqual(init1["type"], "sim_frame")

            # Ping / pong
            await ws1.send_json({"type": "ping", "ts": 12345})
            pong = await ws1.receive_json()
            self.assertEqual(pong["type"], "pong")
            self.assertEqual(pong["ts"], 12345)

            # Malformed JSON does NOT kill the connection
            await ws1.send_str("not valid json {{{")
            err_msg = await ws1.receive_json()
            self.assertEqual(err_msg["type"], "error")
            self.assertEqual(err_msg["code"], "bad_json")

            # Connect second teammate and focus different drones independently
            async with self.client.ws_connect(f"/ws/room/{team['team_id']}") as ws2:
                await ws2.send_json({"type": "auth", "token": u2["token"], "view_mode": "drone_fpv_secondary"})
                self.assertEqual((await ws2.receive_json())["type"], "auth_ok")
                init2 = await ws2.receive_json()
                self.assertEqual(init2["view_mode"], "drone_fpv_secondary")

                await ws1.send_json({"type": "focus_drone", "drone_id": "drone_1"})
                await ws2.send_json({"type": "focus_drone", "drone_id": "drone_2"})

                # Drain until each receives its focused sim_frame
                async def _wait_for_focus(ws, expected_did):
                    for _ in range(10):
                        m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                        if m.get("type") == "sim_frame" and m.get("focus_drone_id") == expected_did:
                            return m
                    self.fail(f"Never received sim_frame focused on {expected_did}")

                f1 = await _wait_for_focus(ws1, "drone_1")
                f2 = await _wait_for_focus(ws2, "drone_2")
                self.assertEqual(f1["focus_drone_id"], "drone_1")
                self.assertEqual(f2["focus_drone_id"], "drone_2")

                # Leaving team evicts ws2 immediately
                await self.client.post("/api/teams/leave", headers=h2)
                closed = False
                for _ in range(6):
                    m = await asyncio.wait_for(ws2.receive(), timeout=2.0)
                    if m.type.name in ("CLOSE", "CLOSING", "CLOSED"):
                        closed = True
                        break
                self.assertTrue(closed)

    async def test_ws_events_needs_restart_track_b_default_and_per_team_result(self):
        host = await self._login("host", "host123")
        h_host = {"Authorization": f"Bearer {host['token']}"}

        # Switch to Track B and verify new drones default to Track B retrieval script
        r_set = await self.client.post("/api/host/settings", json={"track": "track_b"}, headers=h_host)
        self.assertEqual(r_set.status, 200)

        u = await self._register("tb_pilot")
        hu = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "TrackBTeam"}, headers=hu)).json())["team"]
        drones = (await (await self.client.get("/api/team/drones", headers=hu)).json())["drones"]
        cfg2 = dict(drones[0]["config"], drone_id="drone_2", name="Retriever 2")
        r_add = await self.client.post("/api/team/drones", json={"config": cfg2, "code": ""}, headers=hu)
        self.assertEqual(r_add.status, 200)
        drones2 = (await (await self.client.get("/api/team/drones", headers=hu)).json())["drones"]
        d2 = next(d for d in drones2 if d["drone_id"] == "drone_2")
        self.assertIn("gripper", d2["code"].lower())
        self.assertNotIn("Basic Autonomous Takeoff", d2["code"])

        # Saving while simulation is running returns needs_restart=True and emits fleet_updated WS event
        async with self.client.ws_connect(f"/ws/room/{team['team_id']}") as ws:
            await ws.send_json({"type": "auth", "token": u["token"]})
            self.assertEqual((await ws.receive_json())["type"], "auth_ok")
            self.assertEqual((await ws.receive_json())["type"], "sim_frame")

            # Start via WS sim_control
            await ws.send_json({"type": "sim_control", "action": "start"})
            got_running = False
            for _ in range(10):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "room_event" and m.get("event") == "status_changed" and m["data"].get("status") == "running":
                    got_running = True
                    break
            self.assertTrue(got_running)

            # Save code while running -> needs_restart=True
            r_save = await self.client.post(
                "/api/team/drones",
                json={"config": drones2[0]["config"], "code": "def step(drone):\n    pass\n"},
                headers=hu,
            )
            self.assertEqual(r_save.status, 200)
            self.assertTrue((await r_save.json())["needs_restart"])

            got_fleet_evt = False
            for _ in range(12):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "room_event" and m.get("event") == "fleet_updated":
                    self.assertTrue(m["data"]["needs_restart"])
                    got_fleet_evt = True
                    break
            self.assertTrue(got_fleet_evt)

            await ws.send_json({"type": "sim_control", "action": "stop"})

    async def test_config_from_env_and_args(self):
        cfg = ServerConfig.from_env_and_args([
            "--host", "0.0.0.0", "--port", "9090", "--no-render", "--trust-proxy",
            "--fps", "12", "--render-width", "1920", "--render-height", "1080", "--jpeg-quality", "90",
        ])
        self.assertEqual(cfg.host, "0.0.0.0")
        self.assertEqual(cfg.port, 9090)
        self.assertFalse(cfg.enable_camera_render)
        self.assertTrue(cfg.trust_proxy)
        self.assertEqual(cfg.stream_fps, 12.0)
        self.assertEqual(cfg.render_width, 1920)
        self.assertEqual(cfg.render_height, 1080)
        self.assertEqual(cfg.jpeg_quality, 90)
        self.assertTrue(cfg.is_public_bind)
        self.assertTrue(cfg.using_default_host_password)

    async def test_pwa_routes_and_hd_ws_stream_resolution(self):
        # Verify PWA manifest, service worker, runtime config, icons, and root-mounted static assets
        for path, expected_sub in (
            ("/manifest.json", "DroneSim"),
            ("/sw.js", "CACHE_NAME"),
            ("/app-config.json", "defaultServerUrl"),
            ("/icon.svg", "<svg"),
            ("/css/styles.css", "sim-viewport-wrap"),
            ("/js/app.js", "loadAppConfig"),
            ("/vendor/codemirror/lib/codemirror.js", "CodeMirror"),
        ):
            r = await self.client.get(path)
            self.assertEqual(r.status, 200, f"GET {path} failed")
            txt = await r.text()
            self.assertIn(expected_sub, txt, f"Unexpected content for {path}")

        r_info = await self.client.get("/api/server/info")
        self.assertEqual(r_info.status, 200)
        info = await r_info.json()
        self.assertEqual(info["default_render_width"], 1920)
        self.assertEqual(info["default_render_height"], 1080)
        self.assertEqual(info["max_render_width"], 2560)
        self.assertEqual(info["max_render_height"], 1440)

        # Verify WS auth + dynamic set_stream resolution switch (1080p -> 1440p QHD) updates sim_frame dimensions
        u = await self._register("hd_pilot")
        hu = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "HDTeam"}, headers=hu)).json())["team"]

        async with self.client.ws_connect(f"/ws/room/{team['team_id']}") as ws:
            await ws.send_json({"type": "auth", "token": u["token"], "width": 1920, "height": 1080, "quality": 90})
            self.assertEqual((await ws.receive_json())["type"], "auth_ok")
            init = await ws.receive_json()
            self.assertEqual(init["type"], "sim_frame")
            self.assertEqual(init["render_width"], 1920)
            self.assertEqual(init["render_height"], 1080)

            await ws.send_json({"type": "set_stream", "width": 2560, "height": 1440, "quality": 90})
            got_qhd = False
            for _ in range(8):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "sim_frame" and m.get("render_width") == 2560 and m.get("render_height") == 1440:
                    got_qhd = True
                    break
            self.assertTrue(got_qhd, "Client should receive updated 2560x1440 sim_frame after set_stream")

    async def test_live_multi_drone_ws_spawn_focus_delete_and_running_restart(self):
        # Verify neutral/cool Final Arena palette (zero purple/violet/indigo hexes)
        self.assertEqual(
            FINAL_ARENA_PALETTE,
            ("#38bdf8", "#94a3b8", "#2dd4bf", "#60a5fa", "#cbd5e1", "#0ea5e9"),
        )
        for forbidden in ("#6366f1", "#a855f7", "#a78bfa"):
            self.assertNotIn(forbidden, FINAL_ARENA_PALETTE)

        rm = self.app[APP_RM_KEY]
        self.assertFalse(await rm.broadcast_room_now("nonexistent_room"))

        u = await self._register("fleet_pilot")
        hu = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "LiveFleetTeam"}, headers=hu)).json())["team"]
        tid = team["team_id"]
        max_drones = rm.settings.max_drones_per_team

        drones = (await (await self.client.get("/api/team/drones", headers=hu)).json())["drones"]
        self.assertEqual(len(drones), 1)
        cfg2 = dict(drones[0]["config"], drone_id="drone_2", name="Wingman 2")

        # (a) Idle WS client receives immediate sim_frame with 2nd drone and can focus_drone on it
        async with self.client.ws_connect(f"/ws/room/{tid}") as ws:
            await ws.send_json({"type": "auth", "token": u["token"]})
            self.assertEqual((await ws.receive_json())["type"], "auth_ok")
            init_frame = await ws.receive_json()
            self.assertEqual(init_frame["type"], "sim_frame")
            self.assertEqual(set(init_frame["telemetry"]["drones"].keys()), {"drone_1"})

            # Direct broadcast_room_now returns True when client connected
            self.assertTrue(await rm.broadcast_room_now(tid))
            direct_frame = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
            self.assertEqual(direct_frame["type"], "sim_frame")

            r_add = await self.client.post("/api/team/drones", json={"config": cfg2, "code": ""}, headers=hu)
            self.assertEqual(r_add.status, 200)
            add_data = await r_add.json()
            self.assertTrue(add_data["ok"])
            self.assertEqual(add_data["drone_id"], "drone_2")
            self.assertTrue(add_data["is_new"])
            self.assertTrue(add_data["rebuilt"])
            self.assertFalse(add_data["needs_restart"])
            self.assertEqual(add_data["fleet_count"], 2)
            self.assertEqual(add_data["max_drones"], max_drones)

            got_fleet_evt = None
            got_spawn_frame = None
            for _ in range(10):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "room_event" and m.get("event") == "fleet_updated":
                    got_fleet_evt = m["data"]
                elif m.get("type") == "sim_frame" and "drone_2" in m["telemetry"]["drones"]:
                    got_spawn_frame = m
                if got_fleet_evt is not None and got_spawn_frame is not None:
                    break
            self.assertIsNotNone(got_fleet_evt, "Expected fleet_updated WS event after idle POST /api/team/drones")
            self.assertIsNotNone(got_spawn_frame, "Expected immediate sim_frame containing drone_2 after idle add")
            self.assertEqual(set(got_spawn_frame["telemetry"]["drones"].keys()), {"drone_1", "drone_2"})
            self.assertTrue(got_fleet_evt["is_new"])
            self.assertTrue(got_fleet_evt["rebuilt"])
            self.assertFalse(got_fleet_evt["needs_restart"])
            self.assertEqual(got_fleet_evt["fleet_count"], 2)
            self.assertEqual(got_fleet_evt["max_drones"], max_drones)

            # Focusing newly added drone_2 on the SAME WS connection must succeed (proves stale-room fix)
            await ws.send_json({"type": "focus_drone", "drone_id": "drone_2"})
            focused_frame = None
            for _ in range(10):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "error":
                    self.fail(f"Unexpected WS error when focusing newly added drone_2: {m}")
                if m.get("type") == "sim_frame" and m.get("focus_drone_id") == "drone_2":
                    focused_frame = m
                    break
            self.assertIsNotNone(focused_frame, "Expected sim_frame focused on newly added drone_2")

            # Orbiting with newly added focus_drone_id must also succeed without error
            await ws.send_json({"type": "orbit", "azimuth": 95.0, "focus_drone_id": "drone_2"})
            orbited = False
            for _ in range(8):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "error":
                    self.fail(f"Unexpected WS error on orbit after rebuild: {m}")
                if m.get("type") == "sim_frame" and m.get("focus_drone_id") == "drone_2":
                    orbited = True
                    break
            self.assertTrue(orbited)

            # Updating existing drone reports is_new=False, rebuilt=True, fleet_count=2
            cfg2_upd = dict(cfg2, name="Wingman 2B")
            r_upd = await self.client.post("/api/team/drones", json={"config": cfg2_upd, "code": ""}, headers=hu)
            self.assertEqual(r_upd.status, 200)
            upd_data = await r_upd.json()
            self.assertFalse(upd_data["is_new"])
            self.assertTrue(upd_data["rebuilt"])
            self.assertEqual(upd_data["fleet_count"], 2)
            # Drain update event + frame before delete
            for _ in range(6):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "sim_frame" and m["telemetry"]["drones"].get("drone_2", {}).get("name") == "Wingman 2B":
                    break

            # (b) DELETE /api/team/drones/drone_2 on idle room rebuilds & immediately broadcasts 1-drone frame
            r_del = await self.client.delete("/api/team/drones/drone_2", headers=hu)
            self.assertEqual(r_del.status, 200)
            del_data = await r_del.json()
            self.assertTrue(del_data["ok"])
            self.assertEqual(del_data["deleted_drone_id"], "drone_2")
            self.assertTrue(del_data["rebuilt"])
            self.assertFalse(del_data["needs_restart"])
            self.assertEqual(del_data["fleet_count"], 1)
            self.assertEqual(del_data["max_drones"], max_drones)

            del_evt = None
            del_frame = None
            for _ in range(10):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "room_event" and m.get("event") == "fleet_updated" and m["data"].get("deleted_drone_id") == "drone_2":
                    del_evt = m["data"]
                elif m.get("type") == "sim_frame" and "drone_2" not in m["telemetry"]["drones"]:
                    del_frame = m
                if del_evt is not None and del_frame is not None:
                    break
            self.assertIsNotNone(del_evt, "Expected fleet_updated WS event after idle DELETE")
            self.assertIsNotNone(del_frame, "Expected immediate sim_frame without drone_2 after idle DELETE")
            self.assertEqual(set(del_frame["telemetry"]["drones"].keys()), {"drone_1"})
            self.assertEqual(del_frame["focus_drone_id"], "drone_1")
            self.assertTrue(del_evt["rebuilt"])
            self.assertEqual(del_evt["fleet_count"], 1)
            self.assertEqual(del_evt["max_drones"], max_drones)

        # Confirm WS finally: cleaned up client from LIVE rebuilt ManagedRoom (not stale room)
        await asyncio.sleep(0.05)
        self.assertEqual(len(rm.rooms[tid].clients), 0)
        self.assertFalse(await rm.broadcast_room_now(tid))

        # (c) POST /api/team/drones while room is running returns needs_restart=True, rebuilt=False,
        # and leaves active run uninterrupted until reset
        async with self.client.ws_connect(f"/ws/room/{tid}") as ws:
            await ws.send_json({"type": "auth", "token": u["token"]})
            self.assertEqual((await ws.receive_json())["type"], "auth_ok")
            self.assertEqual((await ws.receive_json())["type"], "sim_frame")

            r_start = await self.client.post("/api/sim/start", headers=hu)
            self.assertEqual(r_start.status, 200)

            sim_time_before = 0.0
            for _ in range(25):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "sim_frame" and m["telemetry"]["status"] == "running" and m["telemetry"]["sim_time"] > 0.0:
                    sim_time_before = m["telemetry"]["sim_time"]
                    break
            self.assertGreater(sim_time_before, 0.0, "Simulation should be actively running")

            running_room = rm.rooms[tid]
            r_add_running = await self.client.post("/api/team/drones", json={"config": cfg2, "code": ""}, headers=hu)
            self.assertEqual(r_add_running.status, 200)
            run_add_data = await r_add_running.json()
            self.assertTrue(run_add_data["ok"])
            self.assertTrue(run_add_data["is_new"])
            self.assertFalse(run_add_data["rebuilt"])
            self.assertTrue(run_add_data["needs_restart"])
            self.assertEqual(run_add_data["fleet_count"], 2)
            self.assertEqual(run_add_data["max_drones"], max_drones)

            # Active room object was NOT replaced and keeps running uninterrupted with drone_1 only
            self.assertIs(rm.rooms[tid], running_room)
            self.assertEqual(running_room.session.status, "running")

            running_fleet_evt = None
            still_running_frame = None
            for _ in range(20):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "room_event" and m.get("event") == "fleet_updated":
                    running_fleet_evt = m["data"]
                elif (
                    running_fleet_evt is not None
                    and m.get("type") == "sim_frame"
                    and m["telemetry"]["status"] == "running"
                    and m["telemetry"]["sim_time"] >= sim_time_before
                ):
                    still_running_frame = m
                    break
            self.assertIsNotNone(running_fleet_evt)
            self.assertTrue(running_fleet_evt["needs_restart"])
            self.assertFalse(running_fleet_evt["rebuilt"])
            self.assertTrue(running_fleet_evt["is_new"])
            self.assertEqual(running_fleet_evt["fleet_count"], 2)
            self.assertIsNotNone(still_running_frame)
            self.assertEqual(set(still_running_frame["telemetry"]["drones"].keys()), {"drone_1"})

            # Reset spawns full 2-drone fleet immediately and focus_drone works on the same WS
            r_reset = await self.client.post("/api/sim/reset", headers=hu)
            self.assertEqual(r_reset.status, 200)
            self.assertEqual((await r_reset.json())["status"], "idle")
            self.assertIsNot(rm.rooms[tid], running_room)

            reset_frame = None
            for _ in range(15):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "sim_frame" and m["telemetry"]["status"] == "idle" and "drone_2" in m["telemetry"]["drones"]:
                    reset_frame = m
                    break
            self.assertIsNotNone(reset_frame, "Expected immediate idle sim_frame with both drones after reset")
            self.assertEqual(set(reset_frame["telemetry"]["drones"].keys()), {"drone_1", "drone_2"})

            await ws.send_json({"type": "focus_drone", "drone_id": "drone_2"})
            post_reset_focus = None
            for _ in range(10):
                m = await asyncio.wait_for(ws.receive_json(), timeout=2.0)
                if m.get("type") == "error":
                    self.fail(f"Unexpected WS error focusing drone_2 after reset: {m}")
                if m.get("type") == "sim_frame" and m.get("focus_drone_id") == "drone_2":
                    post_reset_focus = m
                    break
            self.assertIsNotNone(post_reset_focus)

    async def test_host_live_monitor_ws_overseer_security_and_live_code(self):
        # Register a participant and create a team
        u = await self._register("overseer_pilot")
        hu = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "Alpha Lab"}, headers=hu)).json())["team"]
        tid = team["team_id"]
        drones = (await (await self.client.get("/api/team/drones", headers=hu)).json())["drones"]

        # 1. Non-host participant MUST be rejected with 4403 Forbidden on /ws/host/monitor
        async with self.client.ws_connect("/ws/host/monitor") as ws_bad:
            await ws_bad.send_json({"type": "auth", "token": u["token"]})
            err = await asyncio.wait_for(ws_bad.receive_json(), timeout=2.0)
            self.assertEqual(err["type"], "error")
            self.assertEqual(err["code"], "forbidden")
            close_msg = await asyncio.wait_for(ws_bad.receive(), timeout=2.0)
            self.assertEqual(close_msg.data, 4403)

        # 2. Host connects to /ws/host/monitor, receives live snapshot, selects team, and receives live code updates
        host = await self._login("host", "host123")
        async with self.client.ws_connect("/ws/host/monitor") as ws_host:
            await ws_host.send_json({"type": "auth", "token": host["token"]})
            auth_ok = await asyncio.wait_for(ws_host.receive_json(), timeout=2.0)
            self.assertEqual(auth_ok["type"], "auth_ok")
            self.assertEqual(auth_ok["scope"], "host_monitor")

            snap_msg = await asyncio.wait_for(ws_host.receive_json(), timeout=3.0)
            self.assertEqual(snap_msg["type"], "host_snapshot")
            rooms = snap_msg["data"]["rooms"]
            alpha = next((r for r in rooms if r["team"]["team_id"] == tid), None)
            self.assertIsNotNone(alpha)
            self.assertGreaterEqual(alpha["drones"][0]["code_lines"], 1)

            # Subscribe to live overseer detail for Alpha Lab
            await ws_host.send_json({"type": "set_options", "watch_team_id": tid, "watch_view": "top_down"})
            detail1 = None
            for _ in range(8):
                m = await asyncio.wait_for(ws_host.receive_json(), timeout=3.0)
                if m.get("type") == "host_team_detail" and m["data"]["team"]["team_id"] == tid:
                    detail1 = m["data"]
                    break
            self.assertIsNotNone(detail1, "Host should receive initial host_team_detail")
            self.assertEqual(detail1["view_mode"], "top_down")
            self.assertIn("def step", detail1["drones"][0]["code"])

            # Participant edits and saves new code -> host monitor receives updated code live!
            new_code = "def step(drone):\n    # HOST_LIVE_CODE_SENTINEL\n    drone.log('overseer check')\n"
            r_save = await self.client.post(
                "/api/team/drones",
                json={"config": drones[0]["config"], "code": new_code},
                headers=hu,
            )
            self.assertEqual(r_save.status, 200)

            detail2 = None
            for _ in range(12):
                m = await asyncio.wait_for(ws_host.receive_json(), timeout=3.0)
                if m.get("type") == "host_team_detail":
                    d0 = m["data"]["drones"][0]
                    if not d0.get("code_unchanged") and "HOST_LIVE_CODE_SENTINEL" in (d0.get("code") or ""):
                        detail2 = m["data"]
                        break
            self.assertIsNotNone(detail2, "Host monitor should push newly saved participant code live")

            # Ping/pong latency check
            await ws_host.send_json({"type": "ping", "ts": 123456})
            got_pong = False
            for _ in range(8):
                m = await asyncio.wait_for(ws_host.receive_json(), timeout=2.0)
                if m.get("type") == "pong" and m.get("ts") == 123456:
                    got_pong = True
                    break
            self.assertTrue(got_pong)

    async def test_team_final_submission_freeze_validation_and_host_lock(self):
        import sqlite3
        import tempfile
        from dronesim.competition.database import HackathonDatabase

        # 0. Verify idempotent SQLite migration on a legacy teams table missing submission columns
        with tempfile.TemporaryDirectory() as td:
            legacy_path = os.path.join(td, "legacy.db")
            conn = sqlite3.connect(legacy_path)
            conn.execute(
                """
                CREATE TABLE teams (
                    team_id TEXT PRIMARY KEY,
                    name TEXT UNIQUE NOT NULL,
                    invite_code TEXT UNIQUE NOT NULL,
                    owner_user_id TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO teams (team_id, name, invite_code, owner_user_id, created_at) VALUES (?, ?, ?, ?, ?)",
                ("team_legacy", "Legacy Crew", "ABC123", "usr_1", 1000.0),
            )
            conn.commit()
            conn.close()

            migrated_db = HackathonDatabase(legacy_path)
            legacy_team = migrated_db.get_team("team_legacy")
            self.assertIsNotNone(legacy_team)
            self.assertFalse(legacy_team["ready_for_final"])
            self.assertFalse(legacy_team["submission_locked"])
            self.assertIsNone(legacy_team["submitted_at"])

        # 1. Register participant & create team
        u = await self._register("submit_pilot")
        hu = {"Authorization": f"Bearer {u['token']}"}
        team = (await (await self.client.post("/api/teams/create", json={"name": "Finalists"}, headers=hu)).json())["team"]
        tid = team["team_id"]
        self.assertFalse(team["ready_for_final"])
        self.assertFalse(team["submission_locked"])

        drones = (await (await self.client.get("/api/team/drones", headers=hu)).json())["drones"]
        cfg = drones[0]["config"]
        valid_code = drones[0]["code"]

        # 2. Save forbidden sandbox code -> submit for Final MUST fail with 400
        bad_code = "import os\ndef step(drone):\n    pass\n"
        r_bad = await self.client.post("/api/team/drones", json={"config": cfg, "code": bad_code}, headers=hu)
        self.assertEqual(r_bad.status, 200)
        r_sub_fail = await self.client.post("/api/team/submission", json={"ready": True, "lock": True}, headers=hu)
        self.assertEqual(r_sub_fail.status, 400)
        sub_fail_body = await r_sub_fail.json()
        self.assertIn("Cannot submit", sub_fail_body["error"])
        self.assertTrue(len(sub_fail_body.get("errors", [])) >= 1)

        # 3. Restore valid code -> submit for Final succeeds, locks team, and pushes live to Host Monitor
        r_fix = await self.client.post("/api/team/drones", json={"config": cfg, "code": valid_code}, headers=hu)
        self.assertEqual(r_fix.status, 200)

        host = await self._login("host", "host123")
        hh = {"Authorization": f"Bearer {host['token']}"}
        async with self.client.ws_connect("/ws/host/monitor") as ws_host:
            await ws_host.send_json({"type": "auth", "token": host["token"]})
            await asyncio.wait_for(ws_host.receive_json(), timeout=2.0)  # auth_ok
            await asyncio.wait_for(ws_host.receive_json(), timeout=3.0)  # initial snapshot

            r_sub = await self.client.post("/api/team/submission", json={"ready": True, "lock": True}, headers=hu)
            self.assertEqual(r_sub.status, 200)
            sub_body = await r_sub.json()
            self.assertTrue(sub_body["team"]["ready_for_final"])
            self.assertTrue(sub_body["team"]["submission_locked"])
            self.assertEqual(sub_body["team"]["submitted_by"], "submit_pilot")
            self.assertIsNotNone(sub_body["team"]["submitted_at"])

            # Verify live Host Monitor snapshot reflects ready_for_final immediately
            saw_ready = False
            for _ in range(8):
                m = await asyncio.wait_for(ws_host.receive_json(), timeout=3.0)
                if m.get("type") == "host_snapshot":
                    match = next((r for r in m["data"]["rooms"] if r["team"]["team_id"] == tid), None)
                    if match and match["team"]["ready_for_final"]:
                        saw_ready = True
                        break
            self.assertTrue(saw_ready, "Host Monitor WS should broadcast ready_for_final status immediately")

        # 4. While locked, editing or deleting drones returns 423 Locked, while practice sim still works
        r_edit_blocked = await self.client.post(
            "/api/team/drones", json={"config": cfg, "code": valid_code}, headers=hu
        )
        self.assertEqual(r_edit_blocked.status, 423)
        r_del_blocked = await self.client.delete(f"/api/team/drones/{cfg['drone_id']}", headers=hu)
        self.assertEqual(r_del_blocked.status, 423)
        r_sim_ok = await self.client.get("/api/sim/state", headers=hu)
        self.assertEqual(r_sim_ok.status, 200)

        # 5. Participant unlocks while global freeze is OFF -> edits work again
        r_unlock = await self.client.post("/api/team/submission", json={"ready": False, "lock": False}, headers=hu)
        self.assertEqual(r_unlock.status, 200)
        un_body = await r_unlock.json()
        self.assertFalse(un_body["team"]["ready_for_final"])
        self.assertFalse(un_body["team"]["submission_locked"])

        r_edit_ok = await self.client.post(
            "/api/team/drones", json={"config": cfg, "code": valid_code}, headers=hu
        )
        self.assertEqual(r_edit_ok.status, 200)

        # Re-submit before host global freeze
        r_sub2 = await self.client.post("/api/team/submission", json={"ready": True, "lock": True}, headers=hu)
        self.assertEqual(r_sub2.status, 200)

        # 6. Host enables global freeze (submissions_locked=True) -> blocks edits AND participant unlock (423)
        r_freeze = await self.client.post(
            "/api/host/settings", json={"submissions_locked": True}, headers=hh
        )
        self.assertEqual(r_freeze.status, 200)
        self.assertTrue((await r_freeze.json())["settings"]["submissions_locked"])

        r_unlock_frozen = await self.client.post(
            "/api/team/submission", json={"ready": False, "lock": False}, headers=hu
        )
        self.assertEqual(r_unlock_frozen.status, 423)
        r_edit_frozen = await self.client.post(
            "/api/team/drones", json={"config": cfg, "code": valid_code}, headers=hu
        )
        self.assertEqual(r_edit_frozen.status, 423)

        # 7. Host per-team override works even during global freeze; host unfreeze restores participant editing
        r_host_override = await self.client.post(
            f"/api/host/room/{tid}/submission", json={"ready": False, "lock": False}, headers=hh
        )
        self.assertEqual(r_host_override.status, 200)
        self.assertFalse((await r_host_override.json())["team"]["ready_for_final"])

        r_unfreeze = await self.client.post(
            "/api/host/settings", json={"submissions_locked": False}, headers=hh
        )
        self.assertEqual(r_unfreeze.status, 200)
        r_edit_after = await self.client.post(
            "/api/team/drones", json={"config": cfg, "code": valid_code}, headers=hu
        )
        self.assertEqual(r_edit_after.status, 200)


if __name__ == "__main__":
    unittest.main()
