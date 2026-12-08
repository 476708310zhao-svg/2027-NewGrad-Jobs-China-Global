#!/usr/bin/env python3
"""
Zhiyin (职引) 2027 New Grad Jobs & Assessment GitHub Repo Generator.

Modes:
  python scripts/sync_from_feishu.py --demo      # Generate full repo with sample data
  python scripts/sync_from_feishu.py --inspect   # List Feishu Bitable tables & field names
  python scripts/sync_from_feishu.py             # Live sync from Feishu Bitable API
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from feishu_client import FeishuBitableClient, extract_text, extract_url

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "field_mapping.json"
DOCS_DIR = ROOT_DIR / "docs"
DATA_DIR = ROOT_DIR / "data"
SNAPSHOT_PATH = DATA_DIR / "snapshot.json"
CN_TZ = timezone(timedelta(hours=8))

OVERSEAS_KEYWORDS = (
    "海外", "北美", "美国", "英国", "欧洲", "香港", "澳门", "新加坡", "日本",
    "澳洲", "澳大利亚", "加拿大", "德国", "法国", "爱尔兰", "荷兰", "瑞士",
    "global", "overseas", "us", "uk", "sg", "hk", "europe", "singapore",
)
DOMESTIC_KEYWORDS = ("中国内地", "国内", "大陆", "北京", "上海", "深圳", "广州", "杭州", "成都", "南京", "武汉")
CLOSED_KEYWORDS = ("已截止", "已结束", "关闭", "暂停", "已下架", "停招", "closed", "ended")


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def load_field_mapping() -> Dict[str, Dict[str, List[str]]]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def pick_field(
    fields: Dict[str, Any], candidates: List[str], *, as_url: bool = False
) -> str:
    for name in candidates:
        if name in fields and fields[name] not in (None, "", []):
            val = extract_url(fields[name]) if as_url else extract_text(fields[name])
            if val:
                return val
    return ""


def extract_linked_record_ids(fields: Dict[str, Any], candidates: List[str]) -> List[str]:
    for name in candidates:
        raw = fields.get(name)
        if isinstance(raw, list):
            ids: List[str] = []
            for item in raw:
                if isinstance(item, dict) and isinstance(item.get("record_ids"), list):
                    ids.extend(str(x) for x in item["record_ids"] if x)
            if ids:
                return ids
    return []


def md_escape(text: str, max_len: int = 0) -> str:
    if not text:
        return "-"
    cleaned = text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if max_len and len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned or "-"


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return cleaned


def is_overseas(region: str, locations: str) -> bool:
    combined = f"{region} {locations}".lower()
    has_overseas = any(k in combined for k in OVERSEAS_KEYWORDS)
    has_domestic = any(k in combined for k in DOMESTIC_KEYWORDS)
    if has_domestic and not has_overseas:
        return False
    if has_overseas and not has_domestic:
        return True
    # Dual-market (e.g. "中国内地、美国、新加坡") -> classify under domestic main table with dual label
    return False


def is_closed(status: str) -> bool:
    s = status.lower()
    return any(k in s for k in CLOSED_KEYWORDS)


def parse_int(value: str) -> int:
    m = re.search(r"\d+", value or "")
    return int(m.group(0)) if m else 0


def build_company_url(site_url: str, slug: str) -> str:
    if not site_url or not slug:
        return ""
    return f"{site_url.rstrip('/')}/company/{slug}"


def build_agency_url(site_url: str, slug: str) -> str:
    if not site_url or not slug:
        return ""
    return f"{site_url.rstrip('/')}/agency/{slug}"


def build_company_index(
    records: List[Dict[str, Any]], mapping: Dict[str, List[str]]
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    by_rec_id: Dict[str, Dict[str, Any]] = {}
    by_name: Dict[str, Dict[str, Any]] = {}
    all_companies: List[Dict[str, Any]] = []

    for rec in records:
        f = rec.get("fields") or {}
        name = pick_field(f, mapping["company"])
        if not name:
            continue
        rec_id = rec.get("record_id") or ""
        slug = pick_field(f, mapping["slug"]) or slugify(name)
        job_ids = extract_linked_record_ids(f, mapping.get("jobs_link", []))
        info = {
            "record_id": rec_id,
            "company": name,
            "slug": slug,
            "industry": pick_field(f, mapping["industry"]) or "综合",
            "hq": pick_field(f, mapping["hq"]) or "-",
            "market": pick_field(f, mapping["market"]) or "",
            "apply_url": pick_field(f, mapping["apply_url"], as_url=True),
            "status": pick_field(f, mapping["status"]) or "",
            "open_count": len(job_ids),
            "updated_at": pick_field(f, mapping["updated_at"]) or "",
        }
        if rec_id:
            by_rec_id[rec_id] = info
        by_name[name] = info
        all_companies.append(info)

    return by_rec_id, by_name, all_companies


def normalize_projects(
    records: List[Dict[str, Any]],
    mapping: Dict[str, List[str]],
    comp_by_rec: Dict[str, Dict[str, Any]],
    comp_by_name: Dict[str, Dict[str, Any]],
    all_companies: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    seen_company_keys: set[str] = set()

    for rec in records:
        f = rec.get("fields") or {}
        company = pick_field(f, mapping["company"])
        linked_comp_ids = extract_linked_record_ids(f, ["所属公司", "关联公司资料"])
        comp_info = None
        for cid in linked_comp_ids:
            if cid in comp_by_rec:
                comp_info = comp_by_rec[cid]
                break
        if not comp_info and company in comp_by_name:
            comp_info = comp_by_name[company]

        if not company and comp_info:
            company = comp_info["company"]
        if not company:
            continue

        region = pick_field(f, mapping["region"]) or (comp_info["market"] if comp_info else "")
        locations = pick_field(f, mapping["locations"]) or (comp_info["hq"] if comp_info else "-")
        slug = (comp_info["slug"] if comp_info and comp_info["slug"] else "") or pick_field(f, mapping["slug"]) or slugify(company)
        industry = (comp_info["industry"] if comp_info and comp_info["industry"] else "") or pick_field(f, mapping["industry"]) or "综合"
        status = pick_field(f, mapping["status"]) or "网申中"
        apply_url = pick_field(f, mapping["apply_url"], as_url=True) or (comp_info["apply_url"] if comp_info else "")

        linked_job_ids = extract_linked_record_ids(f, mapping.get("jobs_link", []))
        open_count = parse_int(pick_field(f, mapping["open_count"]))
        if open_count == 0:
            open_count = len(linked_job_ids) or (comp_info["open_count"] if comp_info else 0)

        seen_company_keys.add(slug or company)
        items.append(
            {
                "id": rec.get("record_id") or f"{company}-{slug}",
                "company": company,
                "slug": slug,
                "region": region or ("海外" if is_overseas(region, locations) else "国内"),
                "is_overseas": is_overseas(region, locations),
                "industry": industry,
                "program_name": pick_field(f, mapping["program_name"]) or "2027 届校招",
                "locations": locations or "-",
                "status": status,
                "is_closed": is_closed(status),
                "open_count": open_count,
                "apply_url": apply_url,
                "deadline": pick_field(f, mapping["deadline"]) or "招满即止",
                "updated_at": pick_field(f, mapping["updated_at"]) or "",
                "has_assessment": pick_field(f, mapping["has_assessment"]),
            }
        )

    # Supplement with active companies that have live ATS open jobs (especially overseas ATS)
    for comp in all_companies:
        key = comp["slug"] or comp["company"]
        if key in seen_company_keys:
            continue
        if comp["open_count"] <= 0 or not comp["apply_url"]:
            continue
        overseas_flag = is_overseas(comp["market"], comp["hq"])
        items.append(
            {
                "id": comp["record_id"] or f"comp-{key}",
                "company": comp["company"],
                "slug": comp["slug"],
                "region": comp["market"] or ("海外" if overseas_flag else "国内"),
                "is_overseas": overseas_flag,
                "industry": comp["industry"] or "综合",
                "program_name": "2027 New Grad / 校招直投" if overseas_flag else "2027 届校招/实习官网直投",
                "locations": comp["market"] or comp["hq"] or "-",
                "status": "在招",
                "is_closed": False,
                "open_count": comp["open_count"],
                "apply_url": comp["apply_url"],
                "deadline": "Rolling / 招满即止",
                "updated_at": comp["updated_at"],
                "has_assessment": "",
            }
        )

    items.sort(key=lambda x: (x["is_closed"], -x["open_count"], x["company"]))
    return items


def normalize_assessments(
    records: List[Dict[str, Any]],
    mapping: Dict[str, List[str]],
    comp_by_rec: Dict[str, Dict[str, Any]],
    comp_by_name: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rec in records:
        f = rec.get("fields") or {}
        company = pick_field(f, mapping["company"])
        if not company:
            continue
        linked_comp_ids = extract_linked_record_ids(f, mapping.get("company_link", []))
        comp_info = None
        for cid in linked_comp_ids:
            if cid in comp_by_rec:
                comp_info = comp_by_rec[cid]
                break
        if not comp_info and company in comp_by_name:
            comp_info = comp_by_name[company]

        slug = (comp_info["slug"] if comp_info and comp_info["slug"] else "") or pick_field(f, mapping["slug"]) or slugify(company)
        items.append(
            {
                "company": company,
                "slug": slug,
                "industry": pick_field(f, mapping["industry"]) or (comp_info["industry"] if comp_info else "综合"),
                "vendor": pick_field(f, mapping["vendor"]) or "27届校招",
                "format": pick_field(f, mapping["format"]) or "行测 / 专业笔试",
                "duration": pick_field(f, mapping["duration"]) or "2027届",
                "difficulty": pick_field(f, mapping["difficulty"]) or "-",
                "has_pack": pick_field(f, mapping["has_pack"]),
            }
        )
    items.sort(key=lambda x: (x["industry"], x["company"]))
    return items


def normalize_agencies(
    records: List[Dict[str, Any]], mapping: Dict[str, List[str]]
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rec in records:
        f = rec.get("fields") or {}
        name = pick_field(f, mapping["name"])
        if not name:
            continue
        slug = pick_field(f, mapping["slug"]) or slugify(name)
        items.append(
            {
                "name": name,
                "slug": slug,
                "focus": pick_field(f, mapping["focus"]) or "全行业",
                "region": pick_field(f, mapping["region"]) or "海内外",
                "price_range": pick_field(f, mapping["price_range"]) or "详见测评页",
                "status": pick_field(f, mapping["status"]) or "正常运营",
                "summary": pick_field(f, mapping["summary"]) or "-",
            }
        )
    items.sort(key=lambda x: ("停业" not in x["status"] and "预警" not in x["status"], x["name"]))
    return items


def get_demo_data() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    today = datetime.now(CN_TZ).strftime("%Y-%m-%d")
    projects = [
        {
            "id": "demo-meituan",
            "company": "美团",
            "slug": "meituan",
            "region": "国内",
            "is_overseas": False,
            "industry": "互联网",
            "program_name": "2027届秋季校园招聘",
            "locations": "北京 / 上海 / 成都",
            "status": "网申中",
            "is_closed": False,
            "open_count": 320,
            "apply_url": "https://campus.meituan.com/",
            "deadline": "招满即止",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-stripe",
            "company": "Stripe",
            "slug": "stripe",
            "region": "海外（美/欧/新）",
            "is_overseas": True,
            "industry": "海外科技",
            "program_name": "2027 New Grad Software Engineer",
            "locations": "Seattle / San Francisco / Dublin / Singapore",
            "status": "Open",
            "is_closed": False,
            "open_count": 42,
            "apply_url": "https://stripe.com/jobs/university",
            "deadline": "Rolling",
            "updated_at": today,
            "has_assessment": "是",
        },
    ]
    assessments = [
        {
            "company": "美团",
            "slug": "meituan",
            "industry": "互联网",
            "vendor": "秋招/春招",
            "format": "技术 / 产品 / 商业分析",
            "duration": "2027届",
            "difficulty": "已核验",
            "has_pack": "已覆盖",
        }
    ]
    agencies = [
        {
            "name": "职业蛙（CareerFrog）",
            "slug": "careerfrog",
            "focus": "海归及国内校招",
            "region": "国内 / 海外",
            "price_range": "历史公开套餐 ¥15,000 – ¥50,000",
            "status": "⚠️ 停业预警",
            "summary": "基于公开报道提示经营异常/停业风险，请勿向同名或关联渠道付款",
        }
    ]
    return projects, assessments, agencies


def load_previous_snapshot() -> Dict[str, Any]:
    if not SNAPSHOT_PATH.exists():
        return {}
    try:
        return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def format_project_row(item: Dict[str, Any], site_url: str, assessment_slugs: set[str]) -> str:
    apply_cell = f"[官网直投]({item['apply_url']})" if item["apply_url"] else "详见官网"
    company_url = build_company_url(site_url, item["slug"])
    has_guide = item["slug"] in assessment_slugs or item["has_assessment"] in ("是", "有", "True", "true", "1")
    if company_url and has_guide:
        guide_cell = f"[笔试/公司页]({company_url})"
    elif company_url:
        guide_cell = f"[公司档案]({company_url})"
    else:
        guide_cell = "-"

    open_str = f"{item['open_count']}+" if item["open_count"] > 0 else "-"
    return (
        f"| **{md_escape(item['company'], 28)}** "
        f"| {md_escape(item['industry'], 20)} "
        f"| {md_escape(item['program_name'], 32)} "
        f"| {md_escape(item['locations'], 26)} "
        f"| {open_str} "
        f"| {md_escape(item['status'], 16)} "
        f"| {apply_cell} "
        f"| {guide_cell} |"
    )


def render_readme(
    *,
    projects: List[Dict[str, Any]],
    assessments: List[Dict[str, Any]],
    agencies: List[Dict[str, Any]],
    new_projects: List[Dict[str, Any]],
    site_url: str,
    miniprogram_name: str,
    feishu_public_url: str,
    updated_date: str,
) -> str:
    domestic = [p for p in projects if not p["is_overseas"]]
    overseas = [p for p in projects if p["is_overseas"]]
    open_projects = [p for p in projects if not p["is_closed"]]
    total_openings = sum(p["open_count"] for p in open_projects)
    assessment_slugs = {a["slug"] for a in assessments}

    domestic_preview = domestic[:35]
    overseas_preview = overseas[:30]
    agency_preview = agencies[:15]

    lines: List[str] = [
        "# 2027 届国内外校招官网直投汇总（每日自动更新）｜职引 Zhiyin",
        "",
        f"![Last Updated](https://img.shields.io/badge/每日自动更新-{updated_date.replace('-', '--')}-2563EB?style=flat-square) "
        f"![Active Projects](https://img.shields.io/badge/在招校招企业-{len(open_projects)}-10B981?style=flat-square) "
        f"![Openings](https://img.shields.io/badge/实时直投岗位-{total_openings}%2B-F59E0B?style=flat-square) "
        f"![Assessments](https://img.shields.io/badge/笔试测评台账-{len(assessments)}家-6366F1?style=flat-square) "
        f"![Agencies](https://img.shields.io/badge/机构防坑测评-{len(agencies)}家-EF4444?style=flat-square)",
        "",
        "> **告别过期死链与二手焦虑营销。** 本仓库由 **职引（Zhiyin）** 自动化巡检底座每日同步飞书《27 届企业资料库》，聚焦 **国内大厂 + 英美港澳新海外双申官网直投**，同步附带 **笔试测评索引** 与 **求职机构客观测评**。",
        "",
        "### 🚀 快捷入口（全站免费查岗位 / 笔试 / 机构防坑）",
        "",
        f"- 🌐 **职引官网（按城市/行业/岗位秒筛）**：{site_url}",
        f"- 📱 **微信小程序**：微信搜索 **`{miniprogram_name}`**（查 27 届校招日历、笔试高频题型、机构防坑评分）",
    ]
    if feishu_public_url and "your-org.feishu.cn" not in feishu_public_url:
        lines.append(f"- 📋 **飞书只读公开库（支持在线筛选）**：{feishu_public_url}")
    lines.extend(
        [
            "- ⭐ **觉得有用请点右上角 `Star`**，随时追踪 27 届校招每日更新。",
            "",
            "---",
            "",
            "## 📑 目录导航",
            "",
            "- [🔥 今日 / 近期新开速递](#-今日--近期新开速递)",
            f"- [🇨🇳 国内 27 届校招官网直投（精选 {len(domestic_preview)} / 共 {len(domestic)} 家）](#-国内-27-届校招官网直投) · [查看国内完整版 →](docs/domestic.md)",
            f"- [🌍 海外英美港澳新 27 届 New Grad 直投（精选 {len(overseas_preview)} / 共 {len(overseas)} 家）](#-海外英美港澳新-27-届-new-grad-直投) · [查看海外完整版 →](docs/overseas.md)",
            f"- [📝 大厂笔试测评备考索引（共 {len(assessments)} 家）](docs/assessments.md)",
            f"- [🛡️ 求职机构客观防坑速查（共 {len(agencies)} 家）](#-求职机构客观防坑速查) · [查看完整测评表 →](docs/agencies.md)",
            "",
            "---",
            "",
            "## 🔥 今日 / 近期新开速递",
            "",
        ]
    )

    if new_projects:
        lines.append(f"本次同步较上次新增 **{len(new_projects)}** 个校招企业/项目（展示前 15 条）：")
        lines.append("")
        for p in new_projects[:15]:
            link = f"[官网直投]({p['apply_url']})" if p["apply_url"] else "见官网"
            lines.append(
                f"- **{md_escape(p['company'], 28)}**（{md_escape(p['region'], 18)} · {md_escape(p['industry'], 18)}）— {md_escape(p['program_name'], 30)} | {link}"
            )
    else:
        lines.append(f"- 当前数据已同步至 **{updated_date}**（每日北京时间 `06:15` 自动巡检更新）。")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 🇨🇳 国内 27 届校招官网直投",
            "",
            f"> 共收录 **{len(domestic)}** 家国内/双申校招项目（本页展示前 {len(domestic_preview)} 条，完整列表见 [docs/domestic.md](docs/domestic.md)）。",
            "",
            "| 公司 | 行业 | 校招项目 | 招聘市场/地点 | 在招数 | 状态 | 官方直投 | 职引攻略 |",
            "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
        ]
    )
    for item in domestic_preview:
        lines.append(format_project_row(item, site_url, assessment_slugs))

    lines.extend(
        [
            "",
            "---",
            "",
            "## 🌍 海外英美港澳新 27 届 New Grad 直投",
            "",
            f"> 共收录 **{len(overseas)}** 家海外 ATS 直投企业/项目（本页展示前 {len(overseas_preview)} 条，完整列表见 [docs/overseas.md](docs/overseas.md)）。",
            "",
            "| 公司 | 行业 | 项目名称 | 覆盖市场/总部 | 在招数 | 状态 | 官方直投 | 职引档案 |",
            "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
        ]
    )
    for item in overseas_preview:
        lines.append(format_project_row(item, site_url, assessment_slugs))

    lines.extend(
        [
            "",
            "---",
            "",
            "## 🛡️ 求职机构客观防坑速查",
            "",
            f"> 共覆盖 **{len(agencies)}** 家海内外求职机构客观档案，含公开套餐参考与经营风险预警（完整列表见 [docs/agencies.md](docs/agencies.md)）。",
            "",
            "| 机构名称 | 擅长方向 | 所在城市 | 公开价格参考 | 状态 | 客观摘要 | 深度测评 |",
            "| :--- | :--- | :--- | :--- | :---: | :--- | :---: |",
        ]
    )
    for ag in agency_preview:
        ag_url = build_agency_url(site_url, ag["slug"])
        detail_cell = f"[查看测评]({ag_url})" if ag_url else "-"
        lines.append(
            f"| **{md_escape(ag['name'], 26)}** "
            f"| {md_escape(ag['focus'], 24)} "
            f"| {md_escape(ag['region'], 16)} "
            f"| {md_escape(ag['price_range'], 24)} "
            f"| {md_escape(ag['status'], 16)} "
            f"| {md_escape(ag['summary'], 48)} "
            f"| {detail_cell} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## ⚠️ 合规与免责声明",
            "",
            "1. **官网直投链接**：本仓库所有投递链接均直接指向企业官方招聘网站或官方 ATS，具体岗位开放状态、截止时间与录用要求以企业官网最新通知为准。",
            "2. **笔试测评说明**：职引整理的笔试测评信息均为基于公开信息与高频题型整理的备考参考，旨在帮助同学熟悉测评节奏，不提供也不承诺“官方原题”“保过”等违规内容。",
            "3. **求职机构测评**：所有机构对比与风险提示均严格基于公开工商信息、公开报道及用户可核验资料客观整理，仅供签约前辅助决策参考。",
            "4. **纠错与补充**：如发现链接失效或新增 27 届校招项目，欢迎提 Issue / PR，我们会在每日巡检中及时核验更新。",
            "",
        ]
    )
    return "\n".join(lines)


def render_project_subpage(
    *,
    title: str,
    subtitle: str,
    items: List[Dict[str, Any]],
    site_url: str,
    assessment_slugs: set[str],
    updated_date: str,
) -> str:
    lines = [
        f"# {title}",
        "",
        f"> {subtitle} · 更新日期：`{updated_date}` · [← 返回主页](../README.md) · [访问职引官网筛选]({site_url})",
        "",
        "| 公司 | 行业 | 校招项目 | 招聘市场/地点 | 在招数 | 状态 | 官方直投 | 职引攻略 |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    for item in items:
        lines.append(format_project_row(item, site_url, assessment_slugs))
    lines.append("")
    return "\n".join(lines)


def render_assessments_page(
    *,
    assessments: List[Dict[str, Any]],
    site_url: str,
    miniprogram_name: str,
    updated_date: str,
) -> str:
    lines = [
        "# 大厂笔试测评备考索引（27 届）",
        "",
        f"> 更新日期：`{updated_date}` · 共收录 **{len(assessments)}** 家企业测评台账 · [← 返回主页](../README.md)",
        f"> 完整分题型练习指南与高频题型说明，请前往 [职引官网]({site_url}) 或微信搜索小程序 **`{miniprogram_name}`**。",
        "",
        "| 公司 | 行业 | 招聘批次 | 覆盖方向/模块 | 届别 | 核验状态 | 职引攻略页 |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: |",
    ]
    for item in assessments:
        url = build_company_url(site_url, item["slug"])
        link = f"[查看攻略]({url})" if url else "-"
        lines.append(
            f"| **{md_escape(item['company'], 26)}** "
            f"| {md_escape(item['industry'], 20)} "
            f"| {md_escape(item['vendor'], 18)} "
            f"| {md_escape(item['format'], 36)} "
            f"| {md_escape(item['duration'], 12)} "
            f"| {md_escape(item['difficulty'], 16)} "
            f"| {link} |"
        )
    lines.extend(
        [
            "",
            "---",
            "*说明：以上为基于公开资料整理的常见测评形式与高频题型练习参考，具体以各企业官方笔试通知为准。*",
            "",
        ]
    )
    return "\n".join(lines)


def render_agencies_page(
    *,
    agencies: List[Dict[str, Any]],
    site_url: str,
    updated_date: str,
) -> str:
    lines = [
        "# 海内外求职机构客观防坑测评索引",
        "",
        f"> 更新日期：`{updated_date}` · 共收录 **{len(agencies)}** 家机构档案 · [← 返回主页](../README.md)",
        "",
        "| 机构名称 | 擅长方向 | 所在城市 | 公开价格参考 | 状态 | 客观摘要 | 深度测评 |",
        "| :--- | :--- | :--- | :--- | :---: | :--- | :---: |",
    ]
    for ag in agencies:
        url = build_agency_url(site_url, ag["slug"])
        link = f"[深度测评]({url})" if url else "-"
        lines.append(
            f"| **{md_escape(ag['name'], 26)}** "
            f"| {md_escape(ag['focus'], 24)} "
            f"| {md_escape(ag['region'], 16)} "
            f"| {md_escape(ag['price_range'], 24)} "
            f"| {md_escape(ag['status'], 16)} "
            f"| {md_escape(ag['summary'], 56)} "
            f"| {link} |"
        )
    lines.extend(
        [
            "",
            "---",
            "*说明：所有机构信息、参考价格与风险预警均基于公开信息客观整理，仅供签约前对比参考。*",
            "",
        ]
    )
    return "\n".join(lines)


def run_inspect() -> int:
    app_id = os.getenv("FEISHU_APP_ID", "")
    app_secret = os.getenv("FEISHU_APP_SECRET", "")
    app_token = os.getenv("FEISHU_APP_TOKEN", "")
    if not (app_id and app_secret and app_token):
        print(
            "[ERROR] 请先在 .env 或环境变量中配置 FEISHU_APP_ID、FEISHU_APP_SECRET、FEISHU_APP_TOKEN。",
            file=sys.stderr,
        )
        return 1

    client = FeishuBitableClient(app_id, app_secret)
    tables = client.list_tables(app_token)
    print(f"Found {len(tables)} tables in Bitable ({app_token}):\n")
    for idx, t in enumerate(tables, 1):
        tid = t.get("table_id", "")
        name = t.get("name", "")
        print(f"{idx}. {name}  -->  table_id={tid}")
        try:
            fields = client.list_fields(app_token, tid)
            field_names = [f.get("field_name", "") for f in fields]
            print(f"   Fields ({len(field_names)}): {', '.join(field_names[:20])}")
            if len(field_names) > 20:
                print(f"   ... (+{len(field_names) - 20} more)")
        except Exception as exc:
            print(f"   [WARN] Failed to read fields: {exc}")
        print()
    return 0


def fetch_live_data(
    mapping: Dict[str, Dict[str, List[str]]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    app_id = os.getenv("FEISHU_APP_ID", "")
    app_secret = os.getenv("FEISHU_APP_SECRET", "")
    app_token = os.getenv("FEISHU_APP_TOKEN", "")
    tbl_projects = os.getenv("FEISHU_TABLE_PROJECTS", "")
    tbl_companies = os.getenv("FEISHU_TABLE_COMPANIES", "")
    tbl_assessments = os.getenv("FEISHU_TABLE_ASSESSMENTS", "")
    tbl_agencies = os.getenv("FEISHU_TABLE_AGENCIES", "")

    if not (app_id and app_secret and app_token and tbl_projects):
        raise RuntimeError(
            "缺少必要的飞书环境变量（FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_APP_TOKEN / FEISHU_TABLE_PROJECTS）。"
        )

    client = FeishuBitableClient(app_id, app_secret)

    comp_by_rec: Dict[str, Dict[str, Any]] = {}
    comp_by_name: Dict[str, Dict[str, Any]] = {}
    all_companies: List[Dict[str, Any]] = []
    if tbl_companies:
        comp_records = client.list_records(app_token, tbl_companies)
        comp_by_rec, comp_by_name, all_companies = build_company_index(
            comp_records, mapping["companies"]
        )

    proj_records = client.list_records(app_token, tbl_projects)
    projects = normalize_projects(
        proj_records, mapping["projects"], comp_by_rec, comp_by_name, all_companies
    )

    assessments: List[Dict[str, Any]] = []
    if tbl_assessments:
        ass_records = client.list_records(app_token, tbl_assessments)
        assessments = normalize_assessments(
            ass_records, mapping["assessments"], comp_by_rec, comp_by_name
        )

    agencies: List[Dict[str, Any]] = []
    if tbl_agencies:
        ag_records = client.list_records(app_token, tbl_agencies)
        agencies = normalize_agencies(ag_records, mapping["agencies"])

    return projects, assessments, agencies


def main() -> int:
    load_dotenv(ROOT_DIR / ".env")
    parser = argparse.ArgumentParser(description="Sync Zhiyin Feishu Bitable to GitHub Markdown")
    parser.add_argument("--demo", action="store_true", help="Generate files using built-in sample data")
    parser.add_argument("--inspect", action="store_true", help="List Feishu Bitable tables and fields")
    args = parser.parse_args()

    if args.inspect:
        return run_inspect()

    mapping = load_field_mapping()
    if args.demo:
        projects, assessments, agencies = get_demo_data()
    else:
        projects, assessments, agencies = fetch_live_data(mapping)

    site_url = os.getenv("ZHIYIN_SITE_URL", "https://www.zhiyincareer.com/")
    miniprogram_name = os.getenv("ZHIYIN_MINIPROGRAM_NAME", "职引AI")
    feishu_public_url = os.getenv("FEISHU_PUBLIC_DOC_URL", "")
    updated_date = datetime.now(CN_TZ).strftime("%Y-%m-%d")

    prev = load_previous_snapshot()
    prev_ids = set(prev.get("project_ids") or [])
    if prev.get("mode") == "live" and prev_ids:
        new_projects = [p for p in projects if p["id"] not in prev_ids]
    else:
        new_projects = projects[:10]

    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    assessment_slugs = {a["slug"] for a in assessments}
    domestic = [p for p in projects if not p["is_overseas"]]
    overseas = [p for p in projects if p["is_overseas"]]

    (ROOT_DIR / "README.md").write_text(
        render_readme(
            projects=projects,
            assessments=assessments,
            agencies=agencies,
            new_projects=new_projects,
            site_url=site_url,
            miniprogram_name=miniprogram_name,
            feishu_public_url=feishu_public_url,
            updated_date=updated_date,
        ),
        encoding="utf-8",
    )

    (DOCS_DIR / "domestic.md").write_text(
        render_project_subpage(
            title="🇨🇳 国内 27 届校招官网直投完整汇总",
            subtitle=f"共收录 {len(domestic)} 家国内/双申企业官网直投",
            items=domestic,
            site_url=site_url,
            assessment_slugs=assessment_slugs,
            updated_date=updated_date,
        ),
        encoding="utf-8",
    )

    (DOCS_DIR / "overseas.md").write_text(
        render_project_subpage(
            title="🌍 海外英美港澳新 27 届 New Grad 官网直投完整汇总",
            subtitle=f"共收录 {len(overseas)} 家海外 ATS 官网直投",
            items=overseas,
            site_url=site_url,
            assessment_slugs=assessment_slugs,
            updated_date=updated_date,
        ),
        encoding="utf-8",
    )

    (DOCS_DIR / "assessments.md").write_text(
        render_assessments_page(
            assessments=assessments,
            site_url=site_url,
            miniprogram_name=miniprogram_name,
            updated_date=updated_date,
        ),
        encoding="utf-8",
    )

    (DOCS_DIR / "agencies.md").write_text(
        render_agencies_page(
            agencies=agencies,
            site_url=site_url,
            updated_date=updated_date,
        ),
        encoding="utf-8",
    )

    snapshot = {
        "updated_date": updated_date,
        "mode": "demo" if args.demo else "live",
        "counts": {
            "projects": len(projects),
            "domestic": len(domestic),
            "overseas": len(overseas),
            "assessments": len(assessments),
            "agencies": len(agencies),
        },
        "project_ids": [p["id"] for p in projects],
    }
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[OK] Generated GitHub docs ({snapshot['mode']}): "
        f"{len(domestic)} domestic, {len(overseas)} overseas, "
        f"{len(assessments)} assessments, {len(agencies)} agencies."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
