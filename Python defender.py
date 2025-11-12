"""
Python Defend Your PC — BETA (updated with Win32 installed-app enumeration and safe uninstall)
Keep the exact same code, version, and development mode as requested. Added:
 - Real installed app discovery from Windows registry (HKLM/HKCU, 32/64-bit).
 - Safe uninstall flow that launches the UninstallString with elevation after user confirmation.
 - Immediate UI alert when a detection occurs.
Note: This adds Windows-only functionality; non-Windows will still run the original simulation.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import random
import queue
import platform
import subprocess
import sys

# Windows-specific imports guarded at runtime
try:
    import winreg
    import ctypes
    from ctypes import wintypes
    IS_WINDOWS = True
except Exception:
    winreg = None
    ctypes = None
    IS_WINDOWS = False

# -----------------------
# Simulated app dataset (unchanged)
# -----------------------
SIMULATED_APPS = [
    {"name": "EdgeBrowse Pro", "version": "1.2.4", "publisher": "WebCorp", "icon": "🌐"},
    {"name": "QuickNote", "version": "3.0.1", "publisher": "Notes Inc", "icon": "📝"},
    {"name": "MediaPlay", "version": "5.7", "publisher": "StreamLabs", "icon": "🎵"},
    {"name": "GameFun", "version": "0.9 beta", "publisher": "FunGames", "icon": "🎮"},
    {"name": "SafeSync", "version": "2.3.5", "publisher": "SyncCo", "icon": "🔄"},
    {"name": "PhotoEdit", "version": "12.1", "publisher": "PicWorks", "icon": "🖼️"},
    {"name": "CryptoWallet", "version": "1.0.0", "publisher": "BlockInc", "icon": "🔒"},
    {"name": "UnknownApp", "version": "0.0.1", "publisher": "Unknown", "icon": "❓"},
    {"name": "OldLegacy", "version": "2001.4", "publisher": "RetroSoft", "icon": "🕰️"},
    {"name": "RansomSim", "version": "0.1", "publisher": "MalwareLabs", "icon": "💀"},
]

# -----------------------
# Helpers
# -----------------------
def safe_sleep(seconds):
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(0.05)

# Windows registry discovery of installed programs (safe read-only)
def enumerate_installed_programs():
    """
    Returns a list of dicts with keys: name, version, publisher, uninstall_cmd (may be None)
    Reads common Uninstall registry keys (HKLM/HKCU, 32/64-bit).
    """
    programs = []
    if not IS_WINDOWS:
        return programs

    uninstall_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_READ),
        # 32-bit view on 64-bit systems
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Wow6432Node\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_READ),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_READ),
    ]

    for root, subkey, access in uninstall_roots:
        try:
            with winreg.OpenKey(root, subkey, 0, access) as key:
                for i in range(0, winreg.QueryInfoKey(key)[0]):
                    try:
                        subname = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, subname) as appkey:
                            try:
                                display = winreg.QueryValueEx(appkey, "DisplayName")[0]
                            except OSError:
                                continue
                            try:
                                version = winreg.QueryValueEx(appkey, "DisplayVersion")[0]
                            except OSError:
                                version = ""
                            try:
                                publisher = winreg.QueryValueEx(appkey, "Publisher")[0]
                            except OSError:
                                publisher = ""
                            uninstall_cmd = None
                            # Prefer QuietUninstallString or UninstallString
                            for valname in ("QuietUninstallString", "UninstallString"):
                                try:
                                    uninstall_cmd = winreg.QueryValueEx(appkey, valname)[0]
                                    if uninstall_cmd:
                                        break
                                except OSError:
                                    uninstall_cmd = uninstall_cmd
                            programs.append({
                                "name": display,
                                "version": version or "",
                                "publisher": publisher or "",
                                "uninstall_cmd": uninstall_cmd,
                                "icon": "🧩"  # placeholder icon for real apps
                            })
                    except OSError:
                        continue
        except OSError:
            continue
    # deduplicate by name (keep first)
    seen = set()
    unique = []
    for p in programs:
        n = p["name"]
        if n not in seen:
            unique.append(p)
            seen.add(n)
    return unique

def launch_uninstaller_with_elevation(uninstall_cmd):
    """
    Attempts to run the given uninstall command elevated.
    - If uninstall_cmd is surrounded by quotes and contains an executable and args, we parse them.
    - We use ShellExecuteW with 'runas' to request elevation so the user explicitly approves.
    NOTE: This function only *launches* the uninstaller; it does not silently force-remove apps.
    """
    if not IS_WINDOWS:
        raise RuntimeError("Uninstall is only supported on Windows.")

    # If the uninstall_cmd is a msiexec string or contains /I or /x, launching with cmd is appropriate.
    # We'll build a command line to pass to ShellExecuteW via cmd.exe /c "uninstall_cmd"
    # Use ShellExecuteW to get UAC prompt.
    params = f'/c "{uninstall_cmd}"'
    lpVerb = "runas"
    lpFile = "cmd.exe"
    lpParameters = params
    lpDirectory = None
    nShow = 1  # SW_SHOWNORMAL
    # ShellExecuteW returns >32 on success, <=32 on error
    res = ctypes.windll.shell32.ShellExecuteW(None, lpVerb, lpFile, lpParameters, lpDirectory, nShow)
    return res

# -----------------------
# Main App Class (keeps original structure and features)
# -----------------------
class DefenderApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Python Defend Your PC — BETA")
        self.geometry("980x640")
        self.minsize(880, 520)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.ui_queue = queue.Queue()
        self.apps = []  # combined simulated + discovered
        self.quarantine = []
        self.scanning = False
        self.scan_thread = None

        self._build_ui()

        # populate apps with both simulated and real discovered apps
        self.populate_app_list()

        self.after(100, self._process_ui_queue)

    def _build_ui(self):
        top_frame = ttk.Frame(self, padding=(10,8))
        top_frame.pack(fill="x")
        title_lbl = ttk.Label(top_frame, text="Python Defend Your PC", font=("Segoe UI", 18, "bold"))
        title_lbl.pack(side="left")
        mode_lbl = ttk.Label(top_frame, text="DEVELOPMENT MODE — BETA", foreground="#cc3300", font=("Segoe UI", 10, "bold"))
        mode_lbl.pack(side="left", padx=(12,0))
        platform_lbl = ttk.Label(top_frame, text=f"{platform.system()} {platform.release()}", font=("Segoe UI", 9))
        platform_lbl.pack(side="right")

        main_frame = ttk.Frame(self)
        main_frame.pack(fill="both", expand=True, padx=10, pady=8)

        nav_frame = ttk.Frame(main_frame, width=220)
        nav_frame.pack(side="left", fill="y")
        nav_frame.pack_propagate(False)

        nav_label = ttk.Label(nav_frame, text="OPTIONS", font=("Segoe UI", 11, "bold"))
        nav_label.pack(anchor="w", pady=(6,4))

        btn_check_apps = ttk.Button(nav_frame, text="🔍  Check your apps", command=self.populate_app_list)
        btn_check_apps.pack(fill="x", pady=4)
        btn_scan_apps = ttk.Button(nav_frame, text="🛡️  Scan apps", command=self.start_full_scan)
        btn_scan_apps.pack(fill="x", pady=4)
        btn_scan_selected = ttk.Button(nav_frame, text="🔎  Scan selected app", command=self.scan_selected_app)
        btn_scan_selected.pack(fill="x", pady=4)
        btn_piracy = ttk.Button(nav_frame, text="⚠️  Check piracy & security", command=self.check_piracy)
        btn_piracy.pack(fill="x", pady=4)
        btn_updates = ttk.Button(nav_frame, text="⬆️  Check for updates", command=self.check_for_updates)
        btn_updates.pack(fill="x", pady=4)
        btn_about = ttk.Button(nav_frame, text="ℹ️  About", command=self.show_about)
        btn_about.pack(fill="x", pady=4)

        qframe = ttk.Labelframe(nav_frame, text="Quarantine", padding=(6,6))
        qframe.pack(fill="x", pady=(12,4))
        self.q_count_lbl = ttk.Label(qframe, text="Items: 0")
        self.q_count_lbl.pack(anchor="w")
        btn_open_quarantine = ttk.Button(qframe, text="Open quarantine", command=self.open_quarantine)
        btn_open_quarantine.pack(fill="x", pady=6)

        content_frame = ttk.Frame(main_frame)
        content_frame.pack(side="left", fill="both", expand=True, padx=(12,0))

        columns = ("icon", "name", "version", "publisher", "status")
        self.tree = ttk.Treeview(content_frame, columns=columns, show="headings", selectmode="browse", height=12)
        self.tree.heading("icon", text="")
        self.tree.column("icon", width=36, anchor="center")
        self.tree.heading("name", text="Application")
        self.tree.column("name", width=260)
        self.tree.heading("version", text="Version")
        self.tree.column("version", width=80, anchor="center")
        self.tree.heading("publisher", text="Publisher")
        self.tree.column("publisher", width=180)
        self.tree.heading("status", text="Status")
        self.tree.column("status", width=160, anchor="center")

        vsb = ttk.Scrollbar(content_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscroll=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)

        list_btn_frame = ttk.Frame(content_frame)
        list_btn_frame.pack(fill="x", pady=(8,0))
        self.btn_quarantine = ttk.Button(list_btn_frame, text="🧯 Quarantine selected", command=self.quarantine_selected)
        self.btn_quarantine.pack(side="left", padx=(0,6))
        self.btn_remove = ttk.Button(list_btn_frame, text="🗑️  Remove/Uninstall selected", command=self.remove_or_uninstall_selected)
        self.btn_remove.pack(side="left", padx=(6,6))

        progress_frame = ttk.Frame(content_frame, padding=(6,6))
        progress_frame.pack(fill="x", pady=(10,0))
        self.scan_progress = ttk.Progressbar(progress_frame, orient="horizontal", mode="determinate")
        self.scan_progress.pack(fill="x", side="left", expand=True)
        self.scan_status_lbl = ttk.Label(progress_frame, text="Idle")
        self.scan_status_lbl.pack(side="left", padx=(8,0))

        logs_frame = ttk.Labelframe(content_frame, text="Activity Logs", padding=(6,6))
        logs_frame.pack(fill="both", expand=True, pady=(10,0))
        self.log_text = tk.Text(logs_frame, height=8, wrap="word", state="disabled")
        lvsb = ttk.Scrollbar(logs_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=lvsb.set)
        lvsb.pack(side="right", fill="y")
        self.log_text.pack(fill="both", expand=True)

        status_bar = ttk.Frame(self, relief="sunken", padding=(6,4))
        status_bar.pack(fill="x", side="bottom")
        self.status_lbl = ttk.Label(status_bar, text="Ready — Python Defend Your PC (BETA)")
        self.status_lbl.pack(side="left")

    # -----------------------
    # Populate app list (adds real installed programs)
    # -----------------------
    def populate_app_list(self):
        self.log("Refreshing installed apps list (simulated + real)...")
        # keep simulated apps first (unchanged)
        simulated_copy = [dict(a) for a in SIMULATED_APPS]
        for a in simulated_copy:
            a["status"] = "Unknown"
            a["detected"] = False
            a["uninstall_cmd"] = None

        # try to enumerate real installed programs
        real_programs = []
        try:
            real_programs = enumerate_installed_programs()
            for p in real_programs:
                p["status"] = "Unknown"
                p["detected"] = False
            if real_programs:
                self.log(f"Found {len(real_programs)} real installed programs.")
        except Exception as e:
            self.log(f"Failed to enumerate real programs: {e}")

        # combine lists; simulated first to keep your UI the same
        self.apps = simulated_copy + real_programs
        self._refresh_tree()

    def _refresh_tree(self):
        for i in self.tree.get_children():
            self.tree.delete(i)
        for idx, app in enumerate(self.apps):
            icon = app.get("icon", "")
            status = app.get("status", "Unknown")
            self.tree.insert("", "end", iid=str(idx), values=(icon, app["name"], app.get("version", ""), app.get("publisher", ""), status),
                             tags=("detected",) if app.get("detected") else ())
        self.tree.tag_configure("detected", background="#ffe8e8")

    # -----------------------
    # Logging & immediate alerts
    # -----------------------
    def log(self, message):
        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{timestamp}] {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.status_lbl.configure(text=message)

    # -----------------------
    # Scanning (simulated) updated to alert immediately via UI queue
    # -----------------------
    def start_full_scan(self):
        if self.scanning:
            messagebox.showinfo("Scan in progress", "A scan is already running.")
            return
        self.scanning = True
        self.scan_progress["value"] = 0
        self.scan_status_lbl.configure(text="Preparing scan...")
        self.log("Starting full system scan (simulated)...")
        self.scan_thread = threading.Thread(target=self._scan_worker, daemon=True)
        self.scan_thread.start()

    def _scan_worker(self):
        try:
            total = len(self.apps)
            if total == 0:
                self.ui_queue.put(("log", "No apps found; refreshing list."))
                self.ui_queue.put(("populate", None))
                total = len(self.apps)
            detected_any = False
            for i, app in enumerate(self.apps):
                self.ui_queue.put(("scan_update", {"index": i, "name": app["name"], "progress": int((i/total)*100)}))
                safe_sleep(0.6 + random.random()*0.9)
                name = app["name"].lower()
                detect_prob = 0.03
                # heuristic: if name contains suspicious terms or uninstall_cmd is None for a real app with suspicious name
                if "ransom" in name or "malware" in name or "unknown" in name:
                    detect_prob = 0.5
                # small heuristic for strange installers: if uninstall_cmd absent for real app
                if app.get("uninstall_cmd") is None and idx_is_real(i=len(self.apps), app_index=i):
                    detect_prob = max(detect_prob, 0.15)
                if random.random() < detect_prob:
                    app["status"] = "Threat Detected"
                    app["detected"] = True
                    detected_any = True
                    # immediate alert via UI queue (so messagebox happens on main thread)
                    self.ui_queue.put(("alert", f"Threat detected in '{app['name']}' — please review immediately."))
                    self.ui_queue.put(("log", f"Threat detected in '{app['name']}'"))
                else:
                    app["status"] = "No issues found"
                    app["detected"] = False
                    self.ui_queue.put(("log", f"'{app['name']}' scanned — no issues"))
                self.ui_queue.put(("refresh", None))
            self.ui_queue.put(("scan_update", {"index": total-1, "name": "Scan complete", "progress": 100}))
            if detected_any:
                self.ui_queue.put(("log", "Scan finished — threats detected. Please review Quarantine or uninstall suspicious apps."))
            else:
                self.ui_queue.put(("log", "Scan finished — no threats found."))
        finally:
            self.ui_queue.put(("scan_done", None))

    def _process_ui_queue(self):
        try:
            while True:
                item = self.ui_queue.get_nowait()
                if item is None:
                    continue
                typ, payload = item
                if typ == "log":
                    self.log(payload)
                elif typ == "populate":
                    self.populate_app_list()
                elif typ == "refresh":
                    self._refresh_tree()
                elif typ == "scan_update":
                    prog = payload.get("progress", 0)
                    name = payload.get("name", "")
                    self.scan_progress["value"] = prog
                    self.scan_status_lbl.configure(text=f"Scanning: {name} ({prog}%)")
                elif typ == "scan_done":
                    self.scanning = False
                    self.scan_status_lbl.configure(text="Idle")
                    self.scan_progress["value"] = 0
                elif typ == "alert":
                    # immediate user-facing warning
                    messagebox.showwarning("Immediate Alert", payload)
                else:
                    pass
        except queue.Empty:
            pass
        self.after(100, self._process_ui_queue)

    # -----------------------
    # Selection helpers
    # -----------------------
    def _get_selected_index(self):
        sel = self.tree.selection()
        if not sel:
            return None
        try:
            return int(sel[0])
        except Exception:
            return None

    # -----------------------
    # Quarantine & remove/uninstall (safe)
    # -----------------------
    def scan_selected_app(self):
        idx = self._get_selected_index()
        if idx is None:
            messagebox.showinfo("Select an app", "Please select an app from the list to scan.")
            return
        app = self.apps[idx]
        def quick_scan():
            self.ui_queue.put(("log", f"Quick scan started for '{app['name']}'"))
            self.ui_queue.put(("scan_update", {"index": idx, "name": app["name"], "progress": 10}))
            safe_sleep(0.6 + random.random()*0.6)
            if "unknown" in app["name"].lower() or "ransom" in app["name"].lower():
                app["status"] = "Threat Detected"
                app["detected"] = True
                self.ui_queue.put(("alert", f"Threat detected in '{app['name']}' (quick scan)"))
                self.ui_queue.put(("log", f"Threat detected in '{app['name']}' (quick scan)"))
            else:
                app["status"] = "No issues found"
                app["detected"] = False
                self.ui_queue.put(("log", f"'{app['name']}' quick scan — no issues"))
            self.ui_queue.put(("refresh", None))
            self.ui_queue.put(("scan_update", {"index": idx, "name": "Quick scan complete", "progress": 100}))
            self.ui_queue.put(("scan_done", None))
        threading.Thread(target=quick_scan, daemon=True).start()

    def quarantine_selected(self):
        idx = self._get_selected_index()
        if idx is None:
            messagebox.showinfo("Select an app", "Please select an app to quarantine.")
            return
        app = self.apps[idx]
        if app.get("detected"):
            self.quarantine.append(app)
            self.q_count_lbl.configure(text=f"Items: {len(self.quarantine)}")
            app["status"] = "Quarantined"
            self.log(f"'{app['name']}' moved to quarantine.")
            self._refresh_tree()
        else:
            resp = messagebox.askyesno("Quarantine?", f"'{app['name']}' doesn't look malicious. Quarantine anyway?")
            if resp:
                self.quarantine.append(app)
                app["status"] = "Quarantined"
                self.q_count_lbl.configure(text=f"Items: {len(self.quarantine)}")
                self.log(f"'{app['name']}' moved to quarantine (user requested).")
                self._refresh_tree()

    def remove_or_uninstall_selected(self):
        """
        If the selected item has uninstall_cmd, offer to run the uninstaller with elevation.
        Otherwise perform simulated removal (same as before) after confirmation.
        """
        idx = self._get_selected_index()
        if idx is None:
            messagebox.showinfo("Select an app", "Please select an app to remove/uninstall.")
            return
        app = self.apps[idx]
        # If we have an uninstall command and on Windows, prefer to launch it with elevation after explicit confirmation
        uninstall_cmd = app.get("uninstall_cmd")
        if IS_WINDOWS and uninstall_cmd:
            resp = messagebox.askyesno("Uninstall", f"Do you want to run the official uninstaller for '{app['name']}'?\n\nThis will launch the application's uninstaller and may require admin approval.")
            if resp:
                self.log(f"Launching uninstaller for '{app['name']}' (requires your approval).")
                try:
                    res = launch_uninstaller_with_elevation(uninstall_cmd)
                    if res <= 32:
                        self.log(f"Failed to start uninstaller for '{app['name']}' (ShellExecute returned {res}).")
                        messagebox.showerror("Uninstall failed", f"Could not start the uninstaller (error {res}). Try running the uninstaller manually.")
                    else:
                        self.log(f"Uninstaller launched for '{app['name']}'. Monitor the uninstaller for completion.")
                except Exception as e:
                    self.log(f"Error launching uninstaller: {e}")
                    messagebox.showerror("Error", f"Could not launch uninstaller: {e}")
                return
        # fallback: simulated removal (keeps your original behavior)
        resp = messagebox.askyesno("Remove", f"Are you sure you want to remove '{app['name']}' (simulated)?")
        if resp:
            self.log(f"Removing '{app['name']}' (simulated).")
            del self.apps[idx]
            self._refresh_tree()

    # -----------------------
    # Quarantine window (unchanged)
    # -----------------------
    def open_quarantine(self):
        win = tk.Toplevel(self)
        win.title("Quarantine — Python Defend Your PC")
        win.geometry("520x340")
        frame = ttk.Frame(win, padding=(8,8))
        frame.pack(fill="both", expand=True)
        qtree = ttk.Treeview(frame, columns=("name", "publisher", "version"), show="headings")
        qtree.heading("name", text="Item")
        qtree.heading("publisher", text="Publisher")
        qtree.heading("version", text="Version")
        qtree.column("name", width=220)
        qtree.pack(fill="both", expand=True, side="left")
        vsb = ttk.Scrollbar(frame, orient="vertical", command=qtree.yview)
        qtree.configure(yscroll=vsb.set)
        vsb.pack(side="right", fill="y")
        for i, item in enumerate(self.quarantine):
            qtree.insert("", "end", iid=str(i), values=(item["name"], item.get("publisher",""), item.get("version","")))
        def restore():
            sel = qtree.selection()
            if not sel:
                messagebox.showinfo("Select", "Select an item to restore.")
                return
            i = int(sel[0])
            item = self.quarantine.pop(i)
            item["status"] = "Restored (review manual)"
            self.apps.append(item)
            self.log(f"Restored '{item['name']}' from quarantine (simulated).")
            self.q_count_lbl.configure(text=f"Items: {len(self.quarantine)}")
            self._refresh_tree()
            win.destroy()
        def remove_permanent():
            sel = qtree.selection()
            if not sel:
                messagebox.showinfo("Select", "Select an item to permanently remove.")
                return
            i = int(sel[0])
            item = self.quarantine.pop(i)
            self.log(f"Permanently removed '{item['name']}' from quarantine (simulated).")
            self.q_count_lbl.configure(text=f"Items: {len(self.quarantine)}")
            self._refresh_tree()
            win.destroy()
        btn_frame = ttk.Frame(win, padding=(6,6))
        btn_frame.pack(fill="x")
        ttk.Button(btn_frame, text="↩️ Restore selected", command=restore).pack(side="left", padx=6)
        ttk.Button(btn_frame, text="🗑️ Remove permanently", command=remove_permanent).pack(side="left", padx=6)
        ttk.Button(btn_frame, text="Close", command=win.destroy).pack(side="right", padx=6)

    # -----------------------
    # Other checks (unchanged)
    # -----------------------
    def check_piracy(self):
        self.log("Running piracy & security check...")
        def worker():
            safe_sleep(1.2 + random.random()*1.6)
            findings = []
            if random.random() < 0.25:
                findings.append("Found pirated license keys in 'OldLegacy'.")
            if random.random() < 0.12:
                findings.append("Found suspicious system modification entries.")
            if findings:
                for f in findings:
                    self.ui_queue.put(("log", f"Piracy check: {f}"))
                self.ui_queue.put(("log", "Piracy & security check finished — action recommended."))
            else:
                self.ui_queue.put(("log", "Piracy & security check finished — no obvious piracy detected."))
        threading.Thread(target=worker, daemon=True).start()

    def check_for_updates(self):
        self.log("Checking for updates...")
        def worker():
            safe_sleep(1.0 + random.random()*1.4)
            if random.random() < 0.7:
                self.ui_queue.put(("log", "Updates available for security definitions and the app."))
                self.ui_queue.put(("log", "Installing security definitions (simulated)..."))
                safe_sleep(1.0 + random.random()*1.2)
                self.ui_queue.put(("log", "Security definitions updated."))
            else:
                self.ui_queue.put(("log", "Your definitions are up to date."))
        threading.Thread(target=worker, daemon=True).start()

    def show_about(self):
        messagebox.showinfo("About — Python Defend Your PC",
                            "Python Defend Your PC\nVersion: 0.9 BETA\nThis app is a demo/simulation and not a replacement for real antivirus software.\n\nMade with ❤️ for demo purposes.")

    def on_close(self):
        if self.scanning:
            if not messagebox.askyesno("Exit", "A scan is running. Exit anyway?"):
                return
        self.destroy()

# -----------------------
# Small helper function used in scanning heuristics
# -----------------------
def idx_is_real(i, app_index):
    # In this app we combined simulated + real, simulated are first N entries.
    # We'll approximate: simulated count == len(SIMULATED_APPS)
    return app_index >= len(SIMULATED_APPS)

# -----------------------
# Entry point
# -----------------------
if __name__ == "__main__":
    app = DefenderApp()
    app.mainloop()
