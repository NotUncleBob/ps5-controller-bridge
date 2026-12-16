include $(PS5_PAYLOAD_SDK)/toolchain/prospero.mk

bt_record_probe.elf: bt_record_probe.c
	$(CC) -O2 -Wall -Wextra -o $@ $< -lSceRegMgr
