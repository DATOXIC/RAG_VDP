#!/usr/bin/env bash
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y docker.io docker-compose-v2
snap install aws-cli --classic
systemctl enable --now docker
mkdir -p /opt/finco
cat > /opt/finco/instance.env <<'ENV'
AWS_REGION=${region}
REGISTRY=${registry}
PARAM_PREFIX=${param_prefix}
ENV
