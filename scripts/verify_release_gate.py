"""正式发布门禁只读校验脚本（scripts/verify_release_gate.py）。

职责：
1. 提供纯远端预检 verify_remote_target（支持 --remote-only）：
   在检出任何候选提交内容之前，先核对目标仓库、main 分支、40 位完整提交 SHA、
   远端 main HEAD 未漂移、无同名标签/Release 冲突、以及该 SHA 的 ci.yml 四项必需任务成功。
2. 提供完整只读校验 verify_release_gate（支持 --expected-verified-sha）：
   在远端预检基础上校验本地四处版本号一致性与 docs/releases/<tag>.md 发布说明；
   当传入 expected_verified_sha 时，强校验与 target_sha / 检出 HEAD / 远端 main 完全一致。
3. 提供两阶段受保护发布辅助函数 execute_guarded_publish（仅用于离线模拟测试与编排核验）：
   在 verify 通过后、紧邻写入前再次执行完整只读复核；任何失败立即抛错且绝不调用发布函数。
4. 本 CLI 脚本本身严格保持只读，不创建标签或 Release，也不执行候选提交内的任何代码。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Callable
import urllib.error
import urllib.request

EXPECTED_REPO = "2211825733p-debug/smart-lab-booking-agent"
REQUIRED_WORKFLOW_FILE = "ci.yml"
# 与 .github/workflows/ci.yml 中的 job name 保持严格一致
REQUIRED_CHECKS = (
    "Backend pytest (MySQL 8.0)",
    "Frontend Vite Build",
    "Playwright Demo E2E",
    "Docker Compose & Full-Stack Smoke",
)

TAG_RE = re.compile(r"^v\d+\.\d+\.\d+$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


class ReleaseGateError(RuntimeError):
    """发布门禁校验失败异常。"""


def default_api_get(url: str, token: str) -> tuple[int, Any]:
    """调用 GitHub REST API（仅只读 GET），返回 (HTTP 状态码, 解析后的 JSON 或 None)。"""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "smart-lab-release-gate",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(body) if body else None
        except ValueError:
            parsed = {"message": body[:200]}
        return exc.code, parsed
    except Exception as exc:
        raise ReleaseGateError(f"查询 GitHub API 失败：{type(exc).__name__}: {exc}") from exc


def verify_local_versions(repo_root: Path, tag: str) -> str:
    """校验版本标签格式、四处版本号一致性与发布说明文件存在且非空。"""
    if not TAG_RE.match(tag):
        raise ReleaseGateError(f"版本标签格式非法：{tag}（必须严格匹配 vX.Y.Z）")
    expected_ver = tag[1:]

    notes_path = repo_root / "docs" / "releases" / f"{tag}.md"
    if not notes_path.is_file() or not notes_path.read_text(encoding="utf-8").strip():
        raise ReleaseGateError(f"缺少或为空的发布说明文件：{notes_path}")

    main_py = (repo_root / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    m = re.search(r'version="([^"]+)"', main_py)
    if not m:
        raise ReleaseGateError("未在 backend/app/main.py 中找到 FastAPI version 定义")
    backend_ver = m.group(1)

    pkg = json.loads((repo_root / "frontend" / "package.json").read_text(encoding="utf-8"))
    pkg_ver = pkg.get("version")

    lock = json.loads((repo_root / "frontend" / "package-lock.json").read_text(encoding="utf-8"))
    lock_ver = lock.get("version")
    lock_root_ver = (lock.get("packages") or {}).get("", {}).get("version")

    found = {
        "tag": expected_ver,
        "backend/app/main.py": backend_ver,
        "frontend/package.json": pkg_ver,
        "frontend/package-lock.json:version": lock_ver,
        "frontend/package-lock.json:packages[''].version": lock_root_ver,
    }
    if len(set(found.values())) != 1:
        raise ReleaseGateError(f"版本号不一致：{found}")
    return expected_ver


def verify_remote_target(
    *,
    repo: str,
    ref: str,
    tag: str,
    target_sha: str,
    token: str = "",
    api_base: str = "https://api.github.com",
    api_get: Callable[[str, str], tuple[int, Any]] = default_api_get,
    expected_repo: str = EXPECTED_REPO,
    required_checks: tuple[str, ...] = REQUIRED_CHECKS,
    expected_verified_sha: str | None = None,
) -> dict[str, Any]:
    """
    纯远端只读校验（不读取候选提交的任何本地文件）：
    用于在检出候选提交前证明目标 SHA 属于本仓库 main HEAD、无标签/Release 冲突且 CI 全绿。
    """
    # 1. 仓库、分支与标签格式核对
    if repo != expected_repo:
        raise ReleaseGateError(f"目标仓库不匹配：实际={repo}，预期={expected_repo}")
    if ref != "refs/heads/main":
        raise ReleaseGateError(f"仅允许在 main 分支发起发布：当前 ref={ref}")
    if not TAG_RE.match(tag):
        raise ReleaseGateError(f"版本标签格式非法：{tag}（必须严格匹配 vX.Y.Z）")

    # 2. 完整 40 位提交 SHA 及与 verify 阶段输出的一致性核对
    sha = (target_sha or "").strip().lower()
    if not SHA_RE.match(sha):
        raise ReleaseGateError(f"target_sha 必须是 40 位小写十六进制完整提交 SHA：{target_sha!r}")
    if expected_verified_sha is not None:
        exp_sha = expected_verified_sha.strip().lower()
        if not SHA_RE.match(exp_sha) or exp_sha != sha:
            raise ReleaseGateError(
                f"待发布提交 SHA 与已验证 SHA 不一致：expected={expected_verified_sha!r}, target={sha}"
            )

    base = f"{api_base.rstrip('/')}/repos/{repo}"

    # 3. 校验远端 main 分支是否已漂移（防止在旧提交上误发）
    st, branch_data = api_get(f"{base}/branches/main", token)
    if st != 200 or not isinstance(branch_data, dict):
        raise ReleaseGateError(f"无法核对远端 main 分支（HTTP {st}，请检查只读权限）")
    remote_main_sha = ((branch_data.get("commit") or {}).get("sha") or "").lower()
    if remote_main_sha != sha:
        raise ReleaseGateError(
            f"远端 main 分支已发生变化：remote_main={remote_main_sha} != target_sha={sha}"
        )

    # 4. 拒绝同名标签或同名 Release 冲突
    tag_st, _ = api_get(f"{base}/git/ref/tags/{tag}", token)
    if tag_st == 200:
        raise ReleaseGateError(f"远端已存在同名标签：{tag}")
    if tag_st not in (404,):
        raise ReleaseGateError(f"无法核对标签是否存在（HTTP {tag_st}）")

    rel_st, _ = api_get(f"{base}/releases/tags/{tag}", token)
    if rel_st == 200:
        raise ReleaseGateError(f"远端已存在同名 Release：{tag}")
    if rel_st not in (404,):
        raise ReleaseGateError(f"无法核对 Release 是否存在（HTTP {rel_st}）")

    # 5. 查询该精确 SHA 的 ci.yml 工作流运行记录（仅接受 main 分支且已完成的最新运行）
    runs_url = f"{base}/actions/workflows/{REQUIRED_WORKFLOW_FILE}/runs?head_sha={sha}&per_page=20"
    runs_st, runs_data = api_get(runs_url, token)
    if runs_st != 200 or not isinstance(runs_data, dict):
        raise ReleaseGateError(f"无法查询 CI 工作流状态（HTTP {runs_st}，需要 actions:read 权限）")

    workflow_runs = runs_data.get("workflow_runs") or []
    matching_runs = [
        r for r in workflow_runs
        if (r.get("head_sha") or "").lower() == sha and r.get("head_branch") == "main"
    ]
    if not matching_runs:
        raise ReleaseGateError(f"未找到提交 {sha} 在 main 分支上的 {REQUIRED_WORKFLOW_FILE} 运行记录")

    # 取最新一条同 SHA + main 的运行记录（防止旧绿掩盖重跑中或新失败）
    latest_run = sorted(matching_runs, key=lambda r: r.get("id", 0), reverse=True)[0]
    if latest_run.get("status") != "completed":
        raise ReleaseGateError(f"CI 仍在执行中（status={latest_run.get('status')}），禁止发布")
    if latest_run.get("conclusion") != "success":
        raise ReleaseGateError(f"CI 未全部成功（conclusion={latest_run.get('conclusion')}），禁止发布")

    # 6. 逐项核对全部必需 Job 状态（缺失/进行中/失败/取消/跳过均拒绝）
    run_id = latest_run.get("id")
    jobs_st, jobs_data = api_get(f"{base}/actions/runs/{run_id}/jobs?per_page=50", token)
    if jobs_st != 200 or not isinstance(jobs_data, dict):
        raise ReleaseGateError(f"无法查询 CI Job 详情（HTTP {jobs_st}）")

    job_map = {j.get("name"): j for j in (jobs_data.get("jobs") or [])}
    missing_or_bad: list[str] = []
    for name in required_checks:
        job = job_map.get(name)
        if not job:
            missing_or_bad.append(f"{name}: 缺失")
        elif job.get("status") != "completed":
            missing_or_bad.append(f"{name}: 未完成(status={job.get('status')})")
        elif job.get("conclusion") != "success":
            missing_or_bad.append(f"{name}: 未成功(conclusion={job.get('conclusion')})")

    if missing_or_bad:
        raise ReleaseGateError("必需检查未通过：" + "；".join(missing_or_bad))

    return {
        "ok": True,
        "repo": repo,
        "ref": ref,
        "tag": tag,
        "version": tag[1:],
        "verified_sha": sha,
        "ci_run_id": run_id,
        "checked_jobs": list(required_checks),
        "optional_workflows": ["rag-eval.yml"],
        "mode": "remote_only",
    }


def verify_release_gate(
    *,
    repo_root: Path,
    repo: str,
    ref: str,
    tag: str,
    target_sha: str,
    token: str = "",
    api_base: str = "https://api.github.com",
    api_get: Callable[[str, str], tuple[int, Any]] = default_api_get,
    expected_repo: str = EXPECTED_REPO,
    required_checks: tuple[str, ...] = REQUIRED_CHECKS,
    local_head_sha: str | None = None,
    expected_verified_sha: str | None = None,
) -> dict[str, Any]:
    """执行完整发布门禁只读校验（先远端核验，再核对候选文件版本与发布说明）；任何异常项均抛错。"""
    sha = (target_sha or "").strip().lower()
    remote_result = verify_remote_target(
        repo=repo,
        ref=ref,
        tag=tag,
        target_sha=sha,
        token=token,
        api_base=api_base,
        api_get=api_get,
        expected_repo=expected_repo,
        required_checks=required_checks,
        expected_verified_sha=expected_verified_sha,
    )
    if local_head_sha and local_head_sha.strip().lower() != sha:
        raise ReleaseGateError(f"检出代码 HEAD ({local_head_sha}) 与 target_sha ({sha}) 不一致")
    version = verify_local_versions(repo_root, tag)
    return {
        **remote_result,
        "version": version,
        "mode": "full",
    }


def execute_guarded_publish(
    *,
    verify_kwargs: dict[str, Any],
    publish_fn: Callable[[str, str], Any],
    pre_publish_verify_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    模拟两阶段受保护发布流程（verify -> 紧邻写入前复核 -> publish）：
    1. 先执行第一阶段只读核验，得到 verified_sha；
    2. 在调用 publish_fn 之前再次执行完整只读复核，并绑定 expected_verified_sha；
    3. 第二阶段任一检查失败时立即抛出 ReleaseGateError，保证 publish_fn 零调用。
    """
    phase1 = verify_release_gate(**verify_kwargs)
    verified_sha = phase1["verified_sha"]

    recheck_kwargs = dict(verify_kwargs)
    if pre_publish_verify_kwargs:
        recheck_kwargs.update(pre_publish_verify_kwargs)
    recheck_kwargs["expected_verified_sha"] = verified_sha

    phase2 = verify_release_gate(**recheck_kwargs)
    publish_result = publish_fn(phase2["tag"], phase2["verified_sha"])
    return {
        "phase1": phase1,
        "phase2": phase2,
        "publish_result": publish_result,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="v0.3.0 正式发布门禁只读校验")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--ref", default=os.environ.get("GITHUB_REF", ""))
    parser.add_argument("--tag", default=os.environ.get("RELEASE_TAG", ""))
    parser.add_argument("--target-sha", default=os.environ.get("TARGET_SHA", ""))
    parser.add_argument("--local-head-sha", default=os.environ.get("LOCAL_HEAD_SHA", ""))
    parser.add_argument("--expected-verified-sha", default=os.environ.get("EXPECTED_VERIFIED_SHA", ""))
    parser.add_argument(
        "--remote-only",
        action="store_true",
        help="仅执行远端只读核验（不读取候选提交任何本地文件），用于检出候选代码前的预检",
    )
    args = parser.parse_args()

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    expected_verified = args.expected_verified_sha or None
    try:
        if args.remote_only:
            result = verify_remote_target(
                repo=args.repo,
                ref=args.ref,
                tag=args.tag,
                target_sha=args.target_sha,
                token=token,
                expected_verified_sha=expected_verified,
            )
        else:
            result = verify_release_gate(
                repo_root=args.repo_root.resolve(),
                repo=args.repo,
                ref=args.ref,
                tag=args.tag,
                target_sha=args.target_sha,
                token=token,
                local_head_sha=args.local_head_sha or None,
                expected_verified_sha=expected_verified,
            )
    except ReleaseGateError as exc:
        print(f"[RELEASE_GATE_DENIED] {exc}", file=sys.stderr)
        return 1

    print("[RELEASE_GATE_OK]", json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
