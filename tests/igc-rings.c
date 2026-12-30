// SPDX-License-Identifier: GPL-2.0-only
/* The driver's own ring reset code on a stand-in for the card. tests/igc-rings.sh takes the functions out of
 * the patched igc_main.c (driver.inc), and igc_xdp.c whole, and compiles them with this file.
 *
 * What stands in: queues with an enable bit, a head and a tail; four with one vector (NAPI) for the receive and the
 * send ring of a pair, or two with a vector for each ring, as igc_set_flag_queue_pairs() does it. A queue that is told
 * to stop stops at once, or, when stuck[] says so, only when the MAC is reset. At every register access, sleep and
 * unlock, step() lets "another CPU" act: it may send one packet with the driver's igc_xdp_xmit(), on a queue that is
 * being changed. A register write counts as under way until the next read.
 *
 * It fails when a buffer is freed while its queue or its NAPI runs, when a NAPI is disabled twice, runs on an empty
 * ring or is not kicked once, when the adapter is reset without need, when the tail of a queue that is off, or whose
 * setup is still under way, is written, and when a packet the driver took is left behind the tail. It is one thread
 * and no card: it says nothing about real DMA, timing or memory order. */
#include <errno.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32; typedef uint64_t u64; typedef int32_t s32;
#define __iomem
#define __must_check __attribute__((warn_unused_result))
#define unlikely(x) (x)
#define likely(x) (x)
#define BIT(n) (1UL << (n))
#define GENMASK(h, l) (((~0U) >> (31 - (h))) & (~0U << (l)))
#define FIELD_PREP(m, v) (((u32)(v) << __builtin_ctz(m)) & (m))
#define READ_ONCE(x) (x)
#define wmb() do { } while (0)
#define xchg(p, v) ({ __typeof__(*(p)) old_ = *(p); *(p) = (v); old_; })
enum { Q = 4, COUNT = 256, DESC = 16 };	/* Q: the most queues, and the vectors */
enum { ETH_DATA_LEN = 1500, ETH_FRAME_LEN = 1514, VLAN_HLEN = 4 };
enum { XDP_XMIT_FLUSH = 1, XDP_XMIT_FLAGS_MASK = 1, XDP_WAKEUP_RX = 1, IGC_RX_DMA_ATTR = 0 };
enum { __IGC_RESETTING, __IGC_DOWN };
enum { NETDEV_QUEUE_TYPE_RX, NETDEV_QUEUE_TYPE_TX };
#define IGC_FLAG_NEED_LINK_UPDATE BIT(9)
#define IGC_FLAG_VLAN_PROMISC BIT(15)
#include "igc_regs.h"
#include "igc_dctl.h"	/* the bits of RXDCTL and TXDCTL, from igc.h */
#include "igc_flags.h"	/* enum igc_ring_flags_t, from igc.h */
#define IGC_RCTL_EN 2
#define IGC_TCTL_EN 2

struct netdev_queue { bool locked, stopped; };
struct net_device { unsigned int mtu; bool running, carrier; struct netdev_queue q[Q]; };
struct napi_struct { bool on; int kicks; };
struct bpf_prog { int x; };
struct netlink_ext_ack { int x; };
struct xsk_buff_pool { bool mapped; };
struct xdp_frame { int x; };
struct device { int x; };
struct pci_dev { struct device dev; };
struct igc_adapter;
struct igc_ring;
struct igc_q_vector { struct igc_adapter *adapter; struct napi_struct napi; struct { struct igc_ring *ring; u16 work_limit; } rx, tx; };
struct igc_ring {
	struct igc_q_vector *q_vector; struct net_device *netdev; struct device *dev;
	void *tx_buffer_info, *desc; unsigned long flags; void *tail; u64 dma; u32 size;
	u16 count; u8 queue_index, reg_idx; u16 next_to_use, next_to_clean; struct xsk_buff_pool *xsk_pool; bool empty;
	int tx_syncp; struct { int restart_queue; } tx_stats; bool oper_gate_closed;
};
struct igc_hw { u8 *hw_addr; struct { bool get_link_status; } mac; };
struct igc_adapter {
	struct net_device *netdev; struct pci_dev *pdev; unsigned long state; unsigned int flags;
	unsigned int num_tx_queues, num_rx_queues, num_q_vectors; struct igc_q_vector *q_vector[Q];
	struct igc_ring *tx_ring[Q], *rx_ring[Q]; struct bpf_prog *xdp_prog; u8 *io_addr; struct igc_hw hw;
	int tx_timeout_factor, watchdog_timer, phy_info_timer, stats64_lock, watchdog_task; u16 link_speed, link_duplex; void *msix_entries;
	struct { struct { bool pmac_enabled; } mmsv; } fpe;
};

