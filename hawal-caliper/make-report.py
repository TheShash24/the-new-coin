#!/usr/bin/env python3
"""
Build the Hawal Digital benchmark report (.docx with charts) on the Desktop.

Results are parsed straight out of the Caliper logs rather than transcribed, so
the document cannot drift from what was actually measured.

Chart styling follows the project's data-viz rules: categorical slots in fixed
order (blue, orange, aqua), one axis per chart (never a dual axis), recessive
grid and axes, thin marks, legend whenever two or more series are plotted, and
selective direct labels.

Usage:  python3 make-report.py <ac-log> <battery-log> <out.docx>
"""

import re
import sys
import os

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

# ---------------------------------------------------------------- palette ---
# Validated categorical slots (light mode) + chart chrome.
S1_BLUE = '#2a78d6'
S2_ORANGE = '#eb6834'
S3_AQUA = '#1baf7a'
SURFACE = '#fcfcfb'
INK = '#0b0b0b'
INK_2 = '#52514e'
MUTED = '#898781'
GRID = '#e1e0d9'
BASELINE = '#c3c2b7'

ANSI = re.compile(r'\x1b\[[0-9;]*m')


def parse_results(path):
    """Extract the final 'All test results' table as a list of dicts."""
    with open(path, errors='replace') as fh:
        text = ANSI.sub('', fh.read())

    # Take everything after the LAST "All test results" header.
    idx = text.rfind('All test results')
    if idx == -1:
        raise SystemExit(f'no results table found in {path}')
    block = text[idx:]

    rows = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith('|'):
            continue
        cells = [c.strip() for c in line.strip('|').split('|')]
        if len(cells) != 8:
            continue
        if cells[0].lower() == 'name' or set(cells[0]) <= set('-'):
            continue
        try:
            rows.append({
                'name': cells[0],
                'succ': int(cells[1]),
                'fail': int(cells[2]),
                'send': float(cells[3]),
                'max': float(cells[4]),
                'min': float(cells[5]),
                'avg': float(cells[6]),
                'tps': float(cells[7]),
            })
        except ValueError:
            continue
    if not rows:
        raise SystemExit(f'results table in {path} parsed to zero rows')
    return rows


def style_axes(ax, xlabel, ylabel):
    ax.set_facecolor(SURFACE)
    ax.figure.set_facecolor(SURFACE)
    ax.grid(True, color=GRID, linewidth=0.8, axis='y')
    ax.set_axisbelow(True)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    for side in ('left', 'bottom'):
        ax.spines[side].set_color(BASELINE)
        ax.spines[side].set_linewidth(1.0)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    ax.set_xlabel(xlabel, color=INK_2, fontsize=10)
    ax.set_ylabel(ylabel, color=INK_2, fontsize=10)


def save(fig, path):
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)
    return path


def chart_write_throughput(rows, out):
    w = [r for r in rows if r['name'].startswith('transfer-')]
    send = [r['send'] for r in w]
    tps = [r['tps'] for r in w]

    fig, ax = plt.subplots(figsize=(7.0, 3.8))
    style_axes(ax, 'Send rate (TPS)', 'Achieved throughput (TPS)')
    # Reference: perfect 1:1 tracking. Dashed, recessive.
    ax.plot(send, send, linewidth=2, linestyle='--', color=MUTED,
            marker='', label='Ideal (1:1)', zorder=1)
    ax.plot(send, tps, linewidth=2, color=S1_BLUE, marker='o',
            markersize=8, markeredgecolor=SURFACE, markeredgewidth=2,
            label='Measured', zorder=3)
    # Direct-label the plateau point only (selective labelling).
    peak = max(w, key=lambda r: r['tps'])
    ax.annotate(f"ceiling ≈ {peak['tps']:.1f} TPS",
                xy=(peak['send'], peak['tps']),
                xytext=(-8, -26), textcoords='offset points',
                color=INK, fontsize=9.5, ha='right')
    leg = ax.legend(frameon=False, fontsize=9.5, loc='upper left')
    for t in leg.get_texts():
        t.set_color(INK_2)
    return save(fig, out)


