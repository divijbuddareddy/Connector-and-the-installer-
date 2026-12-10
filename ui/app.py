"""Connector settings window (PRD section 7 wireframes): Connect, Add camera,
Test + door area, Status. Talks to the same local database as the service."""
import base64
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import cv2

from connector import __version__
from connector.api_client import ApiClient, ApiError
from connector.camera import list_usb_cameras
from connector.probe import test_camera
from connector.store import Store


def _slug(name):
    return "cam_" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class App(tk.Tk):
    def __init__(self, store: Store = None):
        super().__init__()
        self.store = store or Store()
        self.title(f"Face Attendance Connector {__version__}")
        self.geometry("760x640")
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.tab_connect, self.tab_cam, self.tab_status = ttk.Frame(self.nb), ttk.Frame(self.nb), ttk.Frame(self.nb)
        self.tab_emp = ttk.Frame(self.nb)
        self.nb.add(self.tab_connect, text="1 · Connect")
        self.nb.add(self.tab_cam, text="2 · Cameras")
        self.nb.add(self.tab_status, text="3 · Status")
        self.nb.add(self.tab_emp, text="4 · Employees (test)")
        self._build_connect()
        self._build_cameras()
        self._build_status()
        self._build_employees()
        self._preview_img = None
        self._frame_size = (1, 1)
        self.refresh()

    # ---------- 1. Connect ----------
    def _build_connect(self):
        f = self.tab_connect
        self.v_server = tk.StringVar(value=self.store.get("base_url", "https://"))
        self.v_company = tk.StringVar(value=self.store.get("company_code", ""))
        self.v_key = tk.StringVar()
        self.v_pc = tk.StringVar(value=self.store.get("pc_name", ""))
        for i, (label, var, show) in enumerate([("HRMS address", self.v_server, ""), ("Company code", self.v_company, ""),
                                                ("Setup key", self.v_key, ""), ("PC name", self.v_pc, "")]):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", padx=8, pady=6)
            ttk.Entry(f, textvariable=var, width=44, show=show).grid(row=i, column=1, padx=8)
        ttk.Button(f, text="Connect", command=self.do_pair).grid(row=4, column=1, sticky="e", padx=8, pady=8)
        self.lbl_conn = ttk.Label(f, text="", wraplength=600)
        self.lbl_conn.grid(row=5, column=0, columnspan=2, sticky="w", padx=8)
        ttk.Label(f, text="The setup key comes from your HR admin in the HRMS. It works once and expires in 24 hours.",
                  foreground="#666").grid(row=6, column=0, columnspan=2, sticky="w", padx=8, pady=12)

    def do_pair(self):
        # Check we can save BEFORE using the one-time setup key, or the key is spent for nothing.
        try:
            self.store.set("write_check", 1)
        except Exception as e:  # noqa: BLE001
            return messagebox.showerror(
                "Cannot save settings",
                f"This window cannot write to the Connector's data folder:\n{self.store.path.parent}\n\n{e}\n\n"
                "Reinstall the Connector, or ask IT to give 'Users' modify rights on that folder. "
                "Your setup key was NOT used.")
        try:
            r = ApiClient(self.v_server.get().strip()).pair(self.v_company.get().strip(), self.v_key.get().strip(),
                                                           self.v_pc.get().strip())
        except ApiError as e:
            return messagebox.showerror("Could not connect", f"The HRMS refused this setup key.\n{e}")
        except Exception as e:  # noqa: BLE001
            return messagebox.showerror("Could not connect", f"Cannot reach the HRMS address.\n{e}")
        try:
            self.store.save_pairing(self.v_server.get().strip(), self.v_company.get().strip(),
                                    self.v_pc.get().strip(), r["connector_id"], r["token"])
        except Exception as e:  # noqa: BLE001
            return messagebox.showerror(
                "Connected, but not saved",
                f"The HRMS accepted the key but this PC could not save it:\n{e}\n\n"
                "In the HRMS, disconnect the new connector, fix the folder rights, and use a new setup key.")
        self.v_key.set("")
        self.refresh()
        messagebox.showinfo("Connected", "This PC is now connected to your HRMS.")

    # ---------- 2. Cameras ----------
    def _build_cameras(self):
        f = self.tab_cam
        left = ttk.Frame(f); left.pack(side="left", fill="y", padx=8, pady=8)
        self.cam_list = tk.Listbox(left, width=26, height=8)
        self.cam_list.pack(fill="x")
        ttk.Button(left, text="Delete selected", command=self.delete_camera).pack(fill="x", pady=4)
        form = ttk.LabelFrame(left, text="Add camera"); form.pack(fill="x", pady=6)
        self.cv = {k: tk.StringVar(value=v) for k, v in dict(
            kind="rtsp", brand="Hikvision", device="NVR", ip="", port="554", user="", pw="", channel="1",
            name="", direction="IN", url="", usb="0").items()}
        rows = [("Type", "kind", ("rtsp", "usb", "url")), ("Brand", "brand", ("Hikvision", "Dahua", "CP Plus", "Other")),
                ("Device", "device", ("NVR", "DVR", "IP camera")), ("IP address", "ip", None), ("RTSP port", "port", None),
                ("Username", "user", None), ("Password", "pw", "*"), ("Channel", "channel", None),
                ("Paste URL", "url", None), ("USB index", "usb", None), ("Name", "name", None),
                ("Direction", "direction", ("IN", "OUT", "BOTH"))]
        for i, (label, key, opt) in enumerate(rows):
            ttk.Label(form, text=label).grid(row=i, column=0, sticky="w", padx=4, pady=1)
            if isinstance(opt, tuple):
                ttk.Combobox(form, textvariable=self.cv[key], values=opt, width=17, state="readonly").grid(row=i, column=1)
            else:
                ttk.Entry(form, textvariable=self.cv[key], width=19, show=opt or "").grid(row=i, column=1)
        ttk.Button(form, text="USB cameras found", command=self.find_usb).grid(row=len(rows), column=0, pady=4)
        ttk.Button(form, text="Test", command=self.do_test).grid(row=len(rows), column=1, pady=4)
        right = ttk.Frame(f); right.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        self.canvas = tk.Canvas(right, width=420, height=300, bg="#222")
        self.canvas.pack()
        self.lbl_test = ttk.Label(right, text="Press Test to see the live picture.", wraplength=420, justify="left")
        self.lbl_test.pack(anchor="w", pady=6)
        ttk.Label(right, text="Drag on the picture to draw the door area. For a 'Both' camera, then click two points "
                  "for the in/out line and a third point on the inside.", wraplength=420, foreground="#666").pack(anchor="w")
        ttk.Button(right, text="Save camera", command=self.save_camera).pack(anchor="e", pady=8)
        self.door = None            # (x, y, w, h) normalised
        self.line_pts = []
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self._drag_start = None

    def _canvas_norm(self, x, y):
        w, h = int(self.canvas["width"]), int(self.canvas["height"])
        return max(0, min(1, x / w)), max(0, min(1, y / h))

    def _press(self, e):
        if self.cv["direction"].get() == "BOTH" and self.door is not None and len(self.line_pts) < 3 and \
                getattr(self, "_line_mode", False):
            self.line_pts.append(self._canvas_norm(e.x, e.y)); self._redraw(); return
        self._drag_start = (e.x, e.y)

    def _drag(self, e):
        if self._drag_start:
            self._draw_rect(self._drag_start, (e.x, e.y))

    def _release(self, e):
        if not self._drag_start:
            return
        x0, y0 = self._canvas_norm(*self._drag_start); x1, y1 = self._canvas_norm(e.x, e.y)
        self._drag_start = None
        if abs(x1 - x0) > 0.03 and abs(y1 - y0) > 0.03:
            self.door = (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
            self._line_mode = self.cv["direction"].get() == "BOTH"
            self.line_pts = []
        self._redraw()

    def _draw_rect(self, a, b):
        self._redraw(); self.canvas.create_rectangle(*a, *b, outline="#3f8", dash=(4, 2))

    def _redraw(self):
        self.canvas.delete("overlay")
        W, H = int(self.canvas["width"]), int(self.canvas["height"])
        if self.door:
            x, y, w, h = self.door
            self.canvas.create_rectangle(x * W, y * H, (x + w) * W, (y + h) * H, outline="#3f8", dash=(4, 2), tags="overlay")
            self.canvas.create_text(x * W + 4, y * H + 4, text="door area", fill="#3f8", anchor="nw", tags="overlay")
        for i, (px, py) in enumerate(self.line_pts):
            self.canvas.create_oval(px * W - 4, py * H - 4, px * W + 4, py * H + 4, fill="#fc3" if i < 2 else "#3cf", tags="overlay")
        if len(self.line_pts) >= 2:
            (a, b) = self.line_pts[:2]
            self.canvas.create_line(a[0] * W, a[1] * H, b[0] * W, b[1] * H, fill="#fc3", width=2, tags="overlay")

    def _camera_dict(self):
        c = {k: v.get().strip() for k, v in self.cv.items()}
        if not c["name"]:
            raise ValueError("Give the camera a name")
        cam = {"camera_id": _slug(c["name"]), "name": c["name"], "direction": c["direction"], "kind": c["kind"]}
        if c["kind"] == "rtsp":
            if c["brand"] == "Other":
                cam.update(kind="url", rtsp_url=c["url"])
            else:
                cam.update(brand=c["brand"], device_type=c["device"], ip=c["ip"], port=int(c["port"] or 554),
                           username=c["user"], password=c["pw"], channel=int(c["channel"] or 1))
        elif c["kind"] == "url":
            cam["rtsp_url"] = c["url"]
        else:
            cam["usb_index"] = int(c["usb"] or 0)
        return cam

    def find_usb(self):
        found = list_usb_cameras()
        messagebox.showinfo("USB cameras", f"Found at index: {found}" if found else "No USB camera found.")
        if found:
            self.cv["usb"].set(str(found[0]))

    def do_test(self):
        try:
            cam = self._camera_dict()
        except ValueError as e:
            return messagebox.showerror("Camera", str(e))
        self.lbl_test.config(text="Testing... (up to 10 seconds)")
        def work():
            engine = None
            try:
                from connector.vision import FaceEngine
                engine = FaceEngine(self.store.settings())
            except Exception:  # noqa: BLE001
                pass
            r = test_camera(cam, engine)
            self.after(0, lambda: self._show_test(r))
        threading.Thread(target=work, daemon=True).start()

    def _show_test(self, r):
        if not r.get("ok"):
            self.lbl_test.config(text=f"✗ {r.get('message', r.get('error'))}", foreground="#b00")
            return
        jpeg = r.pop("preview_jpeg", b"")
        if jpeg:
            import numpy as np
            img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            img = cv2.resize(img, (int(self.canvas["width"]), int(self.canvas["height"])))
            png = cv2.imencode(".png", img)[1].tobytes()
            self._preview_img = tk.PhotoImage(data=base64.b64encode(png))
            self.canvas.delete("all")
            self.canvas.create_image(0, 0, image=self._preview_img, anchor="nw")
            self._redraw()
        good = r["face_size"] == "Good"
        self.lbl_test.config(foreground="#070" if good else "#a60",
                             text=f"✓ Connected · {r['width']}×{r['height']} · {r['fps']} fps · Face size: {r['face_size']}")

    def save_camera(self):
        try:
            cam = self._camera_dict()
        except ValueError as e:
            return messagebox.showerror("Camera", str(e))
        if self.door:
            cam["door_area"] = dict(zip("xywh", self.door))
        if cam["direction"] == "BOTH":
            if len(self.line_pts) < 3:
                return messagebox.showerror("Camera", "For a 'Both' camera, mark the in/out line (2 points) and an inside point.")
            p = self.line_pts
            cam["line"] = {"p1": list(p[0]), "p2": list(p[1]), "inside": list(p[2])}
        self.store.save_camera(cam)
        self.refresh()
        messagebox.showinfo("Saved", f"Camera '{cam['name']}' saved. The service picks it up within a few seconds.")

    def delete_camera(self):
        sel = self.cam_list.curselection()
        if sel:
            self.store.delete_camera(self._cam_ids[sel[0]])
            self.refresh()

    # ---------- 4. Employees (local enrollment, for testing before the HRMS has its own screen) ----------
    def _build_employees(self):
        f = self.tab_emp
        ttk.Label(f, wraplength=700, justify="left", text=(
            "Test enrollment. Choose a folder of employee photos named like EMP023_1.jpg, EMP023_2.jpg "
            "(or EMP023_Priya Sharma_1.jpg). One person per photo, face looking at the camera. "
            "In production, HR adds photos in the HRMS and they sync here automatically.")).pack(anchor="w", padx=10, pady=8)
        bar = ttk.Frame(f); bar.pack(fill="x", padx=10)
        self.v_replace = tk.BooleanVar(value=True)
        ttk.Button(bar, text="Choose photo folder...", command=self.do_enroll).pack(side="left")
        ttk.Checkbutton(bar, text="Replace existing photos of the same employee", variable=self.v_replace).pack(side="left", padx=10)
        self.lbl_enroll = ttk.Label(f, text="", wraplength=700, justify="left")
        self.lbl_enroll.pack(anchor="w", padx=10, pady=4)
        self.enroll_log = tk.Text(f, height=10, width=90, state="disabled")
        self.enroll_log.pack(padx=10, fill="x")
        ttk.Label(f, text="Employees on this PC").pack(anchor="w", padx=10, pady=(10, 0))
        self.emp_list = tk.Listbox(f, height=8); self.emp_list.pack(fill="x", padx=10)
        ttk.Button(f, text="Remove selected employee", command=self.remove_employee).pack(anchor="e", padx=10, pady=6)
        self._emp_ids = []

    def do_enroll(self):
        folder = filedialog.askdirectory(title="Folder with employee photos")
        if not folder:
            return
        self.lbl_enroll.config(text="Working...", foreground="#666")
        replace = self.v_replace.get()
        def work():
            try:
                from connector.enroll import enroll_folder
                s = dict(self.store.settings()); s["min_eye_distance_px"] = min(s["min_eye_distance_px"], 40)
                from connector.vision import FaceEngine
                rep = enroll_folder(self.store, folder, FaceEngine(s), replace=replace)
            except Exception as e:  # noqa: BLE001
                return self.after(0, lambda: self.lbl_enroll.config(text=f"Failed: {e}", foreground="#b00"))
            self.after(0, lambda: self._show_enroll(rep))
        threading.Thread(target=work, daemon=True).start()

    def _show_enroll(self, rep):
        ok = sum(1 for _, o, _ in rep["files"] if o)
        self.lbl_enroll.config(text=f"{ok} of {len(rep['files'])} photos used · {len(rep['employees'])} employee(s) enrolled",
                               foreground="#070" if ok else "#b00")
        self.enroll_log.config(state="normal"); self.enroll_log.delete("1.0", "end")
        for name, good, msg in rep["files"]:
            self.enroll_log.insert("end", f"{'OK  ' if good else 'SKIP'}  {name}: {msg}\n")
        self.enroll_log.config(state="disabled")
        self.refresh()

    def remove_employee(self):
        sel = self.emp_list.curselection()
        if sel and messagebox.askyesno("Remove", f"Remove {self._emp_ids[sel[0]]} from this PC?"):
            self.store.delete_template(self._emp_ids[sel[0]])
            self.refresh()

    # ---------- 3. Status ----------
    def _build_status(self):
        self.lbl_status = ttk.Label(self.tab_status, text="", justify="left", font=("Segoe UI", 10))
        self.lbl_status.pack(anchor="w", padx=12, pady=12)
        ttk.Label(self.tab_status, text="No faces or names are shown here.", foreground="#666").pack(anchor="w", padx=12)

    def refresh(self):
        paired = self.store.paired
        self.lbl_conn.config(text="✓ Connected to HRMS as " + str(self.store.get("connector_id")) if paired
                             else "Not connected yet.", foreground="#070" if paired else "#a60")
        self._cam_ids = []
        self.cam_list.delete(0, "end")
        for c in self.store.cameras():
            self._cam_ids.append(c["camera_id"])
            self.cam_list.insert("end", f"{c['name']}  [{c['direction']}]")
        self._emp_ids = []
        self.emp_list.delete(0, "end")
        for eid, d in sorted(self.store.templates().items()):
            self._emp_ids.append(eid)
            self.emp_list.insert("end", f"{eid}  {d.get('name', '')}  ({len(d['templates'])} photo(s))")
        self.lbl_status.config(text=(
            f"HRMS connection:  {'connected' if paired else 'NOT connected'}\n"
            f"Company:          {self.store.get('company_code', '-')}\n"
            f"PC name:          {self.store.get('pc_name', '-')}\n"
            f"Cameras:          {len(self._cam_ids)}\n"
            f"Waiting to send:  {self.store.queue_size()} event(s)\n"
            f"Employees known:  {len(self.store.templates())}"))
        self.after(5000, self.refresh)


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
