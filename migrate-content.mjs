// 一次性迁移脚本：把 agent-tutorial/*.md 迁入 content/posts/
import { readFileSync, writeFileSync } from "node:fs";

const SRC = "/Users/pengqinping/Code/Blog/Blog-ai/agent-tutorial";
const DST = "/Users/pengqinping/Code/Blog/Blog-ai/content/posts";

// slug → frontmatter 元数据
const POSTS = [
  { file: "README.md", slug: "00-overview", order: 0, level: "",
    title: "课程总览与学习地图",
    summary: "系列定位、三层学习地图、三句话设计哲学与使用建议",
    digest: "Agent 应用开发系列教程的入口：12 个知识点的全景地图、不同基础读者的阅读路线，以及贯穿全系列的三条设计原则。" },
  { file: "01-LLM基础与调用原理.md", slug: "01-llm-basics", order: 1, level: "基础",
    title: "01 · LLM 基础与调用原理",
    summary: "messages 结构、采样参数、上下文窗口机制、token 计费与 API 容错",
    digest: "一切的地基：对话即状态、采样参数的分布原理、上下文窗口的物理限制、模型选型三角，以及生产级 API 容错封装。" },
  { file: "02-Prompt工程.md", slug: "02-prompt-engineering", order: 2, level: "基础",
    title: "02 · Prompt 工程",
    summary: "系统提示词分层架构、few-shot 工程化、ReAct 格式与注入防护",
    digest: "在 Agent 系统里 prompt 是程序逻辑的文本形态：六区块系统提示词、覆盖边界情况的 few-shot、ReAct 格式与上下文分隔。" },
  { file: "03-结构化输出.md", slug: "03-structured-output", order: 3, level: "基础",
    title: "03 · 结构化输出",
    summary: "schema 约束、strict 模式原理、校验-重试模式与适用边界",
    digest: "Agent 的输出是给下一个程序看的：两级防线（解码约束 + 事后校验）、把 ValidationError 喂回给模型的重试模式、何时不该用 JSON。" },
  { file: "04-工具调用与MCP.md", slug: "04-tools-and-mcp", order: 4, level: "基础",
    title: "04 · 工具调用与 MCP",
    summary: "function calling 协议五步、并行调用、描述工程、错误设计、MCP 标准",
    digest: "工具是 Agent 的手脚：五步协议严格对齐、写给模型的 API 文档、可恢复的错误信息、并行执行，以及 MCP 三类能力与接入决策。" },
  { file: "05-Agent循环与状态机.md", slug: "05-agent-loop", order: 5, level: "进阶",
    title: "05 · Agent 循环与状态机",
    summary: "生产级 ReAct 循环、三重安全阀、错误恢复、断点续跑（含可运行示例）",
    digest: "全系列的核心：带三重安全阀的完整循环实现、停止条件与完成质量校验、分级错误恢复策略、SQLite 检查点与断点续跑。" },
  { file: "06-记忆系统.md", slug: "06-memory", order: 6, level: "进阶",
    title: "06 · 记忆系统",
    summary: "四种上下文管理策略、摘要压缩、长期记忆三层架构与记忆腐烂治理",
    digest: "让模型在正确的时间看到正确的信息：滑动窗口/摘要压缩/工具结果清洗/scratchpad 四种策略、长期记忆的写入治理与腐烂防治。" },
  { file: "07-RAG与知识增强.md", slug: "07-rag", order: 7, level: "进阶",
    title: "07 · RAG 与知识增强",
    summary: "embedding 原理、切块策略、混合检索 + rerank 管线、检索质量评估",
    digest: "RAG 的瓶颈在检索不在模型：语义切块与父子块、查询改写、向量+BM25 混合检索与 RRF、Recall@K 与忠实度的分层评估。" },
  { file: "08-规划与推理策略.md", slug: "08-planning", order: 8, level: "进阶",
    title: "08 · 规划与推理策略",
    summary: "Plan-and-Execute、ReWOO、Reflection 与规划失败模式",
    digest: "把大目标变成可验证的小步骤：规划/直执行的决策框架、依赖拓扑并行调度、动态重规划、生成-批评-修正循环的成本权衡。" },
  { file: "09-多Agent系统.md", slug: "09-multi-agent", order: 9, level: "高级",
    title: "09 · 多 Agent 系统",
    summary: "上下文隔离原理、四种拓扑、handoff 机制与拆分决策框架",
    digest: "多 Agent 的本质是上下文隔离 + 职责分工：什么时候值得拆、Orchestrator-Workers 实现、通信协议、失败冒泡与成本护栏。" },
  { file: "10-评测与可观测性.md", slug: "10-eval-observability", order: 10, level: "高级",
    title: "10 · 评测与可观测性",
    summary: "三层评测体系、LLM-as-judge 校准、轨迹评估与全链路追踪",
    digest: "没有评测的 Agent 团队每次改 prompt 都是在赌：组件/轨迹/端到端三层评测、judge 的对齐校准、trace 的最小信息单元与发布门禁。" },
  { file: "11-安全与权限.md", slug: "11-security", order: 11, level: "高级",
    title: "11 · 安全与权限",
    summary: "prompt 注入纵深四层、最小权限、沙箱隔离与敏感操作确认门",
    digest: "假设模型会被操纵，限制它被操纵后能造成的损失：间接注入攻防、权限收在工具实现层、沙箱配置要点与高危操作确认门。" },
  { file: "12-生产工程.md", slug: "12-production", order: 12, level: "高级",
    title: "12 · 生产工程",
    summary: "模型分级、prompt caching、降级阶梯、幂等设计与上线检查单",
    digest: "从 demo 到生产差的不是功能：模型分级省 50-80% 成本、缓存友好的消息顺序、优雅降级阶梯、幂等键设计与飞行前检查单。" },
];

