# VED — Local AI Companion

A voice and text driven AI assistant that runs fully offline using Ollama (llama3). Built for personal use with persistent memory, a customizable personality, and system-level controls.

---

## Features

- Voice input via microphone and text input via hotkey popup
- Mood-aware text to speech using Edge TTS
- Opens and closes apps, websites, and fetches system time
- Persistent memory with rolling context and conversation history
- User notes system for runtime preference injection
- Background conversation titling (non-blocking)
- Multi-action parsing — handle multiple commands in one sentence

---

## Requirements

- Windows (uses `CREATE_NEW_CONSOLE` for popup)
- Python 3.10+
- [Ollama](https://ollama.com) installed and running with `llama3` pulled

```bash
ollama pull llama3
```

### Python dependencies

```bash
pip install ollama edge-tts pygame SpeechRecognition keyboard pyaudio
```

---

## Setup

1. Clone the repo
2. Install dependencies
3. Make sure Ollama is running in the background
4. Run the assistant:

```bash
python ved12.py
```

---

## Hotkeys

| Hotkey | Action |
|--------|--------|
| `Alt+V` | Voice input |
| `Alt+T` | Text input popup |

---

## File Structure

```
ved12.py              # Main assistant loop
ved_input_popup.py    # Text input terminal popup
ved_personality.txt   # VED's system prompt and personality
ved_memory.json       # Auto-generated — rolling conversation memory
ved_notes.json        # Auto-generated — persistent user preferences
previousconvo/        # Auto-generated — saved conversation history
```

> `ved_memory.json`, `ved_notes.json`, and `previousconvo/` are excluded from the repo via `.gitignore` and will be created automatically on first run.

---

## Commands

| Input | Action |
|-------|--------|
| `note <text>` | Save a personal preference or rule |
| `recall last` | Load last conversation as context |
| `recall <title>` | Search and load a past conversation |
| `stop recall` | Clear loaded recall context |
| `exit` | Shut down VED |

---

## Stack

- [Ollama](https://ollama.com) — local LLM inference (llama3)
- [Edge TTS](https://github.com/rany2/edge-tts) — neural text to speech
- [SpeechRecognition](https://pypi.org/project/SpeechRecognition/) — voice input
- [Pygame](https://www.pygame.org/) — audio playback
- [Keyboard](https://github.com/boppreh/keyboard) — global hotkeys

---

## Notes

- Runs entirely offline after setup — no cloud API required
- Personality and behavior can be customized via `ved_personality.txt`
- Memory is capped at the last 20 messages to manage context size

---

*Built by Vansh*
