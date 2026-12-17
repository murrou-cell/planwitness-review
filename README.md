# PlanWitness

A check for pull requests that change Terraform. It reads the plans, the code of the applications that use the
infrastructure and the provider's documentation, and says whether the change is safe to apply, which applications go
down and for how long. An AI model proposes each answer over MCP; plain code checks the proof and decides the verdict.
It is advice for the person reviewing, not a gate. Status: experimental, tested on one small AWS example.
Walkthrough with screenshots: https://murrou-cell.github.io/planwitness-review/

## Set it up in your organization

This is the setup that was demonstrated: Atlantis plans each stack and uploads the plans to an S3-compatible bucket, and a GitHub Actions workflow reviews every pull request.

1. **Image.** Build it (`docker build -t planwitness .`) and push it to a registry your Actions runners can pull from, for example `ghcr.io/<your-org>/planwitness`, tagged with an exact version. If the image is private, give the Terraform repository read access in the package settings ("Manage Actions access").
2. **Plans.** Configure your planner to plan every stack on every change and upload each plan, and the plans of the base branch, to a bucket. `examples/atlantis.yaml` shows the Atlantis side. Only Atlantis was tested. The planner needs its own credentials that can write to the bucket; the workflow only reads from it.
3. **Workflow.** In the Terraform repository, copy `examples/planwitness.yml` to `.github/workflows/`, `examples/planwitness.env` and `examples/reviewer.yml` to `.github/`, and `scripts/comment.py` and `scripts/pushback.py` to `.github/planwitness/`. Fill in the image, bucket, endpoint, model provider and name, and the name of the repository that deploys your apps.
4. **Secrets** (repository or organization secrets):
   - `PLANWITNESS_S3_ACCESS_KEY` and `PLANWITNESS_S3_SECRET_KEY`: read access to the bucket.
   - `PLANWITNESS_REPOS_TOKEN`: a read-only token that can read the contents of the repositories discovery may open. It is used by the discovery step only, never by the review.
   - `PLANWITNESS_MODEL_KEY`: the API key of the model provider.
5. **Try it.** Open a pull request that changes Terraform. You should get one comment with the verdict, and for a finding a review thread on the changed line. Comment `planwitness rerun` to run the review again on the same plans (add `examples/planwitness-command.yml` for that).
6. **Optional.** To make people deal with a finding, require resolved conversations in the branch protection rules.

## Try it on your laptop

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python scripts/demo.py

No cloud account, bucket, registry or model key. It makes the plans of one test change (database encryption) against a local AWS mock, then runs a real review in which a replay server returns saved answers instead of a model. It shows the whole path (plans, the repositories that use them, the tool calls, the proof checks and the report), but not the judgment of any model. The first run takes about six minutes (it downloads the Terraform AWS provider and applies the base stacks); later runs reuse them. It needs `terraform`, Python 3 and internet. To run it with a model, see "Use an API instead of Claude Code" below.

## Review a branch

    scripts/review.py --repos ~/code --infra my-infra --branch my-change

`--repos` holds one folder per repository: the Terraform one and your apps. It plans `main` and the branch, asks
Claude Code and prints the report. Only committed changes are reviewed. Exit code: 0 safe, 1 not safe or cannot tell,
2 the review did not run. It needs `terraform`, `git`, a logged in `claude` and `.venv` with `requirements.txt`.

## Review plans made elsewhere

    scripts/review.py --repos ~/code --plans plans/ --before base-plans/

For CI and outside runners: no Terraform is run. `plans/` holds one `<stack>.json` per stack, made with
`terraform show -json <planfile>`. The Terraform repository in `--repos` must be checked out at the change.
Without `--before`, destroyed resources have unknown users, so the verdict is `cannot tell` at best unless
something is already `not safe`.

## Use an API instead of Claude Code

