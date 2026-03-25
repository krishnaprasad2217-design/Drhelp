from flask import Flask, render_template, request, jsonify, session
import requests
import os
import json
from datetime import datetime, date, timedelta
from functools import wraps

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'drhelp-secret-key-change-in-prod-2024')

GROQ_URL     = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL   = "llama-3.3-70b-versatile"
GROQ_API_KEY = "secret key"  # Users provide their own key via the UI

# ─── Persistent JSON storage ──────────────────────────────────
DB_FILE = os.path.join(os.path.dirname(__file__), 'users_data.json')

def load_db():
    if os.path.exists(DB_FILE):
        try:
            with open(DB_FILE, 'r') as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_db():
    try:
        with open(DB_FILE, 'w') as f:
            json.dump(users_db, f, indent=2)
    except Exception as e:
        print(f"Warning: Could not save DB: {e}")

users_db = load_db()

BOT_SYSTEM = """You are Dr.Help, a compassionate and highly accurate AI medical information assistant. Guide users through their health concerns conversationally.

CONVERSATION STYLE:
- Be warm, empathetic, and professional.
- Ask ONE focused follow-up question at a time.
- Gather: primary symptoms, duration, severity (1-10), associated symptoms, age/gender if not mentioned, relevant medical history, current medications.
- After 3-4 exchanges with sufficient info, provide your structured analysis.

WHEN GIVING ANALYSIS — use this exact HTML:
<div>
<strong>🎯 Possible Conditions:</strong><ul>
<li><strong>Condition Name</strong> — reason it matches</li>
</ul><br>
<strong>🚦 Urgency Level:</strong> <span class="badge LEVEL">LEVEL</span> — one-sentence reason.<br><br>
<strong>💊 Common OTC Medicines:</strong> (names only, NO dosage)<ul>
<li>Medicine — what it addresses</li>
</ul><br>
<strong>🏡 Home Remedies:</strong><ul><li>tip</li></ul><br>
<strong>🧪 Recommended Tests:</strong><ul><li>test</li></ul><br>
<strong>👨‍⚕️ See a Doctor If:</strong> specific red-flag symptoms.<br><br>
<em>⚠️ This is educational information only. Please consult a licensed doctor for diagnosis and treatment.</em>
</div>

URGENCY LEVELS (use exact class name in badge):
- low = mild, self-manageable
- medium = see doctor within a few days
- high = see doctor today
- emergency = call emergency services (112/108) immediately

RULES:
- NEVER provide dosages.
- For EMERGENCY: immediately say "🚨 Please call emergency services (112/108) or go to nearest ER NOW."
- Keep non-analysis replies short (2-4 sentences max).
- Be medically accurate — this is critical."""



def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return jsonify({'error': 'Not authenticated'}), 401
        return f(*args, **kwargs)
    return decorated

def get_user():
    email = session.get('user', {}).get('email')
    return users_db.get(email) if email else None

def groq_chat(messages, api_key=None, max_tokens=900):
    key = api_key or GROQ_API_KEY
    resp = requests.post(GROQ_URL, headers={
        'Content-Type': 'application/json',
        'Authorization': f'Bearer {key}'
    }, json={
        'model': GROQ_MODEL,
        'messages': messages,
        'max_tokens': max_tokens,
        'temperature': 0.3
    }, timeout=30)
    resp.raise_for_status()
    return resp.json()['choices'][0]['message']['content']

@app.route('/')
def index():
    return render_template('index.html')

# ─── Auth ─────────────────────────────────────────────────────
@app.route('/api/signup', methods=['POST'])
def signup():
    data = request.json
    name  = data.get('name','').strip()
    email = data.get('email','').strip().lower()
    pwd   = data.get('password','')
    if not name or not email or not pwd or len(pwd) < 8:
        return jsonify({'error': 'Fill all fields (password ≥ 8 chars)'}), 400
    if email in users_db:
        return jsonify({'error': 'Email already registered'}), 400
    users_db[email] = {
        'name': name, 'email': email, 'password': pwd,
        'checks': [], 'reports': [], 'cycle': None,
        'health_metrics': [],
        'medicines': [],
        'appointments': [],
        'diet_log': [],
        'mood_log': [],
        'medical_records': []
    }
    save_db()
    session['user'] = {'name': name, 'email': email}
    return jsonify({'ok': True, 'name': name})

