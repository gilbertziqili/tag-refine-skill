#!/usr/bin/env python3
"""Tag all admin slides using the v1, review-first rules."""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

CUSTOMER_ALIASES = {
    "美宜佳": ["美宜佳", "meiyijia"],
    "奈雪": ["奈雪", "奈雪的茶", "naixue"],
    "海正": ["海正", "海正药业", "haizheng"],
    "蓝月亮": ["蓝月亮", "lanyueliang"],
    "康诺思腾": ["康诺思腾", "kangnuositeng"],
    "蒙牛": ["蒙牛", "mengniu"],
    "飞鹤": ["飞鹤", "feihe"],
    "康师傅": ["康师傅", "kangshifu"],
    "立白": ["立白", "liby"],
    "友邦": ["友邦", "AIA", "aia"],
    "极兔": ["极兔", "J&T", "jitu"],
    "自如": ["自如", "ZIROOM", "ziroom"],
    "可口可乐": ["可口可乐", "coca-cola", "cocacola"],
    "RollingAI": ["RollingAI", "Rolling AI", "rollingai"],
}

TYPE_KEYWORDS = {
    "公司介绍": ["商业咨询", "原生咨询", "成功案例", "Our Clients", "RollingAI", "全球领导者", "ai原生"],
    "案例": ["案例", "客户", "项目效果", "成功落地", "AI 销售", "AI销售", "训战营", "营养师", "宠物", "销售代表", "经销商", "助手"],
    "方法论": ["方法论", "模式", "竞争壁垒", "新质生产力", "电力革命", "AI革命", "矩阵", "六大", "三大", "底层逻辑", "趋势", "落地", "原则", "支点", "撬动", "%", "RMB", "提升", "转化率", "增长"],
    "结尾": ["谢谢", "Thank you", "Q&A", "联系我们"],
}
SUBTYPE_KEYWORDS = {
    "项目效果": ["转化率提升", "销售提升", "日活", "RMB 价值", "用户", "时间节省", "节省 90%", "价值"],
    "产品介绍": ["产品", "工具", "助手", "AI 销售", "AI 经销", "AI 角色扮演"],
    "客户痛点": ["问题", "痛点", "挑战", "焦虑", "高频痛点"],
    "团队": ["创始合伙人", "刘开", "LiuKai", "团队", "波士顿咨询", "客座教授"],
    "时间线": ["从2022年", "2022", "2023", "2024", "2025", "2026", "已经完成", "卸任"],
    "矩阵": ["矩阵", "六大", "三维", "维度"],
    "对比": ["对比", "vs", "VS", "前后", "改变"],
    "金句": ["金句", "做一艘船", "不要做柱子", "翻天覆地"],
    "流程图": ["流程", "横向", "纵向", "funnel", "漏斗", "step", "阶段"],
}


def norm(s: str | None) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def contains(text: str, needle: str) -> bool:
    return norm(needle) in norm(text)


def customer_hits(text: str) -> list[str]:
    hits = []
    for canonical, aliases in CUSTOMER_ALIASES.items():
        if any(contains(text, alias) for alias in aliases):
            hits.append(canonical)
    return hits


def visual_asset_hits(html: str) -> list[str]:
    """Use visible image alt/src filenames as machine-readable logo evidence.

    This is not a substitute for visual review: the Skill must still inspect
    the rendered thumbnail. It is a deterministic first pass that catches
    explicit logo filenames and alt text while avoiding the deck's own
    RollingAI footer/logo as a customer signal unless the page contains no
    stronger customer evidence.
    """
    attrs = " ".join(re.findall(r"<(?:img|image)\b[^>]*(?:alt|src|href)=[\"']([^\"']+)[\"'][^>]*>", html or "", re.I))
    hits = customer_hits(attrs)
    return [h for h in hits if h != "RollingAI"]