/* The card */
static u8 regs[0x20000] __attribute__((aligned(8)));
static bool rx_runs[Q], tx_runs[Q], stuck_rx[Q], stuck_tx[Q], under_way[Q], gone;
static int resets, link_cuts;
/* One case */
static struct net_device ndev; static struct pci_dev pdev; static struct igc_adapter ad;
static struct igc_q_vector qv[Q]; static struct igc_ring txr[Q], rxr[Q]; static struct xsk_buff_pool pool, *pools[Q];
static int nq, now, send_at, send_cpu, remove_at, taken, fails, passed, freed_desc; static bool separate, in_step;
static const char *name; static jmp_buf out;

static void fail(const char *what)
{
	static char seen[64][200]; static int n; char s[200];

	fails++;
	snprintf(s, sizeof(s), "%s: %s", name, what);
	for (int i = 0; i < n; i++)
		if (!strcmp(seen[i], s))
			return;
	if (n < 64)
		strcpy(seen[n++], s);
	printf("FAIL %s (send at step %d)\n", s, send_at);
}

static int igc_xdp_xmit(struct net_device *dev, int num_frames, struct xdp_frame **frames, u32 flags);
static void step(void)
{
	struct xdp_frame f, *fp = &f;

	if (in_step)
		return;
	in_step = true;
	for (int i = 0; i < nq; i++)
		if (rxr[i].q_vector->napi.on && rxr[i].empty)
			fail("NAPI runs on an empty ring");
	if (now == remove_at)	/* igc_remove() does this without RTNL */
		ad.state |= BIT(__IGC_DOWN);
	/* The CPU of queue send_cpu sends; when the lock is taken it waits, so it goes at the next step */
	if (now++ >= send_at && !taken && !ndev.q[send_cpu].locked && send_at >= 0) {
		if (igc_xdp_xmit(&ndev, 1, &fp, XDP_XMIT_FLUSH) == 1)
			taken = 1;
		else
			send_at = -1;	/* refused, and the sender knows it */
	}
	in_step = false;
}

static void writel(u32 v, void *p)
{
	u32 off = (u8 *)p - regs;

	step();
	memcpy(p, &v, 4);
	for (int i = 0; i < Q; i++) {
		if (off == IGC_TDT(i) && in_step && !tx_runs[i])
			fail("the tail of a queue that is off is written");
		if (off == IGC_TDT(i) && in_step && under_way[i])
			fail("the tail is written while the setup is under way");
		if (!in_step && (off == IGC_TDT(i) || off == IGC_TXDCTL(i)))
			under_way[i] = true;
		if (off == IGC_RXDCTL(i))
			rx_runs[i] = (v & IGC_RXDCTL_QUEUE_ENABLE) || (rx_runs[i] && stuck_rx[i]);
		if (off == IGC_TXDCTL(i))
			tx_runs[i] = (v & IGC_TXDCTL_QUEUE_ENABLE) || (tx_runs[i] && stuck_tx[i]);
	}
	step();
}

