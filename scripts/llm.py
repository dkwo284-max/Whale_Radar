"""Gemini 무료 등급 호출 (JSON 응답). 키는 환경변수 GEMINI_API_KEY 에서만 읽는다."""
from __future__ import annotations

import json
import os
import time

import httpx

from common import log

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMError(RuntimeError):
    pass


class Gemini:
    def __init__(self, cfg: dict, client: httpx.Client | None = None):
        self.key = os.environ.get("GEMINI_API_KEY", "").strip()
        lc = cfg.get("llm", {})
        # 정해진 시각의 실제 배포 실행(AI_PROFILE=production)은 models_production(Flash 우선), 수동·테스트는 models(Flash-Lite 우선)
        production = os.environ.get("AI_PROFILE", "").strip().lower() == "production"
        # 역할별 모델: 테스트(수동) = Flash-Lite, 실제 실행의 정보 수집(분류·선별·번역) = Flash, 실제 실행의 요약·인사이트 = Gemini 4 Hydrogen
        # (앞 모델이 한도·과부하·없음이면 목록의 다음 모델로 자동 대체)
        self.models = list((lc.get("models_production") if production else None) or lc.get("models", ["gemini-flash-latest"]))
        self.models_insight = list((lc.get("models_insight_production") if production else None) or self.models)
        self.max_requests = int(lc.get("max_requests_per_run", 4))
        self.client = client or httpx.Client(timeout=float(lc.get("timeout_seconds", 240)))
        self.requests = 0

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def json_call(self, system: str, user: str, schema: dict, max_tokens: int = 16000, task: str = "collect") -> dict:
        """task: "collect"(정보 수집·분류·번역) 또는 "insight"(요약·해설)."""
        if not self.key:
            raise LLMError("GEMINI_API_KEY not set")
        if self.requests >= self.max_requests:
            raise LLMError("max_requests_per_run reached")
        # 예산(요청 수)에는 '응답을 받은' 호출만 센다 — 서버 과부하(503)·한도(429)로 실패한 호출이 하루 몫을 먹지 않게.
        # 대신 실패가 무한히 반복되지 않도록 시도 횟수 자체에도 상한(요청 상한의 3배)을 둔다.
        self.attempts = getattr(self, "attempts", 0) + 1
        if self.attempts > self.max_requests * 3:
            raise LLMError("max attempts per run reached")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema, "maxOutputTokens": max_tokens},
        }
        last = None
        for model in (self.models_insight if task == "insight" else self.models):
            for attempt in range(2):
                try:
                    r = self.client.post(URL.format(model=model), json=body, headers={"x-goog-api-key": self.key})
                except httpx.TransportError as e:
                    last = f"{model}: {e}"
                    time.sleep(10)
                    continue
                if r.status_code == 404:
                    last = f"{model}: 404"
                    break  # 없는 모델 → 다음 후보
                if r.status_code in (429, 500, 503) and attempt == 0:
                    time.sleep(30 if r.status_code == 429 else 15)
                    continue
                if r.status_code >= 400:
                    last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
                    break
                try:
                    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    log.info("gemini %s ok", model)
                    out = json.loads(text)
                    self.requests += 1
                    return out
                except Exception as e:  # noqa: BLE001
                    last = f"{model}: bad response {e}"
                    break
        raise LLMError(last or "all models failed")
