# Jarvis check file - Mark-LIV-main folder me rakho aur chalao: python test_jarvis.py
# Ye kuch band/minimize nahi karega, sirf report dikhayega.
import os, sys, datetime
print("Folder:", os.getcwd())
for f in ["core/windows.py", "core/displays.py", "actions/computer_control.py",
          "actions/computer_settings.py", "core/prompt.txt", "core/dpi.py",
          "core/apps.py", "actions/send_message.py",
          "core/barge_in.py", "actions/social_manager.py"]:
    if os.path.exists(f):
        t = datetime.datetime.fromtimestamp(os.path.getmtime(f))
        print("MIL GAYI:", f, "| date:", t.strftime("%d-%m-%Y %H:%M"))
    else:
        print("NAHI MILI:", f, "<-- patch sahi jagah extract nahi hua")
try:
    sys.path.insert(0, os.getcwd())
    from core import displays, windows
    from core.dpi import ensure_dpi_awareness
    print("DPI status:", ensure_dpi_awareness())
    print("\n--- DISPLAYS ---")
    for d in displays.list_displays():
        print(d)
    print("\n--- KHULI WINDOWS ---")
    print(windows.list_windows_text())
    from core import apps
    print("\n--- SOFTWARE INSTALL HAI YA NAHI ---")
    for naam in ["WhatsApp", "Telegram", "Chrome", "Photoshop",
                 "Illustrator", "Microsoft Edge", "Discord", "Spotify"]:
        print(naam, "->", apps.check_app(naam).describe())
    for naam in ["Microsoft Edge", "File Explorer", "Chrome"]:
        mile = windows.find_windows(naam, windows.enumerate_windows())
        print(naam, "->", len(mile), "window mili")
    from memory.config_manager import (get_barge_in_enabled,
                                       get_barge_in_sensitivity)
    print("\n--- BARGE-IN (beech me tokna) ---")
    print("Barge-in:", "ON" if get_barge_in_enabled() else "OFF",
          "| sensitivity:", get_barge_in_sensitivity())
    from actions import social_manager as sm
    items = [i for i in sm.load_queue()
             if i.get("status") in ("scheduled", "needs_approval")]
    print("\n--- SCHEDULED POSTS ---")
    print("\n".join(sm._describe(i) for i in items)
          if items else "Koi scheduled post nahi hai.")
    print("Queue file:", sm.QUEUE_PATH)
except Exception as e:
    import traceback; traceback.print_exc()
    print("\nERROR:", e)
input("\nBand karne ke liye Enter dabao...")