static u32 readl(void *p)
{
	u32 v, off = (u8 *)p - regs;

	step();
	if (!in_step)
		memset(under_way, 0, sizeof(under_way));
	if (gone)
		return ~0U;
	memcpy(&v, p, 4);
	for (int i = 0; i < Q; i++) {
		if (off == IGC_RXDCTL(i))
			v = (v & ~IGC_RXDCTL_QUEUE_ENABLE) | (rx_runs[i] ? IGC_RXDCTL_QUEUE_ENABLE : 0);
		if (off == IGC_TXDCTL(i))
			v = (v & ~IGC_TXDCTL_QUEUE_ENABLE) | (tx_runs[i] ? IGC_TXDCTL_QUEUE_ENABLE : 0);
	}
	return v;
}

/* The kernel */
#define netdev_err(d, ...) ((void)(d), (void)snprintf(NULL, 0, __VA_ARGS__))
#define netdev_warn_once netdev_err
#define WARN(c, ...) ((void)(c))
#define NL_SET_ERR_MSG_MOD(e, m) ((void)(e))
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define test_bit(n, p) (!!(*(p) & BIT(n)))
#define set_bit(n, p) ((void)(*(p) |= BIT(n)))
#define clear_bit(n, p) ((void)(*(p) &= ~BIT(n)))
#define test_and_set_bit(n, p) ({ bool o_ = test_bit(n, p); set_bit(n, p); o_; })
#define smp_processor_id() send_cpu
#define usleep_range(a, b) step()
#define spin_lock(l) ((void)(l))
#define spin_unlock(l) ((void)(l))
#define timer_delete_sync(t) ((void)(t))
#define schedule_work(w) ((void)(w))
#define local_bh_disable() do { } while (0)
#define local_bh_enable() do { } while (0)
#define netdev_priv(d) (&ad)
#define netif_running(d) ((d)->running)
#define netif_carrier_ok(d) ((d)->carrier)
#define netif_trans_update(d) ((void)(d))
#define netif_device_detach(d) ((void)(d))
#define txq_trans_cond_update(q) ((void)(q))
#define netif_queue_set_napi(d, i, t, n) ((void)(n))
#define pci_device_is_present(p) (!gone)
#define pci_channel_offline(p) (gone)
#define bpf_prog_put(p) ((void)(p))
#define xdp_features_set_redirect_target(d, x) ((void)(d))
#define xdp_features_clear_redirect_target(d) ((void)(d))
#define xsk_pool_get_rx_frame_size(p) 2048
#define vfree(p) ((void)(p))
#define ethtool_mmsv_stop(m) ((void)(m))
static struct netdev_queue *netdev_get_tx_queue(struct net_device *d, int i) { return &d->q[i]; }
static struct netdev_queue *txring_txq(const struct igc_ring *r) { return netdev_get_tx_queue(r->netdev, r->queue_index); }
static void __netif_tx_lock(struct netdev_queue *q, int cpu) { (void)cpu; if (q->locked) fail("lock taken twice"); q->locked = true; }
static void __netif_tx_unlock(struct netdev_queue *q) { q->locked = false; step(); }
static void __netif_tx_lock_bh(struct netdev_queue *q) { __netif_tx_lock(q, 1); }
static void __netif_tx_unlock_bh(struct netdev_queue *q) { __netif_tx_unlock(q); }
static void netif_tx_stop_queue(struct netdev_queue *q) { q->stopped = true; }
static void netif_tx_wake_queue(struct netdev_queue *q) { q->stopped = false; step(); }
static void netif_tx_stop_all_queues(struct net_device *d) { for (int i = 0; i < Q; i++) d->q[i].stopped = true; }
static void netif_tx_start_all_queues(struct net_device *d) { for (int i = 0; i < Q; i++) d->q[i].stopped = false; }
static void netif_carrier_off(struct net_device *d) { d->carrier = false; link_cuts++; }
static void napi_disable(struct napi_struct *n)
{
	step();
	if (!n->on) { fail("napi_disable() waits forever"); in_step = false; longjmp(out, 1); }
	n->on = false;
}
static void napi_enable(struct napi_struct *n) { if (n->on) fail("napi_enable() twice"); n->on = true; step(); }
static void napi_schedule(struct napi_struct *n) { n->kicks++; if (!n->on) fail("NAPI kicked while off"); }
static int xsk_pool_dma_map(struct xsk_buff_pool *p, struct device *d, int a) { (void)d; (void)a; p->mapped = true; return 0; }
static void xsk_pool_dma_unmap(struct xsk_buff_pool *p, int a)
{
	(void)a; p->mapped = false;
	for (int i = 0; i < Q; i++)
		if (pools[i] == p && (rx_runs[i] || tx_runs[i]))
			fail("pool unmapped while its queue runs");
}
static struct xsk_buff_pool *xsk_get_pool_from_qid(struct net_device *d, u16 q) { (void)d; return pools[q]; }
static void dma_free_coherent(struct device *d, u32 size, void *desc, u64 dma)
{
	(void)d; (void)size; (void)desc;
	if (tx_runs[dma])
		fail("descriptors freed while the queue runs");
	freed_desc++;
}

