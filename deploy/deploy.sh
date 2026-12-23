#!/usr/bin/env bash
# Chạy trên EC2 (qua SSM Run Command): deploy.sh <tag image>. Chạy lại nhiều lần vẫn an toàn.
set -euo pipefail
cd /opt/finco
source ./instance.env # AWS_REGION, REGISTRY, PARAM_PREFIX: do user_data ghi
TAG=${1:-$(cat current-tag 2>/dev/null || true)}
[ -n "$TAG" ] || { echo "Thiếu tag image" >&2; exit 1; }

param() { aws ssm get-parameter --region "$AWS_REGION" --name "$PARAM_PREFIX/$1" --with-decryption --query Parameter.Value --output text; }

GROQ_API_KEY=$(param GROQ_API_KEY) || { echo "Chưa có $PARAM_PREFIX/GROQ_API_KEY trong Parameter Store" >&2; exit 1; }
DB_PASSWORD=$(param DB_PASSWORD)
APP_ENV=$(param APP_ENV)

umask 077
cat > .env.new <<ENV
$APP_ENV
AWS_REGION=$AWS_REGION
AWS_DEFAULT_REGION=$AWS_REGION
WEB_IMAGE=$REGISTRY/finco-web:$TAG
EMBED_IMAGE=$REGISTRY/finco-embed:$TAG
FINCO_DATABASE_URL=postgresql://finco:$DB_PASSWORD@$(param DB_HOST)/finco?sslmode=require
FINCO_EMBED_URL=http://embed:8100
GROQ_API_KEY=$GROQ_API_KEY
ENV

aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
docker compose --env-file .env.new pull --quiet
mv .env.new .env
docker compose run --rm migrate
docker compose up -d --remove-orphans --wait --wait-timeout 300
echo "$TAG" > current-tag
docker image prune -af >/dev/null
echo "Đã chạy bản $TAG"