def parse_story_customer(title: str) -> str | None:
    m = re.search(r"(?:客户|客户公司|公司)\s*[:：]\s*([^】]|$)+", title or "")
    if not m:
        return None
    candidate = re.split(r"[】\s/｜|，,。]", m.group(0).split("：", 1)[-1])[0].strip()
    if candidate and candidate not in {"通用", "泛用", "未知", ""}:
        return candidate
    return None


def story_for(conn: sqlite3.Connection, deck_id: str, page_no: int):
    return conn.execute(
        "SELECT title FROM stories WHERE deck_id=? AND start_page<=? AND end_page>=? ORDER BY (end_page-start_page), id",
        (deck_id, page_no, page_no),
    ).fetchall()


def guess_type(title: str, body: str, page: int, total: int) -> tuple[str, str, int]:
    text = f"{title} {body}"
    if page == 1:
        return "封面", "page-position", 100
    if page == total:
        return "结尾", "page-position", 100
    if len(body) < 40 and title:
        return "Section", "short-body", 85
    scores = {typ: sum(contains(text, kw) for kw in kws) for typ, kws in TYPE_KEYWORDS.items()}
    best, score = max(scores.items(), key=lambda x: x[1])
    if score:
        return best, "keyword", min(90, 45 + score * 10)
    return "其他", "no-match", 35


def guess_subtype(title: str, body: str) -> tuple[str | None, str, int]:
    text = f"{title} {body}"
    scores = {sub: sum(contains(text, kw) for kw in kws) for sub, kws in SUBTYPE_KEYWORDS.items()}
    best, score = max(scores.items(), key=lambda x: x[1])
    return (best, "keyword", min(90, 40 + score * 12)) if score else (None, "no-match", 25)


def guess_media(body: str, html: str | None) -> tuple[str, str, int]:
    html = html or ""
    if re.search(r"<video\b", html, re.I):
        return "视频", "video-element", 100
    if not re.search(r"<img\b", html, re.I) and body:
        return "纯文字", "no-image", 85
    return "图文", "image-or-mixed", 75


def deck_metadata(repo: Path, deck_id: str, first_title: str) -> tuple[str | None, str]:
    text_parts = [deck_id, first_title]
    imports = repo / "imports"
    # Only inspect the deck id, mounted folder name, and first-slide title.
    # Never scan the absolute repository path: the repo itself may contain
    # words such as "rollingai" and would create false customer hits.
    candidate = imports / deck_id
    if candidate.exists():
        text_parts.append(candidate.name)
    hits = customer_hits(" ".join(text_parts))
    return (hits[0], "deck-metadata") if hits else (None, "none")


def load_slide_html(repo: Path, deck_id: str) -> dict[str, str]:
    """Load per-slide HTML from deck.json so media detection sees real tags."""
    path = repo / "imports" / deck_id / "render-output-full" / "deck.json"
    if not path.is_file():
        return {}
    try:
        deck = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    result = {}
    for slide in deck.get("slides", []):
        key = slide.get("key")
        html = (slide.get("data") or {}).get("html", "")
        if key:
            result[key] = html
    return result