For CI, where there is no Claude Code. The key comes from the environment; nothing else changes:

    ANTHROPIC_API_KEY=... scripts/review.py --repos <folder> --plans <folder> --provider anthropic
    OPENAI_API_KEY=... scripts/review.py --repos <folder> --plans <folder> --provider openai --model <name>

In CI, set the model once with variables instead of options: `PLANWITNESS_PROVIDER` and `PLANWITNESS_MODEL`.

`ANTHROPIC_BASE_URL` or `OPENAI_BASE_URL` points it at another server with the same API, such as a model you host.
The 27 scenarios were scored with one local model, `qwen38-27b`. Anthropic and OpenAI models were not measured.

## Find the repositories that use your infrastructure

Instead of listing the app repositories by hand, let PlanWitness find them:

    GITHUB_TOKEN=... scripts/find_repos.py --owner my-org --plans plans/ --out repos/ --config reviewer.yml --skip my-infra

It clones each repository the config allows, keeps those whose code or deployment files name something in the plans,
and deletes the rest. `reviewer.yml` takes `include`, `exclude`, `always` and `deploy` (repositories that only deploy
apps). It is a separate step, so the AI never sees the token. The token is optional for public repositories. For
private ones it needs read access to their contents; the Actions `GITHUB_TOKEN` only reads its own repository. A kept
repository is read by the AI, and one whose name is a common word in the deployment files (`argocd`) can be kept by
mistake: list it under `exclude`. Over 100 repositories it stops and asks you to narrow
`include`. A repository that names nothing from the plans is not reviewed.

`reviewer/propose.py` suggests an `include` list from GitHub code search without cloning. GitHub does not index every
repository (it found nothing on a small personal account), so an empty result does not mean nothing uses the names.

## Container image

For CI. No Terraform, git or Claude Code inside, so it only reviews ready-made plans, with an API (`anthropic` unless set otherwise):

    docker build -t planwitness:dev .
    docker run --rm -v <folder with repositories>:/repos:ro -v <folder with plans>:/plans:ro \
      -e ANTHROPIC_API_KEY planwitness:dev planwitness-review --repos /repos --plans /plans

`scripts/check_image.py` builds it and runs one test review against a fake API. On a push to `main`, GitHub Actions runs the same check and publishes the image to `ghcr.io/<owner>/planwitness`.

After cloning, turn on the commit checks (secrets, file hygiene): `pre-commit install`.

## GitHub Actions

Two examples, both copied into your Terraform repository:

- `examples/github-actions.yml`: the simplest setup. The job plans your Terraform itself and reviews the result. The plan step and checking out other app repositories are not tested yet.
- `examples/planwitness.yml` with `planwitness.env`, `reviewer.yml` and `atlantis.yaml`: your Terraform planner (Atlantis is the only one tested) plans each stack and uploads the plans to an S3-compatible bucket. The workflow waits for every plan (`planwitness-fetch`), finds the repositories that use the infrastructure (`planwitness-find`, with a read-only token), reviews (`planwitness-review`), then comments on the pull request and opens a thread on the changed line (`scripts/comment.py`, `scripts/pushback.py`). A finding does not fail the job; a review that could not run does. To make people deal with a finding, require resolved conversations on the branch.

The model is a setting: `PLANWITNESS_PROVIDER` (`anthropic` or `openai`), `PLANWITNESS_MODEL`, the key as a secret, and optionally `PLANWITNESS_MODEL_URL` for another server with the same API.

## Use it on your own repository, step by step

    scripts/plan.py repos/my-infra              --out out/plans     # with the change
    scripts/plan.py /path/to/my-infra-unchanged --out out/before    # without it
    python3 reviewer/changes.py out/plans --before out/before --repos repos

`repos/` holds one folder per repository. A repository with Terraform stacks is treated as Terraform, every other one
as an application named like its folder. Hidden files such as `.env` are not read.

`plan.py` runs `terraform init` and `plan` with your credentials (never `apply`), so use it only on code you trust.
Plan JSON can contain secrets: keep `out/` private.