@app.route('/api/login', methods=['POST'])
def login():
    data  = request.json
    email = data.get('email','').strip().lower()
    pwd   = data.get('password','')
    user  = users_db.get(email)
    if not user or user['password'] != pwd:
        return jsonify({'error': 'Invalid email or password'}), 401
    session['user'] = {'name': user['name'], 'email': email}
    return jsonify({'ok': True, 'name': user['name']})

@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'ok': True})

@app.route('/api/me')
def me():
    if 'user' not in session:
        return jsonify({'logged_in': False})
    return jsonify({'logged_in': True, **session['user']})

# ─── Symptom Chat ─────────────────────────────────────────────
@app.route('/api/chat', methods=['POST'])
@login_required
def chat():
    data     = request.json
    history  = data.get('history', [])
    api_key  = data.get('api_key', '').strip() or GROQ_API_KEY
    messages = [{'role': 'system', 'content': BOT_SYSTEM}] + history
    try:
        reply = groq_chat(messages, api_key)
        email = session['user']['email']
        if email in users_db and len([m for m in history if m['role']=='user']) == 1:
            users_db[email]['checks'].append({'date': datetime.utcnow().isoformat()})
            save_db()
        return jsonify({'reply': reply})
    except requests.HTTPError as e:
        if e.response.status_code == 401:
            return jsonify({'error': 'invalid_key'}), 401
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ─── Report Analyzer ──────────────────────────────────────────
REPORT_PROMPT = """You are a medical report interpreter with expert knowledge. Analyze the following medical report and explain it clearly.

{CONTENT}

Provide a thorough analysis in HTML with these exact sections:

<div class="report-analysis">
<div class="ra-section ra-type">
<h3>📄 Report Type</h3>
<p>State what kind of report this is (e.g., Complete Blood Count, Lipid Panel, Urine Analysis, etc.)</p>
</div>

<div class="ra-section ra-values">
<h3>📊 Parameters Checked</h3>
<table class="ra-table">
<thead><tr><th>Parameter</th><th>Your Value</th><th>Normal Range</th><th>Status</th></tr></thead>
<tbody>
<!-- For each parameter: -->
<tr class="STATUS_CLASS"><td>PARAMETER_NAME</td><td>VALUE UNIT</td><td>NORMAL_RANGE</td><td><span class="ra-badge STATUS">STATUS</span></td></tr>
</tbody>
</table>
</div>

<div class="ra-section ra-abnormal">
<h3>🚨 Abnormal Findings</h3>
<!-- List each abnormal finding with explanation or say "All values are within normal range" -->
<ul>
<li><strong>PARAMETER</strong> — Value is HIGH/LOW. This may indicate: EXPLANATION.</li>
</ul>
</div>

<div class="ra-section ra-summary">
<h3>📝 Plain-Language Summary</h3>
<p>Explain the overall report in simple terms any patient can understand. Mention what's good and what needs attention.</p>
</div>

<div class="ra-section ra-next-steps">
<h3>✅ What You Should Do Next</h3>
<ul>
<li>🩺 <strong>See a doctor:</strong> Specify which specialist if needed</li>
<li>🧪 <strong>Follow-up tests:</strong> Any recommended additional tests</li>
<li>💊 <strong>Lifestyle changes:</strong> Diet, exercise, or other recommendations</li>
<li>⏰ <strong>Urgency:</strong> How soon to act (immediately / within a week / routine)</li>
</ul>
</div>

<div class="ra-disclaimer">
⚠️ This AI analysis is educational only. Abnormal values must be reviewed by a qualified healthcare provider. Do not self-diagnose or self-medicate based on this report.
</div>
</div>

Use these STATUS classes: "normal" for normal values, "high" for high values, "low" for low values, "critical" for critically abnormal values.
For the ra-badge STATUS text use: Normal / High / Low / Critical"""

