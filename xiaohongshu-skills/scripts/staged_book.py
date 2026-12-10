#!/usr/bin/env python3
"""staged-book 工作流的共享准备助手（bounded prep helper）。

职责（仅本地、无浏览器、无上传、无 ledger 写入）：

1. ``prepare_book_draft`` —— 把"已确定"的标题 / 正文 / 标签 / 有序图片
   固化到调用方提供的草稿目录 ``dest_dir``：
   - 写 ``title.txt`` / ``content.txt`` / ``tags.txt``（规范化文本）
   - 将有序图片复制为稳定文件名 ``01.png``、``02.png`` ...（保留顺序）
   - 可选封面复制为 ``cover.<ext>``
   - 返回各文件绝对路径的字典，供后续 ``publish_draft.py approve`` 使用

2. ``load_approved_payload`` —— 读取 ``publish_draft.py`` 生成的 sidecar，
   返回其中固化审批载荷（规范化字段 + 媒体哈希 + 源文件路径）。

3. ``build_publish_command`` —— 基于审批载荷构建 ``cli.py publish`` /
   ``publish-video`` 命令，使用 sidecar 记录的**确切**文件路径，确保
   "审批时所见的文件"与"提交时所发的文件"完全一致（中间不重新生成）。

设计约束：

- 仅 Python 标准库；不依赖书单脚本内部模块（除 ``title_utils`` 的纯计算）。
- 不写 ``xhs_output/``；不写 ledger；不触发浏览器或上传。
- 草稿目录由调用方提供（通常是临时目录或调用方自管目录）。
- 复制图片而非符号链接，避免审批后源文件被改动影响哈希。
"""

from __future__ import annotations

import dataclasses
import importlib.util as _ilu
import json
import shutil
import sys as _sys
from pathlib import Path
from typing import Any

# 复用 publish_draft 的规范化逻辑（同目录模块）
_PD_PATH = Path(__file__).resolve().parent / "publish_draft.py"
_spec = _ilu.spec_from_file_location("_staged_pd", _PD_PATH)
assert _spec is not None and _spec.loader is not None
_pd = _ilu.module_from_spec(_spec)
_sys.modules["_staged_pd"] = _pd
_spec.loader.exec_module(_pd)


@dataclasses.dataclass
class PreparedDraft:
    """prepare_book_draft 的返回值：草稿目录中各文件的绝对路径。"""

    dest_dir: Path
    title_file: Path
    content_file: Path
    tags_file: Path
    media_files: list[Path]  # 有序图片/视频
    cover_file: Path | None
    meta_file: Path  # meta.json：发布元数据，供 ledger 更新与去重
    meta: dict  # meta.json 内容

    def to_dict(self) -> dict:
        return {
            "dest_dir": str(self.dest_dir),
            "title_file": str(self.title_file),
            "content_file": str(self.content_file),
            "tags_file": str(self.tags_file),
            "media_files": [str(p) for p in self.media_files],
            "cover_file": str(self.cover_file) if self.cover_file else None,
            "meta_file": str(self.meta_file),
            "meta": self.meta,
        }


