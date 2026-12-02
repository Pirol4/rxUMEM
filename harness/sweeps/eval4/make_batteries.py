#!/usr/bin/env python3
"""Write the final battery h0-h11 (CLAUDE.md 22) as sweep files.

The advisor asked for (2026-12-02): the multiplicative policy (mimd-128,
fork 4b1610aa9) in place of the window policy, rxBisect's two NFs (NAT and a
load balancer, fork 122e2f3b7, l3fwd_nf.h), and ten runs of every cell, as
the rxBisect paper reports (trimmed mean of ten). Same testbed and layout as
eval3 (sm220u, 2 x 100 Gb/s, 8 queues per port on the NIC's socket, PORTS=2).

Systems: the five of eval3 with DAPHNE's new policy, plus the window policy
(dyn-128, the DAPHNE every earlier number measured) as its ablation:
  privring-1024, privring-128, shringfix-8, fill-128, mimd-128, dyn-128.
Every cell n = 10, the order shuffled per round with a fixed seed.

NF cost (CLAUDE.md 22.4): our C NAT / LB cost ~900 cycles per packet in
all (53 in the NF), FastClick's ~1,500 (rxBisect Fig. 3: its LB saturates 12
cores at 200 Gb/s of 1500 B), so every NF cell adds 32 random reads per
packet in 40 MiB (measured: ~1,500 cycles), FastClick's regime; h1 also runs
the lean NFs alone (cells natlean, lblean) as the reference.

NF traffic carries ~131 k flows per queue (2.1 M in all) through the NFs'
10 M-entry table: 512 source IPs per queue x 256 UDP source ports in the
spread profile, 64 x 2048 in the per-queue one (the trace). RSS hashes IPs
only, so the ports do not move packets between queues.

PCM is off wherever the result is loss or latency (its uncore reads interrupt
p1q7's lcore, CLAUDE.md 21.4-21.5) and on only for the DRAM / DDIO cells.

Usage: python3 harness/sweeps/eval4/make_batteries.py   (rewrites h*.txt here)
"""
import importlib.util
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "eval2_batteries", os.path.join(HERE, "..", "eval2", "make_batteries.py"))
eval2 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eval2)

LAT, WARM, MAWI = eval2.LAT, eval2.WARM, eval2.MAWI
line, weights, sizes = eval2.line, eval2.weights, eval2.sizes

N = 10
OFF = "pcm=off"
STALL = "p0q3"
TARGETS = "p0q3,p1q3"
SPORTS_SPREAD = "--sports 256"     # 4096 IPs / 8 queues x 256 = 131 k flows per queue
SPORTS_QUEUE = "--sports 2048"     # 64 IPs per queue x 2048

STATIC = ["privring-1024", "privring-128", "shringfix-8", "fill-128"]
SYS6 = [(s, s, "") for s in STATIC + ["mimd-128", "dyn-128"]]
SYS5 = [(s, s, "") for s in STATIC + ["mimd-128"]]
NFS = ("nat", "lb")
NF_WORK = "work=32"     # FastClick's per-packet cost (22.4)


def write(name, header, body):
    path = os.path.join(HERE, name)
    with open(path, "w") as f:
        f.write("".join("# %s\n" % h if h else "#\n" for h in header))
        f.write("#\n# Needs PORTS=2 and TGEN_MAC2 (run_eval.sh sets PORTS=2 for g* and h*).\n")
        f.write("#\n# label  system  window_ms  headroom_pct  options / extra rate_sweep.py args\n")
        f.write("\n".join(body) + "\n")
    runs = sum(1 for b in body if b and not b.startswith("#"))
    print("%-26s %4d runs" % (name, runs))
    return runs


def systems_rounds(battery, tests, systems, n=N):
    """tests: [(cell, options)]; systems: [(label name, system, extra options)]."""
    out = []
    for k in range(1, n + 1):
        order = [(cell, name, system, ("%s %s" % (opts, extra)).strip())
                 for cell, opts in tests for name, system, extra in systems]
        random.Random("%s-%d" % (battery, k)).shuffle(order)
        out.append("# round %d" % k)
        out += [line("%s_%s_%s_n%02d" % (battery, cell, name, k), system, options)
                for cell, name, system, options in order]
    return out


def nf_tests(opts, sports=SPORTS_SPREAD, lean=False):
    tests = [(nf, "nf=%s %s %s %s" % (nf, NF_WORK, opts, sports)) for nf in NFS]
    if lean:
        tests += [(nf + "lean", "nf=%s %s %s" % (nf, opts, sports)) for nf in NFS]
    return tests


