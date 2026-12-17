#!/bin/sh
# Installs the new version on the running loyalty instance.
set -eu
aws ssm send-command --document-name AWS-RunShellScript --targets Key=tag:Name,Values=shop-loyalty \
  --parameters "commands=[
    'git -C /opt/shop-loyalty pull',
    'cp /opt/shop-loyalty/deploy/shop-loyalty.service /etc/systemd/system/',
    'systemctl daemon-reload',
    'systemctl enable shop-loyalty',
    'systemctl restart shop-loyalty']"
