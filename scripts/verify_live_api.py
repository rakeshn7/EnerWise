"""Live HTTP workflow smoke verifier against a running Smart Energy Optimization Agent backend."""
import os
import sys
import httpx


BASE_URL = os.getenv("ENERWISE_API_URL", "http://127.0.0.1:8000")
DEMO_EMAIL = os.getenv("DEMO_USER_EMAIL", "facility.manager@enerwise.io")
DEMO_PASSWORD = os.getenv("DEMO_USER_PASSWORD", "EnerWiseDemo2026!")


def main() -> None:
    with httpx.Client(base_url=BASE_URL, timeout=60.0) as client:
        health = client.get("/api/health")
        assert health.status_code == 200, health.text
        assert health.json()["database_connected"] is True

        docs = client.get("/docs")
        assert docs.status_code == 200

        login = client.post(
            "/api/auth/login",
            json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD},
        )
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        buildings = client.get("/api/buildings", headers=headers)
        assert buildings.status_code == 200, buildings.text
        b_list = buildings.json()
        assert len(b_list) >= 2
        airport = next(b for b in b_list if b["building_type"] == "airport")
        hotel = next(b for b in b_list if b["building_type"] == "hotel")

        for b in (airport, hotel):
            bid = b["id"]
            mon = client.get(f"/api/monitoring/current/{bid}", headers=headers)
            assert mon.status_code == 200, mon.text

            sim_start = client.post(
                "/api/simulation/start",
                headers=headers,
                json={"building_id": bid, "speed_multiplier": 2.0, "steps_to_advance": 1},
            )
            assert sim_start.status_code == 200, sim_start.text

            sim_stop = client.post(
                "/api/simulation/stop",
                headers=headers,
                json={"building_id": bid},
            )
            assert sim_stop.status_code == 200, sim_stop.text

            fc = client.post(
                "/api/forecast/generate",
                headers=headers,
                json={"building_id": bid, "horizon_hours": 12},
            )
            assert fc.status_code == 201, fc.text

            events = client.get(f"/api/events/{bid}", headers=headers)
            assert events.status_code == 200, events.text
            assert len(events.json()) >= 1

            pre = client.post(
                "/api/preconditioning/recommend",
                headers=headers,
                json={"building_id": bid, "lookahead_hours": 12},
            )
            assert pre.status_code == 201, pre.text

            safety = client.post(
                "/api/safety/validate",
                headers=headers,
                json={
                    "building_id": bid,
                    "source_controller": "RL",
                    "proposed_setpoint_c": 14.0,
                    "proposed_ventilation_pct": 10.0,
                },
            )
            assert safety.status_code == 200, safety.text
            assert safety.json()["decision"] == "CORRECTED"

            rl_status = client.get(f"/api/rl/status?building_id={bid}", headers=headers)
            assert rl_status.status_code == 200, rl_status.text

            hybrid = client.post(
                "/api/optimization/run",
                headers=headers,
                json={"building_id": bid, "controller_mode": "HYBRID", "horizon_hours": 6},
            )
            assert hybrid.status_code == 201, hybrid.text

            ver = client.post(
                "/api/verification/run",
                headers=headers,
                json={"building_id": bid, "reporting_controller": "HYBRID", "duration_hours": 12, "seed": 42},
            )
            assert ver.status_code == 201, ver.text
            v_id = ver.json()["id"]

            rep = client.post(
                f"/api/reports/{bid}",
                headers=headers,
                json={"controller_filter": "ALL", "verification_run_id": v_id},
            )
            assert rep.status_code == 201, rep.text
            r_id = rep.json()["id"]

            csv_res = client.get(f"/api/reports/{r_id}/download?format=csv", headers=headers)
            assert csv_res.status_code == 200, csv_res.text

            pdf_res = client.get(f"/api/reports/{r_id}/download?format=pdf", headers=headers)
            assert pdf_res.status_code == 200 and pdf_res.content.startswith(b"%PDF-"), pdf_res.text

        ext = client.get("/api/integrations/status", headers=headers)
        assert ext.status_code == 200, ext.text
        print("All Prompt 1 & Prompt 2 live API workflows verified successfully.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Live API verification failed: {exc}", file=sys.stderr)
        sys.exit(1)
