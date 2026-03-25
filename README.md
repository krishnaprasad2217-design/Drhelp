# Dr.Help – AI Medical Assistant (Python / Flask)

## Setup & Run

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Run the server
```bash
python app.py
```

### 3. Open in browser
```
http://localhost:5000
```

### 4. Add your Groq API key
- Get a free key at https://console.groq.com/keys
- Paste it in the **API Key** field shown inside the app (Symptom Chat & Report Analyzer pages)
- Click **Save Key** — it stays saved in your browser

## Features
- 🔐 Login / Signup (server-side sessions)
- 💬 AI Symptom Checker (Groq LLaMA 3.3)
- 📋 Medical Report Analyzer (paste text)
- 📅 Menstrual Cycle Tracker with calendar
- 🏥 Nearby Hospitals finder with map

## Hosting (Free)
To get a public URL, deploy to **Render.com**:
1. Push this folder to a GitHub repo
2. Go to render.com → New Web Service
3. Connect your repo, set start command: `python app.py`
4. Done — get a live link!

## Note
> This app is for educational purposes only. Always consult a licensed doctor.
