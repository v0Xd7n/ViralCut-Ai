from __future__ import annotations

import json
from typing import Any, Dict, Optional
import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.logging import logger
from app.core.security import decrypt_secret
from app.models.db_models import AppSetting


class HybridAIRouter:
    """Routes context/classification/title tasks across Local AI and consented Cloud LLM providers."""

    def get_routing_config(self, db: Optional[Session] = None) -> Dict[str, Any]:
        mode = settings.ai_routing_mode
        consent = settings.cloud_upload_consent
        openai_key = settings.openai_api_key
        gemini_key = settings.gemini_api_key
        anthropic_key = settings.anthropic_api_key

        if db is not None:
            rows = {r.key: r for r in db.query(AppSetting).all()}
            if "ai_routing_mode" in rows:
                mode = str(rows["ai_routing_mode"].value.get("value", mode))
            if "cloud_upload_consent" in rows:
                consent = bool(rows["cloud_upload_consent"].value.get("value", consent))
            if "openai_api_key" in rows and rows["openai_api_key"].value.get("encrypted"):
                openai_key = decrypt_secret(rows["openai_api_key"].value["encrypted"])
            if "gemini_api_key" in rows and rows["gemini_api_key"].value.get("encrypted"):
                gemini_key = decrypt_secret(rows["gemini_api_key"].value["encrypted"])
            if "anthropic_api_key" in rows and rows["anthropic_api_key"].value.get("encrypted"):
                anthropic_key = decrypt_secret(rows["anthropic_api_key"].value["encrypted"])

        return {
            "mode": mode,
            "cloud_upload_consent": consent,
            "openai_api_key": openai_key,
            "gemini_api_key": gemini_key,
            "anthropic_api_key": anthropic_key,
        }

    def can_use_cloud(self, db: Optional[Session] = None, override_mode: Optional[str] = None) -> bool:
        cfg = self.get_routing_config(db)
        mode = override_mode or cfg["mode"]
        if mode == "local_only":
            return False
        if not cfg["cloud_upload_consent"]:
            return False
        return bool(cfg["openai_api_key"] or cfg["gemini_api_key"])

    def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        db: Optional[Session] = None,
        override_mode: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Invoke configured Cloud JSON completion only when authorized & consented; else None."""
        cfg = self.get_routing_config(db)
        mode = override_mode or cfg["mode"]
        if mode == "local_only" or not cfg["cloud_upload_consent"]:
            return None

        if cfg["openai_api_key"]:
            try:
                resp = httpx.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {cfg['openai_api_key']}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": "gpt-4o-mini",
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        "temperature": 0.3,
                    },
                    timeout=30.0,
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"]
                    return json.loads(content)
                logger.warning("OpenAI API returned %s", resp.status_code)
            except Exception as exc:
                logger.warning("Cloud OpenAI request failed, falling back to local AI: %s", exc)

        if cfg["gemini_api_key"]:
            for gem_model in ("gemini-2.5-flash", "gemini-2.0-flash"):
                try:
                    url = (
                        "https://generativelanguage.googleapis.com/v1beta/models/"
                        f"{gem_model}:generateContent?key={cfg['gemini_api_key']}"
                    )
                    resp = httpx.post(
                        url,
                        json={
                            "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]}],
                            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
                        },
                        timeout=30.0,
                    )
                    if resp.status_code == 200:
                        text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                        return json.loads(text)
                    logger.warning("Gemini API (%s) returned %s", gem_model, resp.status_code)
                except Exception as exc:
                    logger.warning("Cloud Gemini (%s) request failed, falling back: %s", gem_model, exc)

        return None


hybrid_ai_router = HybridAIRouter()
