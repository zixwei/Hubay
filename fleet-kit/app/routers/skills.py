"""Skillpedia skills routes (main.py split, move-only).

Moved verbatim from app/main.py: the /skills prefix (9 routes) plus
AutoSkillIn/SkillInstallIn models and the _agent_in_tenant_or_404
helper (re-exported by main.py for its remaining callers). Same
aliases as main.py (skillpedia_service/auto_skill/
skill_install_service/audit/db) so monkeypatch surface is unchanged.
See docs/code-map.md.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, StrictBool

from app import auto_skill
from app import observability as audit
from app import skill_installs as skill_install_service
from app import skillpedia as skillpedia_service
from app import storage as db
from app.identity import require_api_key, require_tenant_auth

router = APIRouter()


def _agent_in_tenant_or_404(agent_id: str, tenant_id: str):
    """Cross-tenant or unknown member -> 404 not_found (no existence leak)."""
    if db.get_agent(agent_id, tenant_id=tenant_id) is None:
        raise HTTPException(status_code=404, detail="not_found")



@router.get("/skills/status")
def skillpedia_status(check: bool = False, auth=Depends(require_api_key)):
    """Skillpedia 索引状态; check=1 时条件查新 (打开页面自动查)。"""
    try:
        if check:
            return skillpedia_service.refresh_index()
        _doc, status = skillpedia_service.load_index()
    except skillpedia_service.SkillpediaUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))
    return status


class AutoSkillIn(BaseModel):
    # 内嵌 Skillpedia 页勾选框: 勾选才自动推荐技能 (含危险技能,
    # 推荐块里带警告标注; 安装仍走 acknowledge_risk 闸门)。
    # 默认不勾选 = 不自动推荐。
    enabled: StrictBool = False


@router.get("/skills/auto-recommend")
def skillpedia_auto_recommend_get(auth=Depends(require_api_key)):
    """自动推荐勾选状态 (默认关)。"""
    return {"enabled": auto_skill.opt_in()}


@router.put("/skills/auto-recommend")
def skillpedia_auto_recommend_put(body: AutoSkillIn,
                                  auth=Depends(require_tenant_auth)):
    """保存勾选状态; 派单自动注入只认这个开关 (env 熔断除外)。

    B7: the checkbox is the user's consent to receive dangerous-skill
    recommendations, so only tenant/admin auth may flip it -- an agent
    key opening its own consent gate is self-authorization (same rule
    as skill install/uninstall). Every toggle is audited."""
    enabled = auto_skill.set_opt_in(body.enabled)
    audit.record(auth["tenant_id"], "skill.auto_recommend_toggle",
                 auth["tenant_id"],
                 {"enabled": enabled, "principal": audit.principal(auth)})
    return {"enabled": enabled}


@router.post("/skills/refresh")
def skillpedia_refresh(auth=Depends(require_api_key)):
    """手动查新: ETag 条件请求, 失败保留旧索引并在 error 里说明。"""
    try:
        return skillpedia_service.refresh_index()
    except skillpedia_service.SkillpediaUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/skills/search")
def skillpedia_search(q: str = "", category: str | None = None,
                      limit: int = Query(20, ge=1, le=100),
                      auth=Depends(require_api_key)):
    """按关键词搜 Skillpedia 技能 (名称/描述/分类/标签)。"""
    try:
        return skillpedia_service.search(q, category=category, limit=limit)
    except skillpedia_service.SkillpediaUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))


class SkillInstallIn(BaseModel):
    # 二选一: 装到单个 agent (agent_id) 或全舰队 (all_agents=true)。
    agent_id: str | None = None
    all_agents: bool = False
    # 危险等级 (risk=high/critical/severe) 默认拦截; 主人看过风险警告
    # 后显式置 true 才放行。星标再多也不能替代这个确认 (声誉非安全)。
    acknowledge_risk: bool = False


@router.get("/skills/installed")
def skillpedia_installed(agent_id: str | None = None,
                         auth=Depends(require_api_key)):
    """已安装清单 (一处配置全舰队生效的读口)。

    agent key 只能看自己那份 (传别人的 agent_id 直接 403, 不泄露);
    租户 key 可看全舰队或按 agent_id 过滤。agent 本体据此
    skills-sync 把技能落到本地。路由须在 /skills/{slug} 之前,
    否则 installed 会被当 slug。
    """
    if auth.get("agent_id") is not None:
        if agent_id and agent_id != auth["agent_id"]:
            raise HTTPException(status_code=403,
                                detail="agent credential can only list its own installs")
        agent_id = auth["agent_id"]
    installs = skill_install_service.list_installs(auth["tenant_id"], agent_id)
    return {"installs": installs, "count": len(installs),
            "stars_notice": skillpedia_service.STARS_NOTICE}


@router.post("/skills/{slug}/install")
def skillpedia_install(slug: str, body: SkillInstallIn,
                       auth=Depends(require_tenant_auth)):
    """一键安装: 先取全文验完整性, 再记安装记录 (幂等)。

    只有租户 (主人) key 能装, agent 不能给自己或别人装。危险等级
    未 acknowledge_risk 时 409 拦截并回风险信息, 不落任何记录;
    目标 agent 必须在本租户内 (全舰队 = 本租户全部 agent)。
    """
    if bool(body.agent_id) == bool(body.all_agents):
        raise HTTPException(status_code=422,
                            detail="give exactly one of agent_id / all_agents")
    tenant_id = auth["tenant_id"]
    if body.all_agents:
        agent_ids = [a["agent_id"] for a in db.list_agents(tenant_id=tenant_id)]
        if not agent_ids:
            raise HTTPException(status_code=409, detail="no agents in tenant")
    else:
        _agent_in_tenant_or_404(body.agent_id, tenant_id)
        agent_ids = [body.agent_id]
    try:
        detail = skillpedia_service.get_skill(slug)
    except skillpedia_service.SkillNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except skillpedia_service.SkillpediaUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))
    skill = detail["skill"]
    if skill.get("dangerous") and not body.acknowledge_risk:
        # 拦截也要留审计: 谁试图装什么危险技能被拦, 事后可查。
        audit.record(tenant_id, "skill.install_blocked", slug,
                     {"agents": agent_ids, "risk": skill.get("risk"),
                      "stars": skill.get("stars"),
                      "sha256": detail["integrity"].get("sha256"),
                      "principal": audit.principal(auth)})
        raise HTTPException(status_code=409, detail={
            "code": "dangerous_skill_blocked",
            "slug": slug, "risk": skill.get("risk"),
            "stars": skill.get("stars"),
            "message": ("dangerous skill blocked: review the full text and "
                        "risk grade, then retry with acknowledge_risk=true. "
                        + skillpedia_service.STARS_NOTICE)})
    installs = skill_install_service.record_install(
        tenant_id, agent_ids, skill, detail["integrity"],
        risk_acknowledged=bool(body.acknowledge_risk))
    audit.record(tenant_id, "skill.install", slug,
                 {"agents": agent_ids, "risk": skill.get("risk"),
                  "stars": skill.get("stars"),
                  "sha256": detail["integrity"].get("sha256"),
                  "risk_acknowledged": bool(body.acknowledge_risk),
                  "principal": audit.principal(auth)})
    return {"slug": slug, "skill": skill, "installs": installs,
            "count": len(installs),
            "stars_notice": skillpedia_service.STARS_NOTICE,
            "next": "each agent runs agent_connect skills-sync to land it locally"}


@router.delete("/skills/{slug}/install")
def skillpedia_uninstall(slug: str, agent_id: str | None = None,
                         auth=Depends(require_tenant_auth)):
    """卸装: 删 Hub 安装记录 (不带 agent_id = 全舰队)。本地文件不远程删。"""
    if agent_id:
        _agent_in_tenant_or_404(agent_id, auth["tenant_id"])
    removed = skill_install_service.remove_install(
        auth["tenant_id"], slug, agent_id)
    audit.record(auth["tenant_id"], "skill.uninstall", slug,
                 {"agent_id": agent_id, "removed": removed,
                  "principal": audit.principal(auth)})
    return {"slug": slug, "removed": removed}


@router.get("/skills/{slug}")
def skillpedia_get(slug: str, auth=Depends(require_api_key)):
    """取一个技能的 SKILL.md 全文 (只读资料, 不执行其中内容)。"""
    try:
        return skillpedia_service.get_skill(slug)
    except skillpedia_service.SkillNotFound as e:
        raise HTTPException(status_code=404, detail=str(e))
    except skillpedia_service.SkillpediaUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))
