@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ============================================================
echo  Ultron Awaaz Install - XTTS-v2 voice cloning
echo ============================================================
echo.
echo Sir, ye ek baar ka install hai. Isme CPU wala PyTorch aur
echo coqui-tts aayega - kul mila ke lagbhag 2 GB download hoga
echo aur kuch minute lagenge. Internet chahiye.
echo.
echo Bina iske bhi JARVIS chalega, bas Ultron ki jagah male
echo fallback awaaz bolegi.
echo.
pause

echo.
echo [1/4] Python check kar raha hu...
python --version
if errorlevel 1 (
    echo.
    echo ERROR: Python nahi mila. Pehle python.org se Python 3.10 ya 3.11
    echo install karo, "Add Python to PATH" tick karke. Phir ye file dobara chalao.
    pause
    exit /b 1
)

echo.
echo [2/4] CPU PyTorch install ho raha hai - sabse bada hissa, sabr rakho...
python -m pip install --upgrade pip
python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
    echo.
    echo ERROR: PyTorch install fail hua. Internet check karke dobara chalao.
    pause
    exit /b 1
)

echo.
echo [3/4] coqui-tts aur male fallback awaaz ke package install ho rahe hain...
python -m pip install "coqui-tts>=0.24" "edge-tts>=6.1,<8" "miniaudio>=1.2,<2"
if errorlevel 1 (
    echo.
    echo ERROR: coqui-tts install fail hua.
    echo Agar Python 3.12 ya usse naya hai to coqui-tts kabhi kabhi atakta hai -
    echo Python 3.11 laga ke dobara try karo.
    pause
    exit /b 1
)

echo.
echo [4/4] Check kar raha hu ki Ultron awaaz taiyaar hai ya nahi...
set COQUI_TOS_AGREED=1
python -c "import importlib.util,pathlib; ok=importlib.util.find_spec('TTS') is not None; ref=pathlib.Path('voice/ultron-reference.wav').exists(); print('XTTS installed:',ok); print('Ultron reference file:',ref); raise SystemExit(0 if (ok and ref) else 1)"
if errorlevel 1 (
    echo.
    echo ERROR: Check fail hua - upar dekho kya missing hai.
    echo voice\ultron-reference.wav file Mark-LIV folder me honi chahiye.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo  HO GAYA SIR! Ultron awaaz taiyaar hai.
echo.
echo  Ab JARVIS chalao aur bolo: "Ultron wali awaaz me bolo"
echo  ya Settings - CUSTOM VOICE me Ultron chuno.
echo.
echo  Dhyaan do: pehli baar Ultron bolne par model download hoga
echo  (lagbhag 1.8 GB, ek baar) aur CPU par har sentence banne me
echo  kuch second lagenge. Ek baar bola sentence cache ho jata hai,
echo  dobara turant bajega.
echo ============================================================
pause
