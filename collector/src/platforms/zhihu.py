"""TikHub 知乎回答和专栏文章，提取正文而非摘要。"""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .tikhub_common import request
from ..types import VideoMaterial
from ..platform import _safe_int


class BodyParser(HTMLParser):
    _STRUCTURE = {"li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str | int] = []
        self.protected_parts: set[int] = set()
        self.hidden = 0
        self.structured = 0

    def _break(self, count):
        if self.parts and isinstance(self.parts[-1], int):
            self.parts[-1] = max(self.parts[-1], count)
        else:
            self.parts.append(count)

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif not self.hidden:
            if tag in self._STRUCTURE:
                self._break(2)
                self.structured += 1
            elif tag in {"p", "div"}:
                self._break(2 if self.structured else 1)
            elif tag == "br":
                self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden:
            if tag in self._STRUCTURE:
                self._break(2)
                self.structured = max(0, self.structured - 1)
            elif tag in {"p", "div"}:
                self._break(2 if self.structured else 1)

    def handle_data(self, data):
        if not self.hidden:
            if self.parts and isinstance(self.parts[-1], int) and not data.strip(" \t\r\n"):
                return
            if self.structured:
                self.protected_parts.add(len(self.parts))
            self.parts.append(data)


def _parse_body(html: str) -> tuple[str, list[int]]:
    parser = BodyParser()
    parser.feed(html)
    parser.close()
    parts = []
    protected_lines = set()
    line = 0
    for index, part in enumerate(parser.parts):
        piece = "\n" * part if isinstance(part, int) else part
        parts.append(piece)
        line_count = len(re.findall(r"\r\n|[\r\n]", piece))
        if index in parser.protected_parts:
            protected_lines.update(range(line, line + line_count + 1))
        line += line_count
    text = "".join(parts)
    leading = len(re.findall(r"\r\n|[\r\n]", text[:len(text) - len(text.lstrip("\r\n"))]))
    return text.strip("\r\n"), sorted(line - leading for line in protected_lines if line >= leading)


def fetch_metadata(url: str) -> VideoMaterial:
    path = urlsplit(url).path
    answer = re.search(r"/answer/(\d+)(?:/|$)", path)
    article = re.fullmatch(r"/p/(\d+)/?", path)
    if answer:
        target = answer[1]
        data = request("/api/v1/zhihu/web/fetch_answer_detail", answer_id=target)
        title = (data.get("question") or {}).get("title") or "知乎回答"
    elif article:
        target = article[1]
        data = request("/api/v1/zhihu/web/fetch_column_article_detail", article_id=target)
        title = data.get("title") or "知乎文章"
    else:
        raise ValueError("请复制具体知乎回答的分享链接（含 /answer/），或专栏文章链接；问题首页不能确定要采集哪条回答")
    if str(data.get("id")) != target:
        raise RuntimeError("TikHub 返回的知乎内容 ID 与链接不一致")
    if data.get("content_need_truncated"):
        raise RuntimeError("知乎接口返回受限或截断正文，无法采集完整内容")
    content = data.get("content")
    body, protected_lines = _parse_body(content) if isinstance(content, str) else ("", [])
    if not body.strip():
        raise RuntimeError("TikHub 未返回知乎正文，不能用摘要代替全文")
    return VideoMaterial(
        platform="zhihu", title=title, author=(data.get("author") or {}).get("name") or "未知作者",
        url=url, likes=_safe_int(data.get("voteup_count")), comments=_safe_int(data.get("comment_count")),
        favorites=_safe_int(data.get("favorite_count")), views=_safe_int(data.get("visit_count")),
        publish_time=str(data.get("created_time") or data.get("created") or ""),
        transcript=body, content_type="image_text", transcript_structure=protected_lines,
    )
