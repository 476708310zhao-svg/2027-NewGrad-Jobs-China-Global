# 职引（Zhiyin）GitHub 每日自动更新仓库部署指南

只需 **5 分钟、4 个步骤**，即可把飞书《27 届企业资料库》接通到 GitHub 每日自动更新仓库（全程 0 第三方依赖、0 人工日常维护）。

---

## Step 1：配置飞书开放平台只读权限

1. 打开 [飞书开放平台](https://open.feishu.cn/)，使用你已有的企业自建应用（或新建一个，命名为 `职引GitHub同步`）。
2. 在「权限管理」中开通以下 **最小只读权限**：
   - `bitable:app:readonly`（查看、读取多维表格数据）
3. 发布应用版本（使其生效）。
4. 打开飞书《27 届企业资料库》多维表格 → 右上角 `...` → **添加文档应用** → 搜索并添加该应用，授予 **可阅读** 权限。
5. 从浏览器地址栏复制 `App Token`（即 `/base/` 后面的那串字符，例如 `bascnXXXX...`）。

---

## Step 2：本地一键探测 Table ID 与字段名

1. 复制环境变量模板：
   ```bash
   cp .env.example .env
   ```
2. 先在 `.env` 中填入 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_APP_TOKEN`。
3. 运行一键探测命令，列出《27 届企业资料库》里所有子表的 `table_id` 和字段名：
   ```bash
   python scripts/sync_from_feishu.py --inspect
   ```
4. 把输出中对应的 3 个 `table_id` 填进 `.env`：
   - `FEISHU_TABLE_PROJECTS`（校招项目/官网直投表，必填）
   - `FEISHU_TABLE_ASSESSMENTS`（619 家笔试测评表，选填）
   - `FEISHU_TABLE_AGENCIES`（56 家求职机构测评表，选填）
5. 如果你的飞书列名与 `config/field_mapping.json` 默认别名不一致，直接把你的实际列名加到对应数组第一位即可。
6. 本地测试实时拉取：
   ```bash
   python scripts/sync_from_feishu.py
   ```

---

## Step 3：创建 GitHub 仓库并开启每日自动同步

1. 在 GitHub 新建公开仓库，推荐仓库名（利于 Google / GitHub 搜索 SEO）：
   - **`2027-NewGrad-Jobs-China-Global`**（或 `zhiyin-2027-campus-jobs`）
   - Description 建议：`2027届国内外校招官网直投汇总（每日自动更新）｜国内大厂+英美港澳新双申+笔试测评+求职机构防坑｜职引 Zhiyin`
   - Topics 建议：`2027-new-grad`, `campus-recruitment`, `china-jobs`, `xiaozhao`, `new-grad-positions`, `校招`, `秋招`, `春招`
2. 推送本目录到 GitHub：
   ```bash
   git init
   git add .
   git commit -m "feat: initialize Zhiyin 2027 jobs auto-sync repo"
   git branch -M main
   git remote add origin https://github.com/<你的用户名或组织名>/2027-NewGrad-Jobs-China-Global.git
   git push -u origin main
   ```
3. 在 GitHub 仓库 → `Settings` → `Secrets and variables` → `Actions`：
   - **Secrets（机密）** 添加：
     - `FEISHU_APP_ID`
     - `FEISHU_APP_SECRET`
     - `FEISHU_APP_TOKEN`
     - `FEISHU_TABLE_PROJECTS`
     - `FEISHU_TABLE_ASSESSMENTS`
     - `FEISHU_TABLE_AGENCIES`
   - **Variables（公开变量）** 添加：
     - `ZHIYIN_SITE_URL`（如 `https://zhiyin.cn`）
     - `ZHIYIN_MINIPROGRAM_NAME`（如 `职引求职`）
     - `FEISHU_PUBLIC_DOC_URL`（完成 `docs/FEISHU_PUBLIC_GUIDE.md` 后填入公开链接）
4. 打开仓库 `Actions` 页面，点击 `Daily Sync from Feishu Bitable` → `Run workflow` 手动触发一次验证即可。之后每天北京时间 **06:15** 会自动同步并提交更新。

---

## Step 4：配套冷启动传播（当天即可拿到首批自然 Star）

1. 在 **牛客网 / 一亩三分地 / 知乎** 发一篇《27 届国内外校招太乱了，我写了个每天自动更新 5,000+ 官网直投的 GitHub 开源库》，贴出仓库链接和 README 截图。
2. 在 **职引官网首页、公众号菜单栏、微信群公告** 放上 GitHub 仓库入口，用已有种子用户冲过前 100 Star（过 100 Star 后更容易进入 GitHub Trending 和搜索前排）。
