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
    "澳洲", "澳大利亚", "加拿大", "global", "overseas", "us", "uk", "sg", "hk",
)
CLOSED_KEYWORDS = ("已截止", "已结束", "关闭", "暂停", "closed", "ended")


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
            return extract_url(fields[name]) if as_url else extract_text(fields[name])
    return ""


def md_escape(text: str) -> str:
    if not text:
        return "-"
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").strip()


def slugify(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return cleaned


def is_overseas(region: str, locations: str) -> bool:
    combined = f"{region} {locations}".lower()
    if "国内" in combined and not any(k in combined for k in ("双申", "海外", "英国", "美国", "新加坡")):
        return False
    return any(k in combined for k in OVERSEAS_KEYWORDS)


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


def normalize_projects(
    records: List[Dict[str, Any]], mapping: Dict[str, List[str]]
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rec in records:
        f = rec.get("fields") or {}
        company = pick_field(f, mapping["company"])
        if not company:
            continue
        region = pick_field(f, mapping["region"])
        locations = pick_field(f, mapping["locations"])
        slug = pick_field(f, mapping["slug"]) or slugify(company)
        status = pick_field(f, mapping["status"]) or "网申中"
        apply_url = pick_field(f, mapping["apply_url"], as_url=True)
        items.append(
            {
                "id": rec.get("record_id") or f"{company}-{slug}",
                "company": company,
                "slug": slug,
                "region": region or ("海外" if is_overseas(region, locations) else "国内"),
                "is_overseas": is_overseas(region, locations),
                "industry": pick_field(f, mapping["industry"]) or "综合",
                "program_name": pick_field(f, mapping["program_name"]) or "2027届校招",
                "locations": locations or "-",
                "status": status,
                "is_closed": is_closed(status),
                "open_count": parse_int(pick_field(f, mapping["open_count"])),
                "apply_url": apply_url,
                "deadline": pick_field(f, mapping["deadline"]) or "招满即止",
                "updated_at": pick_field(f, mapping["updated_at"]) or "",
                "has_assessment": pick_field(f, mapping["has_assessment"]),
            }
        )
    items.sort(key=lambda x: (x["is_closed"], -x["open_count"], x["company"]))
    return items


def normalize_assessments(
    records: List[Dict[str, Any]], mapping: Dict[str, List[str]]
) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rec in records:
        f = rec.get("fields") or {}
        company = pick_field(f, mapping["company"])
        if not company:
            continue
        slug = pick_field(f, mapping["slug"]) or slugify(company)
        items.append(
            {
                "company": company,
                "slug": slug,
                "industry": pick_field(f, mapping["industry"]) or "综合",
                "vendor": pick_field(f, mapping["vendor"]) or "待补充",
                "format": pick_field(f, mapping["format"]) or "行测/专业笔试",
                "duration": pick_field(f, mapping["duration"]) or "-",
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
    items.sort(key=lambda x: (x["status"] == "正常运营", x["name"]))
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
            "id": "demo-jd",
            "company": "京东",
            "slug": "jd",
            "region": "国内",
            "is_overseas": False,
            "industry": "互联网",
            "program_name": "2027届校园招聘（TET/技术/产品）",
            "locations": "北京 / 上海 / 深圳",
            "status": "网申中",
            "is_closed": False,
            "open_count": 285,
            "apply_url": "https://campus.jd.com/",
            "deadline": "招满即止",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-xiaomi",
            "company": "小米",
            "slug": "xiaomi",
            "region": "国内",
            "is_overseas": False,
            "industry": "硬科技/新能源",
            "program_name": "2027届未来星 & 校招",
            "locations": "北京 / 武汉 / 南京 / 上海",
            "status": "网申中",
            "is_closed": False,
            "open_count": 190,
            "apply_url": "https://hr.xiaomi.com/campus",
            "deadline": "招满即止",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-boc",
            "company": "中国银行",
            "slug": "boc",
            "region": "国内",
            "is_overseas": False,
            "industry": "银行金融",
            "program_name": "2027届全球校园招聘",
            "locations": "全国多地 / 港澳海外分行",
            "status": "网申中",
            "is_closed": False,
            "open_count": 410,
            "apply_url": "https://campus.chinahr.com/pages/2027-boc/",
            "deadline": "以官网各分行通知为准",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-citics",
            "company": "中信证券",
            "slug": "citics",
            "region": "国内",
            "is_overseas": False,
            "industry": "银行金融",
            "program_name": "2027届校园招聘",
            "locations": "北京 / 上海 / 深圳 / 香港",
            "status": "网申中",
            "is_closed": False,
            "open_count": 95,
            "apply_url": "https://careers.citics.com/",
            "deadline": "招满即止",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-deloitte",
            "company": "德勤中国",
            "slug": "deloitte",
            "region": "国内/双申",
            "is_overseas": False,
            "industry": "咨询/四大",
            "program_name": "2027届校园招聘（审计/咨询/税务）",
            "locations": "上海 / 北京 / 深圳 / 广州 / 香港",
            "status": "网申中",
            "is_closed": False,
            "open_count": 150,
            "apply_url": "https://deloitte.wintalent.cn/",
            "deadline": "分批滚动",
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
        {
            "id": "demo-gs",
            "company": "Goldman Sachs",
            "slug": "goldman-sachs",
            "region": "海外（美/英/港/新）",
            "is_overseas": True,
            "industry": "海外投行",
            "program_name": "2027 New Analyst Program",
            "locations": "New York / London / Hong Kong / Singapore",
            "status": "Open",
            "is_closed": False,
            "open_count": 68,
            "apply_url": "https://www.goldmansachs.com/careers/students/",
            "deadline": "Rolling",
            "updated_at": today,
            "has_assessment": "是",
        },
        {
            "id": "demo-databricks",
            "company": "Databricks",
            "slug": "databricks",
            "region": "海外（北美/欧洲）",
            "is_overseas": True,
            "industry": "海外科技",
            "program_name": "2027 University Grad - SWE / DS",
            "locations": "Mountain View / Seattle / Amsterdam",
            "status": "Open",
            "is_closed": False,
            "open_count": 35,
            "apply_url": "https://www.databricks.com/company/careers/university-recruiting",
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
            "vendor": "牛客 / 北森",
            "format": "技术岗：算法编程 + 选择；非技术岗：行测（言语/数推/资料）+ 性格",
            "duration": "90–120 分钟",
            "difficulty": "中高",
            "has_pack": "已整理练习包",
        },
        {
            "company": "京东",
            "slug": "jd",
            "industry": "互联网",
            "vendor": "赛码 / 北森",
            "format": "通用素质测评（图形/言语/资料）+ 岗位专业题",
            "duration": "60–90 分钟",
            "difficulty": "中等",
            "has_pack": "已整理练习包",
        },
        {
            "company": "中国银行",
            "slug": "boc",
            "industry": "银行金融",
            "vendor": "ATA / 智鼎",
            "format": "EPI 行测 + 英语托业风格 + 综合知识（金融/经济/时政）+ 性格",
            "duration": "150 分钟",
            "difficulty": "中高",
            "has_pack": "已整理练习包",
        },
        {
            "company": "德勤中国",
            "slug": "deloitte",
            "industry": "咨询/四大",
            "vendor": "SHL / 智鼎 OT",
            "format": "逻辑推理 + 数字推理 + 情景判断（SJT）+ 性格问卷",
            "duration": "45–60 分钟",
            "difficulty": "中等",
            "has_pack": "已整理练习包",
        },
        {
            "company": "Goldman Sachs",
            "slug": "goldman-sachs",
            "industry": "海外投行",
            "vendor": "HireVue / HackerRank",
            "format": "HireVue 录屏行为面；技术岗含 HackerRank 编程测试",
            "duration": "30–120 分钟",
            "difficulty": "高",
            "has_pack": "已整理高频框架",
        },
    ]

    agencies = [
        {
            "name": "UniCareer（职优你）",
            "slug": "unicareer",
            "focus": "留学生海内外金融/咨询/互联网",
            "region": "北美 / 英国 / 国内",
            "price_range": "¥20,000 – ¥60,000+（按套餐）",
            "status": "正常运营",
            "summary": "课程体系较全，签约前需逐条核对退费条款与导师匹配机制",
        },
        {
            "name": "职业蛙（CareerFrog）",
            "slug": "careerfrog",
            "focus": "海归及国内校招",
            "region": "国内 / 海外",
            "price_range": "历史公开套餐 ¥15,000 – ¥50,000",
            "status": "⚠️ 停业预警",
            "summary": "基于公开报道提示经营异常/停业风险，请勿向同名或关联渠道付款",
        },
        {
            "name": "Offer先生",
            "slug": "offer-xiansheng",
            "focus": "国内校招 / 互联网 / 金融 / 快消",
            "region": "国内为主",
            "price_range": "¥12,000 – ¥38,000（按服务时长）",
            "status": "正常运营",
            "summary": "国内校招内容沉淀较多，建议明确 1v1 课时数与保底定义后再决策",
        },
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
        f"| **{md_escape(item['company'])}** "
        f"| {md_escape(item['industry'])} "
        f"| {md_escape(item['program_name'])} "
        f"| {md_escape(item['locations'])} "
        f"| {open_str} "
        f"| {md_escape(item['status'])} "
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

    domestic_preview = domestic[:30]
    overseas_preview = overseas[:25]
    agency_preview = agencies[:15]

    lines: List[str] = [
        "# 2027 届国内外校招官网直投汇总（每日自动更新）｜职引 Zhiyin",
        "",
        f"![Last Updated](https://img.shields.io/badge/每日自动更新-{updated_date.replace('-', '--')}-2563EB?style=flat-square) "
        f"![Active Projects](https://img.shields.io/badge/在招校招项目-{len(open_projects)}-10B981?style=flat-square) "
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
        f"- 📋 **飞书只读公开库（支持在线筛选）**：{feishu_public_url}",
        "- ⭐ **觉得有用请点右上角 `Star`**，或点击 `Watch -> Custom -> Releases` 追踪 27 届校招每日更新。",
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

    if new_projects:
        lines.append(f"本次同步较上次新增 **{len(new_projects)}** 个校招项目：")
        lines.append("")
        for p in new_projects[:15]:
            link = f"[官网直投]({p['apply_url']})" if p["apply_url"] else "见官网"
            lines.append(
                f"- **{md_escape(p['company'])}**（{md_escape(p['region'])} · {md_escape(p['industry'])}）— {md_escape(p['program_name'])} | {link}"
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
            f"> 共收录 **{len(domestic)}** 家国内校招项目（本页展示前 {len(domestic_preview)} 条，完整列表见 [docs/domestic.md](docs/domestic.md)）。",
            "",
            "| 公司 | 行业 | 校招项目 | 地点 | 在招数 | 状态 | 官方直投 | 职引攻略 |",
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
            f"> 共收录 **{len(overseas)}** 家海外 ATS 直投项目（本页展示前 {len(overseas_preview)} 条，完整列表见 [docs/overseas.md](docs/overseas.md)）。",
            "",
            "| 公司 | 行业 | 项目名称 | 地区/城市 | 在招数 | 状态 | 官方直投 | 职引档案 |",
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
            "| 机构名称 | 覆盖方向 | 服务区域 | 公开价格参考 | 经营状态 | 客观摘要 | 深度测评 |",
            "| :--- | :--- | :--- | :--- | :---: | :--- | :---: |",
        ]
    )
    for ag in agency_preview:
        ag_url = build_agency_url(site_url, ag["slug"])
        detail_cell = f"[查看测评]({ag_url})" if ag_url else "-"
        lines.append(
            f"| **{md_escape(ag['name'])}** "
            f"| {md_escape(ag['focus'])} "
            f"| {md_escape(ag['region'])} "
            f"| {md_escape(ag['price_range'])} "
            f"| {md_escape(ag['status'])} "
            f"| {md_escape(ag['summary'])} "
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
        "| 公司 | 行业 | 校招项目 | 地点 | 在招数 | 状态 | 官方直投 | 职引攻略 |",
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
        "| 公司 | 行业 | 常见测评平台 | 笔试/测评形式 | 参考时长 | 参考难度 | 职引攻略页 |",
        "| :--- | :--- | :--- | :--- | :---: | :---: | :---: |",
    ]
    for item in assessments:
        url = build_company_url(site_url, item["slug"])
        link = f"[查看攻略]({url})" if url else "-"
        lines.append(
            f"| **{md_escape(item['company'])}** "
            f"| {md_escape(item['industry'])} "
            f"| {md_escape(item['vendor'])} "
            f"| {md_escape(item['format'])} "
            f"| {md_escape(item['duration'])} "
            f"| {md_escape(item['difficulty'])} "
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
        "| 机构名称 | 覆盖方向 | 服务区域 | 公开价格参考 | 经营状态 | 客观摘要 | 深度测评 |",
        "| :--- | :--- | :--- | :--- | :---: | :--- | :---: |",
    ]
    for ag in agencies:
        url = build_agency_url(site_url, ag["slug"])
        link = f"[深度测评]({url})" if url else "-"
        lines.append(
            f"| **{md_escape(ag['name'])}** "
            f"| {md_escape(ag['focus'])} "
            f"| {md_escape(ag['region'])} "
            f"| {md_escape(ag['price_range'])} "
            f"| {md_escape(ag['status'])} "
            f"| {md_escape(ag['summary'])} "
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
    tbl_assessments = os.getenv("FEISHU_TABLE_ASSESSMENTS", "")
    tbl_agencies = os.getenv("FEISHU_TABLE_AGENCIES", "")

    if not (app_id and app_secret and app_token and tbl_projects):
        raise RuntimeError(
            "缺少必要的飞书环境变量（FEISHU_APP_ID / FEISHU_APP_SECRET / FEISHU_APP_TOKEN / FEISHU_TABLE_PROJECTS）。\n"
            "提示：可先运行 `python scripts/sync_from_feishu.py --demo` 本地预览，或运行 `--inspect` 查看 Table ID。"
        )

    client = FeishuBitableClient(app_id, app_secret)
    proj_records = client.list_records(app_token, tbl_projects)
    projects = normalize_projects(proj_records, mapping["projects"])

    assessments: List[Dict[str, Any]] = []
    if tbl_assessments:
        ass_records = client.list_records(app_token, tbl_assessments)
        assessments = normalize_assessments(ass_records, mapping["assessments"])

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

    site_url = os.getenv("ZHIYIN_SITE_URL", "https://zhiyin.example.com")
    miniprogram_name = os.getenv("ZHIYIN_MINIPROGRAM_NAME", "职引求职")
    feishu_public_url = os.getenv("FEISHU_PUBLIC_DOC_URL", "https://your-org.feishu.cn/base/xxxxxxxx")
    updated_date = datetime.now(CN_TZ).strftime("%Y-%m-%d")

    prev = load_previous_snapshot()
    prev_ids = set(prev.get("project_ids") or [])
    new_projects = [p for p in projects if p["id"] not in prev_ids] if prev_ids else projects[:5]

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
            subtitle=f"共收录 {len(domestic)} 家国内企业官网直投",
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
