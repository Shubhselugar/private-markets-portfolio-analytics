@echo off
pip install -r requirements.txt
if not exist warehouse\pip.duckdb (
  python data_gen\generate_raw.py
  python -m etl.run_pipeline
)
streamlit run app\streamlit_app.py
