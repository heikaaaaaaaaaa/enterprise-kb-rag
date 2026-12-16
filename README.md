# 企业知识问答助手

基于企业制度和产品文档的检索增强生成（RAG）示例。项目包含三份 Markdown 样例，使用 BM25 检索、FastAPI 服务和 DeepSeek 生成。没有 API Key 时也能演示检索和来源展示。

## 启动和演示

以下命令在项目根目录执行（Windows PowerShell）。`data/` 中的资料均仅用于演示。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe build_index.py
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8011 --reload
```

打开 [演示页](http://127.0.0.1:8011/demo)，点击「住宿报销上限」，再点「提问」。右侧会显示编号、文件名、BM25 分数和原始片段。无 Key 时页面显示「检索模式」。API 可以在 [Swagger UI](http://127.0.0.1:8011/docs) 中试调。

当前样例可用「住宿」回归测试。它命中 `报销制度.md` 的片段 `9`，分数为 `2.5593`，而「住宿」只出现在小节标题里。

### 启用 DeepSeek

复制 `.env.example` 为项目根目录的 `.env`，填写 `DEEPSEEK_API_KEY`。默认模型为 `deepseek-flash`，可通过 `DEEPSEEK_MODEL` 设置。系统环境变量优先，项目文件会在问答请求时读取。模型请求发送问题和命中的标题、正文给 [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)。

## 接口

| 接口 | 输入与结果 |
| --- | --- |
| `GET /`、`GET /health` | 服务信息与存活检查 |
| `GET /search` | 查询参数 `q` 和 `top_k`，返回 `results`，每条带片段信息和 BM25 分数 |
| `POST /ask` | JSON 请求体 `{"question":"住宿","top_k":3}`，返回 `answer`、`sources`、`mode` |
| `POST /ask/stream` | 请求体同 `/ask`，返回 SSE（服务器逐条发送的文本事件） |
| `POST /admin/reindex` | 重新读取 `data/*.md`，返回文档数和片段数，本机同源调用 |
| `GET /demo` | 单页演示 |

搜索词和问题去掉首尾空白后须为 1～500 字符。 `top_k` 范围为 1～10，默认 3。验证失败返回 422。

问答的 `mode` 有三种。 `generated` 表示已生成回答，`retrieval_only` 表示缺少 Key，响应里只有检索资料且 `answer` 为 `null`，`no_match` 表示没有候选片段并返回「根据现有资料，无法确定。」。

流式接口先发送 `sources`，再发零到多个 `delta` 正文事件，最后以 `done` 结束。流已经开始时使用 `error` 事件报告上游错误，已发送的 HTTP 状态码保持 200。演示页用 `fetch` 读取 POST 响应的字节流，并按事件边界解析。

```powershell
curl.exe -N -X POST http://127.0.0.1:8011/ask/stream -H 'Content-Type: application/json' --data-binary '{"question":"\u4f4f\u5bbf","top_k":3}'
curl.exe -X POST http://127.0.0.1:8011/admin/reindex
```

## 实现

1. `build_index.py` 读取 UTF-8 Markdown。按二、三级标题切分，过滤不足 40 字符的正文。长片段使用 500 字符窗口、80 字符重叠。标题和正文一起分词，中文用相邻两个字，英文和数字按词，输出倒排索引和片段元数据。
2. `search.py` 复用分词规则，从倒排索引取候选片段。BM25 按词频、词项稀有程度和片段长度打分。降序选前 `top_k`，同分按片段 ID 排序。分数用于排序，无法直接作为模型答对的概率。当前分词对同义表达和单个汉字的匹配能力有限。
3. `generation.py` 把片段编号后放入提示词，要求仅依据资料回答、逐条引用 `[编号]`、资料不足时回答无法确定。编号可回查具体来源。当前由提示词约束模型，引用是否真正支持答案仍需人工核对。
4. 热更新在内存构建完整新索引，通过同目录临时文件替换 `index.json`，写入成功后再切换当前索引。构建或落盘失败时仍使用旧索引。演示使用单个 Uvicorn worker，多个服务进程各自维护索引快照。
5. `demo.html` 依次展示来源和正文。问题、片段和模型文本以纯文本插入页面。

## 测试与排错

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_smoke
```

测试使用临时索引和模拟的模型响应，无需 API Key 或正在运行的 Uvicorn。覆盖关键词命中与分数、参数校验、无 Key 降级、无命中、流式事件顺序、上游错误和重建失败后保留旧索引。

| 现象 | 检查 |
| --- | --- |
| 页面打不开或 8011 连接失败 | 看 Uvicorn 是否已显示启动完成，检查端口和终端当前目录 |
| 返回 422 | 检查请求字段名称、问题长度和 `top_k` 范围 |
| 检索不出刚更新的文档 | 保存为 UTF-8 的 `.md`，放入 `data`，调用 `POST /admin/reindex` |
| 返回 502 或流内 `error` | 根据错误详情检查 DeepSeek Key、余额、模型权限和网络 |

