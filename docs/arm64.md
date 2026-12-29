# arm64: what this kernel is for, and what it is not for yet

The arm64 kernel comes from Debian's general config. It is meant for machines that start through **UEFI
and GRUB** and describe themselves with ACPI: Ampere servers and virtual machines. It stays a candidate
until a stress run on such a machine passes.

It carries the same three `igc` patches. The driver has no code of its own for any architecture, so they
apply unchanged.

## Banana Pi R4 Lite: not supported

Checked in the source of Linux 7.3.3 and 7.3.11 (search for `mt7987` in the whole tree, then each driver's
`of_device_id` table). What the board carries comes from [OpenWrt's board file](https://github.com/openwrt/openwrt/blob/f911c2dc4427b01221ca2a4c24551740185970d6/target/linux/mediatek/dts/mt7987a-bananapi-bpi-r4-lite.dts)
and the chip's `mt7987.dtsi` beside it; OpenWrt has support for this board in its own patches. The board has a MediaTek **MT7987A** ([vendor's
page](https://docs.banana-pi.org/en/BPI-R4_Lite/BananaPi_BPI-R4_Lite)). Linux 7.3.3 names MT7987 in two
drivers only: the random number generator (`drivers/char/hw_random/mtk-rng.c`) and the temperature sensor
(`drivers/thermal/mediatek/lvts_thermal.c`). Its relative MT7988 (Banana Pi R4) is supported much further,
which is easy to mistake for this one.

| Needed | In 7.3.3 | Missing |
|---|---|---|
| Device tree | `arch/arm64/boot/dts/mediatek/` has `mt7988a-bananapi-bpi-r4*`; nothing for MT7987 | the chip's `.dtsi` and the board's `.dts` |
| Clocks | `drivers/clk/mediatek/clk-mt7981-*`, `-mt7986-*`, `-mt7988-*` | a driver for MT7987; almost all else waits for it |
| Pins | `drivers/pinctrl/mediatek/pinctrl-mt7981.c`, `-mt7986.c`, `-mt7988.c` | a driver for MT7987 |
| Ethernet (the ports) | `drivers/net/ethernet/mediatek/mtk_eth_soc.c`: newest is `mt7988-eth` | support for MT7987 |
| 2.5G copper port | `drivers/net/phy/mediatek/mtk-2p5ge.c`: only the MT7988 part and its firmware `i2p5ge-phy-pmb.bin` | support for MT7987: the WAN port uses the PHY inside the chip |
| 4 x 1G LAN switch | `drivers/net/dsa/mt7530-mdio.c` knows `mt7531`, the switch on this board | only the device tree; the SFP cage hangs on this switch too |
| eMMC and SD | `drivers/mmc/host/mtk-sd.c`: newest of this family is `mt7988-mmc` | an entry for MT7987, or proof that an older one fits |
| Watchdog and reset | `drivers/watchdog/mtk_wdt.c`: `mt7986-wdt`, `mt7988-wdt` | the same |
| Serial, PCIe | general names that a device tree can use: `mt6577-uart`, `mt8192-pcie` | only the device tree, if the hardware is the same; not proved |
| USB | OpenWrt uses the general names `mtk-xhci` and `generic-tphy-v2`; `drivers/phy/mediatek/phy-mtk-tphy.c` knows the second | only the device tree |
| Wi-Fi 7 card in the PCIe slot | `drivers/net/wireless/mediatek/mt76/mt7996/` knows MT7996, MT7992, MT7990 | PCIe must work first |

Off in our `arm64.config` and needed there: `CONFIG_MEDIATEK_2P5GE_PHY`. The USB PHY driver, `CONFIG_PHY_MTK_TPHY`, is on.

**Fast path.** `mtk_eth_soc.c` has XDP (`ndo_bpf`, `ndo_xdp_xmit`) but no AF_XDP zero-copy: the file does not
contain `xsk_` at all. AF_XDP would run in copy mode. The `igc` patches do nothing for the board's own ports.

**Start-up.** These boards start with U-Boot; the vendor's page names NAND, NOR, eMMC and SD to start from, and no UEFI. Our trial
of a new kernel (start it once, come back by itself) is written for GRUB: `grub-reboot`, `grub-editenv`,
`GRUB_DEFAULT=saved` and `update-grub`. None of that works under U-Boot. It needs another way with the same
promise: U-Boot's `bootcount` and `bootlimit` with two kernel slots, or U-Boot's own UEFI starting GRUB if it
can write GRUB's environment block. Not tried.

**Memory.** The board has 2 GB of RAM and 8 GB of eMMC. The general kernel was not measured there.

### Proposed ticket

"Banana Pi R4 Lite: first boot of our kernel", in this order, each step a point to stop:

1. Ask on `linux-mediatek` and look at OpenWrt's patches for the state of MT7987. MT7987 support written by others
   belongs upstream; this repo takes only patches that are on their way there.
2. Start mainline plus those patches from an SD card: serial, eMMC, watchdog.
3. Ethernet: the 2.5G WAN port, the switch and the SFP cage. Measure XDP and AF_XDP in copy mode.
4. Decide on the way back after a bad kernel (above), and test it by pulling the plug.
5. Only then: a kernel for it from this repo, its own config if the general one does not fit, a stress test for
   its network driver (the present one is for `igc`), and a change to the box installer.