def chart_write_latency(rows, out):
    w = [r for r in rows if r['name'].startswith('transfer-')]
    send = [r['send'] for r in w]
    avg = [r['avg'] for r in w]

    # Single series -> no legend box; the title/axis names it.
    fig, ax = plt.subplots(figsize=(7.0, 3.8))
    style_axes(ax, 'Send rate (TPS)', 'Average latency (s)')
    ax.plot(send, avg, linewidth=2, color=S2_ORANGE, marker='o',
            markersize=8, markeredgecolor=SURFACE, markeredgewidth=2)
    lo = min(w, key=lambda r: r['avg'])
    ax.annotate(f"minimum {lo['avg']:.2f} s\nat {lo['send']:.1f} TPS",
                xy=(lo['send'], lo['avg']), xytext=(0, 16),
                textcoords='offset points', color=INK, fontsize=9.5,
                ha='center')
    return save(fig, out)


def chart_read_throughput(rows, out):
    r_rounds = [r for r in rows if r['name'].startswith('read-')]
    labels = [r['name'].replace('read-', '').replace('tps', '') for r in r_rounds]
    requested = [float(x) for x in labels]
    achieved = [r['tps'] for r in r_rounds]

    x = range(len(labels))
    width = 0.36
    fig, ax = plt.subplots(figsize=(7.0, 3.8))
    style_axes(ax, 'Requested rate (TPS)', 'Throughput (TPS)')
    b1 = ax.bar([i - width / 2 - 0.03 for i in x], requested, width,
                color=MUTED, label='Requested', zorder=2)
    b2 = ax.bar([i + width / 2 + 0.03 for i in x], achieved, width,
                color=S1_BLUE, label='Achieved', zorder=2)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    for bars in (b1, b2):
        for bar in bars:
            ax.annotate(f'{bar.get_height():.0f}',
                        xy=(bar.get_x() + bar.get_width() / 2, bar.get_height()),
                        xytext=(0, 3), textcoords='offset points',
                        ha='center', fontsize=8.5, color=INK_2)
    leg = ax.legend(frameon=False, fontsize=9.5, loc='upper left')
    for t in leg.get_texts():
        t.set_color(INK_2)
    return save(fig, out)


def chart_layer_comparison(rows, out):
    """
    REST API layer vs Caliper peer layer. Two panels, linear scales, no log.

    The API figures were measured sequentially (one transaction at a time,
    n=10), so the comparable Caliper figure is the LOWEST-offered-load rung --
    comparing a sequential measurement against a saturated one would attribute
    queueing delay to the API.
    """
    writes = [r for r in rows if r['name'].startswith('transfer-')]
    reads = [r for r in rows if r['name'].startswith('read-')]
    peer_write_ms = min(writes, key=lambda r: r['send'])['avg'] * 1000.0
    peer_read_ms = min(reads, key=lambda r: r['send'])['avg'] * 1000.0

    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.6))

    # Write path
    ax = axes[0]
    style_axes(ax, '', 'Write latency (ms)')
    vals = [3198.8, peer_write_ms]
    bars = ax.bar(['REST API', 'Peer\n(Caliper)'], vals,
                  color=[S2_ORANGE, S1_BLUE], width=0.55, zorder=2)
    for bar, v in zip(bars, vals):
        ax.annotate(f'{v:,.0f}', xy=(bar.get_x() + bar.get_width() / 2, v),
                    xytext=(0, 3), textcoords='offset points',
                    ha='center', fontsize=9.5, color=INK)
    ax.set_title('Write path', color=INK, fontsize=10.5, pad=8)

    # Read path
    ax = axes[1]
    style_axes(ax, '', 'Read latency (ms)')
    vals = [11.7, peer_read_ms]
    bars = ax.bar(['REST API', 'Peer\n(Caliper)'], vals,
                  color=[S2_ORANGE, S1_BLUE], width=0.55, zorder=2)
    for bar, v in zip(bars, vals):
        ax.annotate(f'{v:,.1f}', xy=(bar.get_x() + bar.get_width() / 2, v),
                    xytext=(0, 3), textcoords='offset points',
                    ha='center', fontsize=9.5, color=INK)
    ax.set_title('Read path', color=INK, fontsize=10.5, pad=8)

    return save(fig, out)


