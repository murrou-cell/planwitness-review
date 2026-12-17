#!/bin/sh
# Installs the new version on the running API instance.
set -eu
aws ssm send-command --document-name AWS-RunShellScript --targets Key=tag:Name,Values=shop-api \
  --parameters "commands=[
    'git -C /opt/shop-api pull',
    'echo DB_HOST=$DB_HOST > /etc/shop-api.env',
    'cp /opt/shop-api/deploy/shop-api.service /etc/systemd/system/',
    'systemctl daemon-reload',
    'systemctl enable shop-api',
    'systemctl restart shop-api']"
