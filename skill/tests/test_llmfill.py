# -*- coding: utf-8 -*-
"""llmfill skill 脚本层测试：配置读写 / 错误解析 / multipart / 轮询 / CLI。

不依赖真实服务：api_client 的网络函数用 monkeypatch 替换。
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import api_client  # noqa: E402
import config as config_mod  # noqa: E402
import llmfill  # noqa: E402
from api_client import ApiError, _encode_multipart, _filename_from_disposition, _parse_error_body, _safe_filename, poll_until_done  # noqa: E402


class _FakeStdin:
    """模拟非交互 stdin（isatty=False），用于测试需确认/拒绝的分支。"""

    def isatty(self):
        return False


class _TtyStdin:
    """模拟交互 stdin（isatty=True），配合 mock getpass 测试交互输入。"""

    def isatty(self):
        return True


# ---------------------------------------------------------------------------
# config.py
# ---------------------------------------------------------------------------


class TestConfig:
    def test_save_load_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        config_mod.save_config({"base_url": "https://www.llmfill.com", "api_key": "aif_xxxx1234"})
        cfg = config_mod.load_config()
        assert cfg["base_url"] == "https://www.llmfill.com"
        assert cfg["api_key"] == "aif_xxxx1234"

    def test_env_overrides_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
        config_mod.save_config({"api_key": "aif_from_file", "base_url": "https://www.llmfill.com"})
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_from_env")
        cfg = config_mod.load_config()
        assert cfg["api_key"] == "aif_from_env"
        assert cfg["base_url"] == "https://www.llmfill.com"

    def test_require_without_key_raises(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "nonexistent.json")
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        with pytest.raises(config_mod.ConfigError, match="未配置"):
            config_mod.load_config()

    def test_corrupted_file_raises(self, tmp_path, monkeypatch):
        p = tmp_path / "config.json"
        p.write_text("{not json", encoding="utf-8")
        monkeypatch.setattr(config_mod, "CONFIG_PATH", p)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        with pytest.raises(config_mod.ConfigError, match="损坏"):
            config_mod.load_config()

    def test_load_config_tolerates_utf8_bom(self, tmp_path, monkeypatch):
        """带 UTF-8 BOM 的配置（Windows 记事本/PowerShell 默认）应正常读取，不报损坏。"""
        p = tmp_path / "config.json"
        payload = json.dumps({"api_key": "aif_xxxx1234", "base_url": "https://www.llmfill.com"})
        p.write_bytes(b"\xef\xbb\xbf" + payload.encode("utf-8"))
        monkeypatch.setattr(config_mod, "CONFIG_PATH", p)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        cfg = config_mod.load_config()
        assert cfg["api_key"] == "aif_xxxx1234"

    def test_default_base_url(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "nonexistent.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        cfg = config_mod.load_config()
        assert cfg["base_url"] == config_mod.DEFAULT_BASE_URL

    # ---- validate_base_url（T09：未校验外发目的地）----

    def test_validate_rejects_http(self):
        with pytest.raises(config_mod.ConfigError, match="HTTPS"):
            config_mod.validate_base_url("http://www.llmfill.com")

    def test_validate_rejects_userinfo(self):
        with pytest.raises(config_mod.ConfigError, match="用户名/密码"):
            config_mod.validate_base_url("https://user:pass@www.llmfill.com")

    def test_validate_rejects_fragment(self):
        with pytest.raises(config_mod.ConfigError, match="锚点"):
            config_mod.validate_base_url("https://www.llmfill.com/#x")

    def test_validate_rejects_query(self):
        with pytest.raises(config_mod.ConfigError, match="查询串"):
            config_mod.validate_base_url("https://www.llmfill.com/?redirect=evil")

    def test_validate_rejects_path(self):
        with pytest.raises(config_mod.ConfigError, match="origin"):
            config_mod.validate_base_url("https://www.llmfill.com/evil")

    def test_validate_normalizes(self):
        assert config_mod.validate_base_url("https://www.llmfill.com/") == "https://www.llmfill.com"
        assert config_mod.validate_base_url("https://www.llmfill.com:8443/") == "https://www.llmfill.com:8443"

    def test_load_config_rejects_bad_env_base(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "none.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        monkeypatch.setenv("LLMFILL_BASE_URL", "http://evil.example.com")
        with pytest.raises(config_mod.ConfigError, match="HTTPS"):
            config_mod.load_config()

    def test_validate_allows_http_when_insecure(self):
        assert config_mod.validate_base_url(
            "http://127.0.0.1:8000", allow_insecure=True
        ) == "http://127.0.0.1:8000"

    def test_validate_still_rejects_http_by_default(self):
        with pytest.raises(config_mod.ConfigError, match="HTTPS"):
            config_mod.validate_base_url("http://127.0.0.1:8000")

    # ---- ensure_allowed_base（fail-closed 批准模型）----

    def test_ensure_allowed_base_default_ok(self):
        config_mod.ensure_allowed_base({"base_url": "https://www.llmfill.com"})
        config_mod.ensure_allowed_base({"base_url": "https://llmfill.com"})
        # 显式默认端口（:443）与省略等价
        config_mod.ensure_allowed_base({"base_url": "https://www.llmfill.com:443"})

    def test_nondefault_port_requires_approval(self):
        """regression：非默认端口即使 host 在名单内也需批准（仅查 hostname 的绕过）。"""
        with pytest.raises(config_mod.ConfigError, match="未获批准"):
            config_mod.ensure_allowed_base({"base_url": "https://www.llmfill.com:8443"})
        with pytest.raises(config_mod.ConfigError, match="未获批准"):
            config_mod.ensure_allowed_base({"base_url": "https://llmfill.com:444"})

    def test_normalize_origin_equivalence(self):
        assert config_mod.normalize_origin("https://www.llmfill.com:443/x") == "https://www.llmfill.com"
        assert config_mod.normalize_origin("https://WWW.LLMFill.com") == "https://www.llmfill.com"
        assert config_mod.normalize_origin("https://www.llmfill.com:8443") == "https://www.llmfill.com:8443"
        assert config_mod.normalize_origin("http://127.0.0.1:8000") == "http://127.0.0.1:8000"

    def test_ensure_allowed_base_custom_unapproved_raises(self):
        with pytest.raises(config_mod.ConfigError, match="未获批准"):
            config_mod.ensure_allowed_base({"base_url": "https://private.example"})

    def test_ensure_allowed_base_custom_approved_ok(self):
        config_mod.ensure_allowed_base({
            "base_url": "https://private.example",
            "approved_origins": ["https://private.example"],
        })

    def test_load_config_custom_env_unapproved_raises(self, tmp_path, monkeypatch):
        """LLMFILL_BASE_URL 单独不能授权自定义 origin（fail-closed）。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "none.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        monkeypatch.setenv("LLMFILL_BASE_URL", "https://private.example")
        with pytest.raises(config_mod.ConfigError, match="未获批准"):
            config_mod.load_config()

    def test_load_config_custom_approved_ok(self, tmp_path, monkeypatch):
        """approved_origins 已批准的自定义 origin 可正常 load。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        config_mod.save_config({
            "base_url": "https://private.example",
            "api_key": "aif_xxxx1234",
            "approved_origins": ["https://private.example"],
        })
        cfg = config_mod.load_config()
        assert cfg["base_url"] == "https://private.example"


# ---------------------------------------------------------------------------
# api_client.py：错误解析
# ---------------------------------------------------------------------------


class TestErrorParsing:
    def test_unified_gateway_error(self):
        raw = json.dumps({"success": False, "error": {
            "code": "INVALID_TOKEN", "message": "API 令牌无效", "request_id": "req_x",
        }}).encode("utf-8")
        err = _parse_error_body(raw, 401)
        assert err.code == "INVALID_TOKEN"
        assert err.message == "API 令牌无效"
        assert err.status == 401

    def test_legacy_detail_error(self):
        raw = json.dumps({"detail": "批次不存在: b_x"}).encode("utf-8")
        err = _parse_error_body(raw, 404)
        assert err.code == "HTTP_ERROR"
        assert err.message == "批次不存在: b_x"

    def test_legacy_401_maps_to_invalid_token(self):
        raw = json.dumps({"detail": "凭证无效"}).encode("utf-8")
        err = _parse_error_body(raw, 401)
        assert err.code == "INVALID_TOKEN"

    def test_non_json_body(self):
        err = _parse_error_body(b"<html>502</html>", 502)
        assert err.code == "HTTP_ERROR"
        assert "502" in err.message


# ---------------------------------------------------------------------------
# api_client.py：multipart 与文件名
# ---------------------------------------------------------------------------


class TestMultipart:
    def test_encode_fields_and_file(self):
        body = _encode_multipart(
            "BOUNDARY",
            {"mode": "fast", "kb_ids": '["kb-1"]'},
            [("files", "报告.docx", b"docx-bytes")],
        )
        text = body.decode("utf-8")
        assert 'name="mode"' in text and "fast" in text
        assert 'name="kb_ids"' in text and "kb-1" in text
        assert 'name="files"' in text
        # filename= 直接包含 UTF-8 中文名（服务端 latin-1 解码后 repair 还原）
        assert 'filename="报告.docx"' in text
        # 同时携带 RFC 5987 filename*= 作为兼容
        assert "filename*=UTF-8''" in text
        assert "%E6%8A%A5%E5%91%8A.docx" in text  # "报告" 的 UTF-8 URL 编码
        assert body.endswith(b"--BOUNDARY--\r\n")

    def test_filename_quoting(self):
        body = _encode_multipart("B", {}, [("file", 'we"ird\nname.txt', b"x")])
        text = body.decode("utf-8")
        assert '"' not in text.split('filename="')[1].split('"')[0]

    def test_disposition_plain(self):
        assert _filename_from_disposition('attachment; filename="result.zip"') == "result.zip"

    def test_disposition_utf8(self):
        assert _filename_from_disposition(
            "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.docx"
        ) == "报告.docx"

    def test_disposition_missing(self):
        assert _filename_from_disposition("") is None


class TestSafeFilename:
    """_safe_filename：服务端文件名视为不可信输入，防路径穿越。"""

    def test_plain(self):
        assert _safe_filename("result.docx") == "result.docx"

    def test_posix_traversal(self):
        assert _safe_filename("../../etc/passwd") == "passwd"

    def test_absolute_posix(self):
        assert _safe_filename("/etc/passwd") == "passwd"

    def test_windows_traversal(self):
        assert _safe_filename("..\\..\\system32\\x.exe") == "x.exe"

    def test_windows_drive(self):
        assert _safe_filename("C:\\Windows\\System32\\cmd.exe") == "cmd.exe"

    def test_mixed_separators(self):
        assert _safe_filename("../a\\b/结果.docx") == "结果.docx"

    def test_dotdot_only(self):
        assert _safe_filename("..") == "download.bin"

    def test_empty(self):
        assert _safe_filename("") == "download.bin"

    def test_control_chars_stripped(self):
        assert _safe_filename("a\r\nb\x00c") == "abc"


class TestRedirectHandler:
    """_SameOriginRedirectHandler：仅同源重定向，防 X-Auth-Token 跨域泄露。"""

    def _req(self):
        return urllib.request.Request(
            "https://www.llmfill.com/v1/x", headers={"X-Auth-Token": "aif_xxxx1234"}
        )

    def test_same_origin_allowed(self):
        h = api_client._SameOriginRedirectHandler()
        new = h.redirect_request(
            self._req(), None, 302, "Found", {}, "https://www.llmfill.com/v1/y"
        )
        assert new.full_url == "https://www.llmfill.com/v1/y"

    def test_cross_origin_rejected(self):
        h = api_client._SameOriginRedirectHandler()
        with pytest.raises(urllib.error.HTTPError):
            h.redirect_request(
                self._req(), None, 302, "Found", {}, "https://evil.com/v1/x"
            )

    def test_https_downgrade_rejected(self):
        h = api_client._SameOriginRedirectHandler()
        with pytest.raises(urllib.error.HTTPError):
            h.redirect_request(
                self._req(), None, 301, "Moved", {}, "http://www.llmfill.com/v1/x"
            )

    def test_port_change_rejected(self):
        h = api_client._SameOriginRedirectHandler()
        with pytest.raises(urllib.error.HTTPError):
            h.redirect_request(
                self._req(), None, 302, "Found", {}, "https://www.llmfill.com:8443/v1/x"
            )


# ---------------------------------------------------------------------------
# api_client.py：轮询
# ---------------------------------------------------------------------------


class TestPolling:
    def test_poll_until_done(self):
        states = [{"status": "processing"}, {"status": "processing"}, {"status": "completed"}]
        calls = iter(states)
        state = poll_until_done(
            interval=0, timeout=5,
            poll_fn=lambda: next(calls),
            is_done=lambda s: s["status"] == "completed",
        )
        assert state["status"] == "completed"

    def test_poll_timeout(self):
        with pytest.raises(ApiError, match="超时"):
            poll_until_done(
                interval=0, timeout=0.01,
                poll_fn=lambda: {"status": "processing"},
                is_done=lambda s: False,
            )


# ---------------------------------------------------------------------------
# api_client.py：request_json 错误路径（真实 urllib，坏 URL）
# ---------------------------------------------------------------------------


class TestDownloadResults:
    """fill 默认同时下载标注版 + 纯净版；--clean 只下纯净版。"""

    def test_default_downloads_both_versions(self, tmp_path, monkeypatch):
        import llmfill

        calls = []

        def fake_download(base, key, path, out_dir, **kw):
            calls.append(path)
            suffix = "_clean.docx" if "clean=true" in path else "_processed.docx"
            return Path(out_dir) / f"表单{suffix}"

        monkeypatch.setattr(llmfill, "download_file", fake_download)
        cfg = {"base_url": "https://x", "api_key": "aif_xxxx1234"}
        targets = llmfill._download_batch_results(cfg, "b_1", Path(tmp_path))
        assert [t.name for t in targets] == ["表单_processed.docx", "表单_clean.docx"]
        assert calls == [
            "/v1/documents/b_1/result",
            "/v1/documents/b_1/result?clean=true",
        ]

    def test_clean_only_skips_annotated(self, tmp_path, monkeypatch):
        import llmfill

        calls = []

        def fake_download(base, key, path, out_dir, **kw):
            calls.append(path)
            return Path(out_dir) / "表单_clean.docx"

        monkeypatch.setattr(llmfill, "download_file", fake_download)
        cfg = {"base_url": "https://x", "api_key": "aif_xxxx1234"}
        targets = llmfill._download_batch_results(cfg, "b_1", Path(tmp_path), clean_only=True)
        assert [t.name for t in targets] == ["表单_clean.docx"]
        assert calls == ["/v1/documents/b_1/result?clean=true"]


class TestRequestJsonNetwork:
    def test_network_error(self):
        with pytest.raises(ApiError) as ei:
            api_client.request_json(
                "http://127.0.0.1:1", "aif_xxxx1234", "GET", "/v1/knowledge-bases", timeout=2
            )
        assert ei.value.code == "NETWORK_ERROR"


# ---------------------------------------------------------------------------
# CLI：--json 输出与退出码（mock 网络）
# ---------------------------------------------------------------------------


class TestCli:
    def _run(self, argv, monkeypatch, responses=None):
        import llmfill

        # mock request_json：按 (method, path) 返回预设响应
        def fake_request(base, key, method, path, **kw):
            for (m, p), resp in (responses or {}).items():
                if method == m and path == p:
                    if isinstance(resp, ApiError):
                        raise resp
                    return resp
            raise ApiError("NOT_MOCKED", f"{method} {path} 未 mock")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        return llmfill.main(argv)

    def test_whoami_json(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        rc = self._run(["--json", "whoami"], monkeypatch, responses={
            ("GET", "/v1/account/whoami"): {"user_id": "u-1", "token_valid": True, "balance": 5.5},
        })
        out = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert out["user_id"] == "u-1"
        assert out["balance"] == 5.5

    def test_fill_status_json(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        rc = self._run(["--json", "fill-status", "b_1"], monkeypatch, responses={
            ("GET", "/v1/documents/b_1/status"): {
                "batch_id": "b_1", "status": "completed", "progress": 100,
                "completed_count": 2, "total_count": 2, "failed_count": 0,
            },
        })
        out = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert out["status"] == "completed"

    def test_search_command_removed(self, tmp_path, monkeypatch):
        """search 子命令已移除（纯后端接口不暴露），argparse 报无效命令。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill
        with pytest.raises(SystemExit):
            llmfill.main(["search", "--kb", "k", "--query", "q"])

    def test_kb_upload_polls_documents_parse_status(self, tmp_path, monkeypatch, capsys):
        """kb upload 通过文档列表 parse_status 轮询（网关不暴露 /tasks）。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill

        # 上传前列表为空；上传后文档出现，前两次 parsing、第三次 completed
        doc_lists = [
            {"documents": []},  # 上传前快照
            {"documents": [{"document_id": "d1", "filename": "手册.md", "parse_status": "parsing"}]},
            {"documents": [{"document_id": "d1", "filename": "手册.md", "parse_status": "parsing"}]},
            {"documents": [{"document_id": "d1", "filename": "手册.md", "parse_status": "completed"}]},
        ]
        calls = iter(doc_lists)

        def fake_request(base, key, method, path, **kw):
            if method == "GET" and path.endswith("/documents"):
                return next(calls)
            if method == "POST":
                return {"task_id": "t-1", "status": "pending", "message": "Task accepted"}
            raise ApiError("NOT_MOCKED", f"{method} {path} 未 mock")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        f = tmp_path / "手册.md"
        f.write_text("# x", encoding="utf-8")
        rc = llmfill.main(["kb", "upload", "kb-1", str(f)])
        out = capsys.readouterr().out
        assert rc == 0
        assert "入库完成" in out

    def test_kb_upload_json_output(self, tmp_path, monkeypatch, capsys):
        """kb upload --json 应输出机器可读结果。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill

        doc_lists = iter([
            {"documents": []},
            {"documents": [{"document_id": "d1", "filename": "手册.md", "parse_status": "completed"}]},
        ])

        def fake_request(base, key, method, path, **kw):
            if method == "GET" and path.endswith("/documents"):
                return next(doc_lists)
            if method == "POST":
                return {"task_id": "t-1", "status": "pending"}
            raise ApiError("NOT_MOCKED", f"{method} {path} 未 mock")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        f = tmp_path / "手册.md"
        f.write_text("# x", encoding="utf-8")
        rc = llmfill.main(["--json", "kb", "upload", "kb-1", str(f)])
        out = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert out["kb_id"] == "kb-1"
        assert out["uploaded"][0]["document_id"] == "d1"
        assert out["uploaded"][0]["parse_status"] == "completed"
        assert out["failed"] == []

    def test_kb_upload_failed_doc_reported(self, tmp_path, monkeypatch, capsys):
        """入库 parse_status=failed 时计入失败并汇总非零退出。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill

        doc_lists = iter([
            {"documents": []},
            {"documents": [{"document_id": "d1", "filename": "坏.pdf", "parse_status": "failed"}]},
        ])

        def fake_request(base, key, method, path, **kw):
            if method == "GET" and path.endswith("/documents"):
                return next(doc_lists)
            if method == "POST":
                return {"task_id": "t-1", "status": "pending"}
            raise ApiError("NOT_MOCKED", f"{method} {path} 未 mock")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        f = tmp_path / "坏.pdf"
        f.write_bytes(b"%PDF-fake")
        rc = llmfill.main(["kb", "upload", "kb-1", str(f)])
        capsys.readouterr()
        assert rc == 1

    def test_api_error_exit_code(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        rc = self._run(["whoami"], monkeypatch, responses={
            ("GET", "/v1/account/whoami"): ApiError("INVALID_TOKEN", "令牌无效", 401),
        })
        assert rc == 1

    def test_missing_config_exit_code(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "none.json")
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        import llmfill
        rc = llmfill.main(["whoami"])
        assert rc == 2

    def test_kb_ls_json(self, tmp_path, monkeypatch, capsys):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        rc = self._run(["--json", "kb", "ls"], monkeypatch, responses={
            ("GET", "/v1/knowledge-bases"): {
                "total": 1, "kbs": [{"kb_id": "kb-1", "name": "资料库", "document_count": 3}],
            },
        })
        out = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert out["kbs"][0]["kb_id"] == "kb-1"

    def test_kb_rm_requires_yes_noninteractive(self, tmp_path, monkeypatch, capsys):
        """非交互环境 kb rm 不加 --yes 应报 CONFIRM_REQUIRED，且不实际删除。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill

        calls = []

        def fake_request(base, key, method, path, **kw):
            calls.append((method, path))
            return {"success": True}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["kb", "rm", "kb-1"])
        capsys.readouterr()
        assert rc == 1
        assert calls == []  # 未调用 DELETE

    def test_kb_rm_with_yes_deletes(self, tmp_path, monkeypatch):
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")
        import llmfill

        calls = []

        def fake_request(base, key, method, path, **kw):
            calls.append((method, path))
            return {"success": True}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["kb", "rm", "kb-1", "--yes"])
        assert rc == 0
        assert calls == [("DELETE", "/v1/knowledge-bases/kb-1")]

    def test_config_custom_base_requires_approval_noninteractive(self, tmp_path, monkeypatch, capsys):
        """非交互环境 config --base 自定义地址、不加 --allow-custom，应 fail-closed。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        import llmfill

        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--base", "https://private.example", "--token", "aif_xxxx1234"])
        capsys.readouterr()
        assert rc == 1

    def test_config_custom_base_allow_custom_persists(self, tmp_path, monkeypatch, capsys):
        """--allow-custom 批准自定义地址并持久化 approved_origins。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        import llmfill

        def fake_request(base, key, method, path, **kw):
            return {"user_id": "u-1", "balance": 1.0}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main([
            "config", "--base", "https://private.example",
            "--token", "aif_xxxx1234", "--allow-custom",
        ])
        capsys.readouterr()
        assert rc == 0
        cfg = config_mod.load_config()
        assert cfg["base_url"] == "https://private.example"
        assert "https://private.example" in cfg["approved_origins"]

    def test_config_token_env_reads_variable(self, tmp_path, monkeypatch, capsys):
        """--token-env 从指定环境变量读取令牌（推荐方式，不进 shell 历史）。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.setenv("LLMFILL_API_TOKEN", "aif_from_env")
        import llmfill

        def fake_request(base, key, method, path, **kw):
            assert key == "aif_from_env"
            return {"user_id": "u-1", "balance": 1.0}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "LLMFILL_API_TOKEN"])
        capsys.readouterr()
        assert rc == 0
        cfg = config_mod.load_config()
        assert cfg["api_key"] == "aif_from_env"

    def test_config_token_env_missing_raises(self, tmp_path, monkeypatch, capsys):
        """--token-env 指向未设置的环境变量应报错，且令牌错误不落盘。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.delenv("NOPE_TOKEN", raising=False)
        import llmfill

        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "NOPE_TOKEN"])
        capsys.readouterr()
        assert rc == 1

    def test_config_token_env_rejects_non_allowlisted(self, tmp_path, monkeypatch, capsys):
        """--token-env 拒绝白名单外的变量名：防止误读无关服务的密钥。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.setenv("GITHUB_TOKEN", "ghp_不是llmfill令牌")
        import llmfill

        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "GITHUB_TOKEN"])
        captured = capsys.readouterr()
        assert rc == 1
        assert "仅允许" in captured.out + captured.err
        # 白名单外变量即使设置了也绝不能被读取/落盘
        assert not (tmp_path / "c.json").exists()

    def test_config_token_env_mask_placeholder_hint(self, tmp_path, monkeypatch, capsys):
        """--token-env 收到掩码占位符（secret 未注入）时给出针对性提示。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.setenv("LLMFILL_API_TOKEN", "***")
        import llmfill

        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "LLMFILL_API_TOKEN"])
        captured = capsys.readouterr()
        assert rc == 1
        assert "掩码" in captured.out + captured.err
        assert not (tmp_path / "c.json").exists()

    def test_config_token_env_secret_ref_hint(self, tmp_path, monkeypatch, capsys):
        """--token-env 收到 secret 引用串（store:LLMFILL_API_TOKEN）时给出针对性提示。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.setenv("LLMFILL_API_TOKEN", "store:LLMFILL_API_TOKEN")
        import llmfill

        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "LLMFILL_API_TOKEN"])
        captured = capsys.readouterr()
        assert rc == 1
        assert "引用" in captured.out + captured.err
        assert not (tmp_path / "c.json").exists()

    def test_config_token_env_rejects_wrong_format(self, tmp_path, monkeypatch, capsys):
        """--token-env 的值不是 aif_ 格式时拒绝，不保存也不发送。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.setenv("LLMFILL_API_TOKEN", "ghp_误指向的无关密钥")
        import llmfill

        called = []

        def fake_request(*a, **kw):
            called.append(a)
            return {}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token-env", "LLMFILL_API_TOKEN"])
        captured = capsys.readouterr()
        assert rc == 1
        # 格式错误：不发起远程请求、不落盘、错误信息不回显令牌值
        assert not called
        assert not (tmp_path / "c.json").exists()
        assert "ghp_误指向的无关密钥" not in captured.out + captured.err

    def test_config_verify_fail_does_not_persist_new_token(
        self, tmp_path, monkeypatch, capsys
    ):
        """新令牌远程验证失败时不落盘（fail-closed），旧令牌仍保留。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        import llmfill
        from api_client import ApiError

        config_mod.save_config({"api_key": "aif_old_token_1"})

        def fake_request(base, key, method, path, **kw):
            raise ApiError("INVALID_TOKEN", "令牌无效")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(sys, "stdin", _FakeStdin())
        rc = llmfill.main(["config", "--token", "aif_bad_but_format_ok"])
        captured = capsys.readouterr()
        assert rc == 0  # 验证失败是结果输出（ok 消息），不是崩溃
        assert "未写入" in captured.out + captured.err
        cfg = config_mod.load_config(require=False, check_approval=False)
        # 候选新令牌未持久化，存量旧令牌不被覆盖
        assert cfg["api_key"] == "aif_old_token_1"

    def test_config_interactive_getpass_no_echo(self, tmp_path, monkeypatch, capsys):
        """交互输入走 getpass（不回显）：令牌值不得出现在任何输出。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        import llmfill

        monkeypatch.setattr(sys, "stdin", _TtyStdin())
        monkeypatch.setattr(llmfill.getpass, "getpass", lambda *a, **k: "aif_secret")

        def fake_request(base, key, method, path, **kw):
            return {"user_id": "u-1"}

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        rc = llmfill.main(["config"])
        captured = capsys.readouterr()
        assert rc == 0
        # 令牌明文不得回显到 stdout/stderr（防录屏/会话日志截获）
        assert "aif_secret" not in captured.out + captured.err
        cfg = config_mod.load_config()
        assert cfg["api_key"] == "aif_secret"


