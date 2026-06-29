#!/usr/bin/env python3
"""
publish_confluence.py
Publica o relatório semanal em uma página do Confluence via REST API.
Executado opcionalmente pelo GitHub Actions após o fetch_jira.py.

Secrets necessários:
  CONFLUENCE_URL      = https://confluence.suaempresa.com.br
  CONFLUENCE_USER     = email@empresa.com
  CONFLUENCE_TOKEN    = token pessoal do Confluence
  CONFLUENCE_PAGE_ID  = ID numérico da página alvo (ex: 123456789)
"""

import os
import json
import base64
from datetime import datetime, timezone
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

BASE     = os.environ.get("CONFLUENCE_URL", "").rstrip("/")
USER     = os.environ.get("CONFLUENCE_USER", "")
TOKEN    = os.environ.get("CONFLUENCE_TOKEN", "")
PAGE_ID  = os.environ.get("CONFLUENCE_PAGE_ID", "")

if not all([BASE, USER, TOKEN, PAGE_ID]):
    print("❌ Variáveis de ambiente não configuradas.")
    raise SystemExit(1)

creds = base64.b64encode(f"{USER}:{TOKEN}".encode()).decode()
HDRS  = {
    "Authorization":  f"Basic {creds}",
    "Accept":         "application/json",
    "Content-Type":   "application/json",
}


def cf_get(path: str) -> dict:
    req = Request(f"{BASE}/rest/api/{path}", headers=HDRS)
    with urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def cf_put(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req  = Request(f"{BASE}/rest/api/{path}", data=data, headers=HDRS, method="PUT")
    with urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def priority_color(p: str) -> str:
    return {"Highest":"#E53935","Critical":"#E53935","High":"#FB8C00",
            "Medium":"#1E88E5","Low":"#8DA4BF","Lowest":"#8DA4BF"}.get(p, "#8DA4BF")


def build_confluence_html(d: dict) -> str:
    s   = d["summary"]
    gen = datetime.fromisoformat(d["meta"]["generated_at"].replace("Z","+00:00"))
    gen_fmt = gen.strftime("%d/%m/%Y %H:%M UTC")

    # KPI table
    crit_color = "#E53935" if s["critical_open"] > 0 else "#43A047"
    kpi_html = f"""
<table>
  <tbody>
    <tr>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Métrica</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Valor</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Observação</th>
    </tr>
    <tr><td>Chamados na semana</td><td><strong>{s['total_week']}</strong></td><td>Criados nos últimos 7 dias</td></tr>
    <tr><td>Resolvidos na semana</td><td><strong>{s['resolved_week']}</strong></td><td>—</td></tr>
    <tr><td>Em aberto (total)</td><td><strong>{s['open_total']}</strong></td><td>Componente completo</td></tr>
    <tr><td>Críticos em aberto</td><td><strong style="color:{crit_color}">{s['critical_open']}</strong></td>
        <td>{'⚠ Atenção necessária' if s['critical_open'] > 0 else '✅ OK'}</td></tr>
    <tr><td>Incidentes na semana</td><td><strong>{s['incidents_week']}</strong></td><td>—</td></tr>
  </tbody>
</table>"""

    # Critical issues
    crits = d.get("critical_recent", [])
    if crits:
        rows = "".join(f"""
    <tr>
      <td><a href="{i['url']}">{i['key']}</a></td>
      <td>{i['summary']}</td>
      <td style="color:{priority_color(i['priority'])};font-weight:bold">{i['priority']}</td>
      <td>{i['status']}</td>
      <td>{i['assignee']}</td>
    </tr>""" for i in crits[:10])
        crits_html = f"""
<table>
  <tbody>
    <tr>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Chamado</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Descrição</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Prioridade</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Status</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Responsável</th>
    </tr>{rows}
  </tbody>
</table>"""
    else:
        crits_html = "<p>✅ Nenhum chamado crítico recente.</p>"

    # Open issues
    open_issues = d.get("open_issues", [])
    if open_issues:
        orows = "".join(f"""
    <tr>
      <td><a href="{i['url']}">{i['key']}</a></td>
      <td>{i['summary']}</td>
      <td style="color:{priority_color(i['priority'])}">{i['priority']}</td>
      <td>{i['status']}</td>
      <td>{i['assignee']}</td>
    </tr>""" for i in open_issues[:15])
        open_html = f"""
<table>
  <tbody>
    <tr>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Chamado</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Descrição</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Prioridade</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Status</th>
      <th style="background:#0D1B2A;color:#fff;padding:8px">Responsável</th>
    </tr>{orows}
  </tbody>
</table>"""
        if len(open_issues) > 15:
            open_html += f"<p><em>… e mais {len(open_issues)-15} chamado(s) aberto(s).</em></p>"
    else:
        open_html = "<p>✅ Nenhuma pendência aberta no momento.</p>"

    # Risks
    risks = d.get("risks", [])
    risks_html = "".join(
        f'<p>{"🔴" if r["level"]=="alto" else "🟡"} {r["message"]} '
        f'<em>({", ".join(r["items"])})</em></p>'
        for r in risks
    ) or "<p>✅ Nenhum risco identificado.</p>"

    # Actions
    actions = d.get("recommended_actions", [])
    actions_html = "<ul>" + "".join(f"<li>{a}</li>" for a in actions) + "</ul>" \
        if actions else "<p>Nenhuma ação identificada.</p>"

    return f"""
<p><em>Atualizado automaticamente em {gen_fmt} via GitHub Actions.</em></p>
<hr/>

<h2>📊 KPIs da Semana</h2>
{kpi_html}

<h2>🚨 Principais Incidentes &amp; Eventos Críticos</h2>
{crits_html}

<h2>📋 Pendências em Aberto</h2>
{open_html}

<h2>⚠️ Riscos &amp; Atenções</h2>
{risks_html}

<h2>✅ Ações Recomendadas</h2>
{actions_html}

<hr/>
<p style="font-size:11px;color:#8DA4BF">
  Componente: {d['meta']['component']} •
  <a href="{d['meta']['jira_base_url']}">Abrir Jira</a>
</p>
"""


def main():
    report_path = os.path.join(os.path.dirname(__file__), "..", "data", "report.json")
    with open(report_path, encoding="utf-8") as f:
        data = json.load(f)

    print(f"📄 Buscando metadados da página {PAGE_ID}…")
    meta    = cf_get(f"content/{PAGE_ID}?expand=version")
    version = meta["version"]["number"] + 1
    title   = meta["title"]

    body_html = build_confluence_html(data)

    print(f"📝 Publicando versão {version} em '{title}'…")
    result = cf_put(f"content/{PAGE_ID}", {
        "version": {"number": version},
        "title":   title,
        "type":    "page",
        "body": {
            "storage": {
                "value":          body_html,
                "representation": "storage",
            }
        },
    })
    print(f"✅ Confluence atualizado! URL: {BASE}/pages/viewpage.action?pageId={PAGE_ID}")


if __name__ == "__main__":
    main()
