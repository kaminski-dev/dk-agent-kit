#!/usr/bin/env bash
PLANT=week-summary-delivery exec bash "$(dirname "$0")/../_fixture/build.sh" app 402-unreproduced summary-sent-twice
