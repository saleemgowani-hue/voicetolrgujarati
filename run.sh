#!/bin/bash
cd "$(dirname "$0")"
[ -d venv ] || { python3 -m venv venv && . venv/bin/activate && pip install -r requirements.txt; }
. venv/bin/activate
pip install -q -r requirements.txt
[ -f .streamlit/secrets.toml ] || cp .streamlit/secrets.toml.example .streamlit/secrets.toml
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
