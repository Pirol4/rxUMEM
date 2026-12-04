#!/usr/bin/env python3
"""Latency CDFs of the final battery (CLAUDE.md 22), from TRex's HDR histograms.

For every cell (battery and variable) one figure with two panels per role:
the CDF (linear, the body) and the CCDF on a log scale (P(latency > t), the
tail down to 1e-5). Each system's curve pools the histograms of all its runs
(n = 10) and of all the queues in the role:
  all        every queue (TRex's aggregate stream set)
  special    the stalled or target queue(s): h6, h8 (p0q3), h9, h11 (p0q3, p1q3)
  bystander  every other queue
Batteries without a special queue get the "all" panels only.

Usage:
  python3 analysis/eval4_cdf.py <data dir with dut_exp/ and tgen_exp/> --out docs/eval4/cdf
Needs hdrhistogram and matplotlib. Also writes cdf_percentiles.csv (p50 ...
p99.999 and max per cell, role and system).
"""
import argparse
import collections
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_report as er  # noqa: E402

from hdrh.histogram import HdrHistogram  # noqa: E402

PCTS = (50, 90, 99, 99.9, 99.99, 99.999)
ROLE_TITLE = {"all": "all queues", "special": "stalled / target queue",
              "bystander": "other queues"}


def pooled(encoded):
    hist = HdrHistogram(1, 10 * 1000 * 1000, 3)
    for e in encoded:
        hist.add(HdrHistogram.decode(e))
    return hist


def curve(hist):
    total = hist.get_total_count()
    xs, cdf = [], []
    for it in hist.get_recorded_iterator():
        xs.append(it.value_iterated_to)
        cdf.append(it.total_count_to_this_value / total)
    return xs, cdf


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("data")
    parser.add_argument("--out", required=True)
    parser.add_argument("--battery", nargs="*")
    args = parser.parse_args()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    records = er.windows(er.read_csv_rows(args.data), er.read_details(args.data),
                         er.read_summaries(args.data), {}, {})
    records = [r for r in records if r["battery"].startswith("h")
               and (not args.battery or r["battery"] in args.battery)]
    groups = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in records:
        if "hdrh" in r:
            groups[(r["battery"], str(r["x"]))][r["system"]].append(r)
    os.makedirs(args.out, exist_ok=True)
    rows = []
    for (battery, x), by_system in sorted(groups.items(),
                                          key=lambda k: (er.battery_rank(k[0][0]), k[0][1])):
        has_special = any(r["hdrh"]["special"] for runs in by_system.values() for r in runs)
        roles = ["special", "bystander"] if has_special else ["all"]
        fig, axes = plt.subplots(len(roles), 2, figsize=(10, 3.4 * len(roles)),
                                 constrained_layout=True, squeeze=False)
        for i, role in enumerate(roles):
            ax_cdf, ax_tail = axes[i]
            hi = 0
            for system in sorted(by_system, key=er.system_rank):
                runs = by_system[system]
                hist = pooled([e for r in runs for e in r["hdrh"][role]])
                if not hist.get_total_count():
                    continue
                xs, cdf = curve(hist)
                color, marker = er.style(system)
                label = "%s (n=%d)" % (system, len(runs))
                ax_cdf.plot(xs, cdf, color=color, lw=1.5, label=label)
                ax_tail.plot(xs, [max(1 - c, 1e-7) for c in cdf], color=color, lw=1.5,
                             label=label)
                hi = max(hi, hist.get_value_at_percentile(99.9))
                row = {"battery": battery, "x": x, "role": role, "system": system,
                       "runs": len(runs), "samples": hist.get_total_count(),
                       "max_us": hist.get_max_value()}
                row.update({"p%g_us" % p: hist.get_value_at_percentile(p) for p in PCTS})
                rows.append(row)
            ax_cdf.set_xlim(0, hi * 1.1 if hi else None)
            ax_cdf.set_ylim(0, 1.01)
            ax_cdf.set_xlabel("latency (us)")
            ax_cdf.set_ylabel("CDF")
            ax_tail.set_yscale("log")
            ax_tail.set_ylim(1e-6, 1.1)
            ax_tail.set_xscale("log")
            ax_tail.set_xlabel("latency (us)")
            ax_tail.set_ylabel("fraction slower (CCDF)")
            for ax in (ax_cdf, ax_tail):
                ax.grid(alpha=0.3)
            ax_cdf.set_title("%s %s: %s" % (battery, x, ROLE_TITLE[role]), loc="left",
                             fontsize=10)
            ax_cdf.legend(frameon=False, fontsize=7, loc="lower right")
        name = "%s_%s" % (battery, x.replace(".", "_"))
        for ext in ("png", "pdf"):
            fig.savefig(os.path.join(args.out, "%s.%s" % (name, ext)), dpi=130)
        plt.close(fig)
    with open(os.path.join(args.out, "cdf_percentiles.csv"), "w", newline="") as f:
        fields = ["battery", "x", "role", "system", "runs", "samples"] + \
                 ["p%g_us" % p for p in PCTS] + ["max_us"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print("wrote %d figures and cdf_percentiles.csv to %s" % (len(groups), args.out))


if __name__ == "__main__":
    main()
