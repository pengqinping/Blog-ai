---
title: "07 · RAG 与知识增强"
slug: "07-rag"
order: 7
level: 进阶
summary: "embedding 原理、切块策略、混合检索 + rerank 管线、检索质量评估"
digest: "RAG 的瓶颈在检索不在模型：语义切块与父子块、查询改写、向量+BM25 混合检索与 RRF、Recall@K 与忠实度的分层评估。"
---

> 知识点：embedding 原理、切块策略、混合检索、rerank、检索质量评估、Agentic RAG。
> RAG 解决"模型不知道你的私有知识"。效果瓶颈通常不在模型，而在检索——本篇重点讲如何把检索做好。

## 一、原理：embedding 为什么能做语义检索

Embedding 模型把文本映射为高维向量（如 1536 维），**语义相近的文本在向量空间中距离相近**。检索 = 把用户问题与所有文档块都变成向量，找余弦相似度最高的 K 个。

理解三点即可避掉大部分坑：

1. **embedding 表示的是"语义相似"不是"事实正确"**——它找的是"说法相近"的内容，专业术语、编号、代码这类**精确匹配**场景它反而弱（这正是需要 BM25 混合的原因）。
2. **查询与文档在同一模型下才可比**：换 embedding 模型必须全库重建索引。
3. **块是检索单元不是回答单元**：检索命中一个块，但回答可能需要它前后文——所以块要带元数据（文档名、章节、页码）支持上下文回扩。

## 二、切块（chunking）：决定召回上限的第一道工序

| 策略 | 做法 | 适用 |
|------|------|------|
| 固定长度 + 重叠 | 300~800 字符，10~15% 重叠 | 兜底方案，快速起步 |
| 语义边界 | 按标题/段落切（Markdown/HTML 结构感知） | 大多数文档，推荐起点 |
| 递归分割 | 先按大分隔符切，超长再按小分隔符递归 | 混合结构文档 |
| 父子块 | 检索用小块（精准），回答用父块（完整） | 质量敏感场景，性价比最高的进阶技巧 |
| 结构感知 | 表格整表一块、代码按函数切 | 技术文档、财报 |

**父子块模式**（推荐）：

```python
# 检索用 200 字小块 → 命中后返回其所属的 2000 字父块
# 小块保证"指哪打哪"，父块保证"上下文完整"
chunks = split(parent, size=200)
for c in chunks:
    store.upsert(vector=embed(c.text), meta={"parent_id": parent.id, "text": c.text})

def retrieve(query, k=5):
    hits = store.search(embed(query), k)
    return dedup([store.get_parent(h.meta["parent_id"]) for h in hits])
```

**切块的常见失误**：把表格拦腰切断；标题与正文分离（标题是重要的语义信号，切块时把标题注入每个子块文本）；块间无重叠导致跨块句子两边都检索不全。

## 三、检索管线：从"纯向量"到生产级

生产级检索是四级流水线，每一级都有独立价值：

```text
查询改写 → 召回(向量+BM25 混合) → 重排序(rerank) → 上下文组装
```

### 3.1 查询改写（query transformation）

用户的问题经常不适合直接检索（口语化、多意图、指代不明）。让 LLM 先改写：

```python
rewrite = client.chat.completions.create(model="gpt-4.1-mini", response_format={"type": "json_object"},
    messages=[{"role": "user", "content":
        "把用户的检索请求改写为 1~3 个适合向量检索的查询（同义扩展、消除指代、拆分多意图）\n"
        f"用户输入：{query}"}])
queries = json.loads(rewrite.choices[0].message.content)["queries"]
# 多路查询并行检索，结果合并去重——一次改写换来召回率显著提升
```

### 3.2 混合检索（hybrid search）

向量检索（语义）+ BM25（关键词精确匹配）加权融合，**几乎所有生产 RAG 都该开**：

```python
def hybrid_search(query, k=20, alpha=0.6):
    vec_hits = store.vector_search(embed(query), k)          # 语义
    kw_hits  = store.bm25_search(query, k)                   # 精确（术语/编号/型号）
    return rrf_fuse(vec_hits, kw_hits, k)                    # Reciprocal Rank Fusion

def rrf_fuse(*hit_lists, k=60):
    """RRF：按排名倒数融合，无需调相似度分数的量纲。"""
    scores = {}
    for hits in hit_lists:
        for rank, h in enumerate(hits):
            scores[h.id] = scores.get(h.id, 0) + 1 / (k + rank + 1)
    return sorted(scores.items(), key=lambda x: -x[1])
```

RRF（倒数排名融合）只用排名不用分数，避免向量分数与 BM25 分数量纲不一致的问题。

### 3.3 重排序（rerank）

粗召回 50~100 条 → rerank 模型精排 → 取 top 5。rerank 模型（如 bge-reranker、Cohere Rerank）对 query-doc 对做深度交叉编码，精度远高于双向量相似度：

