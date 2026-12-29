"""scripts/aws.py deploy: những điều phải đúng khi GitHub Actions chạy nó không có người trông."""

import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("aws_script", Path(__file__).resolve().parents[2] / "scripts" / "aws.py")
aws = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aws)

OUT = {"region": "ap-south-1", "instance_id": "i-1", "ops_bucket": "ops", "url": "https://x"}


class FakeAWS:
    def __init__(self, state="running", result=None):
        self.state, self.result, self.uploaded, self.commands = state, result or {}, {}, []

    def client(self, *_):
        return self

    def describe_instances(self, **_):
        return {"Reservations": [{"Instances": [{"State": {"Name": self.state}}]}]}

    def put_object(self, Key, Body, **_):
        self.uploaded[Key] = Body

    def send_command(self, Parameters, **_):
        self.commands = Parameters["commands"]
        return {"Command": {"CommandId": "c"}}

    def get_command_invocation(self, **_):
        return {"Status": "Success", "StatusDetails": "Success", "StandardOutputContent": "", "StandardErrorContent": ""} | self.result


@pytest.fixture
def fake(monkeypatch):
    def install(**kw):
        f = FakeAWS(**kw)
        monkeypatch.setattr(aws, "boto3", f)
        monkeypatch.setattr(aws.time, "sleep", lambda _: None)
        monkeypatch.setattr(aws, "git", lambda *a: "" if a[0] == "status" else "abc123")
        return f
    return install


def test_aws_dang_tat_thi_dung_truoc_khi_build(fake, monkeypatch):
    fake(state="stopped")
    monkeypatch.setattr(aws, "build_images", lambda *_: pytest.fail("không được build"))
    with pytest.raises(SystemExit, match="đang tắt"):
        aws.cmd_deploy(OUT, None)


def test_script_may_chu_lay_tu_commit_duoc_trien_khai(fake, tmp_path):
    f = fake()
    (tmp_path / "deploy").mkdir()
    for name in ("compose.yml", "deploy.sh"):
        (tmp_path / "deploy" / name).write_bytes(b"ban cu\r\n")
    aws.deploy_server(OUT, "abc123", tmp_path)
    assert f.uploaded == {"deploy/compose.yml": b"ban cu\n", "deploy/deploy.sh": b"ban cu\n"}
    assert f.commands[-1] == "bash deploy.sh abc123"


@pytest.mark.parametrize("details, message", [("AccessDenied", "aws login"), ("Failed", "loi migrate")])
def test_may_chu_loi_thi_bao_ro(fake, tmp_path, details, message):
    fake(result={"Status": "Failed", "StatusDetails": details, "StandardErrorContent": "loi migrate"})
    (tmp_path / "deploy").mkdir()
    for name in ("compose.yml", "deploy.sh"):
        (tmp_path / "deploy" / name).touch()
    with pytest.raises(SystemExit, match=message):
        aws.deploy_server(OUT, "abc123", tmp_path)


def test_web_khong_tra_loi_sau_trien_khai_thi_that_bai(fake, monkeypatch):
    fake()
    def down(*_, **__):
        raise OSError
    monkeypatch.setattr(aws.urllib.request, "urlopen", down)
    with pytest.raises(SystemExit, match="không trả lời"):
        aws.wait_ready("https://x")
