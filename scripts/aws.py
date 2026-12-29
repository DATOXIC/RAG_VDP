"""Triển khai và vận hành trên AWS. Chạy sau `terraform apply` trong thư mục infra/.

    python scripts/aws.py deploy                     # build image và web từ commit hiện tại, đưa lên máy chủ
    python scripts/aws.py deploy --tag <commit>      # quay lui: image, web và script máy chủ đều lấy từ commit đó
    python scripts/aws.py add-user <email>           # tạo tài khoản chuyên viên, Cognito gửi mật khẩu tạm qua email
    python scripts/aws.py stop | start | status      # tắt/bật EC2 và RDS để tiết kiệm

Dùng thông tin đăng nhập AWS của máy (AWS_PROFILE). GitHub Actions đặt FINCO_DEPLOY_PARAM để không cần terraform.tfstate.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[1]


def outputs() -> dict[str, str]:
    if param := os.getenv("FINCO_DEPLOY_PARAM"):
        region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
        raw = boto3.client("ssm", region).get_parameter(Name=param)["Parameter"]["Value"]
        return json.loads(raw)
    raw = subprocess.run(["terraform", f"-chdir={ROOT / 'infra'}", "output", "-json"], check=True, capture_output=True, text=True).stdout
    values = {k: v["value"] for k, v in json.loads(raw).items()}
    if not values:
        raise SystemExit("Chưa có hạ tầng: chạy terraform apply trong infra/ trước.")
    return values


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def build_images(out: dict, tag: str) -> None:
    s3, cb = boto3.client("s3", out["region"]), boto3.client("codebuild", out["region"])
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "source.zip"
        # Chỉ lấy file đã commit và cần cho image: .env hay file nháp không bao giờ bị tải lên.
        git("archive", "--format=zip", "-o", str(archive), tag, "Dockerfile", ".dockerignore", "src", "prompts",
            "data/applications.json", "data/policies", "data/index", "requirements-web.txt", "requirements-embed.txt")
        s3.upload_file(str(archive), out["ops_bucket"], "source.zip")
    build = cb.start_build(projectName=out["build_project"],
                           environmentVariablesOverride=[{"name": "TAG", "value": tag, "type": "PLAINTEXT"}])["build"]["id"]
    print(f"Đang build image {tag} (lần đầu có thể mất 10-20 phút)...", flush=True)
    while True:
        b = cb.batch_get_builds(ids=[build])["builds"][0]
        if b["buildStatus"] != "IN_PROGRESS":
            break
        time.sleep(10)
    if b["buildStatus"] != "SUCCEEDED":
        raise SystemExit(f"Build lỗi ({b['buildStatus']}). Xem log: {b['logs'].get('deepLink')}")


def image_exists(out: dict, tag: str) -> bool:
    ecr = boto3.client("ecr", out["region"])
    try:
        for repo in ("finco-web", "finco-embed"):
            ecr.describe_images(repositoryName=repo, imageIds=[{"imageTag": tag}])
        return True
    except ecr.exceptions.ImageNotFoundException:
        return False


def require_running(out: dict) -> None:
    vm = boto3.client("ec2", out["region"]).describe_instances(InstanceIds=[out["instance_id"]])["Reservations"][0]["Instances"][0]
    if vm["State"]["Name"] != "running":
        raise SystemExit("AWS đang tắt nên chưa triển khai. Chạy `python scripts/aws.py start`, đợi vài phút rồi triển khai lại.")


def deploy_server(out: dict, tag: str, source: Path) -> None:
    s3, ssm = boto3.client("s3", out["region"]), boto3.client("ssm", out["region"])
    for name in ("compose.yml", "deploy.sh"):
        body = (source / "deploy" / name).read_bytes().replace(b"\r\n", b"\n")
        s3.put_object(Bucket=out["ops_bucket"], Key=f"deploy/{name}", Body=body)
    commands = ["set -e", "cloud-init status --wait >/dev/null || true", "export PATH=$PATH:/snap/bin", "cd /opt/finco",
                *(f"aws s3 cp --only-show-errors s3://{out['ops_bucket']}/deploy/{n} {n}" for n in ("compose.yml", "deploy.sh")),
                f"bash deploy.sh {tag}"]
    cmd = ssm.send_command(InstanceIds=[out["instance_id"]], DocumentName="AWS-RunShellScript", TimeoutSeconds=600,
                           Parameters={"commands": commands, "executionTimeout": ["1500"]})["Command"]["CommandId"]
    print("Đang cập nhật máy chủ...", flush=True)
    while True:
        time.sleep(5)
        r = ssm.get_command_invocation(CommandId=cmd, InstanceId=out["instance_id"])
        if r["Status"] not in ("Pending", "InProgress", "Delayed"):
            break
    print(r["StandardOutputContent"][-2000:])
    if r["StatusDetails"] == "AccessDenied":  # SSM từ chối phiên `aws login` đã quá 12 giờ dù các lệnh AWS khác vẫn chạy
        raise SystemExit("Máy chủ từ chối lệnh vì phiên đăng nhập AWS đã quá 12 giờ. Chạy lại `aws login --profile finco-login`.")
    if r["Status"] != "Success":
        raise SystemExit(f"Máy chủ báo lỗi ({r['Status']}):\n{r['StandardErrorContent'][-4000:]}")


def deploy_web(out: dict, source: Path) -> None:
    npm = shutil.which("npm") or "npm"
    for args in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
        subprocess.run([npm, *args], cwd=source / "web", check=True)
    s3, dist = boto3.client("s3", out["region"]), source / "web" / "dist"
    files = [p for p in dist.rglob("*") if p.is_file()]
    for path in sorted(files, key=lambda p: p.name == "index.html"):  # index.html sau cùng: không trỏ tới file chưa có
        key = path.relative_to(dist).as_posix()
        cache = "public, max-age=31536000, immutable" if key.startswith("assets/") else "no-cache"
        content = {".js": "text/javascript", ".woff2": "font/woff2", ".woff": "font/woff"}.get(path.suffix) or mimetypes.guess_type(key)[0]
        s3.upload_file(str(path), out["web_bucket"], key, ExtraArgs={"CacheControl": cache, "ContentType": content or "application/octet-stream"})
    boto3.client("cloudfront").create_invalidation(
        DistributionId=out["distribution_id"],
        InvalidationBatch={"Paths": {"Quantity": 1, "Items": ["/*"]}, "CallerReference": str(time.time())})


def wait_ready(url: str) -> None:
    for _ in range(12):
        try:
            with urllib.request.urlopen(f"{url}/api/ready", timeout=10):
                return
        except OSError:
            time.sleep(5)
    raise SystemExit(f"Đã triển khai nhưng {url}/api/ready không trả lời. Kiểm tra log, hoặc quay lui bằng deploy --tag <commit trước>.")


def cmd_deploy(out: dict, tag: str | None) -> None:
    if tag is None and git("status", "--porcelain"):
        raise SystemExit("Còn thay đổi chưa commit. Commit trước để bản triển khai truy lại được.")
    tag = git("rev-parse", "--short=12", tag or "HEAD")
    require_running(out)
    if image_exists(out, tag):
        print(f"Image {tag} đã có, bỏ qua bước build.")
    else:
        build_images(out, tag)
    with tempfile.TemporaryDirectory() as tmp:  # lấy từ đúng commit, để quay lui không trộn hai phiên bản
        git("archive", "--format=tar", "-o", f"{tmp}/src.tar", tag, "deploy", "web")
        with tarfile.open(f"{tmp}/src.tar") as tar:
            tar.extractall(tmp, filter="data")
        deploy_server(out, tag, Path(tmp))
        deploy_web(out, Path(tmp))
    wait_ready(out["url"])
    print(f"\nXong: {out['url']}")


def cmd_add_user(out: dict, email: str, role: str) -> None:
    idp = boto3.client("cognito-idp", out["region"])
    try:
        idp.admin_create_user(UserPoolId=out["user_pool_id"], Username=email, DesiredDeliveryMediums=["EMAIL"],
                              UserAttributes=[{"Name": "email", "Value": email}, {"Name": "email_verified", "Value": "true"}])
        print(f"Đã tạo {email}. Mật khẩu tạm được gửi qua email, dùng trong 3 ngày.")
    except idp.exceptions.UsernameExistsException:
        print(f"{email} đã có, chỉ cập nhật vai trò.")
    idp.admin_add_user_to_group(UserPoolId=out["user_pool_id"], Username=email, GroupName=role)
    print(f"Vai trò: {role}")


def cmd_power(out: dict, action: str) -> None:
    ec2, rds = boto3.client("ec2", out["region"]), boto3.client("rds", out["region"])
    vm, db = [out["instance_id"]], out["db_id"]
    if action != "status":
        try:
            rds.start_db_instance(DBInstanceIdentifier=db) if action == "start" else rds.stop_db_instance(DBInstanceIdentifier=db)
        except rds.exceptions.InvalidDBInstanceStateFault as e:
            print(f"RDS: {e.response['Error']['Message']}")
        ec2.start_instances(InstanceIds=vm) if action == "start" else ec2.stop_instances(InstanceIds=vm)
    print("EC2:", ec2.describe_instances(InstanceIds=vm)["Reservations"][0]["Instances"][0]["State"]["Name"])
    print("RDS:", rds.describe_db_instances(DBInstanceIdentifier=db)["DBInstances"][0]["DBInstanceStatus"])
    if action == "stop":
        print("Lưu ý: AWS tự bật lại RDS sau 7 ngày; ổ đĩa và IP tĩnh vẫn tính tiền khi tắt.")
    if action == "start":
        print(f"Đợi vài phút để RDS và mô hình khởi động, rồi mở {out['url']}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("deploy").add_argument("--tag")
    user = sub.add_parser("add-user")
    user.add_argument("email")
    user.add_argument("--role", default="officer", choices=["officer", "manager", "council", "compliance", "admin"])
    for name in ("start", "stop", "status"):
        sub.add_parser(name)
    args = ap.parse_args()
    out = outputs()
    if args.command == "deploy":
        cmd_deploy(out, args.tag)
    elif args.command == "add-user":
        cmd_add_user(out, args.email, args.role)
    else:
        cmd_power(out, args.command)


if __name__ == "__main__":
    main()
