import subprocess
import os
import sys
import time
import re
import json
from glob import glob

YT_DLP_PATH = "yt-dlp"
RESUME_FILE = "resume_state.json"

def clear_screen():
    os.system('clear')

def get_url():
    clear_screen()
    url = input("Enter YouTube URL: ").strip()
    if not url:
        print("No URL entered.")
        input("\nPress Enter to continue...")
        return None
    return url

def get_cookies_arg():
    while True:
        clear_screen()
        choice = input("Use cookies? (1 = Yes with cookies.txt, 0 = No): ").strip()
        if choice == "1":
            if os.path.exists("cookies.txt"):
                return ["--cookies", "cookies.txt"]
            else:
                print("cookies.txt not found! Continuing without cookies.")
                input("Press Enter...")
                return []
        elif choice == "0":
            return []
        else:
            print("Please enter 1 or 0.")

def show_default_formats(url, cookies_args):
    clear_screen()
    print("=== Available Formats ===\n")
    subprocess.run([YT_DLP_PATH] + cookies_args + ["-F", url])
    input("\nPress Enter to continue...")

def show_default_formats_for_item(url, cookies_args, item):
    subprocess.run([YT_DLP_PATH] + cookies_args + ["--playlist-items", str(item), "-F", url])

# ==================== VIDEO INFO + ID EXTRACTION ====================

def get_video_info(url, cookies_args, format_code, playlist_item=None):
    base_args = cookies_args[:]
    if playlist_item is not None:
        base_args += ["--playlist-items", str(playlist_item)]

    name_args = [YT_DLP_PATH] + base_args + ["-f", format_code, "--print", "filename", url]
    name_result = subprocess.run(name_args, capture_output=True, text=True)
    expected_name = name_result.stdout.strip()

    size_args = [YT_DLP_PATH] + base_args + ["-f", format_code, "--print", "filesize", url]
    size_result = subprocess.run(size_args, capture_output=True, text=True)
    size_str = size_result.stdout.strip()
    filesize = int(size_str) if size_str.isdigit() else None

    video_id_match = re.search(r'\[([a-zA-Z0-9_-]{11})\]', expected_name)
    video_id = video_id_match.group(1) if video_id_match else None

    return expected_name, filesize, video_id

# ==================== SMART DUPLICATE CHECK (TWO-STEP) ====================
# 1. Find files with similar title (cleaned base name)
# 2. Among them, check if any has exact same size → true duplicate → skip

def is_duplicate_smart(title_base, ext, expected_size):
    if expected_size is None:
        return None

    # Pattern: any file that starts with the cleaned title base, has any [stuff], and correct extension
    pattern = f"{title_base}*[{ext[1:]}]" if ext.startswith('.') else f"{title_base}*{ext}"
    candidates = glob(pattern)

    for candidate in candidates:
        if candidate.endswith(".part") or "temp." in candidate:
            continue
        try:
            if os.path.getsize(candidate) == expected_size:
                return candidate
        except:
            pass
    return None

# ==================== UNIQUE FILENAME (KEEPS [ID] IN ALL FILES) ====================

def find_unique_filename(title_part, suffix, video_id, ext):
    base = title_part.strip()
    if suffix:
        base += f" {suffix}"
    base_with_id = f"{base} [{video_id}]"

    candidate = f"{base_with_id}{ext}"
    if not os.path.exists(candidate):
        return candidate

    i = 2
    while True:
        candidate = f"{base_with_id} ({i}){ext}"
        if not os.path.exists(candidate):
            return candidate
        i += 1

# ==================== DOWNLOAD WITH PROGRESS ====================

def download_with_progress(args):
    try:
        process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        progress_pattern = re.compile(r"\[download\]\s*([\d\.]+)%\s*of\s*~?([\d\.]+[KMG]?)")
        last_progress = -1
        stalled_start = None
        STALL_THRESHOLD = 15

        print("\nStarting download...\n")

        for line in process.stdout:
            line = line.rstrip()
            if line:
                print(line)
            match = progress_pattern.search(line)
            if match:
                progress = float(match.group(1))
                if progress > last_progress + 0.1:
                    last_progress = progress
                    stalled_start = None
                    print(f"\033[92m█ Progress: {progress:.1f}% (Downloading...)\033[0m")
                else:
                    if stalled_start is None:
                        stalled_start = time.time()
                    elif time.time() - stalled_start > STALL_THRESHOLD:
                        print(f"\033[91m█ No progress for {STALL_THRESHOLD}s – Check internet?\033[0m")
                        stalled_start = time.time()

        process.wait()
        return process.returncode == 0
    except Exception as e:
        print(f"\n\033[91mError: {e}\033[0m")
        return False

# ==================== CORE DOWNLOAD FUNCTION ====================

