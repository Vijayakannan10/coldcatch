# ColdCatch: Fish Quality and Cold Storage (starter project)

A working starter: live sensor dashboard, alerts, fish batches, and fish photo check.

## Run it (Windows, step by step)

1. Open this folder in VS Code. Open a terminal (Ctrl + `).
2. Go into the backend folder:
       cd backend
3. Create a virtual environment and turn it on:
       python -m venv venv
       venv\Scripts\activate
4. Install the packages:
       pip install -r requirements.txt
5. Start the website and API (keep this terminal open):
       uvicorn app.main:app --reload
6. Open http://127.0.0.1:8000 in your browser. You will see the dashboard.
7. Open a SECOND terminal, go to the project folder, and start the fake sensor:
       cd iot
       pip install -r requirements.txt
       python sensor_simulator.py
8. Watch the dashboard. Numbers and the graph move every 5 seconds.
   Every ~100 seconds the temperature jumps up and an alert appears.

API pages for testing: http://127.0.0.1:8000/docs

## Run the test
From the project folder, with the venv on:
       pytest tests

## What is real and what is a placeholder
- Live readings, graph, alerts, batches, database: real and working.
- Freshness check: DEMO until you train a model (ai/freshness/train.py).
- Shelf life: simple rule until you train XGBoost on real data.

## Next steps
1. Get a fish freshness image dataset, put it in ai/freshness/dataset/, run train.py.
2. Add login (JWT).
3. Move from SQLite to PostgreSQL (set DATABASE_URL).
4. Replace the HTTP simulator with MQTT (Mosquitto).
5. Rebuild the page in React, or make the Flutter mobile app using the same API.
