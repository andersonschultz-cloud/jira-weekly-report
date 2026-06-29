#!/usr/bin/env python3
"""
fetch_jira.py
Busca dados do Jira e gera data/report.json para o frontend estático.
Executado pelo GitHub Actions com credenciais seguras via Secrets.
"""

import os
import json
import sys
from datetime import datetime, timezone
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
import base64

# ─── Configuração via variáveis de ambiente ───────────────────────────────────
JIRA_BASE_URL = os.environ.get("JIRA_BASE_URL", "").rstrip("/")
JIRA_USER     = os.environ.get("JIRA_USER", "")
JIRA_TOKEN    = os.environ.get("JIRA_TOKEN", "")
COMPONENT     = os.environ.get("JIRA_COMPONENT", "infraestrutura - aplicações core e crédito")

if not all([JIRA_BASE_URL, JIRA_USER, JIRA_TOKEN]):
    print("❌ Variáveis de ambiente obrigatórias não configuradas.")
    print("   Defina: JIRA_BASE_URL, JIRA_USER, JIRA_TOKEN")
    sys.exit(1)

# ─── Auth ─────────────────────────────────────────────────────────────────────
_creds = base64.b64encode(f"{JIRA_USER}:{JIRA_TOKEN}".encode()).decode()
HEADERS = {
    "Authorization": f"Basic {_creds}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

# ─── JQL queries ─────────────────────────────────────────────────────────────
JQL_WEEK = (
    f'component = "{COMPONENT}" AND created >= -7d ORDER BY priority ASC'
)
JQL_OPEN = (
    f'component = "{COMPONENT}" AND statusCategory != Done ORDER BY priority ASC'
)
JQL_CRITICAL = (
    f'component = "{COMPONENT}" AND priority in (Highest, High, Critical) '
    f'AND created >= -30d ORDER BY created DESC'
)

# ─── Helpers ──────────────────────────────────────────────────────────────────
def jira_get(path: str) -> dict:
    url = f"{JIRA_BASE_URL}/rest/api/2/{path}"
    req = Request(url, headers=HEADERS)
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as e:
        body = e.read().decode(errors="replace")
        print(f"❌ HTTP {e.code} em {url}: {body[:300]}")
        raise
    except URLError as e:
        print(f"❌ Falha de conexão em {url}: {e.reason}")
        raise


def search_issues(jql: str, max_results: int = 100) -> list:
    params = urlencode({
        "jql": jql,
        "maxResults": max_results,
        "fields": (
            "summary,status,priority,issuetype,assignee,"
            "reporter,created,updated,resolutiondate,labels,description"
        ),
    })
    data = jira_get(f"search?{params}")
    return data.get("issues", [])


def normalize_issue(issue: dict) -> dict:
    f = issue.get("fields", {})
    assignee = f.get("assignee") or {}
    reporter  = f.get("reporter") or {}
    priority  = f.get("priority") or {}
    status    = f.get("status") or {}
    itype     = f.get("issuetype") or {}
    scat      = status.get("statusCategory") or {}

    return {
        "key":           issue.get("key", ""),
        "summary":       f.get("summary", ""),
        "status":        status.get("name", ""),
        "statusCategory": scat.get("name", ""),
        "priority":      priority.get("name", ""),
        "priorityIcon":  priority.get("iconUrl", ""),
        "type":          itype.get("name", ""),
        "typeIcon":      itype.get("iconUrl", ""),
        "assignee":      assignee.get("displayName", "Não atribuído"),
        "reporter":      reporter.get("displayName", ""),
        "created":       f.get("created", ""),
        "updated":       f.get("updated", ""),
        "resolved":      f.get("resolutiondate"),
        "labels":        f.get("labels", []),
        "url":           f"{JIRA_BASE_URL}/browse/{issue.get('key', '')}",
    }


def bucket_by_priority(issues: list) -> dict:
    buckets = {"Highest": [], "High": [], "Medium": [], "Low": [], "Lowest": [], "Outros": []}
    for iss in issues:
        p = iss["priority"]
        buckets.setdefault(p, buckets["Outros"]).append(iss) if p not in buckets else buckets[p].append(iss)
    return {k: v for k, v in buckets.items() if v}


def bucket_by_status(issues: list) -> dict:
    buckets: dict = {}
    for iss in issues:
        s = iss["status"]
        buckets.setdefault(s, []).append(iss)
    return buckets


def bucket_by_type(issues: list) -> dict:
    buckets: dict = {}
    for iss in issues:
        t = iss["type"]
        buckets.setdefault(t, []).append(iss)
    return buckets


def assignee_stats(issues: list) -> list:
    counts: dict = {}
    for iss in issues:
        a = iss["assignee"]
        counts[a] = counts.get(a, 0) + 1
    return sorted(
        [{"name": k, "count": v} for k, v in counts.items()],
        key=lambda x: -x["count"],
    )


def compute_risks(open_issues: list) -> list:
    risks = []
    critical = [i for i in open_issues if i["priority"] in ("Highest", "High", "Critical")]
    if critical:
        risks.append({
            "level": "alto",
            "message": f"{len(critical)} chamado(s) crítico(s) ou de alta prioridade ainda aberto(s).",
            "items": [i["key"] for i in critical[:5]],
        })
    unassigned = [i for i in open_issues if i["assignee"] == "Não atribuído"]
    if unassigned:
        risks.append({
            "level": "medio",
            "message": f"{len(unassigned)} chamado(s) sem responsável atribuído.",
            "items": [i["key"] for i in unassigned[:5]],
        })
    old_open = []
    for iss in open_issues:
        try:
            created_dt = datetime.fromisoformat(iss["created"].replace("Z", "+00:00"))
            age_days = (datetime.now(timezone.utc) - created_dt).days
            if age_days > 14:
                old_open.append({**iss, "_age_days": age_days})
        except Exception:
            pass
    if old_open:
        risks.append({
            "level": "medio",
            "message": f"{len(old_open)} chamado(s) aberto(s) há mais de 14 dias.",
            "items": [f"{i['key']} ({i['_age_days']}d)" for i in old_open[:5]],
        })
    return risks


def compute_recommended_actions(risks: list, open_issues: list, week_issues: list) -> list:
    actions = []
    for r in risks:
        if r["level"] == "alto":
            actions.append(f"🔴 Priorizar resolução: {', '.join(r['items'])}")
        elif r["level"] == "medio":
            actions.append(f"🟡 Revisar e atribuir: {', '.join(r['items'])}")
    if len(week_issues) > 15:
        actions.append(f"📊 Volume elevado na semana ({len(week_issues)} chamados) — considere análise de causa raiz.")
    if not actions:
        actions.append("✅ Nenhuma ação urgente identificada. Manter monitoramento regular.")
    return actions


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    print("🔍 Buscando dados do Jira...")

    try:
        raw_week     = search_issues(JQL_WEEK)
        raw_open     = search_issues(JQL_OPEN)
        raw_critical = search_issues(JQL_CRITICAL, max_results=20)
    except Exception as e:
        print(f"Falha ao buscar dados: {e}")
        sys.exit(1)

    week_issues     = [normalize_issue(i) for i in raw_week]
    open_issues     = [normalize_issue(i) for i in raw_open]
    critical_issues = [normalize_issue(i) for i in raw_critical]

    risks   = compute_risks(open_issues)
    actions = compute_recommended_actions(risks, open_issues, week_issues)

    # Resumo da semana
    resolved_this_week = [i for i in week_issues if i["statusCategory"] == "Done"]
    incidents_week     = [i for i in week_issues if i["type"] in ("Incident", "Incidente", "Bug", "Problem")]

    report = {
        "meta": {
            "generated_at":   datetime.now(timezone.utc).isoformat(),
            "jira_base_url":  JIRA_BASE_URL,
            "component":      COMPONENT,
            "jql_week":       JQL_WEEK,
            "jql_open":       JQL_OPEN,
        },
        "summary": {
            "total_week":         len(week_issues),
            "resolved_week":      len(resolved_this_week),
            "open_total":         len(open_issues),
            "critical_open":      len([i for i in open_issues if i["priority"] in ("Highest","High","Critical")]),
            "incidents_week":     len(incidents_week),
        },
        "week_issues":        week_issues,
        "open_issues":        open_issues,
        "critical_recent":    critical_issues,
        "by_priority_week":   bucket_by_priority(week_issues),
        "by_status_open":     bucket_by_status(open_issues),
        "by_type_week":       bucket_by_type(week_issues),
        "assignee_stats":     assignee_stats(open_issues),
        "risks":              risks,
        "recommended_actions": actions,
    }

    out_path = os.path.join(os.path.dirname(__file__), "..", "data", "report.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"✅ report.json gerado com sucesso.")
    print(f"   Semana : {len(week_issues)} chamados | Abertos: {len(open_issues)} | Críticos: {report['summary']['critical_open']}")


if __name__ == "__main__":
    main()