def attempt_download(format_code, part_name="", playlist_item=None, url=None, cookies_args=None):
    expected_name, expected_size, video_id = get_video_info(url, cookies_args, format_code, playlist_item)
    if not expected_name or not video_id:
        print("Could not retrieve video info or ID.")
        return False

    # Extract clean title base (without any [ID] or duplicate markers)
    match = re.match(r'(.*)\s*\[[a-zA-Z0-9_-]{11}\](\.[a-z0-9]+)$', expected_name)
    if not match:
        print("Unexpected filename format from yt-dlp.")
        return False

    title_base = match.group(1).strip()
    ext = match.group(2)

    # Suffix for audio part
    suffix = "audio" if part_name == "AUDIO" else ""

    print(f"\nChecking duplicate for {part_name or 'FILE'} ({format_code})...")
    duplicate = is_duplicate_smart(title_base, ext, expected_size)
    if duplicate:
        print(f"\033[92m✓ Already downloaded (matched by size): {duplicate}\033[0m")
        return True  # Skip download

    unique_name = find_unique_filename(title_base, suffix, video_id, ext)
    print(f"Downloading {part_name or 'FILE'} ({format_code}) → {unique_name}")

    base_args = cookies_args[:]
    if playlist_item is not None:
        base_args += ["--playlist-items", str(playlist_item)]

    # Validate format
    validate_args = [YT_DLP_PATH] + base_args + ["-F", url]
    validate_result = subprocess.run(validate_args, capture_output=True, text=True)
    
    if format_code not in validate_result.stdout:
        clear_screen()
        print(f"\033[91mInvalid or unavailable format: {format_code}\033[0m")
        print("This format code is not available for the selected video.")
        input("\nPress Enter to continue...")
        return False

    args = [YT_DLP_PATH] + base_args + [
        "-f", format_code,
        "--continue",
        "--no-overwrites",
        "--output", unique_name,
        url
    ]

    success = download_with_progress(args)
    if success and os.path.exists(unique_name):
        size_mb = os.path.getsize(unique_name) / (1024*1024)
        print(f"\n\033[92m✓ Saved: {unique_name} ({size_mb:.1f} MB)\033[0m")
    elif not success:
        part_file = unique_name + ".part"
        if os.path.exists(part_file):
            print("\nPartial file remains → can be resumed later.")
    return success

# ==================== PLAYLIST RANGE PARSER ====================

def parse_playlist_items(prange, total):
    if prange.lower() == "all":
        return list(range(1, total + 1))
    items = []
    for part in prange.replace(" ", "").split(','):
        if '-' in part:
            start, end = map(int, part.split('-'))
            items.extend(range(start, end + 1))
        else:
            items.append(int(part))
    return [x for x in items if 1 <= x <= total]

# ==================== RESUME STATE ====================

def save_resume_state(download_type, url, cookies_args, fchoice, **kwargs):
    state = {"type": download_type, "url": url, "cookies_args": cookies_args, "fchoice": fchoice}
    state.update(kwargs)
    with open(RESUME_FILE, "w") as f:
        json.dump(state, f)

def load_resume_state():
    if os.path.exists(RESUME_FILE):
        try:
            with open(RESUME_FILE, "r") as f:
                return json.load(f)
        except:
            return None
    return None

def delete_resume_state():
    if os.path.exists(RESUME_FILE):
        os.remove(RESUME_FILE)

# ==================== SINGLE VIDEO ====================

def download_single_or_playlist(url, cookies_args, fchoice=None, is_resume=False):
    clear_screen()
    print("=== Download Single Video ===\n")
    if not fchoice:
        print("Examples: best | 137 | 247+ba | bestvideo+bestaudio")
        fchoice = input("\nFormat: ").strip()
        if not fchoice:
            input("\nNo format. Press Enter...")
            return

    success = False
    try:
        if "+" in fchoice:
            v_code, a_code = [x.strip() for x in fchoice.split("+", 1)]
            success = attempt_download(v_code, "VIDEO", url=url, cookies_args=cookies_args)
            if success:
                success = attempt_download(a_code, "AUDIO", url=url, cookies_args=cookies_args)
        else:
            success = attempt_download(fchoice, "FILE", url=url, cookies_args=cookies_args)
    except:
        success = False

    if not success and not is_resume:
        save_resume_state("single", url, cookies_args, fchoice)

    if success:
        delete_resume_state()
        print("\n\033[92mDownload completed!\033[0m")
    input("\nPress Enter to return...")

# ==================== PLAYLIST ====================