/* The driver: small parts that stand in */
#define igc_xdp_is_enabled(a) (!!(a)->xdp_prog)
union igc_adv_tx_desc { u8 b[DESC]; struct { u32 pad[3], status; } wb; }; union igc_adv_rx_desc { u8 b[DESC]; };
void igc_down(struct igc_adapter *adapter);
void igc_up(struct igc_adapter *adapter);
int igc_xsk_wakeup(struct net_device *dev, u32 queue_id, u32 flags);
int igc_xdp_set_prog(struct igc_adapter *adapter, struct bpf_prog *prog, struct netlink_ext_ack *extack);
int igc_xdp_setup_pool(struct igc_adapter *adapter, struct xsk_buff_pool *pool, u16 queue_id);
int igc_xsk_wakeup(struct net_device *dev, u32 queue_id, u32 flags)
{
	(void)dev; (void)flags;
	return test_bit(__IGC_DOWN, &ad.state) || !rxr[queue_id].xsk_pool ? -ENETDOWN : 0;
}
static void igc_ptp_suspend(struct igc_adapter *a) { (void)a; }
static void igc_irq_disable(struct igc_adapter *a) { (void)a; }
static void igc_irq_enable(struct igc_adapter *a) { (void)a; }
static void igc_update_stats(struct igc_adapter *a) { (void)a; }
static void igc_configure_msix(struct igc_adapter *a) { (void)a; }
static void igc_assign_vector(struct igc_q_vector *q, int v) { (void)q; (void)v; }
static void igc_reset(struct igc_adapter *a)
{
	(void)a; resets++;
	for (int i = 0; i < Q; i++)
		rx_runs[i] = tx_runs[i] = stuck_rx[i] = stuck_tx[i] = false;
}
static struct xsk_buff_pool *igc_get_xsk_pool(struct igc_adapter *a, struct igc_ring *r)
{
	return a->xdp_prog && test_bit(IGC_RING_FLAG_AF_XDP_ZC, &r->flags) ? pools[r->queue_index] : NULL;
}
void igc_clean_rx_ring(struct igc_ring *r)
{
	if (rx_runs[r->queue_index])
		fail("receive buffers freed while the queue runs");
	if (r->q_vector->napi.on)
		fail("receive buffers freed while the NAPI runs");
	r->empty = true;
}
void igc_clean_tx_ring(struct igc_ring *r)
{
	if (tx_runs[r->queue_index])
		fail("send buffers freed while the queue runs");
	if (r->q_vector->napi.on)
		fail("send buffers freed while the NAPI runs");
	if (r->next_to_use)
		taken = -1;	/* freed with the ring, as any reset does */
	r->next_to_use = 0;
}
static void igc_configure_rx_ring(struct igc_adapter *adapter, struct igc_ring *r)
{
	struct igc_hw *hw = &adapter->hw;

	r->xsk_pool = igc_get_xsk_pool(adapter, r);
	wr32(IGC_RXDCTL(r->reg_idx), 0);
	wr32(IGC_RXDCTL(r->reg_idx), IGC_RXDCTL_QUEUE_ENABLE);
}
static int igc_desc_unused(struct igc_ring *r) { return r->count - 1; }
static void igc_alloc_rx_buffers(struct igc_ring *r, int n) { (void)n; r->empty = false; }
static void igc_alloc_rx_buffers_zc(struct igc_ring *r, int n) { (void)n; r->empty = false; }
static int igc_xdp_init_tx_descriptor(struct igc_ring *r, struct xdp_frame *f) { (void)f; r->next_to_use++; return 0; }
static void igc_configure_tx(struct igc_adapter *adapter);
static void igc_configure(struct igc_adapter *a)
{
	igc_configure_tx(a);
	for (int i = 0; i < nq; i++) {
		igc_configure_rx_ring(a, &rxr[i]);
		igc_alloc_rx_buffers(&rxr[i], 0);
	}
}
/* What igc_clean_tx_irq() needs */
enum { IGC_TX_BUFFER_TYPE_SKB, IGC_TX_BUFFER_TYPE_XDP, IGC_TX_BUFFER_TYPE_XSK, ETHTOOL_MMSV_LD_SENT_VERIFY_MPACKET };
enum { HZ = 100, jiffies = 0, DESC_NEEDED = 21, IGC_TXD_STAT_DD = 1, IGC_STATUS_TXOFF = 0x10 };
struct igc_tx_buffer {
	union igc_adv_tx_desc *next_to_watch; int type, bytecount, gso_segs; bool xsk_pending_ts; long time_stamp; void *skb, *xdpf;
};
#define IGC_TX_DESC(r, i) (&((union igc_adv_tx_desc *)(r)->desc)[i])
#define cpu_to_le32(x) (x)
#define smp_rmb() do { } while (0)
#define smp_mb() do { } while (0)
#define prefetch(p) ((void)(p))
#define time_after(a, b) ((a) > (b))
#define igc_fpe_is_pmac_enabled(a) false
#define igc_fpe_transmitted_smd_v(d) false
#define ethtool_mmsv_event_handle(m, e) ((void)(m))
#define xdp_return_frame(f) ((void)(f))
#define napi_consume_skb(s, b) ((void)(s))
#define igc_unmap_tx_buffer(d, b) ((void)(b))
#define dma_unmap_len(b, l) 0
#define netdev_tx_completed_queue(q, n, b) ((void)(q))
#define igc_update_tx_stats(q, n, b) ((void)(q))
#define xsk_tx_completed(p, n) ((void)(p))
#define xsk_uses_need_wakeup(p) false
#define xsk_set_tx_need_wakeup(p) ((void)(p))
#define igc_xdp_xmit_zc(r) ((void)(r))
#define u64_stats_update_begin(s) ((void)(s))
#define u64_stats_update_end(s) ((void)(s))
#define netif_stop_subqueue(d, i) netif_tx_stop_queue(&(d)->q[i])
#define netif_wake_subqueue(d, i) netif_tx_wake_queue(&(d)->q[i])
#define __netif_subqueue_stopped(d, i) ((d)->q[i].stopped)
#include "driver.inc"
#include "igc_xdp.c"

