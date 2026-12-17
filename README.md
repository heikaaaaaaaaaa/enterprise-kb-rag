# 企业知识库问答系统

把员工手册、报销制度和产品 FAQ 变成可以提问的知识库。回答会附上来源，方便回查原文。项目使用 **FastAPI、BM25 和 DeepSeek**，仓库里的资料仅用于演示。

## 30 秒看懂项目

- **[打开在线演示（无需安装）](https://heikaaaaaaaaaa.github.io/enterprise-kb-rag/)**：点「一线城市住宿」，查看 **每晚 600 元（含税）** 的样例结果，再点引用核对《报销制度》的「住宿」条款。这个页面是静态演示，不运行 FastAPI，也不调用 DeepSeek。
- **想试真实接口或流式问答？** 按下方步骤启动 FastAPI，再打开本机演示或 Swagger。没有 DeepSeek API Key 也能用检索模式查看原文。

## 本地运行

在 Windows PowerShell 中进入仓库目录后运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe build_index.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8011
```

启动成功后，在**运行服务的同一台电脑**上打开：

- [本机问答页面 `/demo`](http://127.0.0.1:8011/demo)
- [本机 Swagger 接口文档 `/docs`](http://127.0.0.1:8011/docs)

这两个链接不是公开网址。未启动服务时打不开；远程查看请用上面的在线演示，或直接阅读下面的接口概要。

如需生成答案，把 `.env.example` 复制为 `.env`，在本机填写 `DEEPSEEK_API_KEY`。问题和命中的资料片段会发送给 DeepSeek，请只使用可外发的资料。

## 接口概要（不启动也能看）

| 接口 | 用途 |
| --- | --- |
| `GET /health` | 检查后端是否启动 |
| `GET /search?q=住宿&top_k=3` | 检索资料片段和出处，不调用 DeepSeek |
| `POST /ask` | 返回答案、引用来源和模式 |
| `POST /ask/stream` | 以 SSE 返回来源、可用的回答片段和结束状态 |

`POST /ask` 和 `POST /ask/stream` 使用相同的请求体：

```json
{"question":"一线城市住宿报销上限是多少？","top_k":3}
```

`question` 必填；`top_k` 可省略，默认 3，范围 1–10。普通问答响应包含 `answer`、`sources` 和 `mode`：`generated` 表示模型已生成答案，`retrieval_only` 表示仅返回检索来源，`no_match` 表示没有命中相关资料。

## 工作原理

**Markdown 按标题切块 → BM25 检索 → DeepSeek 根据资料回答并引用 → SSE 流式展示。**

- **检索也考虑小节标题。** 「住宿」有时只出现在标题里，把标题纳入索引可以避免漏掉对应条款。
- **支持索引热更新。** `POST /admin/reindex` 重建后切换索引，无需重启本机演示服务。
- **适用范围：** 当前是小规模、单进程 Demo；BM25 对同义改写有限，模型引用仍需和原文核对。不要直接暴露带付费模型的接口。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_smoke
```

8 项冒烟测试覆盖检索、参数校验、无 Key 降级、无匹配、流式响应和索引重建等场景，不需要真实的 API Key。