def download_playlist(url, cookies_args, prange=None, fchoice=None, start_idx=0, skipped=None, is_resume=False):
    clear_screen()
    print("=== Playlist Download ===\n")

    result = subprocess.run([YT_DLP_PATH] + cookies_args + ["--flat-playlist", "--print", "id", url],
                            capture_output=True, text=True)
    ids = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    total = len(ids)
    if total == 0:
        print("No videos found or invalid playlist.")
        input("Press Enter...")
        return

    print(f"Playlist has {total} videos.\n")

    if not prange:
        print("Enter range: all | 1-10 | 1,3,5 | 7 | 1-10 3,7")
        prange = input("Range (or 'all'): ").strip()
        if not prange:
            prange = "all"

    items = parse_playlist_items(prange, total)
    if not items:
        print("Invalid range.")
        input("Press Enter...")
        return

    print(f"Selected videos: {len(items)}\n")

    if not fchoice:
        print("Examples: best | 137 | bestvideo+bestaudio | 247+ba")
        fchoice = input("\nFormat: ").strip()
        if not fchoice:
            input("No format. Press Enter...")
            return

    is_merge = "+" in fchoice
    v_code = fchoice if not is_merge else fchoice.split("+", 1)[0].strip()
    a_code = None if not is_merge else fchoice.split("+", 1)[1].strip()

    if skipped is None:
        skipped = []

    for i in range(start_idx, len(items)):
        idx = items[i]
        print(f"\n[{idx}/{total}] Processing video {idx}...")

        success = attempt_download(v_code, "VIDEO" if is_merge else "", playlist_item=idx, url=url, cookies_args=cookies_args)
        if is_merge:
            success &= attempt_download(a_code, "AUDIO", playlist_item=idx, url=url, cookies_args=cookies_args)

        if not success:
            title_result = subprocess.run([YT_DLP_PATH] + cookies_args + ["--playlist-items", str(idx), "--print", "%(title)s", url],
                                          capture_output=True, text=True)
            title = title_result.stdout.strip() or f"Video {idx}"
            print(f"✗ Failed: {title}")
            skipped.append((idx, title))
            save_resume_state("playlist", url, cookies_args, fchoice, prange=prange, start_idx=i+1, skipped=skipped)
            input("\nPress Enter to return to menu...")
            return

    if skipped:
        print(f"\n{len(skipped)} videos failed earlier. Handling now...")
        for idx, title in skipped[:]:
            clear_screen()
            print(f"Failed video: {title} (#{idx})")
            show_default_formats_for_item(url, cookies_args, idx)
            new_fmt = input("\nNew format (or 's' to skip): ").strip()
            if new_fmt.lower() == 's':
                continue
            v_new = new_fmt.split("+")[0] if "+" in new_fmt else new_fmt
            success = attempt_download(v_new, "VIDEO" if "+" in new_fmt else "", playlist_item=idx, url=url, cookies_args=cookies_args)
            if "+" in new_fmt:
                a_new = new_fmt.split("+")[1]
                success &= attempt_download(a_new, "AUDIO", playlist_item=idx, url=url, cookies_args=cookies_args)
            if success:
                skipped.remove((idx, title))

        if skipped:
            save_resume_state("playlist", url, cookies_args, fchoice, prange=prange, start_idx=len(items), skipped=skipped)

    delete_resume_state()
    print("\n\033[92mPlaylist download finished!\033[0m")
    input("\nPress Enter to return...")

# ==================== RESUME ====================

def resume_unfinished():
    state = load_resume_state()
    if not state:
        clear_screen()
        print("No unfinished download.")
        input("Press Enter...")
        return

    url = state["url"]
    cookies_args = state.get("cookies_args", [])
    fchoice = state["fchoice"]

    if state["type"] == "single":
        download_single_or_playlist(url, cookies_args, fchoice, is_resume=True)
    elif state["type"] == "playlist":
        download_playlist(url, cookies_args,
                          state.get("prange"),
                          fchoice,
                          state.get("start_idx", 0),
                          state.get("skipped", []),
                          is_resume=True)

# ==================== MAIN MENU ====================

def main_menu():
    while True:
        clear_screen()
        print("=== YT-DLP Helper (iOS a-Shell) ===")
        print("1 - Download Single Video")
        print("2 - Show Formats Only")
        print("3 - Download Playlist")
        print("4 - Resume Unfinished Download")
        print("0 - Exit")
        choice = input("\nSelect option: ").strip()

        if choice == "0":
            clear_screen()
            print("Goodbye!")
            sys.exit(0)

        if choice not in ["1", "2", "3", "4"]:
            input("Invalid option. Press Enter...")
            continue

        if choice == "4":
            resume_unfinished()
            continue

        url = get_url()
        if not url:
            continue

        cookies_args = get_cookies_arg()

        if choice == "1":
            download_single_or_playlist(url, cookies_args)
        elif choice == "2":
            show_default_formats(url, cookies_args)
            input("\nPress Enter to return...")
        elif choice == "3":
            download_playlist(url, cookies_args)

if __name__ == "__main__":
    main_menu()