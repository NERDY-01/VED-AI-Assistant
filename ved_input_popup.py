import os

# Must be in the same directory as ved8.py
os.chdir(os.path.dirname(os.path.abspath(__file__)))

TMP_INPUT = "ved_input.tmp"

print("=" * 36)
print("  VED — Text Input")
print("=" * 36)

try:
    text = input("You: ").strip()
    if text:
        with open(TMP_INPUT, "w", encoding="utf-8") as f:
            f.write(text)
        print("Sent to VED.")
    else:
        print("Nothing entered.")
except (KeyboardInterrupt, EOFError):
    print("Cancelled.")