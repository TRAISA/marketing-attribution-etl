"""Build the public case study: a static web page and a PDF, from the exported KPI tables.

    site/index.html                                    interactive page, ready for any static host
    site/kolom-marketing-attribution-case-study.pdf    the same content laid out for print

The web page loads plotly.js from its CDN. The PDF is printed by headless Chrome or Edge from a
print version with plotly.js inlined, so printing needs no network. Set CHROME_PATH if the
browser is not in a standard location.

Usage:
    python -m attribution_etl.report            # web page and PDF
    python -m attribution_etl.report --no-pdf   # web page only
"""

from __future__ import annotations

import argparse
import html
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from string import Template

import pandas as pd
import plotly.offline
from plotly.graph_objects import Figure

from attribution_etl import charts
from attribution_etl.config import EXPORT_DIR, PROJECT_ROOT

SITE_DIR = PROJECT_ROOT / "site"
PDF_NAME = "kolom-marketing-attribution-case-study.pdf"
REPO_URL = "https://github.com/TRAISA/marketing-attribution-etl"
LINKEDIN_URL = "https://www.linkedin.com/in/raisatariktapti/"
GITHUB_URL = "https://github.com/TRAISA"
PRINT_WIDTH = 700  # px: a US Letter page minus margins
PAGE = Template((Path(__file__).parent / "templates" / "case_study.html").read_text("utf-8"))

BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
    "microsoft-edge",
]

# Shorter charts in print, so a heading, its text and two or three charts fit on one page.
PRINT_HEIGHTS = {"scatter": 300, "campaigns": 280, "monthly": 300}
PRINT_DEFAULT_HEIGHT = 230
TITLE_CHARS_PER_LINE = 80  # at 14 px in a 700 px chart
HALF_WIDTH_CHARTS = {"visit", "plan"}  # side by side on the web
HALF_WIDTH_TITLE_CHARS = 50


def _wrap_title(text: str, limit: int = TITLE_CHARS_PER_LINE) -> str:
    """Break a long chart title onto two lines at the last space before the limit."""
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", 0, limit)
    return text[:cut] + "<br>" + text[cut + 1 :]


def _figures(k: charts.Kpis, h: charts.Headline, for_print: bool) -> dict[str, Figure]:
    figs = {
        "credit": charts.credit_by_model(k, h),
        "roas": charts.roas_by_model(k, h),
        "scatter": charts.cac_vs_roas(k, h),
        "campaigns": charts.campaign_roas(k, h),
        "visit": charts.visit_to_paid(k, h),
        "plan": charts.plan_value(k, h),
        "monthly": charts.monthly_sessions(k, h),
    }
    if not for_print:
        for name, fig in figs.items():
            limit = HALF_WIDTH_TITLE_CHARS if name in HALF_WIDTH_CHARTS else 95
            wrapped = _wrap_title(fig.layout.title.text, limit)
            if "<br>" in wrapped:
                fig.update_layout(title_text=wrapped, margin_t=85)
    else:
        for name, fig in figs.items():
            wrapped = _wrap_title(fig.layout.title.text)
            fig.update_layout(
                width=PRINT_WIDTH,
                height=PRINT_HEIGHTS.get(name, PRINT_DEFAULT_HEIGHT),
                title_text=wrapped,
                title_font_size=14,
                margin_t=75 if "<br>" in wrapped else 50,
            )
    return figs


# On phones, chart titles written for a desktop width would be cut off, so the web page re-wraps
# them to fit the screen. Not used for the PDF, which has a fixed page width.
MOBILE_JS = """<script>
window.addEventListener("load", function () {
  var maxChars = Math.max(24, Math.floor(window.innerWidth / 12));
  if (window.innerWidth >= 760) return;
  document.querySelectorAll(".js-plotly-plot").forEach(function (div) {
    var title = (div.layout && div.layout.title && div.layout.title.text) || "";
    var words = title.replace(/<br>/g, " ").split(" "), lines = [], line = "";
    words.forEach(function (w) {
      if ((line + " " + w).trim().length > maxChars) { lines.push(line.trim()); line = w; }
      else { line += " " + w; }
    });
    lines.push(line.trim());
    Plotly.relayout(div, {"title.text": lines.join("<br>"), "title.font.size": 14,
                          "margin.t": 24 + 20 * lines.length});
  });
});
</script>"""


def _chart_html(name: str, fig: Figure, for_print: bool) -> str:
    config = {"staticPlot": True} if for_print else {"displayModeBar": False, "responsive": True}
    # A fixed div id keeps the generated page identical from build to build.
    body = fig.to_html(
        full_html=False, include_plotlyjs=False, div_id=f"chart-{name}", config=config
    )
    return f'<div class="chart">{body}</div>'


def _cell(value: object) -> str:
    """Whole numbers get thousands separators; everything else prints as is."""
    if isinstance(value, int | float) and float(value).is_integer() and abs(value) >= 1000:
        return f"{int(value):,}"
    return str(value)


