"""Build the single-file project handoff from its maintained chapters."""
from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
CHAPTERS = [
    "01_PROJECT_MASTER_PLAN.md",
    "02_BACKEND_AND_RUNTIME.md",
    "03_FRONTEND_UX_AND_REFACTOR.md",
    "04_RESEARCH_REFERENCES_AND_LABS.md",
    "05_WORKSPACES_ROADMAP_AND_AGENT_RUNBOOK.md",
]
OUTPUT = ROOT / "docs" / "PROJECT_HANDOFF_COMPLETE.md"
LINK = re.compile(r"(\[[^\]\n]*\]\()([^\)\n]+)(\))")


def rebase_links(text: str, original: Path) -> str:
    def replace(match: re.Match[str]) -> str:
        href = match.group(2)
        bare = href.strip("<>")
        if bare.startswith("#") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", bare):
            return match.group()
        path, marker, fragment = bare.partition("#")
        if not path:
            return match.group()
        target = (original.parent / unquote(path)).resolve()
        rebased = Path(os.path.relpath(target, OUTPUT.parent)).as_posix()
        if marker:
            rebased += marker + fragment
        if " " in rebased:
            rebased = "<" + rebased + ">"
        return match.group(1) + rebased + match.group(3)

    return LINK.sub(replace, text)


def build() -> None:
    intro = (
        "# 鸿雁智航：项目深度复盘与完整交接手册\n\n"
        "整理日期：2026-11-09，America/New_York。\n\n"
        "本文件由维护分册自动合订，供完整转交。编辑入口为 [交接索引](handoff/README.md)，"
        "重新生成命令为 `python scripts/build_handoff.py`（在源码根执行）。"
        "实际源码与验证工件优先于旧摘要；章节中的目标与建议不等于已实现。\n\n"
        "覆盖：定位与技术选型、真实模块、未完事项、业务和前端痛点、参考研究、"
        "开发区及资源边界、实施步骤、智能体分工、验证及历史坑。\n\n"
        "目录：[一、项目总方案](#part-1) · [二、后端与运行](#part-2) · "
        "[三、前端与体验](#part-3) · [四、研究与原生实验](#part-4) · "
        "[五、开发区及接手执行](#part-5)。\n"
    )
    parts = [intro]
    for index, name in enumerate(CHAPTERS, 1):
        chapter = ROOT / "docs" / "handoff" / name
        text = chapter.read_text(encoding="utf-8-sig")
        parts.append(f"\n\n---\n\n<a id=\"part-{index}\"></a>\n\n")
        parts.append(rebase_links(text, chapter))
    result = "".join(parts).rstrip() + "\n"
    OUTPUT.write_text(result, encoding="utf-8")
    print(f"Built {OUTPUT.name}: {len(result.splitlines())} lines from {len(CHAPTERS)} chapters")


if __name__ == "__main__":
    build()