def h0():
    tv = weights(0.0722)
    cells = [line("h0_bal_mimd-128", "mimd-128", "rates=98 duration=20 %s %s %s"
                  % (OFF, WARM, LAT))]
    cells += [line("h0_nat_%s" % s, s, "rates=98 duration=20 nf=nat %s %s %s %s"
                   % (SPORTS_SPREAD, OFF, WARM, LAT)) for s, _, _ in SYS6]
    cells += [
        line("h0_lb_mimd-128", "mimd-128", "rates=98 duration=20 nf=lb %s %s %s %s"
             % (SPORTS_SPREAD, OFF, WARM, LAT)),
        line("h0_len750_mimd-128", "mimd-128", "rates=98,98 duration=20 stall=%s:750:100 %s %s %s"
             % (STALL, OFF, WARM, LAT)),
        line("h0_pv2400_mimd-128", "mimd-128", "rates=98 duration=20 work=2 target=%s:2400 "
             "--queue-weights %s %s %s %s" % (TARGETS, tv, OFF, WARM, LAT)),
        line("h0_trace_lb_mimd-128", "mimd-128", "rates=98 duration=20 nf=lb --trace %s %s %s %s %s"
             % (MAWI, SPORTS_QUEUE, OFF, WARM, LAT)),
        line("h0_load_nat_mimd-128", "mimd-128", "rates=98,100 duration=20 nf=nat %s %s %s %s"
             % (SPORTS_SPREAD, OFF, WARM, LAT)),
    ]
    return write("h0_smoke.txt", [
        "Smoke of the final battery (~17 min), read before the rest: mimd-128 starts",
        "('multiplicative budgets' in the FILL-ring line, 'FILL mimd' lines at stop);",
        "NAT on every system and LB on mimd-128 print 'NF:' with 10 M entries and",
        "'NF lcore' lines with new_flows ~131 k per lcore; the 750 us stall's second",
        "window loses nothing on mimd-128 (period learnt ~200 ms); the slow target",
        "shows overload cuts; the trace runs with the LB; 98 then 100% with the NAT.",
    ], cells)


def h1():
    return write("h1_nf_balanced.txt", [
        "rxBisect Fig. 10: NAT and LB on all 16 cores at 2 x 98 Gb/s of 1500 B, 60 s",
        "after a 10 s warm-up, n = 10, PCM off: throughput, loss, latency per queue,",
        "ring occupancy, cycles per packet (Rx and NF). nat / lb: with FastClick's",
        "cost (32 reads); natlean / lblean: the C NFs alone.",
    ], systems_rounds("h1", nf_tests("rates=98 duration=60 %s %s %s" % (OFF, WARM, LAT),
                                     lean=True), SYS6))


def h2():
    return write("h2_nf_dram.txt", [
        "rxBisect Fig. 10d: memory bandwidth with NAT and LB at 2 x 98 Gb/s, 30 s,",
        "n = 10, pcm-memory on.",
    ], systems_rounds("h2", nf_tests("rates=98 duration=30 %s %s" % (WARM, LAT)), SYS6))


def h3():
    return write("h3_nf_ddio.txt", [
        "rxBisect Fig. 10e: DDIO hit rate with NAT and LB at 2 x 98 Gb/s, 30 s,",
        "n = 10, pcm-pcie on (the window policy left out: its working set is",
        "mimd-128's in balanced load).",
    ], systems_rounds("h3", nf_tests("rates=98 duration=30 pcm=pcie %s %s" % (WARM, LAT)), SYS5))


def h4():
    rates = "95,98,100"
    return write("h4_nf_load.txt", [
        "Latency against load with NAT and LB at %s%% of each port, 20 s each," % rates,
        "n = 10, PCM off: the saturated tail the window policy lost to the small",
        "static rings (CLAUDE.md 21.5) with the real NFs.",
    ], systems_rounds("h4", nf_tests("rates=%s duration=20 %s %s %s" % (rates, OFF, WARM, LAT)),
                      SYS6))


def h5():
    return write("h5_nf_trace.txt", [
        "rxBisect Fig. 16 without co-location: the MAWI trace's per-queue load and",
        "frame sizes (CAIDA is restricted) through NAT and LB, 60 s, n = 10, PCM off.",
    ], systems_rounds("h5", nf_tests("rates=98 duration=60 --trace %s --timeseries %s %s %s"
                                     % (MAWI, OFF, WARM, LAT), SPORTS_QUEUE), SYS6))


