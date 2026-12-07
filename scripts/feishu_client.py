#!/usr/bin/env python3
"""
Dependency-free Feishu (Lark) Open API client for Bitable (多维表格).
Requires only Python 3.9+ standard library.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

FEISHU_API_BASE = "https://open.feishu.cn/open-apis"
CN_TZ = timezone(timedelta(hours=8))


class FeishuAPIError(RuntimeError):
    """Raised when Feishu Open API returns a non-zero code or HTTP error."""


class FeishuBitableClient:
    def __init__(self, app_id: str, app_secret: str, timeout: int = 20) -> None:
        self.app_id = app_id.strip()
        self.app_secret = app_secret.strip()
        self.timeout = timeout
        self._token: Optional[str] = None
        self._token_expire_at: float = 0.0

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
        auth: bool = True,
        retries: int = 3,
    ) -> Dict[str, Any]:
        url = f"{FEISHU_API_BASE}{path}"
        if params:
            query = urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None and v != ""}
            )
            if query:
                url = f"{url}?{query}"

        headers = {"Content-Type": "application/json; charset=utf-8"}
        if auth:
            headers["Authorization"] = f"Bearer {self.get_tenant_access_token()}"

        data = json.dumps(body).encode("utf-8") if body is not None else None

        last_err: Optional[Exception] = None
        for attempt in range(1, retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                code = payload.get("code", 0)
                if code != 0:
                    raise FeishuAPIError(
                        f"Feishu API error {code}: {payload.get('msg', 'unknown')} ({path})"
                    )
                return payload
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as exc:
                last_err = exc
                if attempt < retries:
                    time.sleep(1.5 * attempt)
                else:
                    raise FeishuAPIError(f"HTTP request failed for {path}: {exc}") from exc
        raise FeishuAPIError(f"Request failed for {path}: {last_err}")

    def get_tenant_access_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_expire_at - 120:
            return self._token

        payload = self._request(
            "POST",
            "/auth/v3/tenant_access_token/internal",
            body={"app_id": self.app_id, "app_secret": self.app_secret},
            auth=False,
        )
        token = payload.get("tenant_access_token")
        if not token:
            raise FeishuAPIError("Missing tenant_access_token in response.")
        self._token = token
        self._token_expire_at = now + int(payload.get("expire", 7200))
        return token

    def list_tables(self, app_token: str) -> List[Dict[str, Any]]:
        tables: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            payload = self._request(
                "GET",
                f"/bitable/v1/apps/{app_token}/tables",
                params={"page_size": 100, "page_token": page_token},
            )
            data = payload.get("data") or {}
            tables.extend(data.get("items") or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
        return tables

    def list_fields(self, app_token: str, table_id: str) -> List[Dict[str, Any]]:
        fields: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            payload = self._request(
                "GET",
                f"/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
                params={"page_size": 100, "page_token": page_token},
            )
            data = payload.get("data") or {}
            fields.extend(data.get("items") or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
        return fields

    def list_records(self, app_token: str, table_id: str) -> List[Dict[str, Any]]:
        records: List[Dict[str, Any]] = []
        page_token: Optional[str] = None
        while True:
            payload = self._request(
                "GET",
                f"/bitable/v1/apps/{app_token}/tables/{table_id}/records",
                params={"page_size": 500, "page_token": page_token},
            )
            data = payload.get("data") or {}
            records.extend(data.get("items") or [])
            if not data.get("has_more"):
                break
            page_token = data.get("page_token")
        return records


def extract_text(value: Any) -> str:
    """Normalize diverse Feishu Bitable field values into a clean string."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        # Detect millisecond timestamps (e.g. 2020-01-01 to 2040-01-01)
        if 1_577_836_800_000 <= value <= 2_208_988_800_000:
            dt = datetime.fromtimestamp(value / 1000, tz=CN_TZ)
            return dt.strftime("%Y-%m-%d")
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        if "text" in value and value["text"]:
            return str(value["text"]).strip()
        if "link" in value and value["link"]:
            return str(value["link"]).strip()
        if "value" in value:
            return extract_text(value["value"])
        return ""
    if isinstance(value, list):
        parts: List[str] = []
        for item in value:
            if isinstance(item, dict):
                if "text" in item and item["text"]:
                    parts.append(str(item["text"]).strip())
                elif "name" in item and item["name"]:
                    parts.append(str(item["name"]).strip())
                elif "link" in item and item["link"]:
                    parts.append(str(item["link"]).strip())
                elif "value" in item:
                    text = extract_text(item["value"])
                    if text:
                        parts.append(text)
            else:
                text = extract_text(item)
                if text:
                    parts.append(text)
        return " / ".join(p for p in parts if p)
    return str(value).strip()


def extract_url(value: Any) -> str:
    """Extract a URL from Feishu link / text / rich-text fields."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        if value.get("link"):
            return str(value["link"]).strip()
        if value.get("text") and str(value["text"]).startswith(("http://", "https://")):
            return str(value["text"]).strip()
    if isinstance(value, list):
        for item in value:
            url = extract_url(item)
            if url.startswith(("http://", "https://")):
                return url
    return ""