def build_rows(conn: sqlite3.Connection, repo: Path):
    rows = conn.execute("SELECT * FROM slides ORDER BY deck_id, page_no").fetchall()
    cols = [d[0] for d in conn.execute("SELECT * FROM slides LIMIT 0").description]
    data = [dict(zip(cols, row)) for row in rows]
    totals = Counter(r["deck_id"] for r in data)
    first_titles = {}
    for r in data:
        first_titles.setdefault(r["deck_id"], r["title"] or "")
    deck_defaults = {d: deck_metadata(repo, d, first_titles.get(d, "")) for d in totals}
    html_by_deck = {d: load_slide_html(repo, d) for d in totals}
    out = []
    for r in data:
        title, body, deck = r["title"] or "", r["body_text"] or "", r["deck_id"]
        typ, type_source, type_conf = guess_type(title, body, r["page_no"], totals[deck])
        sub, sub_source, sub_conf = guess_subtype(title, body)
        media, media_source, media_conf = guess_media(body, html_by_deck[deck].get(r["slide_key"], ""))
        story_title = None
        story_customer = None
        for (st,) in story_for(conn, deck, r["page_no"]):
            candidate = parse_story_customer(st)
            if candidate:
                story_title, story_customer = st, candidate
                break
        visual_hits = visual_asset_hits(html_by_deck[deck].get(r["slide_key"], ""))
        hits = customer_hits(f"{title} {body}")
        if story_customer:
            customer, customer_source, customer_conf = story_customer, "story", 100
        elif len(set(visual_hits)) == 1:
            customer, customer_source, customer_conf = visual_hits[0], "visual-asset", 92
        elif len(set(visual_hits)) > 1:
            customer, customer_source, customer_conf = None, "visual-conflict", 20
        elif hits:
            customer, customer_source, customer_conf = hits[0], "slide-content", 85 if len(set(hits)) == 1 else 60
        else:
            customer, customer_source, customer_conf = deck_defaults[deck][0], deck_defaults[deck][1], 65 if deck_defaults[deck][0] else 20
        out.append({**r, "proposed_type": typ, "proposed_subtype": sub, "proposed_customer": customer, "proposed_media": media,
                    "type_source": type_source, "subtype_source": sub_source, "customer_source": customer_source, "media_source": media_source,
                    "type_conf": type_conf, "subtype_conf": sub_conf, "customer_conf": customer_conf, "media_conf": media_conf,
                    "story_title": story_title or "", "customer_evidence": "; ".join(visual_hits) if visual_hits else ("; ".join(hits) or deck_defaults[deck][0] or "无明确客户线索"),
                    "visual_evidence": "; ".join(visual_hits)})
    return out


def write_report(rows, path: Path):
    changed = [r for r in rows if any([
        r["type_tag"] != r["proposed_type"], r["subtype_tag"] != r["proposed_subtype"],
        r["customer_tag"] != r["proposed_customer"], r["media_tag"] != r["proposed_media"]])]
    lines = ["# Tag Skill v1 逐页评审报告", "", f"共 {len(rows)} 页；建议变更 {len(changed)} 页。", "",
             "评审时只需修改‘建议客户’或在‘评审意见’列写：保留 / 改为 XXX / 留空。", "",
             "| Deck | 页 | 标题 | 当前客户 | 建议客户 | 来源 | 置信度 | Story | 视觉/文本证据 | 类型 | 细分 | 媒体 |", "|---|---:|---|---|---|---|---:|---|---|---|---|---|"]
    for r in changed:
        def esc(v): return str(v or "").replace("|", "\\|").replace("\n", " ")
        lines.append("| " + " | ".join(map(esc, [r["deck_id"], r["page_no"], r["title"], r["customer_tag"], r["proposed_customer"], r["customer_source"], r["customer_conf"], r["story_title"], r["customer_evidence"], r["proposed_type"], r["proposed_subtype"], r["proposed_media"]])) + " |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, required=True)
    ap.add_argument("--repo", type=Path, required=True)
    ap.add_argument("--report", type=Path, required=True)
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()
    conn = sqlite3.connect(args.db)
    rows = build_rows(conn, args.repo)
    write_report(rows, args.report)
    if args.csv:
        fields = ["deck_id", "page_no", "title", "type_tag", "proposed_type", "subtype_tag", "proposed_subtype", "customer_tag", "proposed_customer", "customer_source", "customer_conf", "media_tag", "proposed_media", "story_title", "customer_evidence"]
        with args.csv.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows({k: r.get(k, "") for k in fields} for r in rows)
    if args.write:
        for r in rows:
            conn.execute("UPDATE slides SET type_tag=?, subtype_tag=?, customer_tag=?, media_tag=? WHERE id=?",
                         (r["proposed_type"], r["proposed_subtype"], r["proposed_customer"], r["proposed_media"], r["id"]))
        conn.commit()
    print(json.dumps({"slides": len(rows), "write": args.write, "report": str(args.report)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