def prepare_book_draft(
    dest_dir: Path | str,
    *,
    title: str,
    content: str,
    tags: list[str],
    image_paths: list[Path | str],
    cover_path: Path | str | None = None,
    schedule_at: str | None = None,
    visibility: str | None = None,
    meta: dict | None = None,
) -> PreparedDraft:
    """把确切物料固化到 ``dest_dir``，返回各文件路径。

    - 标题/正文/标签按 ``publish_draft`` 规范化后写入文本文件。
    - 图片按给定顺序复制为 ``01.<ext>``、``02.<ext>`` ...，保留发布顺序。
    - 封面（可选）复制为 ``cover.<ext>``。
    - ``meta.json`` 记录发布元数据（book_name/author 或 theme/books、确切
      本地日期、唯一标题等），供提交后更新 ledger 与去重。
    - ``schedule_at`` / ``visibility`` 不写入文本文件，但记入 meta.json，
      并由调用方在 approve 时通过 CLI 参数传入。

    不触发任何外部动作；``dest_dir`` 不存在则创建。
    """
    from datetime import datetime

    dest = Path(dest_dir).expanduser()
    dest.mkdir(parents=True, exist_ok=True)

    title_file = dest / "title.txt"
    content_file = dest / "content.txt"
    tags_file = dest / "tags.txt"

    norm_title = _pd.normalize_title(title)
    title_file.write_text(norm_title, encoding="utf-8")
    content_file.write_text(_pd.normalize_content(content), encoding="utf-8")
    tags_file.write_text(
        "\n".join(_pd.normalize_tags(tags)), encoding="utf-8"
    )

    media_files: list[Path] = []
    for idx, src in enumerate(image_paths, start=1):
        src_path = Path(src).expanduser()
        if not src_path.exists():
            raise FileNotFoundError(f"媒体文件不存在: {src_path}")
        ext = src_path.suffix.lower() or ".png"
        dst = dest / f"{idx:02d}{ext}"
        shutil.copyfile(src_path, dst)
        media_files.append(dst)

    cover_file: Path | None = None
    if cover_path:
        src_cover = Path(cover_path).expanduser()
        if not src_cover.exists():
            raise FileNotFoundError(f"封面文件不存在: {src_cover}")
        ext = src_cover.suffix.lower() or ".png"
        cover_file = dest / f"cover{ext}"
        shutil.copyfile(src_cover, cover_file)

    # meta.json：发布元数据。调用方可传入 book_name/author 或 theme/books
    # 等任意字段；本函数补充确切本地日期与唯一标题，供 ledger 去重。
    local_date = datetime.now().astimezone().strftime("%Y-%m-%d")
    meta_data = dict(meta) if meta else {}
    meta_data.setdefault("title", norm_title)
    meta_data.setdefault("local_date", local_date)
    meta_data["schedule_at"] = schedule_at
    meta_data["visibility"] = visibility or _pd.DEFAULT_VISIBILITY
    meta_data["prepared_at"] = _now_iso()
    meta_file = dest / "meta.json"
    meta_file.write_text(
        json.dumps(meta_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return PreparedDraft(
        dest_dir=dest,
        title_file=title_file,
        content_file=content_file,
        tags_file=tags_file,
        media_files=media_files,
        cover_file=cover_file,
        meta_file=meta_file,
        meta=meta_data,
    )


def load_meta_from_sidecar(draft_sidecar: Path | str) -> dict | None:
    """从 sidecar 推导并读取对应的 meta.json。

    sidecar 的 ``payload.title_file`` 指向 prepare 目录中的 title.txt，
    据此定位 meta.json。若不存在则返回 None（兼容未通过 prepare 生成
    的 sidecar）。
    """
    payload = load_approved_payload(draft_sidecar)
    title_file = payload.get("title_file", "")
    if not title_file:
        return None
    prepare_dir = Path(title_file).resolve().parent
    meta_path = prepare_dir / "meta.json"
    if not meta_path.exists():
        return None
    with meta_path.open(encoding="utf-8") as fp:
        return json.load(fp)


def load_approved_payload(draft_sidecar: Path | str) -> dict:
    """读取 publish_draft sidecar，返回 payload 字段。"""
    path = Path(draft_sidecar).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"审批草稿不存在: {path}")
    with path.open(encoding="utf-8") as fp:
        document = json.load(fp)
    if not isinstance(document, dict) or "payload" not in document:
        raise ValueError(f"草稿文件格式非法：缺少 payload: {path}")
    return document["payload"]


def build_publish_command(
    payload: dict,
    *,
    subcommand: str = "publish",
    project_dir: Path | str | None = None,
) -> list[str]:
    """基于审批载荷构建 cli.py 命令，使用 sidecar 记录的确切文件路径。

    ``subcommand``: ``publish``（图文，默认）或 ``publish-video``。
    返回的命令以 ``uv run python scripts/cli.py <subcommand> ...`` 形式，
    供在 ``project_dir`` 下执行。
    """
    if subcommand not in {"publish", "publish-video"}:
        raise ValueError(f"不支持的子命令: {subcommand}")

    media = payload.get("media", []) or []
    if not media:
        raise ValueError("审批载荷未记录任何媒体文件")

    cmd: list[str] = ["uv", "run", "python", "scripts/cli.py", subcommand]

    title_file = payload.get("title_file", "")
    content_file = payload.get("content_file", "")
    if not title_file or not content_file:
        raise ValueError("审批载荷未记录标题/正文源文件路径")
    cmd.extend(["--title-file", title_file, "--content-file", content_file])

    if subcommand == "publish":
        # 图文：--images 接收有序图片列表
        cmd.extend(["--images", *[m["path"] for m in media]])
    else:
        # 视频：--video 接收单个视频
        cmd.extend(["--video", media[0]["path"]])

    tags = payload.get("tags", []) or []
    if tags:
        cmd.extend(["--tags", *tags])

    schedule_at = payload.get("schedule_at")
    if schedule_at:
        cmd.extend(["--schedule-at", schedule_at])

    visibility = payload.get("visibility", "")
    if visibility:
        cmd.extend(["--visibility", visibility])

    # 转发审批时确认的「引用AI」声明：
    # - True → 显式追加 --ai-declaration（cli.py 的 store_true 默认 False）
    # - False / 旧 sidecar 缺字段 → 不追加，保持默认 False，行为与历史一致
    # 调用方若提供了覆盖设置，应在 approve 阶段固化，而非在此处静默改写。
    if _pd.normalize_ai_declaration(payload.get("ai_declaration")):
        cmd.append("--ai-declaration")

    return cmd


def verify_before_submit(draft_sidecar: Path | str) -> dict:
    """提交前调用 publish_draft.verify_draft 校验当前文件与审批一致。

    返回 ``{success, matches, mismatches, payload}``。失败时**不**重试，
    由调用方决定是否重新 approve。

    若 sidecar 缺失或格式非法（``verify_draft`` 内部 ``_error`` 会
    ``sys.exit``），捕获 ``SystemExit`` 并返回 ``{success: False, ...}``。
    """
    path = Path(draft_sidecar).expanduser()
    try:
        result = _pd.verify_draft(path)
    except SystemExit as e:
        # publish_draft._error 调用 sys.exit；转为失败结果而非终止进程
        return {
            "success": False,
            "matches": [],
            "mismatches": [f"verify_draft 退出码 {e.code}（sidecar 缺失或格式非法）"],
            "payload": {},
        }
    out = result.to_dict()
    out["payload"] = result.payload
    return out


# ─── 提交收据（receipt） ──────────────────────────────────────────────────────


@dataclasses.dataclass
class SubmitReceipt:
    """提交收据：记录一次提交尝试的 begin/结果，与 sidecar 同目录。"""

    draft_sidecar: str
    receipt_path: str
    status: str  # begun | succeeded | failed | ambiguous
    returncode: int | None
    stdout: str
    stderr: str
    begun_at: str
    finished_at: str | None
    error: str | None

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


def _now_iso() -> str:
    """当前时刻的 tz-aware ISO8601 字符串（本地时区）。"""
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


def begin_receipt(draft_sidecar: Path | str) -> tuple[SubmitReceipt, Path]:
    """排他性创建 begin 收据。

    使用 ``open(..., 'x')`` 独占创建：若收据文件**已存在**（无论状态是
    begun/succeeded/failed/ambiguous，还是损坏/空），立即拒绝并保留原收据
    供人工核查。**绝不覆盖**已有收据，**绝不自动重试**。

    返回 (receipt, receipt_path)。调用方在子进程结束后调用 ``finish_receipt``
    更新结果。
    """
    import os

    sidecar = Path(draft_sidecar).expanduser()
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    receipt_path = sidecar.with_name(sidecar.name + ".receipt.json")

    # 排他性创建：open('x') 在文件已存在时抛 FileExistsError，保留原文件。
    # 这阻止了任何重复提交——无论上次是 begun（可能 click 已发生）还是
    # succeeded/failed/ambiguous，都必须先人工清理收据才能再次提交。
    begun_at = _now_iso()
    blob = json.dumps(
        {
            "draft_sidecar": str(sidecar),
            "receipt_path": str(receipt_path),
            "status": "begun",
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "begun_at": begun_at,
            "finished_at": None,
            "error": None,
        },
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8")
    try:
        fd = os.open(receipt_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        # 读取已有收据的状态用于错误信息（读不出也拒绝）
        existing_status = "<无法读取>"
        try:
            with receipt_path.open(encoding="utf-8") as fp:
                existing_status = str(json.load(fp).get("status", "<未知>"))
        except (OSError, ValueError, AttributeError):
            existing_status = "<损坏>"
        raise RuntimeError(
            f"已存在提交收据 {receipt_path}（状态: {existing_status}），"
            "拒绝重复提交（不自动重试）。请人工核查后删除该收据再重试。"
        ) from None
    with os.fdopen(fd, "wb") as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())

    receipt = SubmitReceipt(
        draft_sidecar=str(sidecar),
        receipt_path=str(receipt_path),
        status="begun",
        returncode=None,
        stdout="",
        stderr="",
        begun_at=begun_at,
        finished_at=None,
        error=None,
    )
    return receipt, receipt_path


def finish_receipt(
    receipt: SubmitReceipt,
    receipt_path: Path | str,
    *,
    returncode: int | None,
    stdout: str = "",
    stderr: str = "",
    error: str | None = None,
    ambiguous: bool = False,
) -> SubmitReceipt:
    """更新收据为终态。

    - ``returncode == 0`` → succeeded
    - ``returncode != 0`` → **ambiguous**（子进程已启动，click 可能已经发生，
      返回码非 0 不能等同于"未发布"）
    - ``returncode is None`` 或 ``ambiguous=True`` → ambiguous
    """
    status = "succeeded" if returncode == 0 and not ambiguous else "ambiguous"

    finished = SubmitReceipt(
        draft_sidecar=receipt.draft_sidecar,
        receipt_path=receipt.receipt_path,
        status=status,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
        begun_at=receipt.begun_at,
        finished_at=_now_iso(),
        error=error,
    )
    _atomic_write_json(Path(receipt_path), finished.to_dict())
    return finished


def _atomic_write_json(path: Path, data: dict) -> None:
    """原子写入 JSON（同目录 temp + os.replace）。

    用于 ``finish_receipt`` 覆盖 begin 收据为终态——此时 begin 收据已由
    ``begin_receipt`` 独占创建并持有，覆盖是安全的。**不**用于排他创建。
    """
    import os
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, path)
    except OSError:
        with _Suppress():
            tmp_path.unlink(missing_ok=True)
        raise


class _Suppress:
    """轻量 suppress，避免顶层 import contextlib（保持模块自洽）。"""

    def __enter__(self) -> _Suppress:
        return self

    def __exit__(self, *exc: Any) -> bool:
        return True


def clean_approved_media(
    approved_payload: dict,
    receipt: SubmitReceipt,
) -> int:
    """在提交收据 ``status == "succeeded"`` 后删除审批载荷记录的媒体文件。

    语义（保守、仅终态成功才删）：

    - 仅当 ``receipt.status == "succeeded"`` 时执行删除；其它状态一律不动。
    - 只删 ``approved_payload["media"]`` 中 ``path`` 字段列出的**文件**，
      用 ``Path(...).unlink(missing_ok=True)``；绝不删目录、绝不递归。
    - 不碰 title/content/tags/meta.json/approved.json/*.receipt.json。
    - 若 ``path`` 解析后是目录或不存在对应文件，跳过（不报错）。

    返回实际删除的文件数。调用方负责仅在非 ``--prepare`` 模式下调用。
    """
    if receipt.status != "succeeded":
        return 0

    removed = 0
    for entry in approved_payload.get("media", []) or []:
        raw = entry.get("path") if isinstance(entry, dict) else None
        if not raw:
            continue
        p = Path(raw).expanduser()
        # 只删普通文件；目录、符号链接、不存在的一律跳过，绝不递归删除。
        if not p.is_file():
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError:
            continue
        removed += 1
    return removed


def run_approved_submit(
    *,
    draft_sidecar: Path | str,
    subcommand: str = "publish",
    project_dir: Path | str,
    timeout: float = 300.0,
    extra_env: dict | None = None,
) -> SubmitReceipt:
    """执行一次"已审批"提交：校验 → begin 收据 → 子进程 → finish 收据。

    严格顺序：
    1. ``verify_before_submit`` 校验当前文件与审批载荷一致；不一致则**不**
       启动子进程，直接返回 ``failed`` 收据（未 begin，所以可安全重新 approve）。
    2. ``begin_receipt`` 排他创建 begin 收据；若收据已存在则拒绝（不重试），
       返回 ``ambiguous`` 收据（上次提交结果未知，需人工核查）。
    3. 运行 ``build_publish_command`` 生成的子进程；捕获 stdout/stderr。
    4. ``finish_receipt``：returncode==0 → succeeded；其余 → ambiguous
       （子进程已启动，click 可能已发生）。

    **绝不自动重试**。返回最终收据。
    """
    import os
    import subprocess

    sidecar = Path(draft_sidecar).expanduser()
    receipt_path = sidecar.with_name(sidecar.name + ".receipt.json")

    # 1. 校验（未启动子进程，不创建收据）
    vr = verify_before_submit(sidecar)
    if not vr["success"]:
        receipt = SubmitReceipt(
            draft_sidecar=str(sidecar),
            receipt_path=str(receipt_path),
            status="failed",
            returncode=None,
            stdout="",
            stderr="",
            begun_at="",
            finished_at=_now_iso(),
            error="审批校验失败：当前文件与审批载荷不一致",
        )
        # 不写收据文件（未启动子进程，无需排他）；仅返回内存收据
        return receipt

    # 2. begin 收据（排他创建）
    try:
        receipt, receipt_path = begin_receipt(sidecar)
    except RuntimeError as e:
        # 收据已存在 → 上次提交结果未知，拒绝重试，记为 ambiguous
        return SubmitReceipt(
            draft_sidecar=str(sidecar),
            receipt_path=str(receipt_path),
            status="ambiguous",
            returncode=None,
            stdout="",
            stderr="",
            begun_at="",
            finished_at=_now_iso(),
            error=str(e),
        )

    # 3. 构建命令并执行
    payload = vr["payload"]
    try:
        cmd = build_publish_command(payload, subcommand=subcommand, project_dir=project_dir)
    except ValueError as e:
        return finish_receipt(
            receipt, receipt_path, returncode=None, error=f"命令构建失败: {e}"
        )

    env = {k: v for k, v in os.environ.items()}
    if extra_env:
        env.update(extra_env)

    # 子进程一旦启动，任何非 0 结果都视为 ambiguous（click 可能已发生）
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(project_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
        returncode = proc.returncode
        stdout = proc.stdout
        stderr = proc.stderr
    except subprocess.TimeoutExpired as e:
        returncode = None
        raw_out = e.stdout if isinstance(e.stdout, bytes) else (e.stdout or "")
        raw_err = e.stderr if isinstance(e.stderr, bytes) else (e.stderr or "")
        stdout = (
            raw_out.decode("utf-8", "replace") if isinstance(raw_out, bytes) else raw_out
        )
        stderr = (
            raw_err.decode("utf-8", "replace") if isinstance(raw_err, bytes) else raw_err
        ) + "\n[超时]"
    except Exception as e:  # 任意子进程异常都记为 ambiguous
        returncode = None
        stdout = ""
        stderr = str(e)

    return finish_receipt(
        receipt,
        receipt_path,
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="在创作者后台点击发布前登记一次提交")
    parser.add_argument("--begin", required=True, type=Path, help="已确认的发布稿 JSON")
    args = parser.parse_args()
    try:
        if not verify_before_submit(args.begin)["success"]:
            raise ValueError("确认稿校验失败")
        _, receipt_file = begin_receipt(args.begin)
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(receipt_file)


__all__ = [
    "PreparedDraft",
    "SubmitReceipt",
    "begin_receipt",
    "build_publish_command",
    "clean_approved_media",
    "finish_receipt",
    "load_approved_payload",
    "load_meta_from_sidecar",
    "prepare_book_draft",
    "run_approved_submit",
    "verify_before_submit",
]
