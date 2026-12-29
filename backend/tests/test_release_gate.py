"""正式发布门禁脚本与工作流离线模拟测试（零网络、零真实标签/Release）。"""

import json
from pathlib import Path
import sys

import pytest
import yaml

# 将仓库根目录加入模块搜索路径，以便导入 scripts/verify_release_gate.py
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.verify_release_gate import (  # noqa: E402
    EXPECTED_REPO,
    REQUIRED_CHECKS,
    ReleaseGateError,
    execute_guarded_publish,
    verify_release_gate,
    verify_remote_target,
)

GOOD_SHA = "a" * 40
MOVED_SHA = "c" * 40


def _make_mock_repo(tmp_path: Path, *, ver: str = "0.3.0", lock_root_ver: str | None = None, notes: str | None = "# v0.3.0\n说明") -> Path:
    """在临时目录构建最小伪仓库，验证四处版本号与发布说明校验。"""
    (tmp_path / "backend" / "app").mkdir(parents=True, exist_ok=True)
    (tmp_path / "frontend").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "releases").mkdir(parents=True, exist_ok=True)
    (tmp_path / "backend" / "app" / "main.py").write_text(f'app = FastAPI(version="{ver}")\n', encoding="utf-8")
    (tmp_path / "frontend" / "package.json").write_text(json.dumps({"version": ver}), encoding="utf-8")
    (tmp_path / "frontend" / "package-lock.json").write_text(
        json.dumps({"version": ver, "packages": {"": {"version": lock_root_ver or ver}}}),
        encoding="utf-8",
    )
    if notes is not None:
        (tmp_path / "docs" / "releases" / f"v{ver}.md").write_text(notes, encoding="utf-8")
    return tmp_path


def _make_api(
    *,
    main_sha: str = GOOD_SHA,
    tag_status: int = 404,
    release_status: int = 404,
    runs_status: int = 200,
    runs: list[dict] | None = None,
    jobs_status: int = 200,
    jobs: list[dict] | None = None,
    branch_status: int = 200,
):
    """构造离线 mock GitHub REST API 回调函数。"""
    if runs is None:
        runs = [{"id": 101, "head_sha": GOOD_SHA, "head_branch": "main", "status": "completed", "conclusion": "success"}]
    if jobs is None:
        jobs = [{"name": name, "status": "completed", "conclusion": "success"} for name in REQUIRED_CHECKS]

    def api_get(url: str, _token: str):
        if "/branches/main" in url:
            return branch_status, {"commit": {"sha": main_sha}} if branch_status == 200 else {"message": "forbidden"}
        if "/git/ref/tags/" in url:
            return tag_status, {}
        if "/releases/tags/" in url:
            return release_status, {}
        if "/actions/workflows/" in url:
            return runs_status, {"workflow_runs": runs}
        if "/actions/runs/" in url and "/jobs" in url:
            return jobs_status, {"jobs": jobs}
        raise AssertionError(f"未预期的 API 请求: {url}")

    return api_get


def test_release_gate_allows_verified_sha(tmp_path):
    repo = _make_mock_repo(tmp_path)
    res = verify_release_gate(
        repo_root=repo,
        repo=EXPECTED_REPO,
        ref="refs/heads/main",
        tag="v0.3.0",
        target_sha=GOOD_SHA,
        local_head_sha=GOOD_SHA,
        api_get=_make_api(),
    )
    assert res["ok"] is True
    assert res["verified_sha"] == GOOD_SHA
    assert res["version"] == "0.3.0"


def test_remote_only_preflight_checks_before_candidate_checkout():
    """纯远端预检无需读取任何本地候选文件即可拦截非 main / 漂移提交。"""
    ok = verify_remote_target(
        repo=EXPECTED_REPO,
        ref="refs/heads/main",
        tag="v0.3.0",
        target_sha=GOOD_SHA,
        api_get=_make_api(),
    )
    assert ok["ok"] is True
    assert ok["mode"] == "remote_only"

    with pytest.raises(ReleaseGateError, match="main 分支已发生变化"):
        verify_remote_target(
            repo=EXPECTED_REPO,
            ref="refs/heads/main",
            tag="v0.3.0",
            target_sha=GOOD_SHA,
            api_get=_make_api(main_sha=MOVED_SHA),
        )


@pytest.mark.parametrize(
    "kwargs,match",
    [
        ({"repo": "other/repo"}, "目标仓库不匹配"),
        ({"ref": "refs/heads/feature"}, "仅允许在 main 分支"),
        ({"tag": "0.3.0"}, "版本标签格式非法"),
        ({"tag": "v0.3.0-rc1"}, "版本标签格式非法"),
        ({"target_sha": "short123"}, "40 位"),
        ({"local_head_sha": "b" * 40}, "HEAD"),
        ({"expected_verified_sha": "b" * 40}, "已验证 SHA 不一致"),
    ],
)
def test_release_gate_rejects_bad_inputs(tmp_path, kwargs, match):
    repo = _make_mock_repo(tmp_path)
    params = dict(
        repo_root=repo,
        repo=EXPECTED_REPO,
        ref="refs/heads/main",
        tag="v0.3.0",
        target_sha=GOOD_SHA,
        local_head_sha=GOOD_SHA,
        api_get=_make_api(),
    )
    params.update(kwargs)
    with pytest.raises(ReleaseGateError, match=match):
        verify_release_gate(**params)


