"""The knowledge-agent chart (agent/chart) must render for both clusters.

mlops runs the kagent agents; application runs doc2vec next to Qdrant. A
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
    "application": ["--set", "agents.enabled=false", "--set", "doc2vec.enabled=true"],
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
    assert set(_by(docs, "AgentTemplate")) == {"knowledge-agent", "documentation", "knowledge-scout"}
    assert set(_by(docs, "Agent")) == {"knowledge-agent", "documentation-agent", "knowledge-scout-agent"}
    assert set(_by(docs, "EgressPolicy")) == set(_by(docs, "Agent"))
    assert set(_by(docs, "RemoteMCPServer")) == {"kb-mcp-write", "docs-mcp"}
    assert not {"Deployment", "Service", "ConfigMap"} & {d["kind"] for d in docs}


def test_knowledge_agent_binds_both_subagents():
    template = _by(_docs(OVERLAYS["mlops"]), "AgentTemplate")["knowledge-agent"]
    refs = {t["subAgent"]["templateRef"]["name"] for t in template["spec"]["tools"] if "subAgent" in t}
    assert refs == {"documentation", "knowledge-scout"}


def test_plugin_attaches_only_with_a_pinned_commit():
    unpinned = _by(_docs(OVERLAYS["mlops"]), "AgentTemplate")["knowledge-agent"]
    assert "plugins" not in unpinned["spec"]
    sha = "0" * 40
    pinned = _by(_docs(["--set-string", f"agents.plugin.commit={sha}"]), "AgentTemplate")["knowledge-agent"]
    (plugin,) = pinned["spec"]["plugins"]
    assert plugin["source"]["git"]["commit"] == sha
    assert plugin["source"]["path"] == "agent"
    assert set(plugin["skills"]) == {"query", "insert", "collect"}
    for skill in plugin["skills"]:
        assert (CHART.parent / "skills" / skill / "SKILL.md").is_file(), skill


def test_subagents_are_rendered_for_the_orchestrator_even_when_not_standalone():
    docs = _docs(["--set", "documentationAgent.enabled=false",
                  "--set", "knowledgeScoutAgent.enabled=false"])
    assert set(_by(docs, "AgentTemplate")) == {"knowledge-agent", "documentation", "knowledge-scout"}
    assert set(_by(docs, "Agent")) == {"knowledge-agent"}


def test_application_renders_doc2vec_only():
    docs = _docs(OVERLAYS["application"])
    assert set(_by(docs, "Deployment")) == {"doc2vec-controller", "doc2vec-browser", "docs-mcp"}
    assert set(_by(docs, "Service")) == {"doc2vec-controller", "doc2vec-browser", "docs-mcp"}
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