def _run_log_table(runs: pd.DataFrame) -> str:
    """The pipeline's own run log (ops.etl_runs) as an HTML table."""
    cols = {
        "run_id": "Run",
        "mode": "Mode",
        "status": "Status",
        "seconds": "Seconds",
        "events_extracted": "Web events extracted",
        "rows_rejected": "Rejected",
    }
    head = "".join(f"<th>{label}</th>" for label in cols.values())
    body = "".join(
        "<tr>" + "".join(f"<td>{html.escape(_cell(row[c]))}</td>" for c in cols) + "</tr>"
        for _, row in runs.iterrows()
    )
    return f'<table class="runs"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def build_html(kpi_dir: Path = EXPORT_DIR / "kpi", for_print: bool = False) -> str:
    """Render the case study as one HTML document."""
    k = charts.load_kpis(kpi_dir)
    h = charts.headline(k)
    figs = {
        name: _chart_html(name, fig, for_print) for name, fig in _figures(k, h, for_print).items()
    }
    if for_print:
        plotly_js = f'<script type="text/javascript">{plotly.offline.get_plotlyjs()}</script>'
    else:
        version = plotly.offline.get_plotlyjs_version()
        plotly_js = (
            f'<script src="https://cdn.plot.ly/plotly-{version}.min.js" charset="utf-8"></script>'
        )
    values = {
        "plotly_js": plotly_js,
        "pdf_name": PDF_NAME,
        "repo_url": REPO_URL,
        "linkedin_url": LINKEDIN_URL,
        "github_url": GITHUB_URL,
        "spend": charts.money(h.spend),
        "customers": f"{h.customers:,.0f}",
        "trials": f"{h.trials:,.0f}",
        "revenue": charts.money(h.revenue),
        "blended_cac": f"${h.blended_cac:,.0f}",
        "news_min": f"{h.newsletter_roas_min:.1f}",
        "news_max": f"{h.newsletter_roas_max:.1f}",
        "news_cac": f"${h.newsletter_cac:,.0f}",
        "meta_last": f"{h.meta_roas_last:.1f}",
        "meta_linear": f"{h.meta_roas_linear:.1f}",
        "meta_visit": f"{h.meta_visit_to_paid:.2f}%",
        "avg_visit": f"{h.avg_visit_to_paid:.2f}%",
        "meta_x": f"{h.avg_visit_to_paid / h.meta_visit_to_paid:.0f}",
        "li_cac": f"${h.linkedin_cac:,.0f}",
        "li_mrr": f"${h.linkedin_avg_mrr:,.0f}",
        "other_mrr": f"${h.other_paid_avg_mrr:,.0f}",
        "direct_first": f"{h.direct_first:.0f}",
        "direct_last": f"{h.direct_last:.0f}",
        "multi_session": f"{h.multi_session_pct:.0f}%",
        "multi_channel": f"{h.multi_channel_pct:.0f}%",
        "multi_device": f"{h.multi_device_pct:.0f}%",
        "best_campaign": html.escape(h.best_campaign),
        "best_campaign_roas": f"{h.best_campaign_roas:.1f}",
        "worst_campaign": html.escape(h.worst_campaign),
        "worst_campaign_roas": f"{h.worst_campaign_roas:.1f}",
        "peak_months": h.peak_months,
        "low_month": h.low_month,
        "run_seconds": f"{h.full_run_seconds:.0f}",
        "run_events": f"{h.full_run_events:,}",
        "run_rejected": f"{h.full_run_rejected:,}",
        "run_log": _run_log_table(k.runs),
        "body_class": "print" if for_print else "web",
        "mobile_js": "" if for_print else MOBILE_JS,
        **{f"chart_{name}": chart for name, chart in figs.items()},
    }
    return PAGE.substitute(values)


def find_browser() -> str | None:
    """Locate Chrome or Edge for printing the PDF."""
    if os.getenv("CHROME_PATH"):
        return os.environ["CHROME_PATH"]
    for candidate in BROWSER_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
        if found := shutil.which(candidate):
            return found
    return None


def print_pdf(html_text: str, pdf_path: Path) -> None:
    """Print HTML to PDF with headless Chrome/Edge, using a throwaway browser profile."""
    browser = find_browser()
    if browser is None:
        raise RuntimeError("Chrome or Edge not found; set CHROME_PATH or use --no-pdf")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "print.html"
        page.write_text(html_text, encoding="utf-8")
        subprocess.run(
            [
                browser,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--print-to-pdf-no-header",
                f"--user-data-dir={Path(tmp) / 'profile'}",
                f"--print-to-pdf={pdf_path}",
                "--virtual-time-budget=20000",
                page.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=180,
        )
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise RuntimeError(f"the browser did not write {pdf_path}")


def build_site(out_dir: Path = SITE_DIR, pdf: bool = True) -> list[Path]:
    """Write the web page (and the PDF) into out_dir. Returns the files written."""
    out_dir.mkdir(parents=True, exist_ok=True)
    index = out_dir / "index.html"
    index.write_text(build_html(), encoding="utf-8", newline="\n")
    written = [index]
    if pdf:
        pdf_path = out_dir / PDF_NAME
        print_pdf(build_html(for_print=True), pdf_path)
        written.append(pdf_path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the static case study (web page + PDF).")
    parser.add_argument("--no-pdf", action="store_true", help="skip the PDF")
    args = parser.parse_args()
    for path in build_site(pdf=not args.no_pdf):
        print(f"wrote {path.relative_to(PROJECT_ROOT)} ({path.stat().st_size / 1024:,.0f} KB)")


if __name__ == "__main__":
    main()
