"""离线检查员工部署配置；绝不输出配置值。"""

import os
import shutil
import sys
from pathlib import Path

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
REQUIRED = {
    "TIKHUB_API_KEY": "TikHub（抖音/视频号）",
    "SILICONFLOW_API_KEY": "硅基流动摘要/情绪分析",
    "FEISHU_BOT_APP_ID": "飞书 App ID",
    "FEISHU_BOT_APP_SECRET": "飞书 App Secret",
}


def main() -> int:
    print("=== 飞书文案机器人配置检查（不会显示密钥）===")
    if not ENV_FILE.is_file():
        print("FAIL  缺少 .env；请复制 .env.employee.example 后填写")
        return 1

    values = {key: str(value or "").strip() for key, value in dotenv_values(ENV_FILE).items()}
    failures = 0
    if values.get("ASR_PROVIDER", "siliconflow") == "dashscope" and not values.get("DASHSCOPE_API_KEY"):
        print("FAIL  阿里百炼 ASR：缺少 DASHSCOPE_API_KEY")
        failures += 1
    for key, label in REQUIRED.items():
        if values.get(key):
            print(f"OK    {label}")
        else:
            failures += 1
            print(f"FAIL  {label}：缺少 {key}")

    doc_id = values.get("FEISHU_TARGET_DOC_ID", "")
    wiki_token = values.get("FEISHU_TARGET_WIKI_TOKEN", "")
    if bool(doc_id) == bool(wiki_token):
        failures += 1
        print("FAIL  写入目标：FEISHU_TARGET_DOC_ID 和 FEISHU_TARGET_WIKI_TOKEN 必须且只能填一个")
    else:
        print("OK    飞书写入目标")

    for command in ("ffmpeg", "ffprobe", "curl"):
        if shutil.which(command):
            print(f"OK    系统工具 {command}")
        else:
            failures += 1
            print(f"FAIL  系统工具 {command} 未安装或不在 PATH")

    python_ok = sys.version_info >= (3, 11)
    print(("OK    " if python_ok else "FAIL  ") + f"Python {sys.version.split()[0]}（要求 >= 3.11）")
    failures += not python_ok
    print(f"=== 检查完成：{failures} 项失败 ===")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
