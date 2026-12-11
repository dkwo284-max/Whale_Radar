from datetime import datetime, timezone

from budget import UNLIMITED, allowance, describe, nz_today


def test_nz_day_resets_at_auckland_midnight():
    assert nz_today(datetime(2026, 10, 29, 10, 59, tzinfo=timezone.utc)) == "2026-10-29"   # 뉴질랜드 23:59
    assert nz_today(datetime(2026, 10, 29, 11, 0, tzinfo=timezone.utc)) == "2026-10-30"    # 뉴질랜드 00:00 (서머타임 UTC+13)


def test_no_daily_cap_even_after_heavy_use():
    # 앱마다 자기 Google 프로젝트 할당량을 쓰므로 하루 한도로 막지 않는다 (네트워크도 쓰지 않음)
    for used in (0, 7, 50):
        left, info = allowance("daily-brief", used, 7, "2026-10-30")
        assert left == UNLIMITED and info == {"mode": "unlimited", "used": used}
    assert "한도 없음" in describe("whale-radar", UNLIMITED, {"used": 3})