static void open_all(void)
{
	for (int i = 0; i < nq; i++)
		txr[i].desc = regs;
	igc_up(&ad);
	ndev.running = ndev.carrier = true;	/* the watchdog finds the link */
}

static void fresh(int at)
{
	memset(regs, 0, sizeof(regs)); memset(&ndev, 0, sizeof(ndev)); memset(&ad, 0, sizeof(ad));
	memset(qv, 0, sizeof(qv)); memset(txr, 0, sizeof(txr)); memset(rxr, 0, sizeof(rxr)); memset(pools, 0, sizeof(pools));
	memset(rx_runs, 0, Q); memset(tx_runs, 0, Q); memset(stuck_rx, 0, Q); memset(stuck_tx, 0, Q);
	memset(under_way, 0, Q); in_step = gone = false; send_at = remove_at = -1; nq = separate ? 2 : Q;
	ndev.mtu = 1500; ad.netdev = &ndev; ad.pdev = &pdev; ad.hw.hw_addr = ad.io_addr = regs; ad.msix_entries = regs;
	ad.num_tx_queues = ad.num_rx_queues = nq; ad.num_q_vectors = Q;
	for (int i = 0; i < Q; i++) {
		struct igc_ring r = { .q_vector = &qv[i], .netdev = &ndev, .dev = &pdev.dev, .dma = i, .count = COUNT,
				      .size = COUNT * DESC, .queue_index = i, .reg_idx = i };
		txr[i] = rxr[i] = r;
		qv[i].adapter = &ad; ad.q_vector[i] = &qv[i];
		if (i >= nq)
			continue;
		if (separate)
			txr[i].q_vector = &qv[nq + i];
		rxr[i].q_vector->rx.ring = &rxr[i]; txr[i].q_vector->tx.ring = &txr[i];
		ad.tx_ring[i] = &txr[i]; ad.rx_ring[i] = &rxr[i];
	}
	open_all();
	now = taken = resets = link_cuts = freed_desc = 0; send_at = at; send_cpu = 0;
}

