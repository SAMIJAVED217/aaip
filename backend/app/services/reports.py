"""Intelligence report builder and exporters (JSON, CSV, PDF).

Every statement in a generated report is traceable: each item carries the ID of
the record it came from and a ``ReportEvidence`` row links the report to it.
System-drafted text is labelled as such; analyst conclusions are entered by a
human and required before a report can be finalised.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domain import INFORMATION_CLASSES, merged_settings
from app.models import (
    Alert,
    ChangeFinding,
    DataSource,
    Event,
    ImageComparison,
    IntelligenceReport,
    Mission,
    MonitoredArea,
    Observation,
    Organization,
    ReportEvidence,
    RiskForecast,
    User,
)
from app.services.correlation import event_evidence
from app.services.coverage import sector_coverage
from app.services.freshness import observation_temporal_class, source_health
from app.services.geo import from_geom, latlon

SECTION_TITLES = [
    ("executive_summary", "1. Executive summary"),
    ("scope", "2. Scope and reporting period"),
    ("key_observations", "3. Key observations"),
    ("geographic_context", "4. Map and geographic context"),
    ("source_register", "5. Source register"),
    ("timeline", "6. Timeline of relevant events"),
    ("imagery", "7. Imagery comparison results"),
    ("forecasts", "8. Forecasts and risk indicators"),
    ("confidence", "9. Confidence, limitations and uncertainty"),
    ("conflicts_missing", "10. Conflicting or missing evidence"),
    ("analyst_conclusions", "11. Analyst conclusions"),
    ("recommended_steps", "12. Recommended verification steps"),
    ("appendix", "13. Appendix: observation IDs and timestamps"),
]

_STATUS_RANK = {"Conflicting": 0, "New": 1, "Under Review": 2, "Verified": 3, "Dismissed": 5, "Archived": 6}


def _iso(dt):
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).isoformat()


def build(db: Session, report: IntelligenceReport, user: User) -> IntelligenceReport:
    org = db.get(Organization, report.org_id)
    settings = merged_settings(org.settings)
    sel = report.selection or {}
    area = db.get(MonitoredArea, report.area_id) if report.area_id else None
    start, end = report.period_start, report.period_end
    evidence: set[tuple[str, str, str]] = set()

    def ev(kind, eid, section):
        evidence.add((kind, eid, section))

    # ---- observations
    oq = (
        select(Observation, DataSource)
        .join(DataSource, DataSource.id == Observation.data_source_id)
        .where(Observation.org_id == report.org_id, Observation.observed_at.between(start, end))
    )
    if area:
        oq = oq.where(Observation.area_id == area.id)
    if sel.get("event_ids"):
        oq = oq.where(or_(Observation.event_id.in_(sel["event_ids"]), Observation.event_id.is_(None)))
    obs_rows = db.execute(oq.order_by(Observation.observed_at)).all()
    if sel.get("include_dismissed") is not True:
        obs_rows = [(o, s) for o, s in obs_rows if o.status != "Dismissed"]

    # ---- events
    eq = select(Event).where(
        Event.org_id == report.org_id, Event.last_observed_at >= start, Event.first_observed_at <= end
    )
    if area:
        eq = eq.where(Event.area_id == area.id)
    if sel.get("event_ids"):
        eq = eq.where(Event.id.in_(sel["event_ids"]))
    events = list(db.scalars(eq.order_by(Event.first_observed_at)))

    # ---- comparisons, forecasts, missions
    cq = select(ImageComparison).where(ImageComparison.org_id == report.org_id, ImageComparison.status == "completed")
    if area:
        cq = cq.where(ImageComparison.area_id == area.id)
    if sel.get("comparison_ids"):
        cq = cq.where(ImageComparison.id.in_(sel["comparison_ids"]))
    comparisons = list(db.scalars(cq))

    fq = select(RiskForecast).where(RiskForecast.org_id == report.org_id, RiskForecast.generated_at <= end)
    if area:
        fq = fq.where(RiskForecast.area_id == area.id)
    latest_fc: dict[tuple, RiskForecast] = {}
    for fc in db.scalars(fq.order_by(RiskForecast.generated_at)):
        latest_fc[(fc.area_id, fc.risk_type)] = fc
    forecasts = list(latest_fc.values())
    if sel.get("forecast_ids"):
        forecasts = [
            f
            for f in db.scalars(
                select(RiskForecast).where(
                    RiskForecast.org_id == report.org_id, RiskForecast.id.in_(sel["forecast_ids"])
                )
            )
        ]

    mq = select(Mission).where(Mission.org_id == report.org_id, Mission.planned_start.between(start, end))
    if area:
        mq = mq.where(Mission.area_id == area.id)
    if sel.get("mission_ids"):
        mq = select(Mission).where(Mission.org_id == report.org_id, Mission.id.in_(sel["mission_ids"]))
    missions = list(db.scalars(mq))

    sources = {s.id: s for _, s in obs_rows}
    for sid in sel.get("source_ids") or []:
        s = db.get(DataSource, sid)
        if s and s.org_id == report.org_id:
            sources[s.id] = s

    # ---- section 3: key observations
    key_obs = []
    for o, s in sorted(obs_rows, key=lambda t: (_STATUS_RANK.get(t[0].status, 4), -t[0].observed_at.timestamp())):
        tc = observation_temporal_class(o, settings)
        key_obs.append(
            {
                "id": o.id,
                "title": o.title,
                "category": o.category,
                "observed_at": _iso(o.observed_at),
                "source_id": s.id,
                "source": s.name,
                "information_class": o.information_class,
                "status": o.status,
                "confidence": o.confidence,
                "confidence_method": o.confidence_method,
                "simulated": o.is_simulated,
                "temporal_class": tc["temporal_class"],
                "event_id": o.event_id,
                "duplicate_of": o.duplicate_of_id,
            }
        )
        ev("observation", o.id, "key_observations")

    # ---- section 4: geography
    geo = None
    if area:
        b = from_geom(area.boundary)
        geo = {
            "area_id": area.id,
            "name": area.name,
            "description": area.description,
            "centroid": {"lat": b.centroid.y, "lon": b.centroid.x},
            "bounds": list(b.bounds),
            "sectors": [{"id": s["id"], "name": s["name"]} for s in area.sectors or []],
            "assets": area.assets or [],
            "fictional": area.is_fictional,
        }
        ev("area", area.id, "geographic_context")

    # ---- section 5: sources
    src_register = []
    for s in sources.values():
        h = source_health(s, settings)
        src_register.append(
            {
                "id": s.id,
                "name": s.name,
                "type": s.source_type,
                "status_at_generation": h["status"],
                "status_reason": h["reason"],
                "reliability": s.reliability,
                "simulated": s.is_simulated,
                "observations_in_report": sum(1 for _, x in obs_rows if x.id == s.id),
            }
        )
        ev("data_source", s.id, "source_register")

    # ---- section 6: timeline
    timeline = []
    for e in events:
        timeline.append(
            {"type": "event", "id": e.id, "time": _iso(e.first_observed_at), "title": e.title, "status": e.status}
        )
        ev("event", e.id, "timeline")
    for o, s in obs_rows:
        timeline.append(
            {
                "type": "observation",
                "id": o.id,
                "time": _iso(o.observed_at),
                "title": o.title,
                "status": o.status,
                "source": s.name,
            }
        )
    for m in missions:
        timeline.append(
            {"type": "mission", "id": m.id, "time": _iso(m.planned_start), "title": m.name, "status": m.status}
        )
        ev("mission", m.id, "timeline")
    timeline.sort(key=lambda t: t["time"] or "")

    # ---- section 7: imagery
    imagery = []
    for c in comparisons:
        findings = list(db.scalars(select(ChangeFinding).where(ChangeFinding.comparison_id == c.id)))
        imagery.append(
            {
                "id": c.id,
                "title": c.title,
                "method": c.method,
                "before_asset_id": c.before_asset_id,
                "after_asset_id": c.after_asset_id,
                "overlay_asset_id": c.overlay_asset_id,
                "changed_pixel_pct": c.stats.get("changed_pixel_pct"),
                "alignment": c.stats.get("alignment"),
                "findings": [
                    {
                        "id": f.id,
                        "title": f.title,
                        "category": f.category,
                        "origin": f.origin,
                        "status": f.status,
                        "change_magnitude": f.change_magnitude,
                        "confidence": f.confidence,
                        "machine_category": f.original_result.get("category"),
                    }
                    for f in findings
                ],
                "limitations": c.limitations[:4],
            }
        )
        ev("comparison", c.id, "imagery")
        for f in findings:
            ev("finding", f.id, "imagery")

    # ---- section 8: forecasts
    fc_out = []
    for f in forecasts:
        fc_out.append(
            {
                "id": f.id,
                "risk_type": f.risk_type,
                "score": f.score,
                "category": f.category,
                "band": [f.band_low, f.band_high],
                "band_method": f.band_method,
                "horizon_hours": f.horizon_hours,
                "rule_version": f.rule_version,
                "missing_inputs": [m["label"] for m in f.missing_inputs],
                "stale_inputs": [i["label"] for i in f.inputs if i.get("freshness") == "stale"],
                "explanation": f.explanation,
                "generated_at": _iso(f.generated_at),
            }
        )
        ev("forecast", f.id, "forecasts")

    # ---- section 9: confidence
    class_counts = {k: sum(1 for o, _ in obs_rows if o.information_class == k) for k in INFORMATION_CLASSES}
    status_counts: dict[str, int] = {}
    for o, _ in obs_rows:
        status_counts[o.status] = status_counts.get(o.status, 0) + 1
    degraded = [r for r in src_register if r["status_at_generation"] in ("stale", "offline", "delayed", "unavailable")]
    confidence = {
        "information_classes": {INFORMATION_CLASSES[k]: v for k, v in class_counts.items()},
        "verification_status": status_counts,
        "degraded_sources": degraded,
        "statements": [
            "All data in this report is synthetic demonstration material for a fictional facility.",
            f"{class_counts['observed_fact']} of {len(obs_rows)} observations are direct records; the rest are "
            "model interpretations or unverified reports and must not be read as confirmed facts.",
            "Change-detection magnitudes are pixel-difference measures, not probabilities.",
            "Risk indicators are uncalibrated rule scores with input-completeness bands, not predictions.",
        ],
    }

    # ---- section 10: conflicts & missing
    conflicts = []
    for e in events:
        if e.status != "Conflicting":
            continue
        evd = event_evidence(db, e.id)
        conflicts.append(
            {
                "event_id": e.id,
                "title": e.title,
                "supporting": [
                    {
                        "id": o.id,
                        "title": o.title,
                        "observed_at": _iso(o.observed_at),
                        "information_class": o.information_class,
                    }
                    for o, _ in evd["supporting"]
                ],
                "contradicting": [
                    {
                        "id": o.id,
                        "title": o.title,
                        "observed_at": _iso(o.observed_at),
                        "information_class": o.information_class,
                    }
                    for o, _ in evd["contradicting"]
                ],
                "resolution": "Unresolved — both accounts retained; no determination made by the system.",
            }
        )
    unobserved = []
    if area:
        unobserved = [s for s in sector_coverage(db, area, 24) if not s["observed_recently"]]
    missing = {
        "forecast_missing_inputs": [
            {"forecast_id": f["id"], "inputs": f["missing_inputs"]} for f in fc_out if f["missing_inputs"]
        ],
        "stale_sources": [r["name"] for r in degraded],
        "unobserved_sectors_24h": [
            {"sector": s["name"], "last_direct_observation_at": s["last_direct_observation_at"]} for s in unobserved
        ],
        "possible_duplicates": [
            {"id": o.id, "duplicate_of": o.duplicate_of_id} for o, _ in obs_rows if o.duplicate_of_id
        ],
    }

    # ---- section 12: recommended steps
    steps: list[dict] = []
    for f in forecasts:
        for s in f.recommended_steps:
            steps.append({"text": s, "basis": f.id})
    for c in conflicts:
        steps.append(
            {
                "text": f"Resolve conflicting evidence for {c['event_id']} ({c['title']}) with an independent "
                "direct observation.",
                "basis": c["event_id"],
            }
        )
    for s in unobserved:
        steps.append(
            {
                "text": f"Obtain a direct observation of sector '{s['name']}' (none in 24 h).",
                "basis": area.id if area else None,
            }
        )
    alerts_q = select(Alert).where(Alert.org_id == report.org_id, Alert.status.in_(["open", "escalated"]))
    if area:
        alerts_q = alerts_q.where(Alert.area_id == area.id)
    for a in db.scalars(alerts_q):
        if a.alert_type == "stale_source":
            steps.append({"text": f"Restore or replace data source: {a.title}.", "basis": a.id})
    seen, uniq = set(), []
    for s in steps:
        if s["text"] not in seen:
            uniq.append(s)
            seen.add(s["text"])

    # ---- section 13: appendix
    appendix = [
        {
            "id": o.id,
            "source_id": s.id,
            "observed_at": _iso(o.observed_at),
            "ingested_at": _iso(o.ingested_at),
            "status": o.status,
            "information_class": o.information_class,
            "location": latlon(o.location),
        }
        for o, s in obs_rows
    ]

    # ---- section 1: executive summary (system-drafted)
    n_conf = len(conflicts)
    top = sorted(fc_out, key=lambda f: -f["score"])
    points = [
        f"{len(obs_rows)} observations and {len(events)} events in scope; {n_conf} event(s) have conflicting evidence."
    ]
    for f in top[:3]:
        points.append(
            f"{f['risk_type'].replace('_', ' ').title()} indicator {f['category'].upper()} (rule score "
            f"{f['score']:.0f}, band {f['band'][0]:.0f}–{f['band'][1]:.0f})."
        )
    if imagery:
        n_f = sum(len(i["findings"]) for i in imagery)
        pend = sum(1 for i in imagery for f in i["findings"] if f["status"] == "pending_review")
        points.append(f"{len(imagery)} image comparison(s) produced {n_f} finding(s); {pend} still await review.")
    if degraded:
        points.append(
            f"{len(degraded)} source(s) degraded at generation time: " + ", ".join(r["name"] for r in degraded) + "."
        )
    if unobserved:
        points.append(f"{len(unobserved)} sector(s) had no direct observation in the last 24 h.")

    report.content = {
        "meta": {
            "generated_at": datetime.now(UTC).isoformat(),
            "generated_by": user.full_name,
            "builder_version": "report-builder-v0.2",
            "fictional_demo_data": True,
            "section_titles": dict(SECTION_TITLES),
        },
        "executive_summary": {"label": "System-drafted from records — analyst to confirm", "points": points},
        "scope": {
            "area": area.name if area else "All areas",
            "period_start": _iso(start),
            "period_end": _iso(end),
            "missions": [{"id": m.id, "name": m.name, "status": m.status} for m in missions],
            "selection": sel,
        },
        "key_observations": key_obs,
        "geographic_context": geo,
        "source_register": src_register,
        "timeline": timeline,
        "imagery": imagery,
        "forecasts": fc_out,
        "confidence": confidence,
        "conflicts_missing": {"conflicts": conflicts, "missing": missing},
        "analyst_conclusions": None,  # stored separately; filled at export
        "recommended_steps": uniq,
        "appendix": appendix,
    }
    db.query(ReportEvidence).filter(ReportEvidence.report_id == report.id).delete()
    db.flush()
    for kind, eid, section in evidence:
        db.add(ReportEvidence(report_id=report.id, entity_type=kind, entity_id=eid, section=section))
    return report


# ----------------------------------------------------------------------------- exports


def export_json(report: IntelligenceReport) -> bytes:
    payload = {
        "id": report.id,
        "title": report.title,
        "status": report.status,
        "period_start": _iso(report.period_start),
        "period_end": _iso(report.period_end),
        "analyst_conclusions": report.analyst_conclusions,
        "finalized_at": _iso(report.finalized_at),
        "content": report.content,
    }
    return json.dumps(payload, indent=2, default=str).encode()


def export_csv(report: IntelligenceReport) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "report_id",
            "record_type",
            "record_id",
            "time",
            "secondary_time",
            "source_id",
            "status",
            "information_class",
            "lat",
            "lon",
            "title",
        ]
    )
    titles = {o["id"]: o["title"] for o in report.content.get("key_observations", [])}
    for a in report.content.get("appendix", []):
        loc = a.get("location") or {}
        w.writerow(
            [
                report.id,
                "observation",
                a["id"],
                a["observed_at"],
                a["ingested_at"],
                a["source_id"],
                a["status"],
                a["information_class"],
                loc.get("lat"),
                loc.get("lon"),
                titles.get(a["id"], ""),
            ]
        )
    for t in report.content.get("timeline", []):
        if t["type"] != "observation":
            w.writerow([report.id, t["type"], t["id"], t["time"], "", "", t["status"], "", "", "", t["title"]])
    return buf.getvalue().encode()


def export_pdf(report: IntelligenceReport, map_png: bytes | None, image_pngs: dict[str, bytes]) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    c = report.content
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#0b2a4a"))
    h2 = ParagraphStyle(
        "h2", parent=styles["Heading2"], fontSize=12.5, textColor=colors.HexColor("#0e5e74"), spaceBefore=10
    )
    body = ParagraphStyle("b", parent=styles["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444"))
    banner = ParagraphStyle(
        "ban", parent=body, backColor=colors.HexColor("#fff4d6"), borderPadding=4, textColor=colors.HexColor("#6b4a00")
    )

    def esc(t):
        return (str(t) if t is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def table(rows, widths, header=True):
        t = Table(
            [[Paragraph(esc(x), small) for x in r] for r in rows], colWidths=widths, repeatRows=1 if header else 0
        )
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eef5") if header else colors.white),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#b8c4cf")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        return t

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=report.title,
    )
    W = A4[0] - 32 * mm
    s = []
    s.append(Paragraph(esc(report.title), h1))
    s.append(
        Paragraph(
            f"Report {report.id} · status <b>{report.status.upper()}</b> · generated "
            f"{esc(c['meta']['generated_at'][:19])} UTC by {esc(c['meta']['generated_by'])}",
            small,
        )
    )
    s.append(Spacer(1, 4))
    s.append(
        Paragraph(
            "FICTIONAL DEMONSTRATION DATA — all locations, sources, imagery and incidents are synthetic. "
            "Not for operational use.",
            banner,
        )
    )

    s.append(Paragraph("1. Executive summary", h2))
    s.append(Paragraph(f"<i>{esc(c['executive_summary']['label'])}</i>", small))
    for p in c["executive_summary"]["points"]:
        s.append(Paragraph("• " + esc(p), body))

    sc = c["scope"]
    s.append(Paragraph("2. Scope and reporting period", h2))
    s.append(
        Paragraph(
            f"Area: <b>{esc(sc['area'])}</b><br/>Period: {esc(sc['period_start'][:16])} → "
            f"{esc(sc['period_end'][:16])} UTC<br/>Missions: "
            + esc(", ".join(f"{m['id']} ({m['status']})" for m in sc["missions"]) or "none"),
            body,
        )
    )

    s.append(Paragraph("3. Key observations", h2))
    rows = [["ID", "Observed (UTC)", "Title", "Source", "Class", "Status"]]
    for o in c["key_observations"][:25]:
        rows.append(
            [
                o["id"],
                o["observed_at"][:16].replace("T", " "),
                o["title"],
                o["source"],
                o["information_class"].replace("_", " "),
                o["status"],
            ]
        )
    s.append(table(rows, [20 * mm, 26 * mm, 62 * mm, 32 * mm, 22 * mm, 18 * mm]))

    s.append(Paragraph("4. Map and geographic context", h2))
    g = c.get("geographic_context")
    if g:
        s.append(
            Paragraph(
                f"{esc(g['name'])} — {esc(g['description'])} Centroid {g['centroid']['lat']:.5f}, "
                f"{g['centroid']['lon']:.5f} (fictional location in open ocean).",
                body,
            )
        )
    if map_png:
        s.append(Spacer(1, 4))
        s.append(Image(io.BytesIO(map_png), width=W * 0.8, height=W * 0.8 * 0.62, kind="proportional"))
        s.append(
            Paragraph(
                "AI-generated picture of a fictional site. Markers: event locations (red = conflicting, amber = open, teal = verified).",
                small,
            )
        )

    s.append(Paragraph("5. Source register", h2))
    rows = [["ID", "Name", "Type", "Status at generation", "Simulated", "Obs."]]
    for r in c["source_register"]:
        rows.append(
            [
                r["id"],
                r["name"],
                r["type"],
                f"{r['status_at_generation']} — {r['status_reason']}",
                "yes" if r["simulated"] else "no",
                r["observations_in_report"],
            ]
        )
    s.append(table(rows, [22 * mm, 42 * mm, 28 * mm, 56 * mm, 16 * mm, 14 * mm]))

    s.append(Paragraph("6. Timeline of relevant events", h2))
    rows = [["Time (UTC)", "Type", "ID", "Title", "Status"]]
    for t in c["timeline"][:40]:
        rows.append([(t["time"] or "")[:16].replace("T", " "), t["type"], t["id"], t["title"], t["status"]])
    s.append(table(rows, [26 * mm, 18 * mm, 22 * mm, 92 * mm, 20 * mm]))

    s.append(PageBreak())
    s.append(Paragraph("7. Imagery comparison results", h2))
    for im in c["imagery"]:
        s.append(
            Paragraph(
                f"<b>{esc(im['id'])}</b> {esc(im['title'])} — method {esc(im['method'])}, "
                f"{im['changed_pixel_pct']}% pixels changed",
                body,
            )
        )
        if im.get("overlay_asset_id") and im["overlay_asset_id"] in image_pngs:
            s.append(
                Image(
                    io.BytesIO(image_pngs[im["overlay_asset_id"]]), width=W * 0.55, height=W * 0.45, kind="proportional"
                )
            )
        rows = [["Finding", "Origin", "Category (machine → current)", "Magnitude", "Confidence", "Review"]]
        for f in im["findings"]:
            rows.append(
                [
                    f["id"],
                    f["origin"],
                    f"{f['machine_category']} → {f['category']}",
                    f["change_magnitude"],
                    f["confidence"] if f["confidence"] is not None else "not provided",
                    f["status"],
                ]
            )
        s.append(table(rows, [22 * mm, 26 * mm, 52 * mm, 20 * mm, 24 * mm, 30 * mm]))
        s.append(Spacer(1, 6))

    s.append(Paragraph("8. Forecasts and risk indicators", h2))
    for f in c["forecasts"]:
        s.append(
            Paragraph(
                f"<b>{esc(f['risk_type'].replace('_', ' ').title())}</b> ({esc(f['id'])}, "
                f"{esc(f['rule_version'])}, {f['horizon_hours']} h horizon): rule score "
                f"<b>{f['score']:.0f}</b> → {f['category'].upper()}; band {f['band'][0]:.0f}–{f['band'][1]:.0f}. "
                f"Missing: {esc(', '.join(f['missing_inputs']) or 'none')}. "
                f"Stale: {esc(', '.join(f['stale_inputs']) or 'none')}.",
                body,
            )
        )
        for label in ("historical", "current", "projected"):
            for line in f["explanation"].get(label, []):
                s.append(Paragraph(f"<i>{label}</i>: {esc(line)}", small))
    if c["forecasts"]:
        s.append(Paragraph(esc(c["forecasts"][0]["band_method"]), small))

    s.append(Paragraph("9. Confidence, limitations and uncertainty", h2))
    for st in c["confidence"]["statements"]:
        s.append(Paragraph("• " + esc(st), body))
    s.append(
        Paragraph(
            "Information classes: "
            + esc(", ".join(f"{k}: {v}" for k, v in c["confidence"]["information_classes"].items())),
            small,
        )
    )

    s.append(Paragraph("10. Conflicting or missing evidence", h2))
    for cf in c["conflicts_missing"]["conflicts"]:
        s.append(Paragraph(f"<b>{esc(cf['event_id'])}</b> {esc(cf['title'])}", body))
        for o in cf["supporting"]:
            s.append(
                Paragraph(
                    f"&nbsp;&nbsp;Supports: {esc(o['id'])} {esc(o['title'])} ({esc(o['observed_at'][:16])}, "
                    f"{esc(o['information_class'])})",
                    small,
                )
            )
        for o in cf["contradicting"]:
            s.append(
                Paragraph(
                    f"&nbsp;&nbsp;Contradicts: {esc(o['id'])} {esc(o['title'])} ({esc(o['observed_at'][:16])}, "
                    f"{esc(o['information_class'])})",
                    small,
                )
            )
        s.append(Paragraph(f"&nbsp;&nbsp;<i>{esc(cf['resolution'])}</i>", small))
    mi = c["conflicts_missing"]["missing"]
    s.append(Paragraph("Stale/degraded sources: " + esc(", ".join(mi["stale_sources"]) or "none"), body))
    s.append(
        Paragraph(
            "Sectors without direct observation (24 h): "
            + esc(", ".join(x["sector"] for x in mi["unobserved_sectors_24h"]) or "none"),
            body,
        )
    )
    if mi["possible_duplicates"]:
        s.append(
            Paragraph(
                "Possible duplicates (flagged, retained): "
                + esc(", ".join(f"{d['id']}≈{d['duplicate_of']}" for d in mi["possible_duplicates"])),
                body,
            )
        )

    s.append(Paragraph("11. Analyst conclusions", h2))
    s.append(Paragraph(esc(report.analyst_conclusions or "Not yet provided — report is a DRAFT."), body))

    s.append(Paragraph("12. Recommended verification steps", h2))
    for st in c["recommended_steps"]:
        s.append(Paragraph(f"• {esc(st['text'])} <font size=7 color='#666666'>[{esc(st['basis'])}]</font>", body))

    s.append(Paragraph("13. Appendix: observation IDs and timestamps", h2))
    rows = [["ID", "Source", "Observed (UTC)", "Ingested (UTC)", "Status", "Class"]]
    for a in c["appendix"]:
        rows.append(
            [
                a["id"],
                a["source_id"],
                a["observed_at"][:19],
                (a["ingested_at"] or "")[:19],
                a["status"],
                a["information_class"],
            ]
        )
    s.append(table(rows, [22 * mm, 24 * mm, 34 * mm, 34 * mm, 24 * mm, 40 * mm]))

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(16 * mm, 9 * mm, f"{report.id} · fictional demonstration data · not operationally validated")
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"page {_doc.page}")
        canvas.restoreState()

    doc.build(s, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def render_map_snapshot(basemap_bytes: bytes, bounds: dict, area_poly, events: list[tuple[float, float, str]]) -> bytes:
    """Crop the synthetic basemap to the area (+margin) and draw boundary + event markers."""
    from PIL import Image as PImage
    from PIL import ImageDraw

    im = PImage.open(io.BytesIO(basemap_bytes)).convert("RGB")
    W, H = im.size

    def px(lon, lat):
        return (
            (lon - bounds["west"]) / (bounds["east"] - bounds["west"]) * W,
            (bounds["north"] - lat) / (bounds["north"] - bounds["south"]) * H,
        )

    minx, miny, maxx, maxy = area_poly.bounds
    x0, y1 = px(minx, miny)
    x1, y0 = px(maxx, maxy)
    m = 60
    box = (max(0, int(x0 - m)), max(0, int(y0 - m)), min(W, int(x1 + m)), min(H, int(y1 + m)))
    d = ImageDraw.Draw(im)
    d.line([px(x, y) for x, y in area_poly.exterior.coords], fill=(0, 220, 230), width=3)
    colours = {"Conflicting": (230, 60, 60), "Verified": (40, 190, 160)}
    for lat, lon, status in events:
        cx, cy = px(lon, lat)
        d.ellipse(
            [cx - 7, cy - 7, cx + 7, cy + 7], fill=colours.get(status, (240, 170, 40)), outline=(255, 255, 255), width=2
        )
    out = io.BytesIO()
    im.crop(box).save(out, "PNG")
    return out.getvalue()
