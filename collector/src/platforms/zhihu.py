"""TikHub 知乎回答和专栏文章，提取正文而非摘要。"""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .tikhub_common import request
from ..types import VideoMaterial
from ..platform import _safe_int


class BodyParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "br", "li", "h1", "h2", "h3", "blockquote", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in {"p", "div", "li", "h1", "h2", "h3", "blockquote", "tr"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def body_text(html: str) -> str:
    parser = BodyParser()
    parser.feed(html)
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()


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
    if not isinstance(content, str) or not body_text(content):
        raise RuntimeError("TikHub 未返回知乎正文，不能用摘要代替全文")
    return VideoMaterial(
        platform="zhihu", title=title, author=(data.get("author") or {}).get("name") or "未知作者",
        url=url, likes=_safe_int(data.get("voteup_count")), comments=_safe_int(data.get("comment_count")),
        favorites=_safe_int(data.get("favorite_count")), views=_safe_int(data.get("visit_count")),
        publish_time=str(data.get("created_time") or data.get("created") or ""),
        transcript=body_text(content), content_type="image_text",
    )
