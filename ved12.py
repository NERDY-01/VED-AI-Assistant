import ollama
import edge_tts
import asyncio
import pygame
import json
import os
import uuid
import datetime
import subprocess
import threading
import logging
import speech_recognition as sr
import keyboard

# ------------------- SETTINGS -------------------
VOICE = "en-GB-RyanNeural"
RATE = "+10%"
MODEL = "llama3"

MEMORY_FILE = "ved_memory.json"
NOTES_FILE = "ved_notes.json"
CONVO_DIR = "previousconvo"

logging.basicConfig(level=logging.ERROR, format="%(levelname)s: %(message)s")

# ------------------- INIT -------------------
pygame.mixer.init()
os.makedirs(CONVO_DIR, exist_ok=True)

# ------------------- SPEECH RECOGNITION -------------------
recognizer = sr.Recognizer()
recognizer.pause_threshold = 0.8  # seconds of silence before stopping
with sr.Microphone() as _src:
    recognizer.adjust_for_ambient_noise(_src, duration=1)

def listen():
    try:
        with sr.Microphone() as source:
            print("Listening...")
            audio = recognizer.listen(source, timeout=5, phrase_time_limit=10)
        text = recognizer.recognize_google(audio).strip()
        print("You:", text)
        return text
    except sr.WaitTimeoutError:
        return ""
    except sr.UnknownValueError:
        print("VED: Didn't catch that.")
        speak("Didn't catch that, Captain.")
        return ""
    except sr.RequestError as e:
        logging.error("Speech recognition service error: %s", e)
        print("VED: Speech service unavailable.")
        speak("Speech service unavailable.")
        return ""
    except Exception as e:
        logging.error("listen() error: %s", e)
        return ""

# ------------------- HOTKEY SETTINGS -------------------
HOTKEY_VOICE   = "alt+v"      # voice input
HOTKEY_TEXT    = "alt+t"      # text input popup
TMP_INPUT      = "ved_input.tmp"

_state_lock    = threading.Lock()
_voice_pending = False
_text_pending  = False
_shutdown      = False

def _on_voice_hotkey():
    global _voice_pending
    with _state_lock:
        if not _voice_pending:
            _voice_pending = True
            print(f"\n[{HOTKEY_VOICE.upper()}] Voice activated...")

def _on_text_hotkey():
    """Spawn ved_input_popup.py in a new terminal window using CREATE_NEW_CONSOLE."""
    popup = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ved_input_popup.py")
    try:
        subprocess.Popen(
            ["python", popup],
            creationflags=subprocess.CREATE_NEW_CONSOLE
        )
    except Exception as e:
        logging.error("Failed to open text popup: %s", e)

# ------------------- LOAD PERSONALITY -------------------
with open("ved_personality.txt", "r", encoding="utf-8") as f:
    personality = f.read()

# ------------------- MEMORY -------------------
def load_json(path):
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read().strip()
            return json.loads(content) if content else []
    except (json.JSONDecodeError, OSError) as e:
        logging.error("Failed to load %s: %s", path, e)
        return []

def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError as e:
        logging.error("Failed to save %s: %s", path, e)

memory = load_json(MEMORY_FILE)
notes = load_json(NOTES_FILE)

# ------------------- CONVERSATION STORAGE -------------------
current_convo_id = str(uuid.uuid4())[:8]
current_title = "Untitled"
current_convo = []

def save_convo():
    data = {"id": current_convo_id, "title": current_title, "messages": current_convo}
    path = os.path.join(CONVO_DIR, f"{current_convo_id}.json")
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError as e:
        logging.error("Failed to save convo: %s", e)

def generate_title(text):
    # FIX: specific exception, not bare except
    try:
        res = ollama.chat(model=MODEL, messages=[{
            "role": "user",
            "content": f"Give short title (max 5 words): {text}"
        }])
        return res["message"]["content"].strip()
    except Exception as e:
        logging.error("Title generation failed: %s", e)
        return "Untitled"

