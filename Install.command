#!/bin/sh
set -eu
cd "$(dirname "$0")"
./dictator --install
./dictator --login
./dictator --doctor
