# Pump.fun 6H Paper Sprint (Dec 15)

[![make.fun bounty](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/Vins1206/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/Vins1206/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-15-9d39e815)

A make.fun bounty entry: a deterministic, paper-money-only trading
bot for the `pumpfun-replay` template (`agent-fun/replay/v2`,
newline JSON on stdin/stdout, pure Python stdlib, no network).

Strategy: momentum scalp — 0.03 SOL entries into fresh coins with
real buy flow and reserves, exited by take-profit, stop-loss,
trailing stop, or a 20-minute time stop. No randomness and no wall
clock, so two executions produce identical action logs.

## Run

The harness drives it: `python3 main.py` reads hello/batch/done
lines on stdin and replies once per batch on stdout.
