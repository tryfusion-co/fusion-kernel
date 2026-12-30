#!/bin/bash
# The ring reset of our igc patches on a stand-in for the card (igc-rings.c says what that proves and what not).
# Needs the patched source, so it runs after a build (ci/runner-build.sh):
#
#   tests/igc-rings.sh LINUX_TREE       a tree with patches/series applied
#
# It then plants one fault after another in a copy of the driver, and each must be found.
. "$(dirname "$0")/lib.sh"
D=$(realpath "$1")/drivers/net/ethernet/intel/igc
FN="igc_disable_tx_ring_hw igc_disable_rx_ring_hw igc_wait_ring_hw_stopped igc_stop_rx_ring igc_stop_tx_ring
 igc_disable_rx_ring igc_disable_tx_ring igc_configure_tx_ring igc_configure_tx igc_enable_rx_ring igc_enable_tx_ring
 igc_free_tx_resources igc_free_all_tx_resources igc_clean_all_tx_rings igc_clean_all_rx_rings
 igc_disable_all_tx_rings_hw igc_set_queue_napi igc_up igc_down igc_rd32 igc_get_tx_ring igc_flush_tx_descriptors
 igc_xdp_xmit igc_clean_tx_irq"
try() { # try DIR: build the driver in DIR with the stand-in and run it
  local d=$1 f; mkdir "$d/t"; cp "$R/tests/igc-rings.c" "$d/igc_regs.h" "$d/igc_xdp.c" "$d/t/"
  grep -E '^#define IGC_[RT]XDCTL_' "$d/igc.h" > "$d/t/igc_dctl.h"
  sed -n '/^enum igc_ring_flags_t {/,/^};/p' "$d/igc.h" > "$d/t/igc_flags.h"
  : > "$d/t/igc.h"; : > "$d/t/igc_xdp.h"; mkdir -p "$d/t/linux" "$d/t/net"; : > "$d/t/linux/if_vlan.h"; : > "$d/t/net/xdp_sock_drv.h"
  for f in $FN; do   # prototypes first: their order in the file is not ours
    awk -v f="$f" '!on && /^[a-z]/ && index($0, f "(") {on = 1; s = ""} on && !b {s = s $0 "\n"}
      on && /;$/ && !b {on = 0} on && /^{/ {b = 1; sub(/{\n$/, "", s); printf "%s;\n", s; exit}' "$d/igc_main.c"
  done > "$d/t/driver.inc"
  for f in $FN; do
    awk -v f="$f" '!on && /^[a-z]/ && index($0, f "(") {on = 1; s = ""} on {s = s $0 "\n"}
      on && !b && /;$/ {on = 0} on && /^{/ {b = 1} on && /^}/ {printf "%s\n", s; exit}' "$d/igc_main.c"
  done >> "$d/t/driver.inc"
  cc -std=gnu11 -O1 -Wall -Wno-unused-function -Wno-address -I"$d/t" -o "$d/t/run" "$d/t/igc-rings.c" > "$d/t/cc.log" 2>&1 || { tail -20 "$d/t/cc.log"; return 3; }
  timeout 60 "$d/t/run"
}
cp -r "$D" "$T/good"; try "$T/good" > "$T/out"; ok $? 0 "the driver as patched"; cat "$T/out"
# plant NAME FILE PYTHON-EXPRESSION TEXT: the text must be among the faults found
plant() {
  local d=$T/f$RANDOM$RANDOM; cp -r "$D" "$d"
  python3 -I - "$d/$2" "$3" <<'P' || { ok "not planted" planted "$1"; return; }
import re, sys
p, (a, b) = sys.argv[1], eval(sys.argv[2])
s = open(p).read(); n = s.replace(a, b, 1); assert n != s, a
open(p, "w").write(n)
P
  try "$d" > "$d.out" 2>&1; ok $? 1 "$1: is found"
  ok "$(grep -c "FAIL.*$4" "$d.out" | sed 's/[1-9][0-9]*/yes/')" yes "$1: by '$4'"; rm -rf "$d"
}
plant "a queue that does not stop is no error" igc_main.c '("return -ETIMEDOUT;", "return 0;")' "freed while the queue runs"
plant "no napi_enable before igc_down" igc_xdp.c '("while (i-- > first)", "while (0)")' "waits forever"
plant "a ring is cleaned before all have stopped" igc_xdp.c '("err = igc_stop_tx_ring(adapter->tx_ring[i]);", "err = igc_stop_tx_ring(adapter->tx_ring[i]);\n\t\tif (!err)\n\t\t\tigc_clean_rx_ring(adapter->rx_ring[i]);")' "empty ring"
plant "always a reset" igc_xdp.c '("if (!err) {\n\t\tfor", "if (0) {\n\t\tfor")' "without need"
plant "a card that is gone is waited for" igc_main.c '(" ||\n\t\t    IGC_REMOVED(READ_ONCE(hw->hw_addr))", "")' "waits for it"
plant "descriptors freed all the same" igc_main.c '("\t\ttx_ring->desc = NULL;\n\t}", "\t}")' "descriptors freed while"
plant "the flag goes first" igc_main.c '("\t/* disable the queue */\n\twr32(IGC_TXDCTL", "\tclear_bit(IGC_RING_FLAG_TX_DISABLED, &ring->flags);\n\twr32(IGC_TXDCTL")' "behind the tail"
plant "the flag goes before the queue is on" igc_main.c '("\twr32(IGC_TXDCTL(reg_idx), txdctl);", "\tclear_bit(IGC_RING_FLAG_TX_DISABLED, &ring->flags);\n\twr32(IGC_TXDCTL(reg_idx), txdctl);")' "tail of a queue that is off is written"
plant "the flag stays" igc_main.c '("clear_bit(IGC_RING_FLAG_TX_DISABLED, &ring->flags);", "")' "after the next open"
plant "the send ring's own NAPI is forgotten" igc_xdp.c '("if (adapter->tx_ring[i]->q_vector == adapter->rx_ring[i]->q_vector)", "if (1)")' "separate vectors.*send buffers freed while the NAPI runs"
plant "a shared NAPI is taken twice" igc_xdp.c '("if (adapter->tx_ring[i]->q_vector == adapter->rx_ring[i]->q_vector)", "if (0)")' "shared vectors.*waits forever"
plant "the send ring's own NAPI is not enabled for igc_down" igc_xdp.c '("while (i-- > first)\n\t\tigc_xdp_napi_enable(adapter, i);", "while (i-- > first)\n\t\tnapi_enable(igc_xdp_rx_napi(adapter, i));")' "separate vectors.*waits forever"
plant "the send ring's own NAPI is not kicked" igc_xdp.c '("if (tx_napi)\n\t\tnapi_schedule(tx_napi);", "")' "separate vectors.*not kicked"
plant "no read back before the flag" igc_main.c '("\t */\n\twrfl();\n\n\t/* Only now", "\t */\n\n\t/* Only now")' "setup is under way"
plant "the pool is unmapped when the wakeup fails" igc_xdp.c '("igc_xdp_start_queues(adapter, queue_id, queue_id + 1, down);", "igc_xdp_start_queues(adapter, queue_id, queue_id + 1, down);\n\tif (needs_reset && igc_xsk_wakeup(ndev, queue_id, XDP_WAKEUP_RX)) {\n\t\txsk_pool_dma_unmap(pool, IGC_RX_DMA_ATTR);\n\t\treturn -ENETDOWN;\n\t}")' "removal begins: pool unmapped while its queue runs"
plant "a poll wakes a closed queue" igc_main.c '("\t\t    !test_bit(IGC_RING_FLAG_TX_DISABLED, &tx_ring->flags) &&\n", "")' "closed queue is woken"
end
