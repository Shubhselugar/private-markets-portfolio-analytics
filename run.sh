#!/usr/bin/env bash
set -e
pip install -r requirements.txt
[ -f warehouse/pip.duckdb ] || { python data_gen/generate_raw.py; python -m etl.run_pipeline; }
streamlit run app/streamlit_app.py
