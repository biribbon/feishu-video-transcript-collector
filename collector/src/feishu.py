"""新建飞书文档并写入素材内容"""

import json
import logging
import uuid

import httpx

from .formatter import to_feishu_append_blocks, to_feishu_blocks
from .types import VideoMaterial

logger = logging.getLogger(__name__)

FEISHU_BASE = "https://open.feishu.cn/open-apis"


class FeishuWriter:
    """飞书文档写入器"""

    # 飞书 docx 「创建块的子块」接口单次上限 50 个 children
    _CHILDREN_BATCH = 50

    def __init__(self, app_id: str, app_secret: str) -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._client = httpx.Client(base_url=FEISHU_BASE, timeout=15.0)
        self._token: str = ""

    @property
    def token(self) -> str:
        if not self._token:
            self._refresh_token()
        return self._token

    def _refresh_token(self) -> None:
        resp = self._client.post(
            "/auth/v3/tenant_access_token/internal",
            json={"app_id": self._app_id, "app_secret": self._app_secret},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"飞书认证失败: {data.get('msg')}")
        self._token = data["tenant_access_token"]
        logger.info("飞书认证成功")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }

    def create_document(self, title: str) -> tuple[str, str]:
        """新建飞书文档，返回 (document_id, block_id)"""
        resp = self._client.post(
            "/docx/v1/documents",
            headers=self._headers(),
            json={"title": title},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"创建文档失败: {data.get('msg')}")

        doc = data["data"]["document"]
        doc_id = doc["document_id"]
        logger.info("飞书文档已创建: %s", doc_id)
        return doc_id, doc_id  # 根 block_id 与 document_id 相同

    def write_blocks(
        self, document_id: str, block_id: str, blocks: list[dict]
    ) -> None:
        """向飞书文档写入 blocks。

        飞书 docx children 接口单批上限 50，长逐字稿会生成 >50 个 text block，
        一次性提交会 400/99991400；因此按 <=50 分批多次 POST，每批 index=-1
        追加到末尾，并带 client_token(uuid) 做幂等。
        """
        if not blocks:
            return

        url = f"/docx/v1/documents/{document_id}/blocks/{block_id}/children"
        total = len(blocks)
        for start in range(0, total, self._CHILDREN_BATCH):
            batch = blocks[start : start + self._CHILDREN_BATCH]
            resp = self._client.post(
                url,
                headers=self._headers(),
                params={"client_token": str(uuid.uuid4())},
                json={"children": batch, "index": -1},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("code") != 0:
                raise RuntimeError(f"写入 blocks 失败: {data.get('msg')}")
            logger.info(
                "飞书文档写入成功，本批 %d 个 block（累计 %d/%d）",
                len(batch),
                start + len(batch),
                total,
            )

    def publish(self, material: VideoMaterial) -> str:
        """新建文档并写入素材，返回文档链接"""
        title = f"[素材采集] {material.title}"
        doc_id, block_id = self.create_document(title)
        blocks = to_feishu_blocks(material)
        self.write_blocks(doc_id, block_id, blocks)
        url = f"https://my.feishu.cn/docx/{doc_id}"
        logger.info("飞书文档链接: %s", url)
        return url

    def resolve_wiki_token(self, wiki_token: str) -> str:
        """将知识库 wiki token 解析为实际的 docx document_id"""
        resp = self._client.get(
            "/wiki/v2/spaces/get_node",
            headers=self._headers(),
            params={"token": wiki_token},
        )
        resp.raise_for_status()
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"解析 wiki token 失败: {data.get('msg')}")
        obj_token = data["data"]["node"]["obj_token"]
        logger.info("wiki token -> document_id: %s", obj_token)
        return obj_token

    def append_material(self, document_id: str, material: VideoMaterial) -> None:
        """将素材内容追加到已有文档末尾（带分隔线）"""
        blocks = to_feishu_append_blocks(material)
        self.write_blocks(document_id, document_id, blocks)
        logger.info("已追加素材到文档: %s", material.title)

    def close(self) -> None:
        self._client.close()