def generate_title_async(text, callback):
    # FIX: run in background thread so it doesn't block the main loop
    def _run():
        title = generate_title(text)
        callback(title)
    threading.Thread(target=_run, daemon=True).start()

def recall_convo(query):
    try:
        for file in os.listdir(CONVO_DIR):
            if file.endswith(".json"):
                try:
                    with open(os.path.join(CONVO_DIR, file), "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if query in data.get("id", "") or query.lower() in data.get("title", "").lower():
                        return data
                except (json.JSONDecodeError, OSError):
                    continue
    except OSError as e:
        logging.error("Recall scan failed: %s", e)
    return None

def get_last_convo():
    try:
        files = [f for f in os.listdir(CONVO_DIR) if f.endswith(".json")]
        if not files:
            return None
        files.sort(key=lambda x: os.path.getmtime(os.path.join(CONVO_DIR, x)), reverse=True)
        with open(os.path.join(CONVO_DIR, files[0]), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        logging.error("get_last_convo failed: %s", e)
        return None

# ------------------- SPEAK -------------------
import re as _re

# Special phrases with pacing punctuation (ellipsis = long pause, ! = stress)
PHRASE_MAP = {
    "oh captain my captain": "Oh... Captain! My Captain.",
}

# ------------------- MOOD ENGINE -------------------
# rate_val: integer percentage, kept narrow so transitions sound natural
# volume: float 0.0-1.0
# Max jump between sentences is capped at 8% to avoid jarring shifts
MOODS = {
    "excited": {
        "rate_val": 12,
        "volume": 0.97,
        "keywords": ["great", "amazing", "awesome", "let's go", "yes", "absolutely",
                     "perfect", "excellent", "love it", "fantastic", "on it"]
    },
    "serious": {
        "rate_val": -8,
        "volume": 0.88,
        "keywords": ["warning", "careful", "error", "failed", "critical", "important",
                     "danger", "problem", "issue", "alert", "cannot", "blocked"]
    },
    "calm": {
        "rate_val": -4,
        "volume": 0.85,
        "keywords": ["okay", "understood", "noted", "alright", "sure thing",
                     "of course", "no problem", "got it", "i see", "hmm"]
    },
    "curious": {
        "rate_val": 4,
        "volume": 0.9,
        "keywords": ["interesting", "curious", "wonder", "actually", "really",
                     "think about", "consider", "what if", "maybe", "perhaps"]
    },
    "dry": {
        "rate_val": -3,
        "volume": 0.87,
        "keywords": ["obviously", "clearly", "well", "as expected", "naturally",
                     "of course it did", "surprise surprise", "right"]
    },
    "urgent": {
        "rate_val": 10,
        "volume": 0.95,
        "keywords": ["quick", "fast", "hurry", "now", "immediately", "asap",
                     "right now", "closing", "opening", "shutting"]
    },
}

DEFAULT_MOOD    = "calm"
MAX_RATE_JUMP   = 8      # max % change allowed between consecutive sentences
MOMENTUM        = 0.35   # how much previous rate bleeds into next (0=none, 1=full carry)
BASE_RATE       = 0      # neutral baseline in integer %

def detect_mood(text: str) -> str:
    lower = text.lower()
    scores = {mood: 0 for mood in MOODS}
    for mood, cfg in MOODS.items():
        for kw in cfg["keywords"]:
            if kw in lower:
                scores[mood] += 1
    scores["excited"]  += text.count("!")
    scores["urgent"]   += text.count("!") // 2
    scores["calm"]     += text.count("...")
    scores["serious"]  += text.count("...") // 2
    best = max(scores, key=lambda m: scores[m])
    return best if scores[best] > 0 else DEFAULT_MOOD

def smooth_rate(target_val: int, prev_val: int) -> int:
    """
    Blend target toward prev using momentum, then cap the jump.
    This creates a natural glide instead of snapping between rates.
    """
    # Blend: carry some of previous rate forward
    blended = target_val * (1 - MOMENTUM) + prev_val * MOMENTUM
    # Cap max jump from previous
    delta = blended - prev_val
    delta = max(-MAX_RATE_JUMP, min(MAX_RATE_JUMP, delta))
    return int(round(prev_val + delta))

def rate_str(val: int) -> str:
    return f"+{val}%" if val >= 0 else f"{val}%"

def prepare_text(text: str) -> str:
    clean = _re.sub(r'<[^>]+>', '', text).strip()
    lower = clean.lower()
    for phrase, replacement in PHRASE_MAP.items():
        if phrase in lower:
            pattern = _re.compile(_re.escape(phrase), _re.IGNORECASE)
            clean = pattern.sub(replacement, clean)
    return clean

def split_sentences(text: str) -> list:
    parts = _re.split(r'(?<=[^.])([.!?])(?=\s|$)', text)
    sentences = []
    i = 0
    while i < len(parts):
        chunk = parts[i].strip()
        if i + 1 < len(parts) and parts[i+1] in '.!?':
            chunk += parts[i+1]
            i += 2
        else:
            i += 1
        if chunk:
            sentences.append(chunk)
    return sentences if sentences else [text]

async def speak_sentence_async(sentence: str, rate: str, tmp_file: str):
    clean = prepare_text(sentence)
    tts = edge_tts.Communicate(text=clean, voice=VOICE, rate=rate)
    await tts.save(tmp_file)

def play_file(path: str, volume: float):
    pygame.mixer.music.load(path)
    pygame.mixer.music.set_volume(volume)
    pygame.mixer.music.play()
    while pygame.mixer.music.get_busy():
        continue
    pygame.mixer.music.unload()

def speak(text: str):
    sentences = split_sentences(text)
    tmp_files  = []
    prev_rate  = BASE_RATE  # start from neutral

    try:
        async def render_all():
            nonlocal prev_rate
            for idx, sentence in enumerate(sentences):
                mood       = detect_mood(sentence)
                cfg        = MOODS[mood]
                target_val = cfg["rate_val"]
                # Smooth the transition from previous sentence
                actual_val = smooth_rate(target_val, prev_rate)
                prev_rate  = actual_val
                r          = rate_str(actual_val)
                vol        = cfg["volume"]
                tmp        = f"ved_chunk_{idx}.mp3"
                logging.debug("s%d | mood:%-8s target:%+d actual:%+d rate:%s",
                              idx, mood, target_val, actual_val, r)
                await speak_sentence_async(sentence, r, tmp)
                tmp_files.append((tmp, vol))

        asyncio.run(render_all())

        for tmp_path, volume in tmp_files:
            play_file(tmp_path, volume)

    except Exception as e:
        logging.error("TTS/playback error: %s", e)
    finally:
        for tmp_path, _ in tmp_files:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        if os.path.exists("ved.mp3"):
            os.remove("ved.mp3")

# ------------------- RULES -------------------
def build_rules(notes):
    if not notes:
        return ""
    return "Rules:\n" + "\n".join([f"- {n}" for n in notes])

# ------------------- APPS -------------------
APPS = {
    "chrome": "chrome.exe",
    "brave": "brave.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "vscode": "Code.exe"
}

ALLOWED_ACTIONS = {"open_app", "close_app", "get_time", "open_website", "none"}

# ------------------- ACTION EXECUTOR -------------------
def execute_action(action, params):
    app = params.get("app", "").lower().strip()

    DEVNULL = subprocess.DEVNULL

    if action == "open_app":
        if app in APPS:
            try:
                subprocess.run(["cmd", "/c", "start", "", APPS[app]], check=False,
                                stdout=DEVNULL, stderr=DEVNULL)
                return f"Opening {app}"
            except OSError as e:
                logging.error("open_app failed: %s", e)
                return f"Could not open {app}"
        else:
            return f"App '{app}' is not in my allowed list."

    if action == "close_app":
        if app in APPS:
            try:
                subprocess.run(["taskkill", "/f", "/im", APPS[app]], check=False,
                                stdout=DEVNULL, stderr=DEVNULL)
                return f"Closing {app}"
            except OSError as e:
                logging.error("close_app failed: %s", e)
                return f"Could not close {app}"
        else:
            return f"App '{app}' is not in my allowed list."

    if action == "get_time":
        return f"The time is {datetime.datetime.now().strftime('%H:%M')}"

    if action == "open_website":
        url = params.get("url", "").strip()
        if not url or " " in url or ";" in url or "&" in url:
            return "That doesn't look like a valid URL."
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        try:
            subprocess.run(["cmd", "/c", "start", "", url], check=False,
                            stdout=DEVNULL, stderr=DEVNULL)
            return f"Opening {url}"
        except OSError as e:
            logging.error("open_website failed: %s", e)
            return "Could not open the website."

    return None

# ------------------- SMART APP EXTRACTION -------------------
def extract_app_name(text):
    text = text.lower()
    for app in APPS:
        if app in text:
            return app
    words = text.split()
    for i, word in enumerate(words):
        if word in ["open", "close", "launch", "start"] and i + 1 < len(words):
            candidate = words[i + 1]
            if candidate in APPS:
                return candidate
    return None

# ------------------- AI DECISION -------------------
def decide_action(user):
    """Returns a list of action dicts. Always a list, even for single/no actions."""
    prompt = f"""
Return a JSON array ONLY. Each element is one action.
Multiple actions are allowed if the user requests more than one thing.

Actions: open_app, close_app, get_time, open_website, none

Examples:

User: what time is it
[{{"action":"get_time","params":{{}}}}]

User: open chrome
[{{"action":"open_app","params":{{"app":"chrome"}}}}]

User: open chrome and brave
[{{"action":"open_app","params":{{"app":"chrome"}}}},{{"action":"open_app","params":{{"app":"brave"}}}}]

User: close chrome and open notepad
[{{"action":"close_app","params":{{"app":"chrome"}}}},{{"action":"open_app","params":{{"app":"notepad"}}}}]

User: open youtube.com and google.com
[{{"action":"open_website","params":{{"url":"youtube.com"}}}},{{"action":"open_website","params":{{"url":"google.com"}}}}]

User: hi
[{{"action":"none","params":{{}}}}]

User: {user}
"""
    try:
        res = ollama.chat(model=MODEL, messages=[{"role": "user", "content": prompt}])
        raw = res["message"]["content"].strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
            raw = raw.strip()
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        valid = [item for item in parsed
                 if isinstance(item, dict) and item.get("action") in ALLOWED_ACTIONS]
        return valid if valid else [{"action": "none", "params": {}}]
    except json.JSONDecodeError:
        logging.debug("decide_action: non-JSON response, defaulting to chat")
        return [{"action": "none", "params": {}}]
    except Exception as e:
        logging.error("decide_action unexpected error: %s", e)
        return [{"action": "none", "params": {}}]

def extract_all_apps(text, verb):
    """Extract every app name mentioned after a verb like open/close."""
    found = []
    for app in APPS:
        if app in text:
            found.append(app)
    return found

# ------------------- HANDLERS -------------------
def handle_note(user):
    notes.append("User preference: " + user[4:].strip())
    save_json(NOTES_FILE, notes)
    speak("Noted")

def handle_recall(user):
    global active_recall
    if "last" in user:
        convo = get_last_convo()
    else:
        convo = recall_convo(user[6:].strip())
    if convo:
        active_recall = convo["messages"][-10:]
        speak("Context loaded")
    else:
        active_recall = None
        speak("Conversation not found")

def handle_action(user):
    decisions = decide_action(user)
    u = user.lower()

    # FALLBACK: if LLM only returned none, try to parse multi-app intent locally
    if all(d.get("action") == "none" for d in decisions):
        fallback = []
        if "time" in u or "clock" in u:
            fallback.append({"action": "get_time", "params": {}})
        if "open" in u or "launch" in u or "start" in u:
            for app in extract_all_apps(u, "open"):
                fallback.append({"action": "open_app", "params": {"app": app}})
        if "close" in u:
            for app in extract_all_apps(u, "close"):
                fallback.append({"action": "close_app", "params": {"app": app}})
        if fallback:
            decisions = fallback

    results = []
    for d in decisions:
        action = d.get("action", "none")
        if action == "none":
            continue
        result = execute_action(action, d.get("params", {}))
        if result:
            results.append(result)

    if results:
        summary = ", ".join(results)
        print("VED:", summary)
        speak(summary)
        return True
    return False

def handle_chat(user):
    global memory, current_title

    memory.append({"role": "user", "content": user})
    current_convo.append({"role": "user", "content": user})

    # FIX: merge personality + rules into one system message
    system_content = personality.strip()
    rules = build_rules(notes)
    if rules:
        system_content += "\n\n" + rules

    messages = [{"role": "system", "content": system_content}]

    if active_recall:
        messages += active_recall

    messages += memory

    try:
        res = ollama.chat(model=MODEL, messages=messages)
        reply = res["message"]["content"]
    except Exception as e:
        logging.error("Chat failed: %s", e)
        reply = "Something went wrong on my end."

    # FIX: append assistant reply BEFORE trimming memory
    memory.append({"role": "assistant", "content": reply})
    current_convo.append({"role": "assistant", "content": reply})

    if len(memory) > 20:
        memory = memory[-20:]

    save_json(MEMORY_FILE, memory)

    # FIX: generate title in background thread — doesn't block
    if len(current_convo) == 2:
        def set_title(t):
            global current_title
            current_title = t
        generate_title_async(user, set_title)

    save_convo()
    print("VED:", reply)
    speak(reply)

# ------------------- PROCESS INPUT -------------------
def process(user: str) -> bool:
    """Handle one user turn. Returns False if VED should shut down."""
    global active_recall

    if not user:
        return True

    if user.lower() == "exit":
        speak("Shutting down")
        return False

    if user.lower().startswith("note"):
        handle_note(user)
        return True

    if user.lower().startswith("recall"):
        handle_recall(user)
        return True

    if user.lower() == "stop recall":
        active_recall = None
        speak("Exited recall mode")
        return True

    if not handle_action(user):
        handle_chat(user)
    return True

# ------------------- MAIN LOOP -------------------
active_recall = None

keyboard.add_hotkey(HOTKEY_VOICE, _on_voice_hotkey, suppress=False)
keyboard.add_hotkey(HOTKEY_TEXT,  _on_text_hotkey,  suppress=False)

print("VED is online — resting.")
print(f"  {HOTKEY_VOICE.upper()} → voice input")
print(f"  {HOTKEY_TEXT.upper()}  → text input popup")
print(f"  Type 'exit' in popup to shut down.\n")

try:
    while True:
        with _state_lock:
            voice_ready = _voice_pending
            if voice_ready:
                _voice_pending = False

        # --- voice trigger ---
        if voice_ready:
            user = listen()
            if user:
                if not process(user):
                    break

        # --- text trigger: poll for temp file written by popup ---
        elif os.path.exists(TMP_INPUT):
            try:
                with open(TMP_INPUT, "r", encoding="utf-8") as f:
                    user = f.read().strip()
                os.remove(TMP_INPUT)
            except OSError:
                user = ""
            if user:
                print("You (text):", user)
                if not process(user):
                    break

        else:
            # Resting — tiny sleep to avoid busy-wait CPU spin
            threading.Event().wait(0.1)

except KeyboardInterrupt:
    print("\nVED: Shutting down...")
    save_json(MEMORY_FILE, memory)
    save_convo()
finally:
    keyboard.unhook_all()
    if os.path.exists(TMP_INPUT):
        os.remove(TMP_INPUT)