static void healthy(int want_resets)
{
	u32 tail;

	if (resets != want_resets || link_cuts != want_resets)
		fail(want_resets ? "no reset of the adapter" : "a reset, or a link drop, without need");
	if (ad.state & ~(remove_at >= 0 ? BIT(__IGC_DOWN) : 0))
		fail("the adapter is still down or resetting");
	for (int i = 0; i < Q; i++)
		if (!qv[i].napi.on)
			fail("a NAPI is left off");
	for (int i = 0; i < nq; i++) {
		if (!rx_runs[i] || !tx_runs[i])
			fail("a queue is left off");
		if (ndev.q[i].stopped || ndev.q[i].locked || test_bit(IGC_RING_FLAG_TX_DISABLED, &txr[i].flags))
			fail("a send queue is left closed");
		memcpy(&tail, regs + IGC_TDT(i), 4);
		if (tail != txr[i].next_to_use)
			fail("a packet the driver took waits behind the tail");
	}
}

enum { PROG_ON, PROG_OFF, POOL_ON, POOL_OFF, OPS };
static const char *const op_name[] = { "program on", "program off", "pool on", "pool off" };
static struct bpf_prog prog;
static int change(int op)
{
	switch (op) {
	case PROG_ON: return igc_xdp_set_prog(&ad, &prog, NULL);
	case PROG_OFF: return igc_xdp_set_prog(&ad, NULL, NULL);
	case POOL_ON: pools[1] = &pool; return igc_xdp_setup_pool(&ad, &pool, 1);
	default: { int err = igc_xdp_setup_pool(&ad, NULL, 1); pools[1] = NULL; return err; }
	}
}

/* One change, with queue BAD - 1 stuck (sending, or receiving), and one packet sent at step AT on queue CPU; or, with
 * REMOVE, the driver's igc_remove() begins at step AT. */
