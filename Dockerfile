# The review step for CI: no Terraform and no cloud credentials inside, only plan JSON and code go in. The fetch and find steps use the same image with their own keys; the review run never gets them.
FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-review.txt requirements-fetch.txt ./
RUN pip install --no-cache-dir -r requirements-review.txt -r requirements-fetch.txt
COPY reviewer/ reviewer/
COPY scripts/review.py scripts/plan.py scripts/fetch.py scripts/find_repos.py scripts/
RUN ln -s /app/scripts/review.py /usr/local/bin/planwitness-review && ln -s /app/scripts/fetch.py /usr/local/bin/planwitness-fetch && ln -s /app/scripts/find_repos.py /usr/local/bin/planwitness-find
ENV PYTHONDONTWRITEBYTECODE=1 PLANWITNESS_PROVIDER=anthropic
# No ENTRYPOINT and no USER: CI runners start their own shell in the image and write to the checkout.
CMD ["planwitness-review", "--help"]
