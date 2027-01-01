PY := uv run python

# The one kb image: kb-api, kb-mcp-read and the sync job (must match
# chart/values.yaml image.* unless overridden)
IMAGE_REPO ?= ghcr.io/teaglebuilt/kb
IMAGE_TAG  ?= 0.5.3
IMAGE      ?= $(IMAGE_REPO):$(IMAGE_TAG)
GHCR_HOST  ?= ghcr.io
GHCR_SCOPES ?= write:packages,read:packages

# kb-api lands in the cluster that hosts Qdrant and its callers; kagent and
# kb-mcp-read live on mlops.
API_CONTEXT ?= application
API_RELEASE ?= knowledge-tree-api
# Secret in the API namespace holding QDRANT_API_KEY (envFrom; never --set).
API_QDRANT_SECRET ?= qdrant-apikey
MCP_CONTEXT ?= mlops
CHART_DIR ?= chart
AGENT_CHART_DIR ?= agent/chart
# doc2vec controller image. Upstream only publishes its MCP image, so the
# controller is built from the pinned upstream tag (target `runtime`: no bundled
# browser; the chart runs browserless in its own pod). Keep DOC2VEC_VERSION in
# step with agent/chart appVersion and doc2vec.controller.image.tag.
DOC2VEC_VERSION ?= 2.18.1
DOC2VEC_REPO_URL ?= https://github.com/kagent-dev/doc2vec
DOC2VEC_IMAGE ?= ghcr.io/teaglebuilt/doc2vec:$(DOC2VEC_VERSION)
# Cluster nodes are amd64. arm64 needs a native builder: esbuild segfaults
# under QEMU emulation during the UI build.
DOC2VEC_PLATFORMS ?= linux/amd64
AGENT_RELEASE ?= knowledge-agent
DOC2VEC_RELEASE ?= knowledge-agent-doc2vec
# video2vec image, built from agent/apps/video2vec. Keep in step with
# agent/chart video2vec.image.tag and video2vec/__init__.py.
VIDEO2VEC_DIR ?= agent/apps/video2vec
VIDEO2VEC_VERSION ?= 0.4.0
VIDEO2VEC_IMAGE ?= ghcr.io/teaglebuilt/video2vec:$(VIDEO2VEC_VERSION)
# rss2kb image, built from agent/apps/rss2kb. Keep in step with
# agent/chart rss2kb.image.tag and rss2kb/__init__.py.
RSS2KB_DIR ?= agent/apps/rss2kb
RSS2KB_VERSION ?= 0.1.0
RSS2KB_IMAGE ?= ghcr.io/teaglebuilt/rss2kb:$(RSS2KB_VERSION)
GHCR_USER ?= teaglebuilt
OCI_REGISTRY ?= oci://ghcr.io/teaglebuilt/charts
DOCKER_BUILDKIT ?= 1
BUILDKIT_PROGRESS ?= plain

.DEFAULT_GOAL := help
.PHONY: help install extract books ingest reindex index query sync mcp golden clean \
        docker-build docker-login docker-push helm-deploy push-chart translate-scan \
        api helm-deploy-api helm-deploy-agent helm-deploy-doc2vec push-agent-chart doc2vec-build doc2vec-push \
        video2vec-test video2vec-build video2vec-push \
        rss2kb-test rss2kb-build rss2kb-push \
        import-chatgpt test openapi \
        mcp-retrieval ingest-api helm-deploy-ingest \
        secrets-status secrets-encrypt secrets-decrypt secrets-check secrets-config secrets-hooks

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install:
	uv sync

extract:
	$(PY) -m kb extract

ingest: ## changed markdown -> chunk -> embed -> LanceDB
	$(PY) -m kb ingest

reindex: ## Rebuild the BM25 full-text index (run after a bulk ingest)
	$(PY) -m kb reindex

books: ## Every pdf/epub under $$KNOWLEDGE_VOLUME_PATH/books/books -> extract -> ingest, one at a time [DRY_RUN=1] [LIMIT=n] [FORCE=1]
	$(PY) -m kb books $(if $(DRY_RUN),--dry-run) $(if $(LIMIT),--limit $(LIMIT)) $(if $(FORCE),--force)

