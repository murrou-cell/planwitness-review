#!/usr/bin/env python3
"""Fetch the plan JSON a Terraform runner (Atlantis, env0, ...) left in an S3-compatible bucket.

  scripts/fetch.py --bucket terraform-plans --repo my-org/infra --commit abc123 --out plans/ [--before-out base/]
  ... --wait 600 --expect network,orders    poll until every named stack has arrived, else exit 2

Layout, written by the runner's post-plan step:
  runs/<repo>/<commit>/plans/<stack>.json    the plan with the change
  runs/<repo>/<commit>/before/<stack>.json   optional: planned from the base code
Keys come from AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY; a non-AWS server from --endpoint or PLANWITNESS_S3_ENDPOINT.
Run it as its own step, so the AI that reviews the plans never sees these keys.
Exit code: 0 fetched, 2 nothing fetched. A missing plan is never a pass.
"""
import argparse
import os
import sys
import time
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

MAX_BYTES = 50_000_000


class FetchError(Exception):
    pass


def client(endpoint):
    return boto3.client("s3", endpoint_url=endpoint or None,
                        config=Config(retries={"max_attempts": 3}, signature_version="s3v4"))


def download(s3, bucket, prefix, folder):
    """Copy every <stack>.json under prefix into folder; return the stack names."""
    found = []
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
    for page in pages:
        for item in page.get("Contents", []):
            name = item["Key"][len(prefix):]
            # Only direct children ending in .json; anything else in the bucket is not ours.
            if "/" in name or not name.endswith(".json"):
                continue
            if item["Size"] > MAX_BYTES:
                raise FetchError(f"{item['Key']} is {item['Size']} bytes, over the {MAX_BYTES} limit")
            folder.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, item["Key"], str(folder / name))
            found.append(name[:-len(".json")])
    return sorted(found)


def fetch(s3, bucket, repo, commit, out, before_out=None, before_commit=None):
    base = f"runs/{repo.strip('/')}/{commit}/"
    plans = download(s3, bucket, base + "plans/", out)
    if not plans:
        raise FetchError(f"no plans under s3://{bucket}/{base}plans/; the runner has not uploaded them yet")
    before = []
    if before_out:
        # Asked for but absent would silently drop the before-and-after comparison, so it is an error.
        before_base = f"runs/{repo.strip('/')}/{before_commit or commit}/before/"
        before = download(s3, bucket, before_base, before_out)
        if not before:
            raise FetchError(f"no base plans under s3://{bucket}/{before_base}")
    return plans, before


def wait_for(s3, bucket, repo, commit, expect, seconds, pause=10):
    """Poll until every expected stack has a plan; a plan that never arrives is an error, never a pass."""
    prefix = f"runs/{repo.strip('/')}/{commit}/plans/"
    deadline = time.monotonic() + seconds
    while True:
        pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix)
        names = {item["Key"][len(prefix):-len(".json")] for page in pages for item in page.get("Contents", [])
                 if item["Key"].endswith(".json") and "/" not in item["Key"][len(prefix):]}
        missing = sorted(set(expect) - names)
        if not missing:
            return
        if time.monotonic() >= deadline:
            raise FetchError(f"after {seconds} s still no plan for: {', '.join(missing)}")
        time.sleep(pause)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--repo", required=True, help="repository name as the runner wrote it, e.g. my-org/infra")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out", required=True, type=Path, help="folder for the plans")
    parser.add_argument("--before-out", type=Path, help="folder for the base plans, if the runner uploads them")
    parser.add_argument("--before-commit", help="commit the base plans were made for, if not the same as --commit")
    parser.add_argument("--wait", type=int, default=0, help="seconds to wait for the expected plans (needs --expect)")
    parser.add_argument("--expect", default="", help="comma-separated stack names that must all arrive")
    parser.add_argument("--endpoint", default=os.environ.get("PLANWITNESS_S3_ENDPOINT"))
    options = parser.parse_args()
    expect = [name for name in options.expect.split(",") if name]
    if bool(options.wait) != bool(expect):
        parser.error("--wait and --expect go together")
    try:
        s3 = client(options.endpoint)
        if options.wait:
            wait_for(s3, options.bucket, options.repo, options.commit, expect, options.wait)
        plans, before = fetch(s3, options.bucket, options.repo, options.commit, options.out, options.before_out,
                              options.before_commit)
    except (FetchError, ClientError, BotoCoreError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)
    print(f"plans: {', '.join(plans)}" + (f"; before: {', '.join(before)}" if before else ""))


if __name__ == "__main__":
    main()
