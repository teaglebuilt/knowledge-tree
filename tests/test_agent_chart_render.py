"""The knowledge-agent chart (agent/chart) must render for both clusters.

mlops runs the kagent agents; application runs doc2vec and video2vec next to
Qdrant and kb-api. A
template that dereferences a missing values key only fails in GitOps sync, so
render both here.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parent.parent / "agent" / "chart"

OVERLAYS = {
    "mlops": [],
    "application": ["--set", "agents.enabled=false", "--set", "doc2vec.enabled=true",
                    "--set", "video2vec.enabled=true"],
}

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")


def _helm_template(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["helm", "template", "knowledge-agent", str(CHART), "-n", "ai", *args],
        capture_output=True, text=True,
    )


def _docs(args: list[str]) -> list[dict]:
    out = _helm_template(args)
    assert out.returncode == 0, out.stderr
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def _by(docs: list[dict], kind: str) -> dict[str, dict]:
    return {d["metadata"]["name"]: d for d in docs if d["kind"] == kind}


@pytest.mark.parametrize("overlay", OVERLAYS)
def test_renders_with_unique_named_objects(overlay):
    ids = [(d["kind"], d["metadata"]["name"]) for d in _docs(OVERLAYS[overlay])]
    assert ids and all(name for _, name in ids)
    assert len(ids) == len(set(ids)), sorted(i for i in ids if ids.count(i) > 1)


def test_mlops_renders_agents_and_no_workloads():
    docs = _docs(OVERLAYS["mlops"])
    assert set(_by(docs, "AgentTemplate")) == {"knowledge-agent", "documentation", "knowledge-scout", "video"}
    assert set(_by(docs, "Agent")) == {"knowledge-agent", "documentation-agent", "knowledge-scout-agent",
                                       "video-agent"}
    assert set(_by(docs, "EgressPolicy")) == set(_by(docs, "Agent"))
    assert set(_by(docs, "RemoteMCPServer")) == {"kb-mcp-write", "docs-mcp", "video2vec"}
    assert not {"Deployment", "ConfigMap"} & {d["kind"] for d in docs}
    # The only Services are ClusterMesh stubs: no pods behind them here.
    assert set(_by(docs, "Service")) == {"video2vec", "docs-mcp"}


@pytest.mark.parametrize("name", ["video2vec", "docs-mcp"])
def test_mesh_stub_matches_the_real_service(name):
    stub = _by(_docs(OVERLAYS["mlops"]), "Service")[name]
    real = _by(_docs(OVERLAYS["application"]), "Service")[name]
    assert stub["spec"] == real["spec"]
    assert stub["metadata"]["annotations"]["service.cilium.io/global"] == "true"


def test_knowledge_agent_binds_every_subagent():
    template = _by(_docs(OVERLAYS["mlops"]), "AgentTemplate")["knowledge-agent"]
    refs = {t["subAgent"]["templateRef"]["name"] for t in template["spec"]["tools"] if "subAgent" in t}
    assert refs == {"documentation", "knowledge-scout", "video"}


def test_only_the_video_agent_binds_ingest_video():
    templates = _by(_docs(OVERLAYS["mlops"]), "AgentTemplate")
    binders = {
        name for name, t in templates.items()
        for tool in t["spec"]["tools"]
        if tool.get("mcp", {}).get("server", {}).get("name") == "video2vec"
        and "ingest_video" in tool["mcp"].get("tools", [])
    }
    assert binders == {"video"}


def test_plugin_attaches_from_oci_digest_or_git_commit():
    default = _by(_docs([]), "AgentTemplate")["knowledge-agent"]
    (oci_plugin,) = default["spec"]["plugins"]
    assert oci_plugin["source"]["oci"].startswith("ghcr.io/teaglebuilt/agent-plugin-knowledge@sha256:")
    assert set(oci_plugin["skills"]) == {"query", "insert", "collect"}

    unpinned = _by(
        _docs(["--set-string", "agents.plugin.oci=", "--set-string", "agents.plugin.commit="]),
        "AgentTemplate",
    )["knowledge-agent"]
    assert "plugins" not in unpinned["spec"]

    sha = "0" * 40
    pinned = _by(
        _docs(["--set-string", "agents.plugin.oci=", "--set-string", f"agents.plugin.commit={sha}"]),
        "AgentTemplate",
    )["knowledge-agent"]
    (git_plugin,) = pinned["spec"]["plugins"]
    assert git_plugin["source"]["git"]["commit"] == sha
    assert git_plugin["source"]["path"] == "agent"
    assert set(git_plugin["skills"]) == {"query", "insert", "collect"}
    for skill in git_plugin["skills"]:
        assert (CHART.parent / "skills" / skill / "SKILL.md").is_file(), skill


def test_subagents_are_rendered_for_the_orchestrator_even_when_not_standalone():
    docs = _docs(["--set", "documentationAgent.enabled=false",
                  "--set", "knowledgeScoutAgent.enabled=false",
                  "--set", "videoAgent.enabled=false"])
    assert set(_by(docs, "AgentTemplate")) == {"knowledge-agent", "documentation", "knowledge-scout", "video"}
    assert set(_by(docs, "Agent")) == {"knowledge-agent"}


def test_application_renders_doc2vec_and_video2vec_only():
    docs = _docs(OVERLAYS["application"])
    workloads = {"doc2vec-controller", "doc2vec-browser", "docs-mcp", "video2vec"}
    assert set(_by(docs, "Deployment")) == workloads
    assert set(_by(docs, "Service")) == workloads
    assert not {"AgentTemplate", "Agent", "RemoteMCPServer"} & {d["kind"] for d in docs}
    svc = _by(docs, "Service")["docs-mcp"]
    assert svc["metadata"]["annotations"]["service.cilium.io/global"] == "true"


def test_controller_runs_a_single_replica():
    controller = _by(_docs(OVERLAYS["application"]), "Deployment")["doc2vec-controller"]
    assert controller["spec"]["replicas"] == 1
    assert controller["spec"]["strategy"]["type"] == "Recreate"


def test_sources_config_targets_the_one_documentation_collection():
    docs = _docs(OVERLAYS["application"])
    config = yaml.safe_load(_by(docs, "ConfigMap")["doc2vec-sources"]["data"]["documentation.yaml"])
    assert config["embedding"]["dimension"] == 1536
    assert config["sources"]
    for source in config["sources"]:
        assert source["type"] == "website"
        assert source["url"].startswith("https://")
        params = source["database_config"]["params"]
        assert source["database_config"]["type"] == "qdrant"
        assert params["collection_name"] == "documentation"


def test_values_sources_replace_chart_defaults(tmp_path):
    values = tmp_path / "sources.yaml"
    values.write_text(
        "doc2vec:\n"
        "  sources:\n"
        "    - product: cilium\n"
        "      version: stable\n"
        "      url: https://docs.cilium.io/en/stable/\n"
    )
    docs = _docs(OVERLAYS["application"] + ["-f", str(values)])
    config = yaml.safe_load(_by(docs, "ConfigMap")["doc2vec-sources"]["data"]["documentation.yaml"])
    assert [s["product_name"] for s in config["sources"]] == ["cilium"]


@pytest.mark.parametrize("bad", [
    "doc2vec.sources[0].url=http://kagent.dev/docs/",
    "doc2vec.sources[0].product=Kagent Docs",
    "doc2vec.sources[0].url=https://kagent.dev/${OPENAI_API_KEY}/",
])
def test_unsafe_sources_fail_to_render(bad):
    # --set on a list index replaces the element, so set a valid one first and
    # override a single field; the valid source alone must render.
    valid = ["--set", "doc2vec.sources[0].product=kagent",
             "--set", "doc2vec.sources[0].version=latest",
             "--set", "doc2vec.sources[0].url=https://kagent.dev/docs/kagent/"]
    assert _helm_template(OVERLAYS["application"] + valid).returncode == 0
    assert _helm_template(OVERLAYS["application"] + valid + ["--set", bad]).returncode != 0, bad


def test_browser_egress_excludes_private_ranges():
    policy = _by(_docs(OVERLAYS["application"]), "CiliumNetworkPolicy")["doc2vec-browser"]
    cidr_rules = [r for r in policy["spec"]["egress"] if "toCIDRSet" in r]
    (rule,) = cidr_rules
    excepts = set(rule["toCIDRSet"][0]["except"])
    assert {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"} <= excepts
    ports = {p["port"] for p in rule["toPorts"][0]["ports"]}
    assert ports == {"80", "443"}


def test_video2vec_writes_through_kb_api_under_its_own_prefix():
    docs = _docs(OVERLAYS["application"])
    container = _by(docs, "Deployment")["video2vec"]["spec"]["template"]["spec"]["containers"][0]
    env = {e["name"]: e for e in container["env"]}
    assert env["KB_API_PATH_PREFIX"]["value"] == "tree/video/"
    assert env["KB_API_WRITE_TOKEN"]["valueFrom"]["secretKeyRef"]["name"]
    pod_labels = _by(docs, "Deployment")["video2vec"]["spec"]["template"]["metadata"]["labels"]
    selector = _by(docs, "CiliumNetworkPolicy")["video2vec"]["spec"]["endpointSelector"]["matchLabels"]
    assert selector.items() <= pod_labels.items()