index: extract ingest reindex ## Full local build: extract sources, ingest, rebuild FTS index

query: ## Query the local index: make query Q="ebpf network policy"
	@$(PY) -m kb query $(Q)

sync: ## Push local LanceDB vectors -> Qdrant on the k8s cluster
	$(PY) -m kb sync

mcp: ## Run kb-mcp-read (kb_search, kb_get_document; stdio). QDRANT_NETWORK=internal|external
	$(PY) -m kb.mcp --transport stdio

api: ## Run kb-api on :3000 (/v1, /openapi.json, /mcp). Needs KB_API_WRITE_TOKEN, or ANON=1 for local dev
	$(if $(ANON),KB_API_ALLOW_ANONYMOUS_WRITES=true) $(PY) -m kb.api

openapi: ## Print the kb-api OpenAPI document
	@$(PY) -c "import json; from kb.api.app import app; print(json.dumps(app.openapi(), indent=2))"

mcp-retrieval: ## (deprecated) use `make mcp`
	@echo "make mcp-retrieval is deprecated; use make mcp" >&2
	@$(MAKE) --no-print-directory mcp

ingest-api: ## (deprecated) use `make api`
	@echo "make ingest-api is deprecated; use make api (ANON=1 for anonymous local writes)" >&2
	@$(MAKE) --no-print-directory api

import-chatgpt: ## ChatGPT export -> chatgpt_history: make import-chatgpt FILE=~/Downloads/x.zip [DRY_RUN=1] [POLICY=p.yaml] [PRUNE=1]
	@test -n "$(FILE)" || (echo "FILE=<export.zip> is required"; exit 1)
	$(PY) -m kb import-chatgpt "$(FILE)" $(if $(DRY_RUN),--dry-run) \
		$(if $(POLICY),--policy "$(POLICY)") $(if $(PRUNE),--prune) $(if $(LIMIT),--limit $(LIMIT))

test: ## Unit tests (no Qdrant / no model downloads)
	uv run pytest -q tests

docker-build: ## Build the kb image (bakes bge-small FastEmbed weights)
	DOCKER_BUILDKIT=$(DOCKER_BUILDKIT) BUILDKIT_PROGRESS=$(BUILDKIT_PROGRESS) \
		docker build -t $(IMAGE) -f Dockerfile .

docker-login: ## Login to GHCR using gh auth token (write:packages)
	@command -v gh >/dev/null || { echo "gh CLI required (https://cli.github.com)"; exit 1; }
	@gh auth status -h github.com >/dev/null 2>&1 || { echo "run: gh auth login"; exit 1; }
	@gh auth status -h github.com 2>&1 | grep -q 'write:packages' || \
		gh auth refresh -h github.com -s $(GHCR_SCOPES)
	@TOKEN=$$(gh auth token); \
	echo "$$TOKEN" | docker login $(GHCR_HOST) -u "$$(gh api user --jq .login)" --password-stdin

docker-push: docker-build docker-login ## Push the kb image to IMAGE_REPO
	docker push $(IMAGE)

push-chart: ## Package chart/ and push it to $(OCI_REGISTRY)
	@command -v helm >/dev/null || { echo "helm not found on PATH"; exit 1; }
	@test -f $(CHART_DIR)/Chart.yaml || { echo "no Chart.yaml at $(CHART_DIR)"; exit 1; }
	@set -e; \
	meta="$$(helm show chart $(CHART_DIR))"; \
	name="$$(printf '%s\n' "$$meta" | awk '/^name:/{print $$2; exit}')"; \
	ver="$$(printf '%s\n' "$$meta" | awk '/^version:/{print $$2; exit}')"; \
	out="$$(mktemp -d)"; \
	trap 'rm -rf "$$out"' EXIT; \
	token="$${GITHUB_TOKEN:-$${GH_TOKEN:-$$(gh auth token 2>/dev/null || true)}}"; \
	if [ -z "$$token" ]; then \
		echo "gh auth token (or GITHUB_TOKEN) required to push to G+HCR"; \
		exit 1; \
	fi; \
	echo "$$token" | helm registry login $(GHCR_HOST) -u $(GHCR_USER) --password-stdin; \
	helm package $(CHART_DIR) -d "$$out"; \
	helm push "$$out/$${name}-$${ver}.tgz" '$(OCI_REGISTRY)'; \
	echo "published $(OCI_REGISTRY)/$${name}:$${ver}"

