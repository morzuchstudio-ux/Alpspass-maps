#!/bin/bash
# Double-click this file to start the dashboard.
cd "$(dirname "$0")"
(sleep 1; open "http://localhost:8765") &
python3 server.py
