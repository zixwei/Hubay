from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_EXAMPLE = REPO_ROOT / "fleet-kit" / ".env.example"
DEPLOY_MD = REPO_ROOT / "fleet-kit" / "DEPLOY.md"


def test_env_example_mentions_ai_fleet_hub_public_url():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "AI_FLEET_HUB_PUBLIC_URL" in text


def test_deploy_md_mentions_oauth_discovery_endpoints():
    text = DEPLOY_MD.read_text(encoding="utf-8")
    assert ".well-known/oauth-protected-resource" in text
    assert ".well-known/oauth-authorization-server" in text


def test_deploy_md_discovery_criterion_issuer_and_resource():
    # wuse review B1: issuer is the origin, resource is origin + /mcp.
    text = DEPLOY_MD.read_text(encoding="utf-8")
    assert "`issuer` 等于公网 origin" in text
    assert "`resource` 等于公网 origin 加 `/mcp`" in text