def h6():
    return write("h6_nf_stall.txt", [
        "A cold-core stall (1 ms every 100 ms on p0q3) under NAT and LB, 30 s, n = 10,",
        "PCM off: absorption and isolation (G2, G3) with the real NFs.",
    ], systems_rounds("h6", nf_tests("rates=98 duration=30 stall=%s:1000:100 %s %s %s"
                                     % (STALL, OFF, WARM, LAT)), SYS6))


def h7():
    systems = [(s, s, "") for s in ("privring-256", "privring-2048", "mimd-1024")]
    return write("h7_nf_ringsize.txt", [
        "rxBisect Fig. 13: ring size with NAT and LB at 2 x 98 Gb/s, 30 s, n = 10,",
        "PCM off. privRing at 256 and 2048 (128 and 1024 are h1's); DAPHNE with an",
        "entitlement of 1024 per queue (8192 credits per port, budgets up to the",
        "ring of 1024; mimd-128 is h1's): the posted working set should not follow.",
    ], systems_rounds("h7", nf_tests("rates=98 duration=30 %s %s %s" % (OFF, WARM, LAT)), systems))


def h8():
    tests = [("len%d" % us, "rates=98 duration=30 stall=%s:%d:100 %s %s %s"
              % (STALL, us, OFF, WARM, LAT)) for us in (750, 2000)]
    return write("h8_stall_len.txt", [
        "Plain l3fwd, cold-core stall of 750 us and 2 ms every 100 ms on p0q3 (g9),",
        "n = 10, PCM off: the stall curve's two claims (lossless to 750 us; loss at",
        "2 ms against the static rings) under the multiplicative policy.",
    ], systems_rounds("h8", tests, SYS6))


def h9():
    tv = weights(0.0722)
    tests = [("pv%d" % a, "rates=98 duration=30 work=2 target=%s:%d --queue-weights %s %s %s %s"
              % (TARGETS, a, tv, OFF, WARM, LAT)) for a in (1600, 4800)]
    tests.append(("switch", "rates=98 duration=40 work=2 target=%s:800 --queue-weights %s "
                  "--schedule switch:20:%s --timeseries %s %s %s"
                  % (TARGETS, tv, weights(1), OFF, WARM, LAT)))
    return write("h9_overload.txt", [
        "rxBisect Fig. 14 and the load switch (g10): target p0q3 and p1q3 at 1,600",
        "and 4,800 reads per packet, and both switching to their full share with",
        "800 reads at 20 s, n = 10, PCM off: overload halving against the window",
        "policy's drop to the floor.",
    ], systems_rounds("h9", tests, SYS6))


def h10():
    body = systems_rounds("h10", [("bal", "rates=98 duration=60 %s %s" % (WARM, LAT))], SYS6)
    body += ["# DDIO, plain l3fwd"]
    body += systems_rounds("h10", [("ddio", "rates=98 duration=30 pcm=pcie %s %s"
                                    % (WARM, LAT))], SYS5)
    return write("h10_plain.txt", [
        "Plain l3fwd balanced at 2 x 98 Gb/s (g1, g2), n = 10: posted buffers, DRAM",
        "(pcm-memory, 60 s), cycles, then the DDIO hit rate (pcm-pcie, 30 s): the",
        "paper's summary table under the multiplicative policy.",
    ], body)


def h11():
    f = 0.40
    w = 7 * f / (1 - f)
    tests = [("tv40", "rates=98 duration=30 work=2 --queue-weights %s --queue-sizes %s %s %s %s"
              % (weights(w), sizes(60), OFF, WARM, LAT))]
    return write("h11_traffic_var.txt", [
        "rxBisect Fig. 15 (g13): 40% of each port's packets to its queue 3 as 64 B",
        "frames, the rest 1500 B, n = 10, PCM off.",
    ], systems_rounds("h11", tests, SYS6))


# run_eval.sh all5 runs them in this order: the rxBisect comparison with the
# NFs first, then the synthetic experiments the paper already has.
ALL5 = (h1, h6, h4, h5, h2, h3, h9, h8, h10, h7, h11)


def main():
    total = h0()
    for battery in ALL5:
        total += battery()
    print("%-26s %4d runs" % ("total", total))


if __name__ == "__main__":
    main()
