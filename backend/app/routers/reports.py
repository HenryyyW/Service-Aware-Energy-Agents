"""Report generation API endpoints."""

from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from datetime import datetime
import json
import io

from backend.app.routers.simulations import _runs

router = APIRouter()


class ReportRequest(BaseModel):
    run_id: str
    format: str = "markdown"  # markdown, html, json
    include_sections: Optional[list[str]] = None


class ReportResponse(BaseModel):
    """Structured report response with narrative."""

    run_id: str
    run_name: Optional[str] = None
    scenario_id: str
    controller_type: str
    status: str
    generation_status: str  # pending, computing, ready, failed
    outcome_sentence: Optional[str] = None
    markdown: str
    kpi_blocks: dict
    detail_sections: dict
    start_time: str
    end_time: Optional[str] = None


@router.get("/reports/{run_id}", response_model=ReportResponse)
async def get_report(run_id: str):
    """Get structured simulation report with narrative."""
    if run_id not in _runs:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    run = _runs[run_id]

    # Generate report from simulation results
    markdown = _generate_report(run)

    # Build structured response
    kpi_blocks = {
        "energy": run.get("energy_metrics", {}),
        "service": run.get("service_metrics", {}),
        "grid": run.get("grid_metrics", {}),
    }

    detail_sections = {
        "energy_metrics": _format_metrics_table(run.get("energy_metrics", {})),
        "service_metrics": _format_metrics_table(run.get("service_metrics", {})),
        "grid_metrics": _format_metrics_table(run.get("grid_metrics", {})),
    }
    kpi_blocks["steps"] = _steps_summary(run)

    if run.get("settlement"):
        kpi_blocks["settlement"] = run.get("settlement", {})
        detail_sections["settlement"] = _format_metrics_table(run.get("settlement", {}))

    return ReportResponse(
        run_id=run["run_id"],
        run_name=run.get("run_name"),
        scenario_id=run["scenario_id"],
        controller_type=run["controller_type"],
        status=run["status"],
        generation_status=run.get("generation_status", "pending"),
        outcome_sentence=run.get("outcome_sentence"),
        markdown=markdown,
        kpi_blocks=kpi_blocks,
        detail_sections=detail_sections,
        start_time=run["start_time"],
        end_time=run.get("end_time"),
    )


