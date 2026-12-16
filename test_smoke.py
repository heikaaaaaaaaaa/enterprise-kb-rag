import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

import generation
import main
import search
from build_index import DATA_DIR
from generation import ModelSettings


def parse_events(body):
    return [
        (event.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for event, data in (frame.splitlines() for frame in body.strip().split("\n\n"))
    ]


class SmokeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.data_dir = folder / "data"
        shutil.copytree(DATA_DIR, self.data_dir)
        self.index_path = folder / "index.json"
        self.store = search.IndexStore(self.data_dir, self.index_path)
        self.enterContext(patch.object(main, "index_store", self.store))
        self.enterContext(patch.object(search, "index_store", self.store))
        self.enterContext(
            patch.dict(main.app.dependency_overrides, {
                generation.get_model_settings: lambda: self.settings,
            })
        )
        self.settings = ModelSettings(api_key="")
        transport = httpx.ASGITransport(app=main.app, client=("127.0.0.1", 50000))
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8011")
        )

    async def test_routes_and_demo(self):
        self.assertEqual((await self.client.get("/")).json(), {"message": "知识库问答服务"})
        self.assertEqual((await self.client.get("/health")).json(), {"status": "ok"})
        self.assertEqual((await self.client.get("/docs")).status_code, 200)
        demo = await self.client.get("/demo")
        self.assertEqual(demo.status_code, 200)
        self.assertIn("/ask/stream", demo.text)

    async def test_search_regression(self):
        response = await self.client.get("/search", params={"q": "住宿"})
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "9")
        self.assertEqual(results[0]["heading"], "住宿")
        self.assertAlmostEqual(results[0]["score"], 2.5593, places=4)
        params = {"q": "报销", "top_k": 2}
        results = (await self.client.get("/search", params=params)).json()["results"]
        self.assertEqual(len(results), 2)
        self.assertGreaterEqual(results[0]["score"], results[1]["score"])
        self.assertEqual(results, (await self.client.get("/search", params=params)).json()["results"])

    async def test_validation(self):
        self.assertEqual((await self.client.get("/search", params={"q": "  "})).status_code, 422)
        self.assertEqual((await self.client.get("/search", params={"q": "报销", "top_k": 0})).status_code, 422)
        for endpoint in ("/ask", "/ask/stream"):
            with self.subTest(endpoint=endpoint):
                self.assertEqual((await self.client.post(endpoint, json={"question": " "})).status_code, 422)
                self.assertEqual(
                    (await self.client.post(endpoint, json={"question": "住宿", "top_k": 11})).status_code,
                    422,
                )

    async def test_retrieval_only(self):
        data = {"question": "住宿"}
        response = await self.client.post("/ask", json=data)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIsNone(body["answer"])
        self.assertEqual(body["mode"], "retrieval_only")
        self.assertEqual(body["sources"][0]["number"], 1)

        response = await self.client.post("/ask/stream", json=data)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(
            parse_events(response.text),
            [("sources", {"sources": body["sources"]}), ("done", {"mode": "retrieval_only"})],
        )

    async def test_no_match_never_calls_model(self):
        self.settings = ModelSettings(api_key="test-token")
        data = {"question": "zzznomatch8675309"}
        with patch.object(generation, "model_client") as model_client:
            response = await self.client.post("/ask", json=data)
            self.assertEqual(response.json(), {
                "answer": generation.UNKNOWN_ANSWER, "sources": [], "mode": "no_match",
            })
            response = await self.client.post("/ask/stream", json=data)
            self.assertEqual(parse_events(response.text), [
                ("sources", {"sources": []}),
                ("delta", {"text": generation.UNKNOWN_ANSWER}),
                ("done", {"mode": "no_match"}),
            ])
            model_client.assert_not_called()

    async def test_mock_model_and_event_order(self):
        self.settings = ModelSettings(api_key="test-token")

        def respond(request):
            self.assertEqual(str(request.url), generation.COMPLETIONS_URL)
            payload = json.loads(request.content)
            self.assertEqual(payload["model"], "deepseek-flash")
            self.assertEqual(payload["messages"][0]["role"], "system")
            self.assertIn("只依据", payload["messages"][0]["content"])
            context = json.loads(payload["messages"][1]["content"])
            self.assertEqual(context["question"], "住宿")
            self.assertEqual(context["sources"][0]["number"], 1)
            self.assertIn("600 元", context["sources"][0]["text"])
            if not payload["stream"]:
                return httpx.Response(200, json={
                    "choices": [{"message": {"content": "一线城市每晚 600 元 [1]。"}, "finish_reason": "stop"}],
                })
            return httpx.Response(200, text=(
                'data: {"choices":[{"delta":{"content":"一线城市每晚"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":" 600 元 [1]。"}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                'data: [DONE]\n\n'
            ))

        def mocked_client(settings):
            return httpx.AsyncClient(transport=httpx.MockTransport(respond))

        with patch.object(generation, "model_client", mocked_client):
            response = await self.client.post("/ask", json={"question": "住宿"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["answer"], "一线城市每晚 600 元 [1]。")
            self.assertEqual(response.json()["mode"], "generated")
            stream = await self.client.post("/ask/stream", json={"question": "住宿"})
            events = parse_events(stream.text)
            self.assertEqual([name for name, _ in events], ["sources", "delta", "delta", "done"])
            self.assertEqual(events[1][1]["text"] + events[2][1]["text"], response.json()["answer"])

    async def test_model_error_and_interrupted_stream(self):
        self.settings = ModelSettings(api_key="test-token")

        def denied_client(settings):
            return httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(401, text="private upstream response")
            ))

        with patch.object(generation, "model_client", denied_client):
            response = await self.client.post("/ask", json={"question": "住宿"})
            self.assertEqual(response.status_code, 502)
            self.assertIn("API Key", response.json()["detail"])
            self.assertNotIn("private upstream response", response.text)

        def interrupted_client(settings):
            return httpx.AsyncClient(transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=(
                    'data: {"choices":[{"delta":{"content":"半句话"}}]}\n\n'
                ))
            ))

        with patch.object(generation, "model_client", interrupted_client):
            stream = await self.client.post("/ask/stream", json={"question": "住宿"})
            self.assertEqual([name for name, _ in parse_events(stream.text)], ["sources", "delta", "error"])

    async def test_reindex_success_and_failure(self):
        query = {"q": "uniquereindextest"}
        self.assertEqual((await self.client.get("/search", params=query)).json()["results"], [])
        extra = self.data_dir / "test-reindex.md"
        extra.write_text(
            "## uniquereindextest\n用于验证索引热更新的临时正文。"
            "这段资料包含足够多的中文字符以通过最短片段长度限制，并用于检索测试。",
            encoding="utf-8",
        )
        origin = {"Origin": "https://example.invalid"}
        self.assertEqual((await self.client.post("/admin/reindex", headers=origin)).status_code, 403)
        result = await self.client.post("/admin/reindex")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {"documents": 4, "chunks": 14})
        first = (await self.client.get("/search", params=query)).json()["results"][0]
        self.assertEqual(first["source"], extra.name)
        persisted = self.index_path.read_bytes()
        self.assertIn(extra.name, persisted.decode("utf-8"))

        extra.write_bytes(b"\xff")
        with self.assertLogs("main", level="ERROR"):
            self.assertEqual((await self.client.post("/admin/reindex")).status_code, 500)
        self.assertEqual(self.index_path.read_bytes(), persisted)
        self.assertEqual((await self.client.get("/search", params=query)).json()["results"][0], first)


if __name__ == "__main__":
    unittest.main()