## AI review from Claude Code

    scripts/run.py 02-db-encryption   # makes the demo plans once
    claude                            # in this folder, approve the MCP server
    > Review the planned change with planwitness

Another change: set `REVIEW_PLANS` and `REVIEW_REPOS` before starting `claude`.
The server downloads resource docs from registry.terraform.io.
Pages on hosts named with `--docs-site` also count as docs (`.mcp.json` trusts docs.aws.amazon.com and developer.hashicorp.com).

## Downtime

The AI estimates a range for each affected app and says what it assumed. These are guesses, not measurements.

## Data loss

Scenarios `09-new-image` and `10-new-image-uploads` are the same Terraform change; `10` also changes the app,
under `scenarios/10-new-image-uploads/apps/`, to store uploads on the instance.

Data loss means something that exists today cannot be recovered after the change, including backups and restore
points. What can be rebuilt from the repositories or set again is not lost. Local logs are named in the reason,
not counted. The AI is told this; the code does not check it.

## Deployment files

CI files in an app repository (`.github`, `.gitlab-ci.yml`, `.circleci`) are read; other hidden files are not.
A repository that only deploys apps is named with `--deploy <repo>`; a file in it belongs to the apps it names.
Deployment files show what should happen, not what is running now.

## Demo infrastructure

`github/` stands in for a GitHub or GitLab account with a fictional shop:

- `shop-infra`: five stacks, `network` -> `database` -> `compute` -> `orders` linked with `terraform_remote_state`, plus `loyalty` on its own.
- `shop-api`, `orders-worker`: two small applications. `shop-api` is deployed by its own GitHub Actions workflow to one instance.
- `shop-loyalty`: a third application that stores customer points with `diskcache` (SQLite underneath) on its own instance. Scenario `12-loyalty-image-cache` changes it to only cache points held elsewhere.
- `shop-deploy`: Argo CD and Kubernetes manifests that run two copies of `orders-worker` on the worker instances.

Scenario `08-rename-parameter` is not safe only because of the `shop-api` workflow: no app code or stack reads the renamed parameter.

Everything runs against [moto](https://github.com/getmoto/moto) on localhost, so no AWS account or cost is involved.

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    scripts/run.py                    # all scenarios, takes several minutes on a laptop
    scripts/run.py 04-rename          # one scenario
    python3 -m unittest discover tests

## Test the reviewer

    scripts/run.py      # makes the plans once
    scripts/score.py    # AI reviews every scenario, prints PASS or MISS

`score.py` checks verdict, data loss and apps, not the downtime estimate. It uses your AI quota. It runs one review at a time; `--jobs N` runs more, which can time out on a slow model server.

Scenarios 13 to 27 were written on 2026-12-10, with their expected answers, before any model saw them.
Some start from a variant of the shop in `bases/`, named by `base` in `scenario.json`.
12 of the 27 expect `safe`. `19-unused-group` cannot be answered `safe` today, because a removal never is.

## License

Apache-2.0, see `LICENSE`.

## Limits

- Apps are linked only by exact text: a name, address or variable that both the app and a Terraform resource hold.
- A value held by most resources, such as a region, is not used for linking.
- An app with no such match makes the verdict `cannot tell` at best.
- A repository holding both Terraform stacks and an application is treated as Terraform only.
- One Terraform repository per review.
- Every stack in `--repos` needs a plan, or the verdict is `cannot tell` at best.
- Remote state is matched by local path or folder-like backend key. Unmatched ones are listed as not traced.
- The code checks that a quote exists and, for an update, that its paragraph names a changed setting. It cannot check that the quote supports the claim.
- A suggested change also needs a quote from the docs or a trusted page, and may not name a setting that neither the docs nor your code have; without one the report says none was found. With `--docs-site docs.aws.amazon.com` the AI can search AWS's documentation, which sends its search words to AWS.
- The report states what the plan does to each resource. The reason, data loss, apps, downtime and what to change are the AI's answer.
- Tested only against a local AWS mock.
