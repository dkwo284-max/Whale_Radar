"""AI 하루 한도: 없음 (2026-12-11부터).

※ 이 파일은 네 저장소(Daily Brief · 웨일 레이더 · 로봇 레이더 · SDV 레이더)에 똑같이 들어 있습니다.

- 앱마다 자기 Google 프로젝트의 Gemini 키(할당량도 프로젝트별)를 쓰므로, 앱끼리 하루 몫을 나누는
  공용 예산(My Hub budget.json)은 없앴습니다. 실제 상한은 Google 쪽 프로젝트 할당량이고,
  거기에 닿으면(429) llm.py 가 재시도·다음 모델로 넘어가거나 AI 없이(규칙·원문) 진행합니다.
- 한 번 실행에서 보내는 요청 수 상한(config 의 llm.max_requests)은 그대로 둡니다 — 실행 하나가 폭주하지 않게.
- allowance()·describe()·nz_today() 는 호출하는 쪽 코드를 그대로 두기 위해 남겨 둔 것입니다.
"""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

DAY_TZ = ZoneInfo("Pacific/Auckland")
UNLIMITED = 1_000_000  # '오늘 남은 몫' 자리에 들어가는 사실상 무제한 값 (요청 수는 실행별 max_requests 로만 묶임)


def nz_today(now: datetime | None = None) -> str:
    """오클랜드 기준 오늘 날짜 (00시에 바뀜). 사용량 장부(ai-usage.json)의 날짜 기준."""
    return (now or datetime.now(DAY_TZ)).astimezone(DAY_TZ).date().isoformat()


def allowance(app: str, own_used: int, fallback_guaranteed: int = 0, today: str | None = None,
              client=None) -> tuple[int, dict]:
    """오늘 이 앱이 더 보낼 수 있는 AI 요청 수 — 하루 한도가 없으므로 항상 UNLIMITED."""
    return UNLIMITED, {"mode": "unlimited", "used": own_used}


def describe(app: str, left: int, info: dict) -> str:
    return f"AI[{app}] 하루 한도 없음 (오늘 {info.get('used', 0)}회 사용, 실행당 상한은 llm.max_requests)"


if __name__ == "__main__":  # 점검용: python scripts/budget.py app-id 오늘사용량
    import sys

    left, info = allowance(sys.argv[1], int(sys.argv[2]))
    print(json.dumps({"left": left, **info}, ensure_ascii=False, indent=1))