def test_release_gate_rejects_version_mismatch_and_missing_notes(tmp_path):
    repo = _make_mock_repo(tmp_path, lock_root_ver="0.2.9")
    with pytest.raises(ReleaseGateError, match="版本号不一致"):
        verify_release_gate(
            repo_root=repo, repo=EXPECTED_REPO, ref="refs/heads/main",
            tag="v0.3.0", target_sha=GOOD_SHA, api_get=_make_api(),
        )

    repo2 = _make_mock_repo(tmp_path / "no-notes", notes=None)
    with pytest.raises(ReleaseGateError, match="缺少或为空"):
        verify_release_gate(
            repo_root=repo2, repo=EXPECTED_REPO, ref="refs/heads/main",
            tag="v0.3.0", target_sha=GOOD_SHA, api_get=_make_api(),
        )


@pytest.mark.parametrize(
    "api_kwargs,match",
    [
        ({"main_sha": MOVED_SHA}, "main 分支已发生变化"),
        ({"branch_status": 403}, "无法核对远端 main"),
        ({"tag_status": 200}, "已存在同名标签"),
        ({"tag_status": 403}, "无法核对标签"),
        ({"release_status": 200}, "已存在同名 Release"),
        ({"release_status": 403}, "无法核对 Release"),
        ({"runs_status": 403}, "无法查询 CI 工作流"),
        ({"jobs_status": 403}, "无法查询 CI Job"),
        ({"runs": []}, "未找到提交"),
        ({"runs": [{"id": 1, "head_sha": "d" * 40, "head_branch": "main", "status": "completed", "conclusion": "success"}]}, "未找到提交"),
        ({"runs": [{"id": 1, "head_sha": GOOD_SHA, "head_branch": "dev", "status": "completed", "conclusion": "success"}]}, "未找到提交"),
        ({"runs": [{"id": 1, "head_sha": GOOD_SHA, "head_branch": "main", "status": "in_progress", "conclusion": None}]}, "仍在执行中"),
        ({"runs": [{"id": 1, "head_sha": GOOD_SHA, "head_branch": "main", "status": "completed", "conclusion": "cancelled"}]}, "未全部成功"),
        ({"jobs": [{"name": name, "status": "completed", "conclusion": "success"} for name in REQUIRED_CHECKS[:-1]]}, "缺失"),
        ({"jobs": [{"name": name, "status": "completed", "conclusion": ("skipped" if i == 0 else "success")} for i, name in enumerate(REQUIRED_CHECKS)]}, "skipped"),
        ({"jobs": [{"name": name, "status": "completed", "conclusion": ("failure" if i == 2 else "success")} for i, name in enumerate(REQUIRED_CHECKS)]}, "failure"),
    ],
)
def test_release_gate_rejects_remote_and_ci_anomalies(tmp_path, api_kwargs, match):
    repo = _make_mock_repo(tmp_path)
    with pytest.raises(ReleaseGateError, match=match):
        verify_release_gate(
            repo_root=repo,
            repo=EXPECTED_REPO,
            ref="refs/heads/main",
            tag="v0.3.0",
            target_sha=GOOD_SHA,
            api_get=_make_api(**api_kwargs),
        )


def test_guarded_publish_normal_path_calls_stub_once_with_verified_sha(tmp_path):
    """正常路径：verify 与紧邻发布前复核均通过时，发布替身精确调用 1 次且 SHA 完全一致。"""
    repo = _make_mock_repo(tmp_path)
    calls: list[tuple[str, str]] = []

    def publish_stub(tag: str, sha: str):
        calls.append((tag, sha))
        return {"published": True, "tag": tag, "sha": sha}

    out = execute_guarded_publish(
        verify_kwargs=dict(
            repo_root=repo,
            repo=EXPECTED_REPO,
            ref="refs/heads/main",
            tag="v0.3.0",
            target_sha=GOOD_SHA,
            local_head_sha=GOOD_SHA,
            api_get=_make_api(),
        ),
        publish_fn=publish_stub,
    )
    assert len(calls) == 1
    assert calls[0] == ("v0.3.0", GOOD_SHA)
    assert out["publish_result"]["sha"] == GOOD_SHA


