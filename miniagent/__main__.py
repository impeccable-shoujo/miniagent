"""命令行入口：chat / run / doctor。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .cli import Console, run_chat, run_doctor, run_once
from .config import Config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="miniagent", description="从零实现的最小可用 Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(target: argparse.ArgumentParser, *, with_session: bool = True) -> None:
        target.add_argument("--llm", choices=["openai", "mock"], default=None, help="openai=真实模型，mock=离线规则桩")
        target.add_argument("--user", default=None, help="用户标识（长期记忆按用户隔离）")
        target.add_argument("--no-stream", action="store_true", help="关闭 SSE 流式输出")
        target.add_argument("--verbose", action="store_true", help="打印更多运行信息")
        target.add_argument("--data-dir", default=None, help="数据目录（默认 data）")
        target.add_argument("--model", default=None, help="覆盖 LLM_MODEL")
        if with_session:
            target.add_argument("--session", default=None, help="加载指定会话续聊")

    chat = sub.add_parser("chat", help="进入交互式 REPL")
    add_common(chat)
    chat.add_argument("--new", action="store_true", help="忽略 --session，强制新建会话")

    run = sub.add_parser("run", help="执行单轮指令")
    add_common(run)
    run.add_argument("prompt", help="用户输入")

    doctor = sub.add_parser("doctor", help="检查配置与环境")
    add_common(doctor, with_session=False)
    return parser


def apply_overrides(cfg: Config, args: argparse.Namespace) -> Config:
    if getattr(args, "llm", None):
        cfg.llm_provider = args.llm
    if getattr(args, "user", None):
        cfg.user = args.user
    if getattr(args, "no_stream", False):
        cfg.stream = False
    if getattr(args, "verbose", False):
        cfg.verbose = True
    if getattr(args, "data_dir", None):
        cfg.data_dir = Path(args.data_dir)
    if getattr(args, "model", None):
        cfg.model = args.model
    return cfg


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = apply_overrides(Config.from_env(), args)
    console = Console()

    if args.command == "doctor":
        return run_doctor(cfg, console)

    if cfg.llm_provider == "openai" and not cfg.api_key:
        console.error(
            "未检测到 LLM_API_KEY。可设置环境变量后重试，或使用 --llm mock 离线演示；"
            "运行 `python -m miniagent doctor` 查看配置。"
        )
        return 2

    if args.command == "chat":
        return run_chat(cfg, session_id=args.session, new_session=args.new, console=console)
    return run_once(cfg, args.prompt, session_id=args.session, console=console)


if __name__ == "__main__":
    sys.exit(main())