helm-deploy: ## Install/upgrade chart on mlops (kb-mcp-read); key from the mcp-secrets Secret
	@command -v kubectx >/dev/null || { echo "kubectx required (brew install kubectx)"; exit 1; }
	@PREV=$$(kubectl config current-context 2>/dev/null); \
	kubectx $(MCP_CONTEXT) || exit 1; \
	helm upgrade --install knowledge-tree chart -n ai; \
	rc=$$?; \
	[ -n "$$PREV" ] && kubectx "$$PREV" >/dev/null; \
	exit $$rc

helm-deploy-api: ## Install/upgrade kb-api on the cluster holding Qdrant (release $(API_RELEASE))
	@command -v kubectx >/dev/null || { echo "kubectx required (brew install kubectx)"; exit 1; }
	@PREV=$$(kubectl config current-context 2>/dev/null); \
	kubectx $(API_CONTEXT) || exit 1; \
	helm upgrade --install $(API_RELEASE) chart -n ai \
		--set api.enabled=true \
		--set mcp.read.enabled=false \
		--set qdrant.existingSecretEnabled=true \
		--set qdrant.existingSecret=$(API_QDRANT_SECRET); \
	rc=$$?; \
	[ -n "$$PREV" ] && kubectx "$$PREV" >/dev/null; \
	exit $$rc

helm-deploy-agent: ## Install/upgrade the knowledge-agent chart on mlops (kagent agents, RemoteMCPServers)
	@command -v kubectx >/dev/null || { echo "kubectx required (brew install kubectx)"; exit 1; }
	@PREV=$$(kubectl config current-context 2>/dev/null); \
	kubectx $(MCP_CONTEXT) || exit 1; \
	helm upgrade --install $(AGENT_RELEASE) $(AGENT_CHART_DIR) -n ai; \
	rc=$$?; \
	[ -n "$$PREV" ] && kubectx "$$PREV" >/dev/null; \
	exit $$rc

helm-deploy-doc2vec: ## Install/upgrade the knowledge-agent chart's doc2vec and video2vec on the cluster holding Qdrant
	@command -v kubectx >/dev/null || { echo "kubectx required (brew install kubectx)"; exit 1; }
	@PREV=$$(kubectl config current-context 2>/dev/null); \
	kubectx $(API_CONTEXT) || exit 1; \
	helm upgrade --install $(DOC2VEC_RELEASE) $(AGENT_CHART_DIR) -n ai \
		--set agents.enabled=false \
		--set doc2vec.enabled=true \
		--set video2vec.enabled=true; \
	rc=$$?; \
	[ -n "$$PREV" ] && kubectx "$$PREV" >/dev/null; \
	exit $$rc

push-agent-chart: ## Package agent/chart and push it to $(OCI_REGISTRY)
	@$(MAKE) --no-print-directory push-chart CHART_DIR=$(AGENT_CHART_DIR)

doc2vec-build: ## Build the doc2vec controller image for this machine's arch (loads into local docker)
	@set -e; src=$$(mktemp -d); trap 'rm -rf "$$src"' EXIT; \
	git clone -q --depth 1 --branch v$(DOC2VEC_VERSION) $(DOC2VEC_REPO_URL) "$$src"; \
	DOCKER_BUILDKIT=$(DOCKER_BUILDKIT) BUILDKIT_PROGRESS=$(BUILDKIT_PROGRESS) \
		docker build --target runtime -t $(DOC2VEC_IMAGE) "$$src"