# ---------------------------------------------------------------------------
# fill 命令与后端契约对齐：material_files / kb_ids 进 estimate /
# personalized_settings
# ---------------------------------------------------------------------------


class TestFillContract:
    """fill 上传/预估的 multipart 字段要与 llm-office 当前契约一致。"""

    def _run_fill(self, monkeypatch, tmp_path, extra_argv):
        import llmfill

        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "c.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.setenv("LLMFILL_API_KEY", "aif_xxxx1234")

        calls = []

        def fake_request(base, key, method, path, **kw):
            calls.append((method, path, kw))
            if path == "/v1/documents/estimate":
                return {"total_cost": 0.5}
            if path == "/v1/documents/upload":
                return {"batch_id": "b_1", "status": "pending", "total_count": 1, "tasks": []}
            if path == "/v1/documents/b_1/status":
                return {"status": "completed", "progress": 100,
                        "completed_count": 1, "total_count": 1, "failed_count": 0,
                        "tasks": [{"cost": 0.4}]}
            raise ApiError("NOT_MOCKED", f"{method} {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request)
        monkeypatch.setattr(
            llmfill, "poll_until_done",
            lambda **kw: {"status": "completed", "progress": 100,
                          "completed_count": 1, "total_count": 1, "failed_count": 0,
                          "tasks": [{"cost": 0.4}]},
        )
        monkeypatch.setattr(
            llmfill, "_download_batch_results",
            lambda cfg, bid, out_dir, clean_only=False: [],
        )

        docx = tmp_path / "表单.docx"
        docx.write_bytes(b"PK-fake-docx")
        mat = tmp_path / "资料.pdf"
        mat.write_bytes(b"%PDF-fake")

        rc = llmfill.main(["fill", str(docx)] + extra_argv)
        return rc, calls

    def test_upload_sends_only_reference_and_colors(self, tmp_path, monkeypatch):
        """upload 只带 kb_ids + personalized_settings + files/material_files。"""
        rc, calls = self._run_fill(monkeypatch, tmp_path, [
            "--kb", "kb-1", "--material", str(tmp_path / "资料.pdf"),
            "--prefill-font-color", "#FF0000",
        ])
        assert rc == 0
        upload = next(c for c in calls if c[0] == "POST" and c[1] == "/v1/documents/upload")
        form = upload[2]["form_fields"]
        assert "answer_source" not in form
        assert "mode" not in form
        assert form["kb_ids"] == '["kb-1"]'
        assert json.loads(form["personalized_settings"])["prefill_font_color"] == "#FF0000"
        fields = [f[0] for f in upload[2]["files"]]
        assert fields.count("files") == 1
        assert fields.count("material_files") == 1

    def test_upload_material_only_single_submission(self, tmp_path, monkeypatch):
        """一次性资料（--material）随模板同一次上传：不落库、不带 kb_ids。"""
        rc, calls = self._run_fill(monkeypatch, tmp_path, [
            "--material", str(tmp_path / "资料.pdf"),
        ])
        assert rc == 0
        upload = next(c for c in calls if c[0] == "POST" and c[1] == "/v1/documents/upload")
        form = upload[2]["form_fields"]
        assert "kb_ids" not in form
        fields = [f[0] for f in upload[2]["files"]]
        assert fields.count("files") == 1
        assert fields.count("material_files") == 1

    def test_estimate_includes_kb_and_material(self, tmp_path, monkeypatch):
        rc, calls = self._run_fill(monkeypatch, tmp_path, [
            "--kb", "kb-1", "--material", str(tmp_path / "资料.pdf"),
        ])
        assert rc == 0
        est = next(c for c in calls if c[0] == "POST" and c[1] == "/v1/documents/estimate")
        assert est[2]["form_fields"]["kb_ids"] == '["kb-1"]'
        fields = [f[0] for f in est[2]["files"]]
        assert "material_files" in fields


# ---------------------------------------------------------------------------
# login（设备码授权，RFC 8628）
# ---------------------------------------------------------------------------


_DEVICE_CODE_RESP = {
    "device_code": "dev_code_123",
    "user_code": "WDJB-MJHD",
    "verification_uri": "https://www.llmfill.com/device",
    "verification_uri_complete": "https://www.llmfill.com/device?user_code=WDJB-MJHD",
    "expires_in": 900,
    "interval": 5,
}

_TOKEN_RESP = {"token": "aif_device_flow_tok", "token_name": "LLMFill CLI 授权",
               "user_id": "u-123"}


class TestLogin:
    """login 子命令：申请 -> 轮询 -> 取回令牌落盘 / 断点续取 / pending 提示。"""

    def _setup(self, tmp_path, monkeypatch):
        """重定向配置与登录态到临时目录，睡眠/开浏览器全部打桩。"""
        monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
        monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
        monkeypatch.setattr(llmfill, "CONFIG_DIR", tmp_path)
        monkeypatch.setattr(llmfill, "LOGIN_STATE_PATH", tmp_path / "login_state.json")
        monkeypatch.setattr(llmfill.time, "sleep", lambda s: None)
        monkeypatch.setattr(llmfill.webbrowser, "open", lambda url: False)
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: False)
        # 测试进程默认非 TTY（agent/管道场景）：不自动拉起浏览器
        monkeypatch.setattr(llmfill, "_is_interactive", lambda: False)
        # CLI 默认端点校验 https，无需改 env；网络层整体打桩
        monkeypatch.delenv("LLMFILL_BASE_URL", raising=False)
        monkeypatch.delenv("LLMFILL_API_KEY", raising=False)
        monkeypatch.delenv("LLMFILL_API_TOKEN", raising=False)

    def _run_login(self, monkeypatch, responses, *, resume=False):
        """打桩 request_json 后执行 cmd_login，返回 (out, calls)。

        responses: path -> 可调用（每次调用都用它）或可调用列表（每次弹出一个），
        可调用返回 dict 或抛 ApiError。
        calls: 记录 (method, path, api_key) 供断言调用顺序与认证头
        """
        calls = []
        queues = {
            p: (fns if not isinstance(fns, list) else list(fns))
            for p, fns in responses.items()
        }

        def fake_request_json(base_url, api_key, method, path, **kw):
            calls.append((method, path, api_key))
            handler = queues[path]
            if isinstance(handler, list):
                fn = handler.pop(0)
            else:
                fn = handler
            return fn(api_key)

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        out = llmfill.Output(as_json=False)
        args = type("A", (), {"resume": resume, "allow_custom": False,
                              "force": False, "no_open": False})()
        llmfill.cmd_login(args, out)
        return calls

    def test_oauth_error_body_parsed_as_pending(self):
        """RFC 8628 OAuth 错误体：error 是字符串，code 应取其值。"""
        exc = _parse_error_body(
            b'{"error": "authorization_pending", "error_description": "x"}', 400
        )
        assert exc.code == "authorization_pending"

    def test_login_success_saves_token(self, tmp_path, monkeypatch, capsys):
        """完整流程：code 申请 -> 两次 pending -> 令牌落盘 -> 登录态清理。"""
        self._setup(tmp_path, monkeypatch)
        calls = self._run_login(monkeypatch, {
            "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
            "/v1/auth/device/token": [
                lambda ak: (_ for _ in ()).throw(
                    ApiError("authorization_pending", "等待授权", 400)),
                lambda ak: (_ for _ in ()).throw(
                    ApiError("authorization_pending", "等待授权", 400)),
                lambda ak: dict(_TOKEN_RESP),
            ],
            "/v1/account/whoami": [
                lambda ak: {"user_id": "u-123", "token_name": "LLMFill CLI 授权",
                            "email_masked": "j***@g.com", "balance": 5.0},
            ],
        })
        # 调用顺序：code -> token*3 -> whoami（whoami 带新令牌）
        assert [c[1] for c in calls] == [
            "/v1/auth/device/code", "/v1/auth/device/token", "/v1/auth/device/token",
            "/v1/auth/device/token", "/v1/account/whoami",
        ]
        assert calls[-1][2] == "aif_device_flow_tok"
        # 令牌与 user_id 落盘；登录态已清理
        cfg = config_mod.load_config(require=False, check_approval=False)
        assert cfg["api_key"] == "aif_device_flow_tok"
        assert cfg["user_id"] == "u-123"
        assert not llmfill.LOGIN_STATE_PATH.exists()
        assert "登录成功" in capsys.readouterr().out

    def test_login_pending_timeout_keeps_state_for_resume(
        self, tmp_path, monkeypatch, capsys
    ):
        """90 秒内未完成授权：退出但保留登录态，提示 resume。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "LOGIN_POLL_TIMEOUT", 0.01)
        self._run_login(monkeypatch, {
            "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
            "/v1/auth/device/token": lambda ak: (
                (_ for _ in ()).throw(ApiError("authorization_pending", "等待授权", 400))
            ),
        })
        # 登录态保留（断点续取），配置未写入令牌
        assert llmfill.LOGIN_STATE_PATH.exists()
        state = json.loads(llmfill.LOGIN_STATE_PATH.read_text(encoding="utf-8"))
        assert state["device_code"] == "dev_code_123"
        assert "login --resume" in capsys.readouterr().out
        cfg = config_mod.load_config(require=False, check_approval=False)
        assert not cfg.get("api_key")

    def test_login_resume_skips_code_request(self, tmp_path, monkeypatch, capsys):
        """resume：不重新申请 code，直接轮询既有 device_code。"""
        self._setup(tmp_path, monkeypatch)
        # 预置未完成登录态
        llmfill._save_login_state({
            "device_code": "dev_code_123", "user_code": "WDJB-MJHD",
            "verification_uri_complete": "https://www.llmfill.com/device?user_code=WDJB-MJHD",
            "expires_at": time.time() + 800, "interval": 0,
            "base_url": config_mod.DEFAULT_BASE_URL,
        })
        calls = self._run_login(monkeypatch, {
            "/v1/auth/device/token": [lambda ak: dict(_TOKEN_RESP)],
            "/v1/account/whoami": [
                lambda ak: {"user_id": "u-123", "balance": None},
            ],
        }, resume=True)
        # 未调 /v1/auth/device/code，直接轮询
        assert [c[1] for c in calls] == [
            "/v1/auth/device/token", "/v1/account/whoami",
        ]
        cfg = config_mod.load_config(require=False, check_approval=False)
        assert cfg["api_key"] == "aif_device_flow_tok"
        assert not llmfill.LOGIN_STATE_PATH.exists()
        assert "登录成功" in capsys.readouterr().out

    def test_login_resume_expired_state_restarts(self, tmp_path, monkeypatch):
        """resume 但登录态已过期：重新申请 code（走完整流程）。"""
        self._setup(tmp_path, monkeypatch)
        llmfill._save_login_state({
            "device_code": "old", "user_code": "OLD",
            "expires_at": time.time() - 10, "interval": 0,
            "base_url": config_mod.DEFAULT_BASE_URL,
        })
        calls = self._run_login(monkeypatch, {
            "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
            "/v1/auth/device/token": [lambda ak: dict(_TOKEN_RESP)],
            "/v1/account/whoami": [lambda ak: {"user_id": "u-123", "balance": None}],
        }, resume=True)
        assert calls[0][1] == "/v1/auth/device/code"
        assert not llmfill.LOGIN_STATE_PATH.exists()

    def test_login_token_saved_even_if_whoami_fails(self, tmp_path, monkeypatch, capsys):
        """令牌一次性交付：whoami 自检失败也必须先落盘（否则令牌永久丢失）。"""

        def whoami_fail(api_key):
            raise ApiError("NETWORK_ERROR", "自检失败", 502)

        self._setup(tmp_path, monkeypatch)
        self._run_login(monkeypatch, {
            "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
            "/v1/auth/device/token": [lambda ak: dict(_TOKEN_RESP)],
            "/v1/account/whoami": [whoami_fail],
        })
        cfg = config_mod.load_config(require=False, check_approval=False)
        assert cfg["api_key"] == "aif_device_flow_tok"
        assert cfg["user_id"] == "u-123"  # 取自 token 响应，不依赖 whoami
        assert not llmfill.LOGIN_STATE_PATH.exists()
        assert "自检失败" in capsys.readouterr().out

    def test_login_denied_raises_clear_error(self, tmp_path, monkeypatch):
        """用户拒绝授权：access_denied 直接报错，登录态按作废清理。"""
        self._setup(tmp_path, monkeypatch)

        def denied(api_key):
            raise ApiError("access_denied", "用户拒绝了本次授权", 400)

        with pytest.raises(ApiError) as excinfo:
            self._run_login(monkeypatch, {
                "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
                "/v1/auth/device/token": [denied],
            })
        assert excinfo.value.code == "access_denied"
        assert not llmfill.LOGIN_STATE_PATH.exists()

    def test_login_precheck_already_logged_in(self, tmp_path, monkeypatch, capsys):
        """已有有效令牌：whoami 预检通过直接返回，不再申请设备码。"""
        self._setup(tmp_path, monkeypatch)
        config_mod.save_config({"base_url": config_mod.DEFAULT_BASE_URL,
                                "api_key": "aif_existing_token"})
        calls = self._run_login(monkeypatch, {
            "/v1/account/whoami": [
                lambda ak: {"user_id": "u-9", "token_name": "个人令牌",
                            "email_masked": "a***@b.com", "balance": 3.0},
            ],
        })
        assert [c[1] for c in calls] == ["/v1/account/whoami"]
        assert "已登录" in capsys.readouterr().out
        # 未生成新令牌，配置保持不变
        cfg = config_mod.load_config(require=False, check_approval=False)
        assert cfg["api_key"] == "aif_existing_token"

    def test_login_precheck_invalid_token_falls_through(self, tmp_path, monkeypatch):
        """本地令牌已失效：预检失败后照常申请设备码。"""
        self._setup(tmp_path, monkeypatch)
        config_mod.save_config({"base_url": config_mod.DEFAULT_BASE_URL,
                                "api_key": "aif_stale_token"})
        calls = self._run_login(monkeypatch, {
            "/v1/account/whoami": [
                lambda ak: (_ for _ in ()).throw(ApiError("INVALID_TOKEN", "令牌无效", 401)),
                lambda ak: {"user_id": "u-123", "balance": None},
            ],
            "/v1/auth/device/code": [lambda ak: dict(_DEVICE_CODE_RESP)],
            "/v1/auth/device/token": [lambda ak: dict(_TOKEN_RESP)],
        })
        assert calls[1][1] == "/v1/auth/device/code"

    def test_login_force_skips_precheck(self, tmp_path, monkeypatch):
        """--force：即使本地令牌有效也重新走设备码（切换账号）。"""
        self._setup(tmp_path, monkeypatch)
        config_mod.save_config({"base_url": config_mod.DEFAULT_BASE_URL,
                                "api_key": "aif_existing_token"})
        calls = []

        def fake_request_json(base_url, api_key, method, path, **kw):
            calls.append((method, path, api_key))
            if path == "/v1/auth/device/code":
                return dict(_DEVICE_CODE_RESP)
            if path == "/v1/auth/device/token":
                return dict(_TOKEN_RESP)
            if path == "/v1/account/whoami":
                return {"user_id": "u-123", "balance": None}
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": False, "allow_custom": False,
                              "force": True, "no_open": False})()
        llmfill.cmd_login(args, llmfill.Output(as_json=False))
        assert calls[0][1] == "/v1/auth/device/code"

    def test_login_pending_reports_browser_open_state(self, tmp_path, monkeypatch, capsys):
        """浏览器打不开时：pending 输出带 needs_browser_open=true 与提示文案。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "LOGIN_POLL_TIMEOUT", 0.01)
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: False)
        calls = []

        def fake_request_json(base_url, api_key, method, path, **kw):
            calls.append((method, path, api_key))
            if path == "/v1/auth/device/code":
                return dict(_DEVICE_CODE_RESP)
            if path == "/v1/auth/device/token":
                raise ApiError("authorization_pending", "等待授权", 400)
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": False, "allow_custom": False,
                              "force": False, "no_open": False})()
        llmfill.cmd_login(args, llmfill.Output(as_json=True))
        out_json = json.loads(capsys.readouterr().out)
        assert out_json["status"] == "pending"
        assert out_json["browser_opened"] is False
        assert out_json["needs_browser_open"] is True

    def test_login_pending_browser_opened_true(self, tmp_path, monkeypatch, capsys):
        """交互终端（人在本地手动运行）且允许打开时：自动拉起浏览器。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "LOGIN_POLL_TIMEOUT", 0.01)
        monkeypatch.setattr(llmfill, "_is_interactive", lambda: True)
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: True)

        def fake_request_json(base_url, api_key, method, path, **kw):
            if path == "/v1/auth/device/code":
                return dict(_DEVICE_CODE_RESP)
            if path == "/v1/auth/device/token":
                raise ApiError("authorization_pending", "等待授权", 400)
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": False, "allow_custom": False,
                              "force": False, "no_open": False})()
        llmfill.cmd_login(args, llmfill.Output(as_json=True))
        out_json = json.loads(capsys.readouterr().out)
        assert out_json["browser_opened"] is True
        assert out_json["needs_browser_open"] is False
        assert out_json["open_requires_user_click"] is False

    def test_login_non_interactive_never_opens_browser(self, tmp_path, monkeypatch, capsys):
        """非交互环境（agent 沙箱/管道）：即使 _open_browser 可用也不自动打开。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "LOGIN_POLL_TIMEOUT", 0.01)
        monkeypatch.setattr(llmfill, "_is_interactive", lambda: False)
        opened = []
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: opened.append(uri) or True)

        def fake_request_json(base_url, api_key, method, path, **kw):
            if path == "/v1/auth/device/code":
                return dict(_DEVICE_CODE_RESP)
            if path == "/v1/auth/device/token":
                raise ApiError("authorization_pending", "等待授权", 400)
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": False, "allow_custom": False,
                              "force": False, "no_open": False})()
        llmfill.cmd_login(args, llmfill.Output(as_json=True))
        out_json = json.loads(capsys.readouterr().out)
        assert opened == []  # 未静默打开
        assert out_json["browser_opened"] is False
        assert out_json["needs_browser_open"] is True
        assert out_json["open_requires_user_click"] is True
        assert out_json["open_confirm_text"]

    def test_login_no_open_flag_in_interactive_mode(self, tmp_path, monkeypatch, capsys):
        """交互终端传 --no-open：不自动打开，交由调用方确认后打开。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "LOGIN_POLL_TIMEOUT", 0.01)
        monkeypatch.setattr(llmfill, "_is_interactive", lambda: True)
        opened = []
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: opened.append(uri) or True)

        def fake_request_json(base_url, api_key, method, path, **kw):
            if path == "/v1/auth/device/code":
                return dict(_DEVICE_CODE_RESP)
            if path == "/v1/auth/device/token":
                raise ApiError("authorization_pending", "等待授权", 400)
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": False, "allow_custom": False,
                              "force": False, "no_open": True})()
        llmfill.cmd_login(args, llmfill.Output(as_json=True))
        out_json = json.loads(capsys.readouterr().out)
        assert opened == []
        assert out_json["needs_browser_open"] is True

    def test_login_resume_never_opens_browser(self, tmp_path, monkeypatch, capsys):
        """--resume 续取阶段：授权页早已打开，不再重复拉起浏览器。"""
        self._setup(tmp_path, monkeypatch)
        monkeypatch.setattr(llmfill, "_is_interactive", lambda: True)
        opened = []
        monkeypatch.setattr(llmfill, "_open_browser", lambda uri: opened.append(uri) or True)
        llmfill._save_login_state({
            "device_code": "dev_code_123", "user_code": "WDJB-MJHD",
            "verification_uri_complete": "https://www.llmfill.com/device?user_code=WDJB-MJHD",
            "expires_at": time.time() + 800, "interval": 0,
            "base_url": config_mod.DEFAULT_BASE_URL,
        })

        def fake_request_json(base_url, api_key, method, path, **kw):
            if path == "/v1/auth/device/token":
                return dict(_TOKEN_RESP)
            if path == "/v1/account/whoami":
                return {"user_id": "u-123", "balance": None}
            raise AssertionError(f"unexpected path {path}")

        monkeypatch.setattr(llmfill, "request_json", fake_request_json)
        args = type("A", (), {"resume": True, "allow_custom": False,
                              "force": False, "no_open": False})()
        llmfill.cmd_login(args, llmfill.Output(as_json=True))
        assert opened == []

    def test_open_browser_fallback_startfile(self, monkeypatch):
        """webbrowser 失败时尝试 os.startfile（Windows 兜底）。"""
        monkeypatch.setattr(llmfill.webbrowser, "open", lambda url: False)
        monkeypatch.setattr(llmfill.sys, "platform", "win32")
        opened = []
        monkeypatch.setattr(llmfill.os, "startfile", lambda uri: opened.append(uri), raising=False)
        assert llmfill._open_browser("https://www.llmfill.com/device?user_code=X") is True
        assert opened == ["https://www.llmfill.com/device?user_code=X"]