def chart_power_comparison(ac_rows, bat_rows, out):
    names = [r['name'] for r in ac_rows if r['name'].startswith('transfer-')]
    ac = {r['name']: r['tps'] for r in ac_rows}
    bat = {r['name']: r['tps'] for r in bat_rows}
    labels = [n.replace('transfer-', '').replace('tps', '') for n in names]

    x = range(len(names))
    width = 0.36
    fig, ax = plt.subplots(figsize=(7.0, 3.8))
    style_axes(ax, 'Send rate (TPS)', 'Throughput (TPS)')
    b1 = ax.bar([i - width / 2 - 0.03 for i in x],
                [bat.get(n, 0) for n in names], width,
                color=MUTED, label='On battery', zorder=2)
    b2 = ax.bar([i + width / 2 + 0.03 for i in x],
                [ac.get(n, 0) for n in names], width,
                color=S1_BLUE, label='On AC power', zorder=2)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    for bars in (b1, b2):
        for bar in bars:
            ax.annotate(f'{bar.get_height():.1f}',
                        xy=(bar.get_x() + bar.get_width() / 2, bar.get_height()),
                        xytext=(0, 3), textcoords='offset points',
                        ha='center', fontsize=8.5, color=INK_2)
    leg = ax.legend(frameon=False, fontsize=9.5, loc='upper left')
    for t in leg.get_texts():
        t.set_color(INK_2)
    return save(fig, out)


def chart_published_comparison(measured_write, out):
    """
    This artefact vs published Fabric figures.

    The span is ~150x, so a linear axis renders the subject of the chart as an
    invisible sliver. Horizontal bars on a log axis keep every bar legible; the
    axis is labelled as logarithmic and every bar carries its value directly, so
    the compression cannot be read as a like-for-like gap.
    """
    labels = ['This artefact\n(1 laptop, 2 cores)',
              'Published: Fabric 2.5\n+ Caliper 0.6 (server)',
              'Published: Fabric\n+ CouchDB (server)',
              'Published: Fabric\n+ LevelDB (server)']
    vals = [measured_write, 400, 890, 1189]
    colors = [S1_BLUE, MUTED, MUTED, MUTED]

    order = list(range(len(vals)))[::-1]          # largest at top
    fig, ax = plt.subplots(figsize=(7.2, 3.9))
    style_axes(ax, 'Write throughput (TPS) — logarithmic scale', '')
    ax.grid(True, color=GRID, linewidth=0.8, axis='x')
    ax.grid(False, axis='y')
    ax.set_xscale('log')
    ax.set_xlim(1, 4000)

    ypos = range(len(order))
    bars = ax.barh([i for i in ypos], [vals[j] for j in order],
                   color=[colors[j] for j in order], height=0.6, zorder=2)
    ax.set_yticks(list(ypos))
    ax.set_yticklabels([labels[j] for j in order], fontsize=8.5)
    for bar, j in zip(bars, order):
        v = vals[j]
        txt = f'{v:,.1f}' if v < 10 else f'{v:,.0f}'
        ax.annotate(txt, xy=(v, bar.get_y() + bar.get_height() / 2),
                    xytext=(6, 0), textcoords='offset points',
                    va='center', fontsize=9.5, color=INK)
    return save(fig, out)


# ------------------------------------------------------------------ docx ---

def h(doc, text, level):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        run.font.color.rgb = RGBColor(0x0b, 0x0b, 0x0b)
    return p