doc2vec-push: docker-login ## Build the doc2vec controller image for DOC2VEC_PLATFORMS and push it to GHCR
	@set -e; src=$$(mktemp -d); trap 'rm -rf "$$src"' EXIT; \
	git clone -q --depth 1 --branch v$(DOC2VEC_VERSION) $(DOC2VEC_REPO_URL) "$$src"; \
	docker buildx build --target runtime --platform $(DOC2VEC_PLATFORMS) \
		-t $(DOC2VEC_IMAGE) --push "$$src"; \
	echo "pushed $(DOC2VEC_IMAGE)"

video2vec-test: ## Run the video2vec unit tests
	cd $(VIDEO2VEC_DIR) && uv run --no-project --with-requirements requirements.txt --with pytest python -m pytest -q tests

video2vec-build: ## Build the video2vec image for this machine's arch (loads into local docker)
	DOCKER_BUILDKIT=$(DOCKER_BUILDKIT) BUILDKIT_PROGRESS=$(BUILDKIT_PROGRESS) \
		docker build -t $(VIDEO2VEC_IMAGE) $(VIDEO2VEC_DIR)

video2vec-push: docker-login ## Build the video2vec image for DOC2VEC_PLATFORMS and push it to GHCR
	docker buildx build --platform $(DOC2VEC_PLATFORMS) -t $(VIDEO2VEC_IMAGE) --push $(VIDEO2VEC_DIR)
	@echo "pushed $(VIDEO2VEC_IMAGE)"

rss2kb-test: ## Run the rss2kb unit tests
	cd $(RSS2KB_DIR) && uv run --no-project --with-requirements requirements.txt --with pytest python -m pytest -q tests

rss2kb-build: ## Build the rss2kb image for this machine's arch (loads into local docker)
	DOCKER_BUILDKIT=$(DOCKER_BUILDKIT) BUILDKIT_PROGRESS=$(BUILDKIT_PROGRESS) \
		docker build -t $(RSS2KB_IMAGE) $(RSS2KB_DIR)

rss2kb-push: docker-login ## Build the rss2kb image for DOC2VEC_PLATFORMS and push it to GHCR
	docker buildx build --platform $(DOC2VEC_PLATFORMS) -t $(RSS2KB_IMAGE) --push $(RSS2KB_DIR)
	@echo "pushed $(RSS2KB_IMAGE)"

helm-deploy-ingest: ## (deprecated) use `make helm-deploy-api`; installs the NEW release beside the old one
	@echo "make helm-deploy-ingest is deprecated; running make helm-deploy-api (release $(API_RELEASE))." >&2
	@echo "The old knowledge-ingest release is left in place; uninstall it once callers moved (docs/api.md#migration)." >&2
	@$(MAKE) --no-print-directory helm-deploy-api

translate-scan: ## Scan tree for non-English; dry-run (add WRITE=1 to overwrite)
	$(PY) scripts/translation_scan.py tree/ $(if $(WRITE),--write,)

golden: ## Measure retrieval quality (recall@k / MRR) against eval/golden.yaml
	$(PY) -m kb eval

clean: ## Remove local vector/db artifacts (LanceDB + DuckDB)
	rm -rf .lancedb kb.duckdb

secrets-status: ## Per-file: tree/branches.yaml policy vs on-disk state
	@$(PY) -m kb secrets status $(P)

secrets-encrypt: ## Encrypt every file branches.yaml marks encrypted (idempotent)
	@$(PY) -m kb secrets encrypt $(P)

secrets-decrypt: ## Decrypt in place so Obsidian + `make ingest` can read them
	@$(PY) -m kb secrets decrypt $(P)

secrets-check: ## Fail if any file violates the branches.yaml policy
	@$(PY) -m kb secrets check $(P)

secrets-config: ## Regenerate .sops.yaml from tree/branches.yaml
	@$(PY) -m kb secrets config

secrets-hooks: ## Install pre-commit + the git textconv driver for encrypted diffs
	@pre-commit install
	@git config diff.sops.textconv ./scripts/sops-textconv.sh
	@git config diff.sops.cachetextconv false
	@echo "registered diff.sops.textconv (see .gitattributes)"
