# Mexo JARVIS — PC Full (Zeno + JARVIS)

PC wala poora assistant. **App start hote hi female character "Zeno" pehle

> v8.9: kami wali file ab **data/improvements.txt** hai — bolo
> "ye kami hai ..." ya "note karo ...", tareekh ke saath note hogi.
> Drawer me **📝 KAMI NOTE (improvements.txt)** button se dekho.
> "Hey Zeno ..." / "Hey Jarvis ..." bolne par wahi character
> jawab dega. Mic mute button pehle se hai (MICROPHONE MUTED).
open hogi** — cyan holographic look, "zeno is speaking/thinking/listening",
laal TERMINATE button, new/classic toggle. Switch button ya voice se
"Jarvis ko bulao" bolne par male JARVIS aa jayega — mardana
holographic chehra, laal glow aankhein, armor kandhe, bolne par asal
honth/jabda movement, aankh jhapakna. Upar **⇄ ZENO** se wapas Zeno,
Zeno hamesha pehle wala **2D jeevant chehra** rahegi (asal honth
movement, blink). Jarvis ke liye **new** se asal **3D character**
(ghumta sir, mouse drag karke ghumao, bolte jabda, armor), **classic**
se purana 2D image wala chehra. "ChatGPT kholo aur dog ki image banao" bolo to
AI site prompt ke saath khulegi; "image download kar lo, Dogs folder
me save karo" par Downloads ki nayi image Pictures/Dogs me rakh dega.
Dono ki memory alag hai.

> Base code Mark-LIV JARVIS par hai (LICENSE file dekho — CC BY-NC 4.0,
> FatihMakes; personal/non-commercial use ke liye). Naam har jagah Mexo
> kar diya gaya hai, Zeno character aur uski memory alag se jodi gayi hai.

## Install (Windows / Mac / Linux)

1. Python 3.11–3.13 install karo (python.org, "Add to PATH" tick).
2. Is folder me terminal/PowerShell kholo:
   ```
   pip install -r requirements.txt
   ```
   Ya ek saath setup ke liye: `python setup.py`
3. Chalao — pehli baar app khulte hi Zeno bolegi key dalne ko. Wahi screen
   par apni **Gemini API key** paste karke INITIALISE dabao (free key
   aistudio.google.com/apikey se milti hai). Baad me key badalni ho to
   upar ⚙ drawer me **🔑 API KEY SETTINGS** button hai — wahan nayi key
   dalke SAVE KEY dabao, bina restart kiye nayi key chal jayegi.
   ElevenLabs key bhi wahi optional hai. Key sirf tumhare PC par rehti
   hai, screen par dots me dikhti hai, kahin bheji nahi jati.
4. Chalane ka command:
   ```
   python main.py
   ```

## Zeno (female) — pehle open hogi

Uska dimaag alag file `core/zeno.py` me hai: love/care, emotional mood
pehchanna, halki pyaari jealous, chhota gussa aur maan jana — sab
offline, bina API ke. Wake phrase: "Hey Zeno", switch: "Zeno ko bulao".

- Look: cyan holographic silhouette, lambe baal, scanline glow.
- Awaaz: soft female Hindi (config me `"voice_choice": "zeno_female"`,
  Gemini Live voice `"voice_name": "Kore"`).
- Naam badalna ho to `config/api_keys.json` me `"female_name"` badal do.
- Care: "aaj bahut thak gaya hu", "udaas hu", "good night" — Zeno care se
  jawab degi aur mood apni memory me note karegi.
- Upar **⇄ JARVIS** button se male par switch; **classic** se purana HUD;
  **TERMINATE** se baat-cheet roko.

## Memory files (alag-alag)

- `memory/female_memory.json` — Zeno ki yaad (care, mood, pasand)
- `memory/male_memory.json` — JARVIS ki yaad (kaam wali baatein)
- `memory/long_term.json` — common long-term memory
- Password/OTP/API key kabhi memory me save nahi hota.

## All tasks

Browser control, computer control/settings, social manager, message bhejna,
screen dekhna, file controller/processor, reminder, weather, YouTube,
code helper, dev agent, flight finder, game updater, desktop, notifications,
account helper — sab actions jude hain. Koi optional package na ho to wo
feature saaf message dega, poora app crash nahi hoga.

## Character config (`config/api_keys.json`)

```json
"character": "female",
"female_name": "Zeno",
"male_name": "JARVIS",
"voice_choice": "zeno_female",
"voice_name": "Kore",
"user_name": "Mexo"
```

Created by Mexo.