@router.get("/reports/{run_id}/download")
async def download_report(run_id: str, format: str = Query("markdown")):
    """Download report in specified format."""
    if run_id not in _runs:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")

    run = _runs[run_id]
    report_content = _generate_report(run)

    if format == "markdown":
        filename = f"report_{run_id}.md"
        media_type = "text/markdown"
        content = report_content
    elif format == "json":
        filename = f"report_{run_id}.json"
        media_type = "application/json"
        content = json.dumps(_generate_report_json(run), indent=2)
    elif format == "html":
        filename = f"report_{run_id}.html"
        media_type = "text/html"
        content = _markdown_to_html(report_content)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported format: {format}")

    return StreamingResponse(
        io.BytesIO(content.encode()),
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _format_metrics_table(metrics: dict) -> list:
    """Format metrics as a table for structured response."""
    return [{"metric": k, "value": v} for k, v in metrics.items()]


def _format_pv_self_consumption(energy_metrics: dict) -> str:
    """Render the ratio, preserving an explicit zero-generation no-record."""
    ratio = energy_metrics.get(
        "pv_self_consumption_ratio", energy_metrics.get("pv_self_consumption")
    )
    if ratio is None:
        return "N/A (zero PV generation)"
    return f"{ratio:.2%}"


def _steps_summary(run: dict) -> dict:
    """One step contract, shared by the report and the JSON download.

    D2: a reader must be able to tell which steps the metrics describe without
    cross-referencing a separate artifact.
    """
    return {
        "requested_max_steps": run.get("requested_max_steps", run.get("max_steps")),
        "steps_executed": run.get("steps_executed"),
        "trajectory_steps": run.get("trajectory_steps"),
        "metrics_steps": run.get("metrics_steps"),
        "current_step": run.get("current_step"),
        "total_steps": run.get("total_steps"),
        "steps_basis": run.get("steps_basis", "co_sim_history"),
    }


def _generate_report(run: dict) -> str:
    """Generate markdown report from run data."""
    # Extract scenario config from run data
    scenario_config = run.get("scenario_config", {})
    buildings = scenario_config.get("buildings", [])
    timestep_minutes = scenario_config.get("timestep_minutes", 15)
    effective_timestep = scenario_config.get("effective_timestep_minutes")
    effective_label = (
        f"{effective_timestep} min" if effective_timestep is not None else "unknown"
    )

    lines = [
        f"# Simulation Report: {run['run_id']}",
        "",
        f"**Scenario:** {run['scenario_id']}  ",
        f"**Controller:** {run['controller_type']}  ",
        f"**Status:** {run['status']}  ",
        f"**Start Time:** {run['start_time']}  ",
        f"**End Time:** {run.get('end_time', 'N/A')}  ",
        f"**Random Seed:** {run.get('random_seed', 'N/A')}  ",
        "",
        "## Scenario Configuration",
        "",
        f"- Timestep: {timestep_minutes} min (effective: {effective_label})",
        f"- Buildings: {len(buildings)}",
    ]

    for i, b in enumerate(buildings):
        lines.append(
            f"  - {b.get('building_id', f'building_{i+1}')}: {b.get('building_type', 'residential')}"
        )
        if b.get("pv"):
            lines.append(f"    - PV: {b['pv'].get('capacity_kw', 0)} kW")
        if b.get("battery"):
            lines.append(f"    - Battery: {b['battery'].get('capacity_kwh', 0)} kWh")
        if b.get("evs"):
            lines.append(f"    - EV(s): {len(b['evs'])}")
        if b.get("flexible_loads"):
            lines.append(f"    - Flexible loads: {len(b['flexible_loads'])}")
        if b.get("tariff"):
            lines.append(f"    - Tariff: {b['tariff'].get('type', 'time_of_use')}")
        if b.get("weather_file"):
            lines.append(f"    - Weather file: {b['weather_file']}")

    lines.extend(
        [
            f"- Community import limit: {scenario_config.get('community_import_limit_kw', 'N/A')} kW",
            f"- Community export limit: {scenario_config.get('community_export_limit_kw', 'N/A')} kW",
            f"- Energy sharing: {scenario_config.get('energy_sharing', {}).get('enabled', False) if scenario_config.get('energy_sharing') else False}",
            f"- Grid network: {scenario_config.get('pandapower', {}).get('network_type', 'N/A') if scenario_config.get('pandapower') else 'N/A'}",
            "",
            "---",
            "",
            "## Step Accounting",
            "",
        ]
    )

    steps = _steps_summary(run)
    lines.extend(
        [
            f"- Requested max steps: {steps['requested_max_steps'] if steps['requested_max_steps'] is not None else 'full episode'}",
            f"- Steps executed: {steps['steps_executed']}",
            f"- Trajectory records: {steps['trajectory_steps']}",
            f"- Metric samples: {steps['metrics_steps']}",
            f"- Basis: {steps['steps_basis']}",
            "",
            "All energy metrics below cover exactly these steps.",
            "",
            "---",
            "",
            "## Energy Metrics",
            "",
        ]
    )

    em = run.get("energy_metrics", {})

    em = run.get("energy_metrics", {})
    if em:
        lines.extend(
            [
                "| Metric | Value |",
                "|--------|-------|",
                f"| Total Cost | ${em.get('total_cost', 0):.2f} |",
                f"| Grid Import | {em.get('grid_import_kwh', 0):.2f} kWh |",
                f"| Grid Export | {em.get('grid_export_kwh', 0):.2f} kWh |",
                f"| Peak Demand | {em.get('peak_demand_kw', 0):.2f} kW |",
                f"| PV Self-Consumption | {_format_pv_self_consumption(em)} |",
                f"| PV Generation | {em.get('pv_generation_kwh', 0):.2f} kWh |",
                f"| PV Curtailment | {em.get('pv_curtailment', 0):.2f} kWh |",
                f"| Battery Throughput | {em.get('battery_throughput_kwh', 0):.2f} kWh |",
                f"| Carbon Emissions | {em.get('carbon_emissions_kg', 0):.2f} kg CO₂ |",
                "",
            ]
        )

    lines.append("## Service Metrics")
    lines.append("")

    sm = run.get("service_metrics", {})
    if sm:
        lines.extend(
            [
                "| Metric | Value |",
                "|--------|-------|",
                f"| EV Completion Rate | {sm.get('ev_completion_rate', 0):.2%} |",
                f"| Avg EV SOC at Departure | {sm.get('avg_ev_soc_at_departure', 0):.2%} |",
                f"| Comfort Violation (degree-hours) | {sm.get('comfort_violation_degree_hours', 0):.2f} |",
                f"| Flexible Load Completion Rate | {sm.get('flexible_load_completion_rate', 0):.2%} |",
                f"| DR Delivery Rate | {sm.get('dr_delivery_rate', 0):.2%} |",
                f"| Gini Coefficient (Fairness) | {sm.get('gini_coefficient', 0):.3f} |",
                f"| Worst Member Savings | ${sm.get('worst_member_savings', 0):.2f} |",
                "",
            ]
        )

    lines.append("## Grid Metrics")
    lines.append("")

    gm = run.get("grid_metrics", {})
    if gm:
        lines.extend(
            [
                "| Metric | Value |",
                "|--------|-------|",
                f"| Power Flow Convergence Rate | {gm.get('power_flow_convergence_rate', 0):.2%} |",
                f"| Voltage Violations | {gm.get('voltage_violations_count', 0)} |",
                f"| Max Voltage | {gm.get('max_voltage_pu', 1.0):.4f} pu |",
                f"| Min Voltage | {gm.get('min_voltage_pu', 1.0):.4f} pu |",
                f"| Max Line Loading | {gm.get('max_line_loading_pct', 0):.1f}% |",
                f"| Max Transformer Loading | {gm.get('max_transformer_loading_pct', 0):.1f}% |",
                "",
            ]
        )

    # Add settlement info if available
    settlement = run.get("settlement")
    if settlement:
        lines.append("## Energy Sharing Settlement")
        lines.append("")
        lines.extend(
            [
                "| Metric | Value |",
                "|--------|-------|",
                f"| Community Volume | {settlement.get('total_community_volume_kwh', 0):.2f} kWh |",
                f"| Community Revenue | ${settlement.get('total_community_revenue', 0):.2f} |",
                "",
            ]
        )

    lines.append("---")
    lines.append("")
    lines.append("*Report generated by Service-Aware Energy Agents Platform*")
    lines.append(f"*Generated at: {datetime.utcnow().isoformat()}*")

    return "\n".join(lines)


def _generate_report_json(run: dict) -> dict:
    """Generate JSON report structure."""
    settlement = run.get("settlement", {})
    member_settlements = settlement.get("member_settlements", [])

    # Build kpi_blocks for frontend table rendering
    kpi_blocks = {"steps": _steps_summary(run)}
    if member_settlements:
        kpi_blocks["settlement"] = {
            "member_settlements": member_settlements,
            "total_community_volume_kwh": settlement.get(
                "total_community_volume_kwh", 0
            ),
            "total_community_revenue": settlement.get("total_community_revenue", 0),
        }

    return {
        "run_id": run["run_id"],
        "scenario_id": run["scenario_id"],
        "controller_type": run["controller_type"],
        "status": run["status"],
        "start_time": run["start_time"],
        "end_time": run.get("end_time"),
        "random_seed": run.get("random_seed"),
        "steps": _steps_summary(run),
        "energy_metrics": run.get("energy_metrics", {}),
        "service_metrics": run.get("service_metrics", {}),
        "grid_metrics": run.get("grid_metrics", {}),
        "settlement": settlement,
        "kpi_blocks": kpi_blocks,
        "detail_sections": (
            {
                "settlement": {
                    "member_settlements": member_settlements,
                    "total_community_volume_kwh": settlement.get(
                        "total_community_volume_kwh", 0
                    ),
                    "total_community_revenue": settlement.get(
                        "total_community_revenue", 0
                    ),
                }
            }
            if member_settlements
            else {}
        ),
    }


def _markdown_to_html(markdown: str) -> str:
    """Simple markdown to HTML conversion."""
    # This is a very basic conversion - in production use a proper library
    html = markdown.replace("\n", "<br>")
    html = html.replace("# ", "<h1>").replace("## ", "<h2>").replace("### ", "<h3>")
    html = html.replace("**", "<strong>").replace("*", "<em>")
    html = html.replace("|", "<td>").replace("---", "<hr>")
    return f"<html><body>{html}</body></html>"
