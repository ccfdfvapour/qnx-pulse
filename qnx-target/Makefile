# make CC=qcc [QNX_VARIANT=gcc_ntox86_64] | make CC=gcc | mingw32-make CC=gcc
CC = gcc
QNX_VARIANT ?= gcc_ntox86_64
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wpedantic -Werror
CPPFLAGS += -D_POSIX_C_SOURCE=200809L
ifneq (,$(findstring qcc,$(CC)))
CFLAGS += -V$(QNX_VARIANT)
else
LDLIBS += -pthread
endif
ifeq ($(OS),Windows_NT)
EXE = .exe
endif

.PHONY: all clean demo
all: qnx-pulse-target$(EXE)
qnx-pulse-target$(EXE): pulse.c
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $< $(LDLIBS)
demo: all
	./qnx-pulse-target$(EXE) --scenario inversion --output inversion.json
	./qnx-pulse-target$(EXE) --scenario fixed --output fixed.json
clean:
	$(RM) qnx-pulse-target qnx-pulse-target.exe inversion.json fixed.json