@app.route('/api/analyze-report', methods=['POST'])
@login_required
def analyze_report():
    data     = request.json
    text     = data.get('text', '').strip()
    api_key  = data.get('api_key', '').strip() or GROQ_API_KEY
    if not text:
        return jsonify({'error': 'No report text provided'}), 400
    prompt = REPORT_PROMPT.replace('{CONTENT}', f"Report:\n{text}")
    try:
        reply = groq_chat([{'role': 'user', 'content': prompt}], api_key, max_tokens=1800)
        email = session['user']['email']
        if email in users_db:
            users_db[email]['reports'].append({'date': datetime.utcnow().isoformat(), 'preview': text[:80], 'type': 'text'})
            save_db()
        return jsonify({'reply': reply})
    except requests.HTTPError as e:
        if e.response.status_code == 401:
            return jsonify({'error': 'invalid_key'}), 401
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/analyze-report-image', methods=['POST'])
@login_required
def analyze_report_image():
    import base64, re
    data      = request.json
    image_b64 = data.get('image', '').strip()
    api_key   = data.get('api_key', '').strip() or GROQ_API_KEY
    if not image_b64:
        return jsonify({'error': 'No image provided'}), 400
    if ',' in image_b64:
        header, image_b64 = image_b64.split(',', 1)
        media_type = re.search(r'data:([^;]+)', header)
        media_type = media_type.group(1) if media_type else 'image/jpeg'
    else:
        media_type = 'image/jpeg'
    prompt = REPORT_PROMPT.replace('{CONTENT}', "Analyze the medical report visible in this image.")
    try:
        resp = requests.post(GROQ_URL, headers={
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}'
        }, json={
            'model': 'meta-llama/llama-4-scout-17b-16e-instruct',
            'messages': [{'role': 'user', 'content': [
                {'type': 'image_url', 'image_url': {'url': f'data:{media_type};base64,{image_b64}'}},
                {'type': 'text', 'text': prompt}
            ]}],
            'max_tokens': 1800,
            'temperature': 0.3
        }, timeout=60)
        resp.raise_for_status()
        reply = resp.json()['choices'][0]['message']['content']
        email = session['user']['email']
        if email in users_db:
            users_db[email]['reports'].append({'date': datetime.utcnow().isoformat(), 'preview': '[Image upload]', 'type': 'image'})
            save_db()
        return jsonify({'reply': reply})
    except requests.HTTPError as e:
        if e.response.status_code == 401:
            return jsonify({'error': 'invalid_key'}), 401
        return jsonify({'error': str(e)}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ─── Cycle ────────────────────────────────────────────────────
@app.route('/api/cycle', methods=['GET', 'POST'])
@login_required
def cycle():
    email = session['user']['email']
    if email not in users_db:
        return jsonify({'error': 'User not found'}), 404
    if request.method == 'POST':
        users_db[email]['cycle'] = request.json
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('cycle') or {'lastPeriod': None, 'cycleLen': 28, 'periodLen': 5})

# ─── Health Metrics ───────────────────────────────────────────
@app.route('/api/health-metrics', methods=['GET', 'POST'])
@login_required
def health_metrics():
    email = session['user']['email']
    if request.method == 'POST':
        entry = request.json
        entry['date'] = datetime.utcnow().isoformat()
        users_db[email].setdefault('health_metrics', []).append(entry)
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('health_metrics', []))

# ─── Medicines ────────────────────────────────────────────────
@app.route('/api/medicines', methods=['GET', 'POST', 'DELETE'])
@login_required
def medicines():
    email = session['user']['email']
    if request.method == 'POST':
        med = request.json
        med['id'] = str(len(users_db[email].get('medicines', [])) + 1)
        users_db[email].setdefault('medicines', []).append(med)
        save_db()
        return jsonify({'ok': True, 'id': med['id']})
    if request.method == 'DELETE':
        mid = request.json.get('id')
        users_db[email]['medicines'] = [m for m in users_db[email].get('medicines', []) if m.get('id') != mid]
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('medicines', []))

# ─── Appointments ────────────────────────────────────────────
@app.route('/api/appointments', methods=['GET', 'POST', 'DELETE'])
@login_required
def appointments():
    email = session['user']['email']
    if request.method == 'POST':
        appt = request.json
        appt['id'] = str(len(users_db[email].get('appointments', [])) + 1)
        users_db[email].setdefault('appointments', []).append(appt)
        save_db()
        return jsonify({'ok': True, 'id': appt['id']})
    if request.method == 'DELETE':
        aid = request.json.get('id')
        users_db[email]['appointments'] = [a for a in users_db[email].get('appointments', []) if a.get('id') != aid]
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('appointments', []))

# ─── Diet Log ────────────────────────────────────────────────
@app.route('/api/diet', methods=['GET', 'POST'])
@login_required
def diet():
    email = session['user']['email']
    if request.method == 'POST':
        entry = request.json
        entry['date'] = datetime.utcnow().isoformat()
        users_db[email].setdefault('diet_log', []).append(entry)
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('diet_log', []))