const slugToFile = {
  "00-overview": "00-overview.html", "01-llm-basics": "01-llm-basics.html",
  "02-prompt-engineering": "02-prompt-engineering.html", "03-structured-output": "03-structured-output.html",
  "04-tools-and-mcp": "04-tools-and-mcp.html", "05-agent-loop": "05-agent-loop.html",
  "06-memory": "06-memory.html", "07-rag": "07-rag.html", "08-planning": "08-planning.html",
  "09-multi-agent": "09-multi-agent.html", "10-eval-observability": "10-eval-observability.html",
  "11-security": "11-security.html", "12-production": "12-production.html",
};

// 站内 .md 相对链接 → 站点文章页链接
const order = ["README.md", "01-LLM基础与调用原理.md", "02-Prompt工程.md", "03-结构化输出.md",
  "04-工具调用与MCP.md", "05-Agent循环与状态机.md", "06-记忆系统.md", "07-RAG与知识增强.md",
  "08-规划与推理策略.md", "09-多Agent系统.md", "10-评测与可观测性.md", "11-安全与权限.md", "12-生产工程.md"];

for (let i = 0; i < POSTS.length; i++) {
  let md = readFileSync(`${SRC}/${POSTS[i].file}`, "utf8");

  // ① 剥离首个 H1（页面标题由 frontmatter 提供，避免重复）
  md = md.replace(/^# .*?\n/, "");

  // ② README 目录表的 .md 链接 → 同级文章页链接
  md = md.replace(/\]\((\.\/)([^)]+\.md)\)/g, (m, dot, fname) => {
    const idx = order.indexOf(fname);
    return idx === -1 ? m : `](${slugToFile[POSTS[idx].slug]})`;
  });

  // ③ 示例项目链接在站点内不可达，改为纯文本说明
  md = md.replace(/\[`([^`]+)`\]\(\.\/examples\/[^)]+\)/g, "`$1`（位于本仓库 agent-tutorial 目录下）");

  // ④ frontmatter
  const { title, slug, order: ord, level, summary, digest } = POSTS[i];
  const fm = ["---", `title: "${title}"`, `slug: "${slug}"`, `order: ${ord}`];
  if (level) fm.push(`level: ${level}`);
  fm.push(`summary: "${summary}"`, `digest: "${digest}"`, "---", "");
  writeFileSync(`${DST}/${slug}.md`, fm.join("\n") + "\n" + md.trim() + "\n");
  console.log(`写入 ${slug}.md  (order ${ord})`);
}
console.log("迁移完成");
