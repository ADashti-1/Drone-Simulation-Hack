"""Phases 7, 8 & 9 Tests: Multiplayer team rooms, shared authoritative simulation,
team isolation, Host Control Panel permissions, Main Final Arena, and persistent leaderboard.
"""

import asyncio
import os
import tempfile
import unittest

from aiohttp.test_utils import TestClient, TestServer

from dronesim.competition.database import HackathonDatabase
from dronesim.server.app import create_app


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
        # Participant cannot access Host Control Panel
        r_forbid_host = await self.client.get("/api/host/overview", headers=h_alice)
        self.assertEqual(r_forbid_host.status, 403)
        # Team Beta cannot view Team Alpha's private WebSocket room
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

        # 5. Host inspects all teams, configures competition settings, and runs Final Shared Arena with BOTH teams!
        r_ov = await self.client.get("/api/host/overview", headers=h_host)
        self.assertEqual(r_ov.status, 200)
        ov = await r_ov.json()
        self.assertEqual(ov["teams_count"], 2)
        self.assertGreaterEqual(ov["users_count"], 4)

        r_insp = await self.client.get(f"/api/host/room/{team_a['team_id']}/inspect", headers=h_host)
        self.assertEqual(r_insp.status, 200)
        insp = await r_insp.json()
        self.assertIn("host_ground_truth", insp["telemetry"])

        # Host updates competition settings without touching code
        r_cfg = await self.client.post(
            "/api/host/settings",
            json={"num_hoops": 5, "duration_s": 90.0, "seed": 314},
            headers=h_host,
        )
        self.assertEqual(r_cfg.status, 200)
        self.assertEqual((await r_cfg.json())["settings"]["num_hoops"], 5)

        # Load BOTH teams simultaneously into Main Competition Final Arena
        r_fload = await self.client.post(
            "/api/host/final-arena/load",
            json={"team_ids": [team_a["team_id"], team_b["team_id"]]},
            headers=h_host,
        )
        self.assertEqual(r_fload.status, 200)
        fload = await r_fload.json()
        self.assertEqual(len(fload["telemetry"]["drones"]), 2)

        r_fstart = await self.client.post("/api/host/final-arena/control", json={"action": "start"}, headers=h_host)
        self.assertEqual(r_fstart.status, 200)
        await asyncio.sleep(0.30)
        r_fstop = await self.client.post("/api/host/final-arena/control", json={"action": "stop"}, headers=h_host)
        self.assertEqual(r_fstop.status, 200)

        # 6. Verify Leaderboard sorting & persistence across fresh DB instance
        db_direct: HackathonDatabase = self.app["db"]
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

        # Persistence check: re-open fresh HackathonDatabase on same SQLite file
        db_reloaded = HackathonDatabase(self.db_path)
        lb2 = db_reloaded.get_leaderboard(track="track_a", mode="team")
        self.assertEqual(len(lb2), 2)
        self.assertEqual(lb2[0]["team_name"], "Team Beta")


if __name__ == "__main__":
    unittest.main()
