#!/usr/bin/env python3
"""交互生成 .env；密钥输入不回显，避免进入 Codex 对话和终端历史。"""

from getpass import getpass
from pathlib import Path
import os


ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / ".env"


def ask(label: str, *, secret: bool = False, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    reader = getpass if secret else input
    while True:
        value = reader(f"{label}{suffix}: ").strip() or default
        if value and "\n" not in value and "\r" not in value:
            return value
        print("此项不能为空。")


def main() -> int:
    if TARGET.exists():
        answer = input(".env 已存在，是否覆盖？输入 YES 继续: ").strip()
        if answer != "YES":
            print("已取消，原配置未改变。")
            return 1

    print("请本人输入配置。密钥不会显示在屏幕上。")
    values = {
        "TIKHUB_API_KEY": ask("TikHub API Key", secret=True),
        "TIKHUB_BASE_URL": ask("TikHub API 域名", default="https://api.tikhub.dev"),
        "DASHSCOPE_API_KEY": "",
        "DASHSCOPE_BASE": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "ASR_PROVIDER": "siliconflow",
        "ASR_MODEL": "XingChenAGI/XingChenASR-V3.2-Ultra",
        "SILICONFLOW_API_KEY": ask("硅基流动 API Key", secret=True),
        "FEISHU_BOT_APP_ID": ask("飞书 App ID"),
        "FEISHU_BOT_APP_SECRET": ask("飞书 App Secret", secret=True),
        "COLLECT_MAX_WORKERS": ask("同时采集数量", default="2"),
    }
    target_type = ask("目标类型（docx 或 wiki）", default="docx").lower()
    if target_type == "wiki":
        values["FEISHU_TARGET_WIKI_TOKEN"] = ask("飞书 wiki token")
        values["FEISHU_TARGET_WIKI_URL"] = ask(
            "飞书企业域名", default="https://your-tenant.feishu.cn"
        )
        values["FEISHU_TARGET_DOC_ID"] = ""
        values["FEISHU_TARGET_DOC_URL"] = ""
    else:
        values["FEISHU_TARGET_DOC_ID"] = ask("飞书 document_id")
        values["FEISHU_TARGET_DOC_URL"] = ask("飞书文档完整 URL")
        values["FEISHU_TARGET_WIKI_TOKEN"] = ""
        values["FEISHU_TARGET_WIKI_URL"] = ""
    values["DOUYIN_COOKIES_FILE"] = ""

    content = "\n".join(f"{key}={value}" for key, value in values.items()) + "\n"
    TARGET.write_text(content, encoding="utf-8")
    try:
        os.chmod(TARGET, 0o600)
    except OSError:
        pass
    print("配置已保存；密钥未显示。下一步运行配置检查。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
