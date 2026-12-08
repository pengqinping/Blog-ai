# Agent 应用开发教程

一套按知识点拆分的 Agent 应用开发系列教程：**12 篇独立深入的知识点文章 + 2 个可运行示例项目**，配一个深色主题静态博客站（本仓库的 `docs/` 即为站点产物）。

📖 **在线阅读**：https://pengqinping.github.io/Blog-ai/

## 内容一览

| 分层 | 篇目 |
|------|------|
| 基础 | 01 LLM 基础与调用原理 · 02 Prompt 工程 · 03 结构化输出 · 04 工具调用与 MCP |
| 进阶 | 05 Agent 循环与状态机 · 06 记忆系统 · 07 RAG 与知识增强 · 08 规划与推理策略 |
| 高级 | 09 多 Agent 系统 · 10 评测与可观测性 · 11 安全与权限 · 12 生产工程 |

每篇统一结构：核心概念 → 原理深挖 → 代码实现 → 常见坑 → 进阶话题 → 自查清单。

## 仓库结构

```
├── content/posts/        博客文章源文件（Markdown + frontmatter）
├── agent-tutorial/       教程 Markdown 原稿（与 content/posts 内容对应，含站内链接版）
│   ├── examples/agent-loop-demo/    05 篇配套：生产级 Agent 循环（Mock 模式免 API Key）
│   └── examples/tool-calling-demo/  04 篇配套：工具调用协议/并行/错误恢复
├── blog/                 构建器与主题（零依赖，纯 Node 内置模块）
│   ├── build.mjs         构建器：读 blog.config.mjs，输出到 docs/
│   ├── check.mjs         产物相对链接校验
│   └── assets/           深色主题、highlight.js 11、目录/复制按钮脚本
├── blog.config.mjs       站点配置（标题、系列、输出目录）
├── docs/                 构建产物（提交入库，GitHub Pages 直接托管）
└── package.json          build / check / serve / deploy 脚本
```

## 本地开发

无任何 npm 依赖，clone 后直接用：

```bash
npm run build    # 构建：content/posts/*.md → docs/
npm run check    # 校验产物内所有相对链接可解析（防 404）
npm run serve    # 本地预览：http://localhost:8080
npm run dev      # 构建 + 预览
```

### 新增/修改文章

1. 在 `content/posts/` 新建 `.md`，顶部写 frontmatter（新增文章**不需要改任何配置**）：

```markdown
---
title: 文章标题
slug: 13-xxx            # URL 文件名（建议 ASCII）
order: 13               # 排序
level: 基础              # 徽章：基础(green) / 进阶(blue) / 高级(purple)
summary: 卡片上的一句话
digest: 文章页头部的摘要
---
```

2. `npm run dev` 本地看效果，确认后提交源文件与 `docs/` 产物。

注意：站内链接一律用相对路径（同目录 `xxx.html`，跨目录 `../xxx.html`），不要写 `/repo-name/...` 绝对前缀。

## 发布方式

**当前方案：GitHub Pages + `/docs` 目录**（静态托管，无需构建环境）

1. 构建产物在 `docs/`，随仓库提交到 `main` 分支
2. 仓库设置 → Pages → Source 选 `Deploy from a branch` → `main` / `/docs`
3. 之后每次发布只需：

```bash
npm run deploy     # = build + check + 提交 docs + push，Pages 自动重新发布
```

> 首次推送（已完成）：通过 GitHub API 创建仓库并推送，Pages 源用 API 设置：
> `POST /repos/{owner}/{repo}/pages`，body 为 `{"source":{"branch":"main","path":"/docs"}}`

**备选方案**：改 `blog.config.mjs` 的 `outDir` 后用 GitHub Actions / Netlify / Vercel 构建，适合不想提交产物的团队；本仓库选择提交产物，是为了保持 Pages 配置最简。

## 相关说明

- 教程正文与 `agent-tutorial/` 下的 Markdown 原稿保持同步；正文中的示例项目链接指向仓库内 `agent-tutorial/examples/`，clone 后可直接运行（Mock 模式零依赖零配置）
- 主题样式改 `blog/assets/style.css`；渲染逻辑改 `blog/lib/markdown.mjs`
- 站点代码高亮为 highlight.js 11.11.1 common 版，随站点分发、离线可用
