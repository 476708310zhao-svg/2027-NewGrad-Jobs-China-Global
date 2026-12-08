#!/usr/bin/env python3
"""
Sync desensitized Zhiyin 2027 jobs/assessments/agencies data into the public
read-only Feishu Bitable (飞书只读公开库).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from feishu_client import FeishuBitableClient
from sync_from_feishu import (
    ROOT_DIR,
    build_agency_url,
    build_company_url,
    fetch_live_data,
    load_dotenv,
    load_field_mapping,
)

CN_TZ = timezone(timedelta(hours=8))

# Feishu Bitable field types: 1 = Text, 2 = Number, 15 = URL
FIELD_TEXT = 1
FIELD_NUMBER = 2
FIELD_URL = 15


def url_val(link: str, text: str) -> Dict[str, str] | None:
    if not link or not link.startswith(("http://", "https://")):
        return None
    return {"link": link, "text": text}


def ensure_table(
    client: FeishuBitableClient,
    app_token: str,
    existing: Dict[str, str],
    name: str,
    fields_spec: List[Dict[str, Any]],
) -> str:
    if name in existing:
        return existing[name]
    res = client._request(
        "POST",
        f"/bitable/v1/apps/{app_token}/tables",
        body={
            "table": {
                "name": name,
                "default_view_name": "默认视图",
                "fields": fields_spec,
            }
        },
    )
    table_id = res["data"]["table_id"]
    existing[name] = table_id
    return table_id


def replace_table_records(
    client: FeishuBitableClient,
    app_token: str,
    table_id: str,
    rows: List[Dict[str, Any]],
) -> None:
    # Delete existing records in batches of 500
    old_records = client.list_records(app_token, table_id)
    old_ids = [r["record_id"] for r in old_records if r.get("record_id")]
    for i in range(0, len(old_ids), 500):
        client._request(
            "POST",
            f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_delete",
            body={"records": old_ids[i : i + 500]},
        )

    # Insert new records in batches of 500
    for i in range(0, len(rows), 500):
        batch = [{"fields": {k: v for k, v in row.items() if v is not None and v != ""}} for row in rows[i : i + 500]]
        client._request(
            "POST",
            f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create",
            body={"records": batch},
        )


def main() -> int:
    load_dotenv(ROOT_DIR / ".env")
    app_id = os.getenv("FEISHU_APP_ID", "")
    app_secret = os.getenv("FEISHU_APP_SECRET", "")
    public_app_token = os.getenv("FEISHU_PUBLIC_APP_TOKEN", "")
    site_url = os.getenv("ZHIYIN_SITE_URL", "https://www.zhiyincareer.com/")
    miniprogram_name = os.getenv("ZHIYIN_MINIPROGRAM_NAME", "职引AI")
    github_url = os.getenv(
        "ZHIYIN_GITHUB_URL",
        "https://github.com/476708310zhao-svg/2027-NewGrad-Jobs-China-Global",
    )

    if not (app_id and app_secret and public_app_token):
        print("[ERROR] Missing FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_PUBLIC_APP_TOKEN", file=sys.stderr)
        return 1

    mapping = load_field_mapping()
    projects, assessments, agencies = fetch_live_data(mapping)
    domestic = [p for p in projects if not p["is_overseas"]]
    overseas = [p for p in projects if p["is_overseas"]]
    updated_date = datetime.now(CN_TZ).strftime("%Y-%m-%d")

    client = FeishuBitableClient(app_id, app_secret)
    tables = client.list_tables(public_app_token)
    existing = {t["name"]: t["table_id"] for t in tables}

    # 1. Intro & CTA table
    t_intro = ensure_table(
        client,
        public_app_token,
        existing,
        "📌 使用说明与职引入口",
        [
            {"field_name": "栏目", "type": FIELD_TEXT},
            {"field_name": "说明", "type": FIELD_TEXT},
            {"field_name": "快捷入口", "type": FIELD_URL},
        ],
    )
    intro_rows = [
        {
            "栏目": "🌐 职引官网（推荐）",
            "说明": f"按城市/行业/专业秒筛 5,000+ 实时官网直投岗位与校招日历（数据更新至 {updated_date}）",
            "快捷入口": url_val(site_url, "打开职引官网"),
        },
        {
            "栏目": "📱 微信小程序",
            "说明": f"微信搜索「{miniprogram_name}」：查 27 届校招日历、619 家笔试高频题型、56 家机构防坑评分",
            "快捷入口": url_val(site_url, f"微信搜：{miniprogram_name}"),
        },
        {
            "栏目": "💻 GitHub 每日自动更新库",
            "说明": "技术与海外双申同学欢迎 Star，每日自动同步国内外官网直投（告别过期死链）",
            "快捷入口": url_val(github_url, "前往 GitHub 仓库 Star"),
        },
        {
            "栏目": "📋 本公开库包含内容",
            "说明": f"点击底部标签切换：① 国内/双申直投（{len(domestic)} 家）② 海外 ATS 直投（{len(overseas)} 家）③ 机构防坑（{len(agencies)} 家）④ 笔试索引（{len(assessments)} 家）",
        },
        {
            "栏目": "⚠️ 合规与免责说明",
            "说明": "所有投递链接均直达企业官网/ATS；笔试与机构测评均基于公开信息客观整理，不承诺“官方原题/保过”，具体以企业官方通知为准。",
        },
    ]
    replace_table_records(client, public_app_token, t_intro, intro_rows)

    # 2. Domestic projects table
    project_fields = [
        {"field_name": "公司", "type": FIELD_TEXT},
        {"field_name": "行业", "type": FIELD_TEXT},
        {"field_name": "校招项目", "type": FIELD_TEXT},
        {"field_name": "招聘市场/地点", "type": FIELD_TEXT},
        {"field_name": "在招岗位数", "type": FIELD_NUMBER},
        {"field_name": "状态", "type": FIELD_TEXT},
        {"field_name": "官网直投链接", "type": FIELD_URL},
        {"field_name": "职引笔试与公司页", "type": FIELD_URL},
    ]

    def to_project_rows(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for p in items:
            comp_url = build_company_url(site_url, p["slug"])
            out.append(
                {
                    "公司": p["company"],
                    "行业": p["industry"],
                    "校招项目": p["program_name"],
                    "招聘市场/地点": p["locations"],
                    "在招岗位数": p["open_count"] if p["open_count"] > 0 else None,
                    "状态": p["status"],
                    "官网直投链接": url_val(p["apply_url"], "官网直投"),
                    "职引笔试与公司页": url_val(comp_url, "查看笔试/档案"),
                }
            )
        return out

    t_dom = ensure_table(client, public_app_token, existing, "🇨🇳 国内与双申27届直投", project_fields)
    replace_table_records(client, public_app_token, t_dom, to_project_rows(domestic))

    t_over = ensure_table(client, public_app_token, existing, "🌍 海外英美港澳新ATS直投", project_fields)
    replace_table_records(client, public_app_token, t_over, to_project_rows(overseas))

    # 3. Agencies table
    t_ag = ensure_table(
        client,
        public_app_token,
        existing,
        "🛡️ 求职机构客观防坑速查",
        [
            {"field_name": "机构名称", "type": FIELD_TEXT},
            {"field_name": "擅长方向", "type": FIELD_TEXT},
            {"field_name": "所在城市", "type": FIELD_TEXT},
            {"field_name": "公开价格参考", "type": FIELD_TEXT},
            {"field_name": "状态", "type": FIELD_TEXT},
            {"field_name": "客观摘要", "type": FIELD_TEXT},
            {"field_name": "职引深度测评", "type": FIELD_URL},
        ],
    )
    ag_rows = [
        {
            "机构名称": ag["name"],
            "擅长方向": ag["focus"],
            "所在城市": ag["region"],
            "公开价格参考": ag["price_range"],
            "状态": ag["status"],
            "客观摘要": ag["summary"],
            "职引深度测评": url_val(build_agency_url(site_url, ag["slug"]), "查看深度测评"),
        }
        for ag in agencies
    ]
    replace_table_records(client, public_app_token, t_ag, ag_rows)

    # 4. Assessments table (strictly desensitized — NO netdisk links)
    t_ass = ensure_table(
        client,
        public_app_token,
        existing,
        "📝 大厂笔试测评备考索引",
        [
            {"field_name": "公司", "type": FIELD_TEXT},
            {"field_name": "行业", "type": FIELD_TEXT},
            {"field_name": "招聘批次", "type": FIELD_TEXT},
            {"field_name": "覆盖方向", "type": FIELD_TEXT},
            {"field_name": "届别", "type": FIELD_TEXT},
            {"field_name": "核验状态", "type": FIELD_TEXT},
            {"field_name": "职引攻略页", "type": FIELD_URL},
        ],
    )
    ass_rows = [
        {
            "公司": a["company"],
            "行业": a["industry"],
            "招聘批次": a["vendor"],
            "覆盖方向": a["format"],
            "届别": a["duration"],
            "核验状态": a["difficulty"],
            "职引攻略页": url_val(build_company_url(site_url, a["slug"]), "查看备考攻略"),
        }
        for a in assessments
    ]
    replace_table_records(client, public_app_token, t_ass, ass_rows)

    # Clean up default empty table "数据表" if still present
    if "数据表" in existing:
        try:
            client._request("DELETE", f"/bitable/v1/apps/{public_app_token}/tables/{existing['数据表']}")
        except Exception:
            pass

    print(
        f"[OK] Synced public Feishu Bitable ({public_app_token}): "
        f"{len(domestic)} domestic, {len(overseas)} overseas, "
        f"{len(agencies)} agencies, {len(assessments)} assessments."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
