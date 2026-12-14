# SPDX-License-Identifier: GPL-2.0
# Kernel module Makefile; build.sh runs it in a container.
obj-m += dmcset.o

KDIR ?= /w/kbuild/src/linux-7.1.2
all:
	$(MAKE) -C $(KDIR) ARCH=arm64 M=$(CURDIR) modules
clean:
	$(MAKE) -C $(KDIR) ARCH=arm64 M=$(CURDIR) clean