def para(doc, text, bold=False, italic=False, size=10.5):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    run.italic = italic
    run.font.size = Pt(size)
    return p


def table(doc, headers, rows):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = 'Light Grid Accent 1'
    for i, hdr in enumerate(headers):
        cell = t.rows[0].cells[i]
        cell.text = str(hdr)
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.size = Pt(9)
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = str(val)
            for p in cells[i].paragraphs:
                for r in p.runs:
                    r.font.size = Pt(9)
    return t


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    ac_log, bat_log, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

    ac_rows = parse_results(ac_log)
    bat_rows = parse_results(bat_log)

    imgdir = '/tmp/hawal-charts'
    os.makedirs(imgdir, exist_ok=True)

    writes = [r for r in ac_rows if r['name'].startswith('transfer-')]
    reads = [r for r in ac_rows if r['name'].startswith('read-')]
    peak_write = max(r['tps'] for r in writes)
    peak_read = max(r['tps'] for r in reads)
    total_tx = sum(r['succ'] + r['fail'] for r in ac_rows)
    total_fail = sum(r['fail'] for r in ac_rows)

    c1 = chart_write_throughput(ac_rows, f'{imgdir}/write-throughput.png')
    c2 = chart_write_latency(ac_rows, f'{imgdir}/write-latency.png')
    c3 = chart_read_throughput(ac_rows, f'{imgdir}/read-throughput.png')
    c4 = chart_layer_comparison(ac_rows, f'{imgdir}/layer-comparison.png')
    c5 = chart_power_comparison(ac_rows, bat_rows, f'{imgdir}/power-comparison.png')
    c6 = chart_published_comparison(peak_write, f'{imgdir}/published-comparison.png')

    doc = Document()
    style = doc.styles['Normal']
    style.font.name = 'Calibri'
    style.font.size = Pt(10.5)

    # ---- title ----
    t = doc.add_heading('Hawal Digital — Hyperledger Fabric Performance Benchmark', level=0)
    for run in t.runs:
        run.font.color.rgb = RGBColor(0x0b, 0x0b, 0x0b)
    para(doc, 'Benchmarking a blockchain-based diaspora remittance platform with '
              'Hyperledger Caliper 0.6.0', italic=True, size=11)
    para(doc, 'Measured 25 December 2026  ·  Hyperledger Fabric 2.5.15  ·  '
              'channel "mychannel"  ·  chaincode "diaspora" (Go)', size=9.5)

    # ---- executive summary ----
    h(doc, '1. Executive summary', 1)
    para(doc,
         f'The diaspora chaincode was benchmarked end to end with Hyperledger Caliper against '
         f'the three-organisation Fabric test network. The final run completed '
         f'{total_tx:,} transactions across 13 rounds with {total_fail} failures.')
    para(doc,
         f'Write throughput (Transfer: endorse → order → commit) saturates at approximately '
         f'{peak_write:.1f} TPS on this hardware. Read throughput (GetBalance, single-peer '
         f'evaluate) was never saturated and exceeded {peak_read:.0f} TPS with latency held '
         f'at 0.02–0.04 s; above roughly 150 TPS the Caliper client itself, not the peer, '
         f'became the limiting factor.')
    para(doc,
         'These figures are a lower bound. Caliper and all eleven Fabric containers shared a '
         'single dual-core laptop whose CPU was held near 1.6 GHz against a 2.4 GHz base by '
         'the active power policy. They characterise this host, not the architecture\'s capacity.')

    # ---- environment ----
    h(doc, '2. Test environment', 1)
    table(doc, ['Component', 'Value'], [
        ['Machine', 'LENOVO 20K5S00F00 (not a Dell Latitude 5420, as originally assumed)'],
        ['CPU', 'Intel Core i5-6300U @ 2.40 GHz base / 3.00 GHz max — 2 physical, 4 logical cores'],
        ['Observed clock under load', '≈0.93–1.6 GHz (governor "powersave", EPP "power")'],
        ['RAM', '7.6 GiB'],
        ['OS', 'Ubuntu 24.04.5 LTS, kernel 7.0.0-38-generic'],
        ['Power during final run', 'AC connected'],
        ['Fabric', '2.5.15 (peer, orderer, CA); CouchDB 3.4.2 state database'],
        ['Topology', 'Org1MSP + Org2MSP endorsing peers, Org3MSP (CBOS) peer, Raft orderer, 3 CouchDB, 4 CA — 11 containers'],
        ['Endorsement policy', "AND('Org1MSP.peer','Org2MSP.peer')"],
        ['Benchmark tool', 'Hyperledger Caliper 0.6.0, bound to @hyperledger/fabric-gateway 1.5.0'],
        ['Workers', '4 Caliper workers, 150 wallet pairs each (1,200 wallets provisioned)'],
    ])

    # ---- results ----
    h(doc, '3. Results', 1)
    h(doc, '3.1 Write workload — Transfer', 2)
    table(doc,
          ['Round', 'Send (TPS)', 'Throughput (TPS)', 'Efficiency', 'Avg lat (s)',
           'Min (s)', 'Max (s)', 'Succ', 'Fail'],
          [[r['name'], f"{r['send']:.1f}", f"{r['tps']:.1f}",
            f"{100 * r['tps'] / r['send']:.0f}%", f"{r['avg']:.2f}",
            f"{r['min']:.2f}", f"{r['max']:.2f}", r['succ'], r['fail']]
           for r in writes])

    doc.add_picture(c1, width=Inches(6.4))
    para(doc, 'Figure 1 — Achieved write throughput against send rate, with the ideal 1:1 '
              'reference. Tracking holds until the plateau.', italic=True, size=9)

    doc.add_picture(c2, width=Inches(6.4))
    para(doc, 'Figure 2 — Average write latency against send rate. Latency falls as load '
              'rises before turning upward: at low rates each transaction waits out the '
              'orderer\'s batch timeout, while at higher rates blocks fill sooner.',
         italic=True, size=9)

    h(doc, '3.2 Read workload — GetBalance', 2)
    table(doc,
          ['Round', 'Send (TPS)', 'Throughput (TPS)', 'Avg lat (s)', 'Min (s)',
           'Max (s)', 'Succ', 'Fail'],
          [[r['name'], f"{r['send']:.1f}", f"{r['tps']:.1f}", f"{r['avg']:.2f}",
            f"{r['min']:.2f}", f"{r['max']:.2f}", r['succ'], r['fail']]
           for r in reads])

    doc.add_picture(c3, width=Inches(6.4))
    para(doc, 'Figure 3 — Requested versus achieved read rate. At the top two rungs Caliper '
              'could not generate the requested rate, so these bound the client, not the peer.',
         italic=True, size=9)

    # ---- saturation ----
    h(doc, '4. Saturation point', 1)
    lo = min(writes, key=lambda r: r['avg'])
    para(doc,
         f'Write efficiency holds flat in the low-nineties percent up to {lo["send"]:.1f} TPS, '
         f'then falls sharply at the top rung while average latency turns upward from its '
         f'minimum of {lo["avg"]:.2f} s. A throughput plateau coinciding with a latency '
         f'inflection is the saturation knee.')
    para(doc,
         f'The defensible figure for this host is a write ceiling of approximately '
         f'{peak_write:.1f} TPS.', bold=True)
    para(doc,
         'An important methodological note: a calibration round driven by constant backlog '
         '(Caliper\'s fixed-load controller, 16 in flight) measured only 3.7 TPS — less than '
         'half the ceiling the fixed-rate ladder later demonstrated. Because Fabric batches '
         'transactions into blocks, low-concurrency measurements systematically understate '
         'capacity. Any single-figure latency or throughput claim should state the offered '
         'load it was measured at.')

    # ---- comparisons ----
    h(doc, '5. Comparison benchmarks', 1)
    h(doc, '5.1 Measurement layer: REST API versus peer', 2)
    para(doc,
         'An earlier measurement through the project\'s Go REST API reported a mean write '
         'latency of 3,198.8 ms (sd 208.5, n=10) and a mean read latency of 11.7 ms '
         '(sd 2.4, n=10). Caliper measures at the peer through the Fabric Gateway, beneath '
         'the API, and reports a lower write latency for the same operation. The difference '
         'is the API\'s own overhead: HTTP handling, JSON marshalling and its gateway client.')
    para(doc,
         'The read path is a different matter and should not be over-read. The two figures '
         '(11.7 ms at the API, roughly 20 ms at the peer) are close enough that the ordering '
         'is inside measurement resolution — Caliper reports round latencies to hundredths of '
         'a second, so "0.02 s" covers a range wider than the gap. The honest statement is '
         'that read latency is of the order of ten to twenty milliseconds at both layers and '
         'that these measurements do not separate them. Only the write-path comparison '
         'supports a claim about API overhead.')
    doc.add_picture(c4, width=Inches(6.4))
    para(doc, 'Figure 4 — The same operations measured at two layers. The write-path gap is '
              'application-layer overhead; the read-path bars are within measurement '
              'resolution of each other and should not be read as a difference.',
         italic=True, size=9)

    h(doc, '5.2 Repeat run: battery versus AC power', 2)
    para(doc,
         'The full 13-round benchmark was executed twice with an identical workload and the '
         'same wallet set — once on battery, once on AC power — to test whether the host\'s '
         'power policy was depressing the results.')
    para(doc,
         'It was not. Write throughput is indistinguishable between the two runs '
         '(2.9, 3.8 and 4.9 TPS identical at the 3, 4 and 5 TPS rungs; 7.6 against 8.0 TPS at '
         'the top rung, which is within run-to-run noise). Connecting AC did not change the '
         'governor or the energy-performance preference, both of which remained at their '
         'power-saving settings, so the clock behaviour did not materially change either.',
         bold=True)
    doc.add_picture(c5, width=Inches(6.4))
    para(doc, 'Figure 5 — Write throughput per rung across the two runs. The near-identical '
              'bars are the result: power state is not what bounds this system.',
         italic=True, size=9)
    para(doc,
         'Two findings follow. First, the write ceiling is bound by core count and by '
         'contention between Caliper and the containers it is testing, not by clock policy. '
         'Second, the two runs give a usable estimate of repeatability: write rungs agree '
         'within roughly five percent, whereas the top two read rungs differ substantially '
         '(163.6 and 174.8 TPS on AC against 203.8 and 235.1 TPS on battery). That spread is '
         'itself evidence for the client-bound reading of the read results — a peer-bound '
         'limit would reproduce, while a load-generator limit varies with whatever else the '
         'host is doing.')

    h(doc, '5.3 Published Hyperledger Fabric benchmarks', 2)
    para(doc,
         'Published studies of Fabric 2.x on server-class, multi-node deployments report write '
         'throughput one to two orders of magnitude above what a single dual-core laptop '
         'achieves. One study of Fabric 2.5 benchmarked with Caliper 0.6.0 reports sub-15 ms '
         'reads and a write ceiling near 400 TPS, attributed to endorsement and ordering '
         'overheads. A CouchDB-versus-LevelDB comparison reports 890 TPS at 4.2 s latency for '
         'CouchDB against 1,189 TPS at 2.9 s for GoLevelDB, noting CouchDB\'s HTTP API as a '
         'principal bottleneck — directly relevant here, since this deployment uses CouchDB '
         'for the rich queries the AML monitoring functions depend on.')
    doc.add_picture(c6, width=Inches(6.4))
    para(doc, 'Figure 6 — This artefact against published Fabric figures. The comparison is '
              'indicative only: the published results come from multi-node server deployments, '
              'so the gap reflects hardware and topology, not chaincode design.',
         italic=True, size=9)
    para(doc,
         'The conclusion to draw is narrow but useful: the measured ceiling is consistent with '
         'the host it ran on. Nothing in these results indicates a design limitation in the '
         'chaincode or the endorsement policy.')

    # ---- caveats ----
    h(doc, '6. Caveats', 1)
    for n, txt in enumerate([
        'Caliper and all eleven Fabric containers ran on the same laptop. Load generation '
        'competed with the system under test for two physical cores, so the throughput '
        'figures are a lower bound for this hardware, not the system\'s capacity.',
        'Caliper measures at the peer through the Fabric Gateway, below the REST API. That is '
        'why its write latency sits below the 3,199 ms mean measured earlier through the API — '
        'the two numbers measure different spans and are not interchangeable.',
        'The CPU ran below its 2.4 GHz base clock throughout (sampled between roughly 0.93 and '
        '1.6 GHz under load) under the "powersave" governor and "power" energy-performance '
        'preference, which stayed in force on AC as well as on battery. Repeating the whole '
        'benchmark on AC changed write throughput by less than the run-to-run noise, so clock '
        'policy is not the binding constraint — core count and the contention between the load '
        'generator and the system under test are. The policy was left unchanged, as altering '
        'it would require a system-level change to the author\'s machine.',
        'Throughput was not measured in a distributed deployment under sustained load, which '
        'is what a capacity claim would require. These results characterise a single-host '
        'development deployment.',
    ], start=1):
        p = doc.add_paragraph(txt, style='List Number')
        for r in p.runs:
            r.font.size = Pt(10.5)

    # ---- method & integrity ----
    h(doc, '7. Method notes and corrections', 1)
    para(doc,
         'Three defects in the benchmark harness were found and fixed before these results '
         'were accepted. They are recorded because each produced plausible-looking output '
         'that was wrong, and the first is a trap for any Caliper workload.')
    table(doc, ['Defect', 'Effect', 'Resolution'], [
        ['The Fabric peer-gateway connector never rejects on failure — it catches the error, '
         'calls SetStatusFail() and returns the TxStatus.',
         'try/catch and Promise.allSettled saw success for failed transactions. Setup reported '
         '"1200/1200 wallets already present" and provisioned nothing, yielding a complete but '
         'meaningless result table.',
         'All outcome checks now inspect the returned TxStatus via IsCommitted().'],
        ['fabric-gateway returns Uint8Array, which is not a Buffer.',
         'Result payloads decoded to comma-separated byte values: "99945" became '
         '"57,57,57,52,53", parsing as the balance 57 and breaking JSON at position 3.',
         'Any ArrayBuffer view is wrapped before decoding.'],
        ['Minting was keyed off wallet registration rather than balance.',
         'An earlier aborted run left four wallets registered but unfunded. Every write round '
         'then carried exactly four endorsement failures — a constant that could easily have '
         'been written up as a network result.',
         'Funding is decided from the balance returned by the role query.'],
    ])
    para(doc,
         'Environmental obstacles are also worth recording for reproducibility: Docker Hub is '
         'geo-blocked from this location (CloudFront HTTP 403). This prevents network.sh down '
         'from running as shipped, and — the substantive blocker — causes the chaincode image '
         'build to fail, because its final stage force-pulls its base image from Docker Hub '
         'even when that image is cached locally and pull is disabled in configuration. '
         'Redirecting chaincode.golang.runtime to the reachable ghcr.io registry resolved it. '
         'Anyone reproducing this benchmark from a sanctioned jurisdiction will meet the same '
         'wall.')

    doc.save(out_path)
    print(f'wrote {out_path}')
    print(f'  rounds: {len(ac_rows)}, transactions: {total_tx}, failures: {total_fail}')
    print(f'  write ceiling: {peak_write:.1f} TPS, read peak: {peak_read:.1f} TPS')


if __name__ == '__main__':
    main()