@pytest.mark.parametrize(
    "mutated_api_kwargs,match",
    [
        ({"main_sha": MOVED_SHA}, "main 分支已发生变化"),
        ({"tag_status": 200}, "已存在同名标签"),
        ({"release_status": 200}, "已存在同名 Release"),
        (
            {
                "runs": [
                    {"id": 101, "head_sha": GOOD_SHA, "head_branch": "main", "status": "completed", "conclusion": "success"},
                    {"id": 202, "head_sha": GOOD_SHA, "head_branch": "main", "status": "in_progress", "conclusion": None},
                ]
            },
            "仍在执行中",
        ),
        (
            {
                "runs": [
                    {"id": 101, "head_sha": GOOD_SHA, "head_branch": "main", "status": "completed", "conclusion": "success"},
                    {"id": 202, "head_sha": GOOD_SHA, "head_branch": "main", "status": "completed", "conclusion": "failure"},
                ]
            },
            "未全部成功",
        ),
        ({"branch_status": 403}, "无法核对远端 main"),
        ({"tag_status": 403}, "无法核对标签"),
        ({"release_status": 403}, "无法核对 Release"),
        ({"runs_status": 403}, "无法查询 CI 工作流"),
        ({"jobs_status": 403}, "无法查询 CI Job"),
    ],
)
def test_guarded_publish_aborts_when_state_changes_after_verify(tmp_path, mutated_api_kwargs, match):
    """TOCTOU 模拟：第一次 verify 通过后远端状态变化，发布前复核必须拦截且发布替身调用数为 0。"""
    repo = _make_mock_repo(tmp_path)
    calls: list[tuple[str, str]] = []

    def publish_stub(tag: str, sha: str):
        calls.append((tag, sha))

    with pytest.raises(ReleaseGateError, match=match):
        execute_guarded_publish(
            verify_kwargs=dict(
                repo_root=repo,
                repo=EXPECTED_REPO,
                ref="refs/heads/main",
                tag="v0.3.0",
                target_sha=GOOD_SHA,
                local_head_sha=GOOD_SHA,
                api_get=_make_api(),
            ),
            pre_publish_verify_kwargs={"api_get": _make_api(**mutated_api_kwargs)},
            publish_fn=publish_stub,
        )
    assert len(calls) == 0


def test_workflows_trust_boundary_and_pages_same_dist_guard():
    """静态契约测试：核验 release.yml 信任边界与 pages.yml 同份产物 E2E 门禁。"""
    release_yml = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))
    verify_job = release_yml["jobs"]["verify"]
    publish_job = release_yml["jobs"]["publish"]

    # verify 为纯只读权限
    assert verify_job["permissions"]["contents"] == "read"
    assert verify_job["permissions"]["actions"] == "read"
    assert verify_job["permissions"]["checks"] == "read"

    # verify 第一步先检出 trusted 工作流提交，且在检出 candidate 前先执行 --remote-only
    v_steps = verify_job["steps"]
    assert v_steps[0]["with"]["ref"] == "${{ github.sha }}"
    assert v_steps[0]["with"]["path"] == "trusted"
    pre_idx = next(i for i, s in enumerate(v_steps) if "--remote-only" in (s.get("run") or ""))
    cand_idx = next(i for i, s in enumerate(v_steps) if s.get("with", {}).get("path") == "candidate")
    assert pre_idx < cand_idx
    for s in v_steps:
        run = s.get("run") or ""
        assert "candidate/scripts/verify_release_gate.py" not in run

    # publish 写权限仅限创建 Release，且执行 trusted 脚本紧邻 gh release create 复核
    assert publish_job["permissions"]["contents"] == "write"
    assert publish_job["permissions"]["actions"] == "read"
    assert publish_job["permissions"]["checks"] == "read"
    p_steps = publish_job["steps"]
    assert p_steps[0]["with"]["ref"] == "${{ github.sha }}"
    assert p_steps[0]["with"]["path"] == "trusted"
    pub_run = p_steps[-1]["run"]
    assert "trusted/scripts/verify_release_gate.py" in pub_run
    assert "--expected-verified-sha" in pub_run
    assert "candidate/scripts/verify_release_gate.py" not in pub_run
    assert pub_run.index("verify_release_gate.py") < pub_run.index("gh release create")
    # 两次 checkout 均在子目录中，发布命令不能依赖工作区根目录存在 .git。
    assert p_steps[-1]["env"]["GITHUB_REPOSITORY"] == "${{ github.repository }}"
    publish_cmd = pub_run.split("gh release create", 1)[1].replace("\\\n", " ").splitlines()[0]
    assert '--repo "$GITHUB_REPOSITORY"' in publish_cmd
    assert '--target "$EXPECTED_VERIFIED_SHA"' in publish_cmd
    assert '--notes-file "candidate/docs/releases/${RELEASE_TAG}.md"' in publish_cmd

    # pages.yml 仍保留同一份 dist 通过 E2E 后才部署的约束
    pages_yml = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8"))
    build_steps = pages_yml["jobs"]["build"]["steps"]
    e2e_idx = next(i for i, s in enumerate(build_steps) if "test:e2e:demo" in (s.get("run") or ""))
    upload_idx = next(i for i, s in enumerate(build_steps) if "upload-pages-artifact" in (s.get("uses") or ""))
    assert build_steps[e2e_idx]["env"]["E2E_SKIP_BUILD"] == "1"
    assert e2e_idx < upload_idx
    assert pages_yml["jobs"]["deploy"]["needs"] == "build"