static bool one(int op, int bad, bool tx, int cpu, bool remove, int at)
{
	static char s[200]; int before = fails;

	snprintf(s, sizeof(s), "%s, %s vectors, %s%s", op_name[op], separate ? "separate" : "shared", !bad ? "all queues stop" :
		 tx ? "a send queue does not stop" : "a receive queue does not stop", remove ? ", removal begins" : "");
	name = s;
	if (setjmp(out))
		return false;
	fresh(-1);
	for (int o = PROG_ON; o < op; o++)	/* what comes before it */
		if ((op == PROG_OFF || o != PROG_OFF) && change(o))
			fail("setup");
	for (int i = 0; i < Q; i++)
		qv[i].napi.kicks = 0;
	now = taken = resets = link_cuts = 0; send_cpu = cpu; *(remove ? &remove_at : &send_at) = at;
	if (bad)
		(tx ? stuck_tx : stuck_rx)[bad - 1] = true;
	if (change(op))
		fail("the change was refused");
	ndev.carrier = true;
	in_step = true;
	healthy(!!bad);
	for (int i = op >= POOL_ON; i < (op >= POOL_ON ? 2 : nq); i++)
		if (rxr[i].q_vector->napi.kicks != 1 || txr[i].q_vector->napi.kicks != 1)
			fail("a NAPI is not kicked, or twice");
	if (op == POOL_ON && !pool.mapped)
		fail("the pool is in use and not mapped");
	in_step = false;
	if (remove && op == POOL_ON && (change(POOL_OFF) || pool.mapped))	/* unregister_netdev() comes to this */
		fail("the pool stays when the driver goes");
	passed += fails == before;
	return now > at;	/* more steps to send at */
}

static void all_changes(void)
{
	for (int op = 0; op < OPS; op++)
		for (int bad = 0; bad <= nq; bad++)
			for (int tx = 0; tx < 2; tx++) {
				int cpu = op >= POOL_ON;	/* a pool goes to queue 1, and only that is stopped */

				if (op >= POOL_ON && bad && bad != 2)
					continue;
				for (int at = 0; one(op, bad, tx, cpu, false, at); at++)
					;
				for (int at = 0; one(op, bad, tx, cpu, true, at); at++)
					;
			}
}

/* A NAPI finds a packet done after its queue was closed. It must leave the queue stopped; whoever opens it wakes it. */
static void late_poll(void)
{
	static struct igc_tx_buffer b[COUNT]; static union igc_adv_tx_desc d[COUNT]; int before = fails;

	name = "a poll after the queue was closed";
	if (setjmp(out))
		return;
	fresh(-1);
	txr[1].tx_buffer_info = b; txr[1].desc = d; txr[1].q_vector->tx.work_limit = 128;
	b[0].next_to_watch = d; b[0].gso_segs = 1; d[0].wb.status = IGC_TXD_STAT_DD;
	if (igc_stop_tx_ring(&txr[1]))
		fail("setup");
	igc_clean_tx_irq(txr[1].q_vector, 64);
	if (txr[1].next_to_clean != 1)
		fail("the poll did nothing");
	if (!ndev.q[1].stopped)
		fail("a closed queue is woken");
	igc_enable_tx_ring(&txr[1]);
	healthy(0);
	passed += fails == before;
}

int main(void)
{
	for (int i = 0; i < 2; i++) {
		separate = i;
		fresh(-1);
		all_changes();
		late_poll();
	}
	separate = false;

	name = "down and up";
	if (!setjmp(out)) {
		int before = fails;

		fresh(-1);
		igc_down(&ad);
		igc_free_all_tx_resources(&ad);
		if (freed_desc != Q)
			fail("descriptors not freed");
		open_all();
		now = taken = 0; send_at = 0; step();
		if (taken != 1)
			fail("nothing goes out by XDP after the next open");
		resets = link_cuts = 0;
		healthy(0);
		passed += fails == before;
	}
	name = "close, and the reset did not stop a queue";
	if (!setjmp(out)) {
		int before = fails;

		fresh(-1);
		igc_down(&ad);
		tx_runs[2] = stuck_tx[2] = true;
		igc_free_all_tx_resources(&ad);
		if (freed_desc != Q - 1 || txr[2].desc)
			fail("want one ring of descriptors leaked");
		passed += fails == before;
	}
	name = "the card is gone from the bus";
	if (!setjmp(out)) {
		int before = fails;

		fresh(-1);
		gone = true;
		memset(rx_runs, 0, Q); memset(tx_runs, 0, Q);
		change(PROG_ON);
		if (resets || link_cuts || now > 200)
			fail("waits for it, or resets it");
		passed += fails == before;
	}
	printf("%d cases passed, %d faults\n", passed, fails);
	return fails || passed < 100;
}
