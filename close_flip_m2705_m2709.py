# -*- coding: utf-8 -*-
"""Cancelled. This script used to close rx222's m2705/m2709 book and open the other side.

It must not log in or send orders. The 2026-12-22 book was already flipped by hand.
"""
import sys


def main():
    print("close-and-flip cancelled; this script does not trade", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