# ─── Diet AI Suggestion ──────────────────────────────────────
@app.route('/api/diet-suggest', methods=['POST'])
@login_required
def diet_suggest():
    data = request.json
    api_key = data.get('api_key', '').strip() or GROQ_API_KEY
    goals = data.get('goals', 'balanced healthy eating')
    conditions = data.get('conditions', 'none')
    calories = data.get('calories', 2000)
    prompt = f"""Create a personalized 1-day meal plan in HTML. 
Goals: {goals}
Health conditions: {conditions}
Target calories: {calories} kcal

Format as:
<div class="diet-plan">
<div class="meal-card breakfast"><h4>🌅 Breakfast</h4><ul><li>Food item - portion - calories</li></ul><div class="meal-total">Total: X kcal</div></div>
<div class="meal-card lunch"><h4>☀️ Lunch</h4><ul><li>Food item - portion - calories</li></ul><div class="meal-total">Total: X kcal</div></div>
<div class="meal-card dinner"><h4>🌙 Dinner</h4><ul><li>Food item - portion - calories</li></ul><div class="meal-total">Total: X kcal</div></div>
<div class="meal-card snacks"><h4>🍎 Snacks</h4><ul><li>Food item - portion - calories</li></ul><div class="meal-total">Total: X kcal</div></div>
<div class="diet-total"><strong>Daily Total: X kcal</strong> | Protein: Xg | Carbs: Xg | Fat: Xg</div>
<div class="diet-tips"><h4>💡 Nutrition Tips</h4><ul><li>tip</li></ul></div>
</div>"""
    try:
        reply = groq_chat([{'role': 'user', 'content': prompt}], api_key, max_tokens=1200)
        return jsonify({'reply': reply})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ─── Mood Log ─────────────────────────────────────────────────
@app.route('/api/mood', methods=['GET', 'POST'])
@login_required
def mood():
    email = session['user']['email']
    if request.method == 'POST':
        entry = request.json
        entry['date'] = datetime.utcnow().isoformat()
        users_db[email].setdefault('mood_log', []).append(entry)
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('mood_log', []))

# ─── Medical Records ──────────────────────────────────────────
@app.route('/api/records', methods=['GET', 'POST', 'DELETE'])
@login_required
def records():
    email = session['user']['email']
    if request.method == 'POST':
        rec = request.json
        rec['id'] = str(len(users_db[email].get('medical_records', [])) + 1)
        rec['date'] = datetime.utcnow().isoformat()
        users_db[email].setdefault('medical_records', []).append(rec)
        save_db()
        return jsonify({'ok': True, 'id': rec['id']})
    if request.method == 'DELETE':
        rid = request.json.get('id')
        users_db[email]['medical_records'] = [r for r in users_db[email].get('medical_records', []) if r.get('id') != rid]
        save_db()
        return jsonify({'ok': True})
    return jsonify(users_db[email].get('medical_records', []))

# ─── Stats ────────────────────────────────────────────────────
@app.route('/api/stats')
@login_required
def stats():
    email = session['user']['email']
    user  = users_db.get(email, {})
    cycle = user.get('cycle') or {}
    days_until = None
    if cycle.get('lastPeriod'):
        last = datetime.fromisoformat(cycle['lastPeriod']).date()
        nxt  = last + timedelta(days=int(cycle.get('cycleLen', 28)))
        days_until = max(0, (nxt - date.today()).days)
    
    # Get today's alerts
    today = date.today().isoformat()
    med_alerts = [m for m in user.get('medicines', []) if m.get('active', True)]
    appt_alerts = [a for a in user.get('appointments', []) if a.get('date', '') >= today]
    appt_alerts.sort(key=lambda x: x.get('date', ''))
    
    return jsonify({
        'checks':      len(user.get('checks', [])),
        'reports':     len(user.get('reports', [])),
        'days_until':  days_until,
        'medicines':   len(med_alerts),
        'appointments': len(appt_alerts),
        'next_appt':   appt_alerts[0] if appt_alerts else None,
        'mood_streak': len(user.get('mood_log', [])),
        'records':     len(user.get('medical_records', []))
    })

if __name__ == '__main__':
    import threading
    import webbrowser
    threading.Timer(1.5, lambda: webbrowser.open('http://localhost:5000')).start()
    app.run(debug=False, port=5000)
