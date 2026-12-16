import json
import re
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

PROJECT_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_DIR / "data"
INDEX_PATH = PROJECT_DIR / "index.json"

MIN_CHARS = 40
WINDOW_SIZE = 500
OVERLAP = 80

HEADING_PATTERN = re.compile(r"^ {0,3}#{2,3}[ \t]+(.+?)\s*$")
TOKEN_PATTERN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+|[a-z0-9]+")


def split_sections(markdown, default_heading):
    heading = default_heading
    lines = []

    for line in markdown.splitlines():
        match = HEADING_PATTERN.match(line)
        if match:
            yield heading, "\n".join(lines).strip()
            heading = match.group(1)
            lines = []
        else:
            lines.append(line)

    yield heading, "\n".join(lines).strip()


def split_windows(text):
    if len(text) < MIN_CHARS:
        return

    start = 0
    while True:
        end = start + WINDOW_SIZE
        yield text[start:end]

        if end >= len(text):
            return

        start = end - OVERLAP


def tokenize(text):
    for token in TOKEN_PATTERN.findall(text.lower()):
        if token.isascii():
            yield token
        else:
            for index in range(len(token) - 1):
                yield token[index:index + 2]


def collect_index(data_dir=DATA_DIR):
    documents = sorted(data_dir.glob("*.md"))
    if not documents:
        raise ValueError(f"没有找到 Markdown 文档，请检查目录 {data_dir}")

    chunks = []
    postings = {}

    for path in documents:
        markdown = path.read_text(encoding="utf-8-sig")

        for heading, section in split_sections(markdown, path.stem):
            for text in split_windows(section):
                chunk_id = str(len(chunks))
                counts = Counter(tokenize(f"{heading}\n{text}"))

                chunks.append(
                    {
                        "id": chunk_id,
                        "source": path.name,
                        "heading": heading,
                        "text": text,
                        "token_count": sum(counts.values()),
                    }
                )

                for token, count in counts.items():
                    postings.setdefault(token, {})[chunk_id] = count

    return {"chunks": chunks, "postings": postings}, len(documents)


def save_index(index, index_path=INDEX_PATH):
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=index_path.parent,
            prefix=f".{index_path.name}.", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(index, temporary, ensure_ascii=False, indent=2)
        temporary_path.replace(index_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def build_index():
    index, document_count = collect_index()
    save_index(index)
    print(f"已读取 {document_count} 份文档，生成 {len(index['chunks'])} 个片段")
    print(f"索引已写入 {INDEX_PATH}")


if __name__ == "__main__":
    try:
        build_index()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
