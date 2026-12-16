# 企业知识库问答系统

把员工手册、报销制度和产品 FAQ 变成可以提问的知识库。回答会附上来源，方便回查原文。项目使用 **FastAPI、BM25 和 DeepSeek**，仓库里的资料仅用于演示。

## 30 秒演示

打开 `/demo`，输入「一线城市住宿报销上限是多少？」。页面先显示检索来源，再流式输出回答。可在《报销制度》的「住宿」条款中核对：**每晚 600 元（含税）**。

没有 DeepSeek API Key 也能查看检索结果和原文，但不会生成回答。

## 本地运行

在 Windows PowerShell 中进入仓库目录后运行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe build_index.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8011
```

- [演示页面](http://127.0.0.1:8011/demo) · [接口文档](http://127.0.0.1:8011/docs)
- 如需生成答案，把 `.env.example` 复制为 `.env`，在本机填写 `DEEPSEEK_API_KEY`。问题和命中的资料片段会发送给 DeepSeek，请只使用可外发的资料。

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
