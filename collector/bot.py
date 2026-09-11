"""飞书机器人入口 — WebSocket 长连接模式"""

import logging
import os
import sys
from pathlib import Path

import lark_oapi as lark
from dotenv import load_dotenv

from src.bot_handler import make_handler

# 加载 .env
load_dotenv(Path(__file__).parent.parent / ".env")

# 日志配置
LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_DIR / "bot.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("bot")


def main() -> None:
    app_id = os.getenv("FEISHU_BOT_APP_ID", "")
    app_secret = os.getenv("FEISHU_BOT_APP_SECRET", "")

    if not app_id or not app_secret:
        logger.error("缺少 FEISHU_BOT_APP_ID 或 FEISHU_BOT_APP_SECRET 环境变量")
        sys.exit(1)

    # API 客户端（用于回复消息）
    api_client = (
        lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
    )

    # 事件处理器
    handler = make_handler(api_client)
    event_handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(handler)
        .build()
    )

    # WebSocket 长连接客户端
    ws_client = lark.ws.Client(
        app_id,
        app_secret,
        event_handler=event_handler,
        log_level=lark.LogLevel.INFO,
    )

    logger.info("飞书机器人启动中...")
    ws_client.start()  # 阻塞主线程


if __name__ == "__main__":
    main()
