import subprocess
import shutil
import time
from pathlib import Path

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
ARTIFACT_DIR = Path(r"C:\Users\aksha\.gemini\antigravity\brain\7e3d206b-7514-4b1b-beff-30a5409d90c0")
WORKSPACE_DIR = Path(r"C:\Users\aksha\Downloads\TacticalGhost")

TARGETS = [
    ("http://127.0.0.1:3000/?mode=video", "phase21_01_video_intelligence_centre.png"),
    ("http://127.0.0.1:3000/?mode=dashboard", "phase21_02_redesigned_landing_dashboard.png"),
]

def capture_url(url, out_name):
    out_path = WORKSPACE_DIR / out_name
    cmd = [
        CHROME,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        f"--screenshot={out_path}",
        "--window-size=1600,1050",
        url
    ]
    print(f"Capturing {out_name} from {url}...")
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if out_path.exists() and out_path.stat().st_size > 5000:
            print(f"✓ Created {out_name} ({out_path.stat().st_size} bytes)")
            art_path = ARTIFACT_DIR / out_name
            shutil.copyfile(out_path, art_path)
            print(f"  Copied to artifact dir: {art_path}")
            return True
        else:
            print(f"✗ Failed or empty: {out_name}")
            return False
    except Exception as e:
        print(f"Error capturing {out_name}: {e}")
        return False

def main():
    print("=== CAPTURING PHASE 21 VERIFICATION SCREENSHOTS ===")
    for url, filename in TARGETS:
        capture_url(url, filename)
        time.sleep(2)
    print("=== FINISHED CAPTURING PHASE 21 SCREENSHOTS ===")

if __name__ == "__main__":
    main()