```python
def rerank(query, candidates, top_k=5):
    scores = rerank_model.compute(query, [c.text for c in candidates])
    ranked = sorted(zip(candidates, scores), key=lambda x: -x[1])
    return [c for c, s in ranked[:top_k] if s > THRESHOLD]   # 分数低于阈值的宁缺毋滥
```

**召回宽 + 精排严**是性价比结构：召回阶段宁可多不可漏，精度交给 rerank。

### 3.4 上下文组装

- 每块标注来源（文档名 + 章节），模型回答时可引用，用户可核查；
- 相关块**按原文顺序**拼接（打乱顺序会伤害模型理解）；
- 总量控制：检索内容通常 2~8K token 足够，多塞不等于多好。

## 四、评估：RAG 的效果必须拆开测

端到端"答案好不好"无法定位问题，必须**拆层评估**：

| 层 | 指标 | 测法 |
|----|------|------|
| 检索层 | Recall@K、MRR、命中率 | 标注"问题→应命中的块"，看 top-K 是否包含 |
| 生成层 | 忠实度（faithfulness）、答案相关性 | LLM-as-judge：答案是否有据可依、是否答了所问 |
| 端到端 | 回答准确率、拒答正确率 | 全量评测集 + 人工抽检 |

```python
# 检索层评估：没有标注集就没有优化方向
def eval_retrieval(cases, k=5):
    hit = 0
    for c in cases:                    # case = {"query":..., "relevant_doc_ids":[...]}
        hits = hybrid_search(c["query"], k)
        if set(c["relevant_doc_ids"]) & {h.id for h in hits}:
            hit += 1
    return hit / len(cases)            # Recall@5
```

**两个关键诊断**：

- **Recall 低** → 问题在索引/切块/查询改写，改检索管线；
- **Recall 高但答案错** → 问题在生成端：prompt、上下文组装、模型能力。
- **该拒答没拒答**（检索无相关内容仍硬答）→ 加"检索分数低于阈值时回复'知识库中未找到'"的规则，幻觉的最大单一来源就是被强行回答的无据问题。

## 五、Agentic RAG：把检索作为工具

固定管道（先检索后回答）的问题是**检索次数、查询词、是否需要检索都由代码写死**。Agentic RAG 把检索交给 Agent 决策：

```python
tools = [{
    "type": "function",
    "function": {
        "name": "search_knowledge_base",
        "description": "检索公司知识库。可多角度多次检索；"
                       "结果不足时更换关键词重试；与问题无关时不要检索。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"},
            "filter": {"type": "string", "enum": ["all", "policy", "tech", "hr"],
                       "description": "知识域过滤"}}},
    },
}]
```

Agent 获得的能力：**要不要检索**（闲聊不检索）、**检索什么**（多角度改写）、**检索几轮**（结果不足换词再查）、**多源综合**。代价是多几轮 LLM 调用。实践建议：简单 FAQ 用固定管道（快、便宜），复杂问答用 Agentic RAG。

## 常见坑

1. **"检索到了"但没进 prompt**：召回排序 OK，但组装时被其他内容挤掉/截断。检查上下文组装逻辑。
2. **embedding 模型与语言不匹配**：纯中文库用了偏英文的模型，召回率莫名低。选多语或中文优化的 embedding 模型并实测。
3. **索引更新失灵**：文档改了，向量库没增量更新，回答引用旧版本。索引管道要有文档指纹比对 + 失效重建。
4. **K 太大稀释注意力**：top-20 全塞进去，模型在长列表里"迷路"。精排后 3~8 块为宜。
5. **把 rerank 分数当置信度给模型**："相关度 0.35"这种数字模型不会用，还会被引用成数据。阈值在代码层用，不要进 prompt。

## 进阶话题

- **GraphRAG**：抽取实体关系建知识图谱，回答"跨文档全局性问题"（如"A 和 B 两个方案分别被哪些部门采用"）显著优于向量 RAG，代价是建图成本高。
- **多模态 RAG**：图片/表格用多模态 embedding 或"视觉转文本摘要"入库，财报、论文场景必需。
- **Rerank 的自我进化**：用线上点击/采纳数据微调 reranker，形成数据飞轮。
- **缓存层**：查询级缓存（相同问题直接返回）+ 块级缓存（相同块不再重复 embed），高频问答场景成本下降一个量级。

## 自查清单

- [ ] 切块结构感知，标题注入子块，表格/代码不被切断
- [ ] 混合检索（向量+BM25）+ RRF 融合 + rerank
- [ ] 有标注的检索评测集，Recall@K 与忠实度分开跟踪
- [ ] 低置信检索时拒答而非硬答
- [ ] 索引有增量更新与版本失效机制
