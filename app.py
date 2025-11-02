"""
A simple Tkinter + Matplotlib desktop app to track daily mobile usage hours.

Features
- Enter hours for a given date (defaults to today) and save them locally in a JSON file
- Automatically updates the embedded chart after each entry
- Switch views between Day (daily values), Week (avg daily hours per ISO week), and Month (avg daily hours per month)
- Clean, user-friendly interface using ttk widgets

Run
- Ensure Python 3 is installed
- pip install -r requirements.txt
- python app.py
"""

import json
import os
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Tuple

import tkinter as tk
from tkinter import ttk, messagebox

from matplotlib import figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.dates as mdates

# Constants for file storage and date formatting
DATA_FILE = "usage_data.json"
DATE_FMT = "%Y-%m-%d"


@dataclass
class UsageEntry:
    """In-memory representation of a single usage record."""
    day: date
    hours: float


class DataStore:
    """
    Handles reading/writing usage data to a local JSON file and provides
    aggregated series for different views (day/week/month).
    """

    def __init__(self, file_path: str) -> None:
        self.file_path = file_path
        # Create the file if it doesn't exist to avoid first-run errors
        if not os.path.exists(self.file_path):
            self._write_json([])

    # ---------- Low-level persistence ----------
    def _read_json(self) -> List[Dict]:
        """Read the entire JSON file returning a list of dicts."""
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError:
            # Corrupt file fallback: start fresh but keep backup
            backup = self.file_path + ".bak"
            try:
                os.replace(self.file_path, backup)
            except Exception:
                pass
            self._write_json([])
            return []

    def _write_json(self, data: List[Dict]) -> None:
        """Write the full list back to disk atomically where possible."""
        tmp_path = self.file_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, self.file_path)

    # ---------- Public API ----------
    def upsert_entry(self, the_date: date, hours: float) -> None:
        """
        Insert or update the entry for the given date.
        If a record for 'the_date' exists, update its hours; otherwise, append.
        """
        raw = self._read_json()
        key = the_date.strftime(DATE_FMT)
        updated = False
        for rec in raw:
            if rec.get("date") == key:
                rec["hours"] = hours
                updated = True
                break
        if not updated:
            raw.append({"date": key, "hours": hours})
        # Keep file sorted by date ascending for readability
        raw.sort(key=lambda r: r["date"]) 
        self._write_json(raw)

    def read_entries(self) -> List[UsageEntry]:
        """Return all entries as typed objects sorted by date ascending."""
        entries: List[UsageEntry] = []
        for rec in self._read_json():
            try:
                d = datetime.strptime(rec["date"], DATE_FMT).date()
                h = float(rec["hours"])  # tolerate numeric-like strings
                entries.append(UsageEntry(d, h))
            except Exception:
                # Skip malformed rows
                continue
        entries.sort(key=lambda e: e.day)
        return entries

    # ---------- Aggregations for views ----------
    def series_by_day(self) -> Tuple[List[date], List[float]]:
        """Daily view: one point per day with recorded hours."""
        entries = self.read_entries()
        xs = [e.day for e in entries]
        ys = [e.hours for e in entries]
        return xs, ys

    def series_by_week(self) -> Tuple[List[str], List[float]]:
        """
        Weekly view: average daily hours per ISO week.
        X labels like '2025-W45'.
        """
        entries = self.read_entries()
        buckets: Dict[Tuple[int, int], List[float]] = {}
        for e in entries:
            iso_year, iso_week, _ = e.day.isocalendar()
            buckets.setdefault((iso_year, iso_week), []).append(e.hours)
        # Sort by (year, week)
        keys = sorted(buckets.keys())
        xs = [f"{y}-W{w:02d}" for (y, w) in keys]
        ys = [sum(vals) / len(vals) for vals in (buckets[k] for k in keys)]
        return xs, ys

    def series_by_month(self) -> Tuple[List[str], List[float]]:
        """
        Monthly view: average daily hours per month.
        X labels like '2025-11'.
        """
        entries = self.read_entries()
        buckets: Dict[Tuple[int, int], List[float]] = {}
        for e in entries:
            buckets.setdefault((e.day.year, e.day.month), []).append(e.hours)
        keys = sorted(buckets.keys())
        xs = [f"{y}-{m:02d}" for (y, m) in keys]
        ys = [sum(vals) / len(vals) for vals in (buckets[k] for k in keys)]
        return xs, ys


class UsageApp(ttk.Frame):
    """Main application frame embedding the Matplotlib chart."""

    def __init__(self, master: tk.Tk, store: DataStore) -> None:
        super().__init__(master, padding=10)
        self.store = store
        self.pack(fill=tk.BOTH, expand=True)
        self._build_ui()
        self._refresh_chart()

    # ---------- UI Construction ----------
    def _build_ui(self) -> None:
        master: tk.Tk = self.winfo_toplevel()  # type: ignore
        master.title("Mobile Usage Tracker")
        master.geometry("900x560")
        master.minsize(760, 480)

        # Use a modern ttk theme where available
        try:
            style = ttk.Style()
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass

        # Top controls frame (inputs and view switcher)
        controls = ttk.Frame(self)
        controls.pack(side=tk.TOP, fill=tk.X)

        # Date input (defaults to today)
        ttk.Label(controls, text="Date (YYYY-MM-DD)").pack(side=tk.LEFT, padx=(0, 6))
        self.date_var = tk.StringVar(value=date.today().strftime(DATE_FMT))
        self.date_entry = ttk.Entry(controls, textvariable=self.date_var, width=12)
        self.date_entry.pack(side=tk.LEFT, padx=(0, 12))

        # Hours input (float, in hours)
        ttk.Label(controls, text="Hours").pack(side=tk.LEFT, padx=(0, 6))
        self.hours_var = tk.StringVar(value="")
        self.hours_entry = ttk.Entry(controls, textvariable=self.hours_var, width=8)
        self.hours_entry.pack(side=tk.LEFT, padx=(0, 12))

        # Save button
        self.save_btn = ttk.Button(controls, text="Add/Update Entry", command=self._on_save)
        self.save_btn.pack(side=tk.LEFT, padx=(0, 16))

        # View selector: Day / Week / Month
        ttk.Label(controls, text="View").pack(side=tk.LEFT, padx=(0, 6))
        self.view_var = tk.StringVar(value="Day")
        self.view_chooser = ttk.Combobox(
            controls,
            textvariable=self.view_var,
            values=["Day", "Week", "Month"],
            state="readonly",
            width=10,
        )
        self.view_chooser.pack(side=tk.LEFT)
        self.view_chooser.bind("<<ComboboxSelected>>", lambda _e: self._refresh_chart())

        # Chart container frame
        chart_frame = ttk.Frame(self)
        chart_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, pady=(10, 0))

        # Matplotlib Figure embedded into Tk
        self.figure = figure.Figure(figsize=(6, 4), dpi=100)
        self.ax = self.figure.add_subplot(111)
        self.ax.grid(True, linestyle=":", linewidth=0.5, alpha=0.7)
        self.ax.set_ylabel("Hours")

        self.canvas = FigureCanvasTkAgg(self.figure, master=chart_frame)
        self.canvas_widget = self.canvas.get_tk_widget()
        self.canvas_widget.pack(fill=tk.BOTH, expand=True)

    # ---------- Event handlers ----------
    def _on_save(self) -> None:
        """Validate inputs and persist the entry, then refresh the chart."""
        # Validate date
        try:
            the_date = datetime.strptime(self.date_var.get().strip(), DATE_FMT).date()
        except ValueError:
            messagebox.showerror("Invalid date", "Please enter date as YYYY-MM-DD.")
            return

        # Validate hours
        try:
            hours = float(self.hours_var.get().strip())
        except ValueError:
            messagebox.showerror("Invalid hours", "Please enter a number (e.g., 2 or 1.5).")
            return
        if hours < 0 or hours > 24:
            messagebox.showerror("Invalid hours", "Hours must be between 0 and 24.")
            return

        # Save and refresh
        self.store.upsert_entry(the_date, hours)
        # Clear hours field for convenience
        self.hours_var.set("")
        self._refresh_chart()
        messagebox.showinfo("Saved", f"Saved {hours} hours for {the_date.strftime(DATE_FMT)}")

    # ---------- Chart rendering ----------
    def _refresh_chart(self) -> None:
        """
        Read the stored data and render the chart according to the view.
        Called on startup, after saving an entry, and when changing the view.
        """
        view = self.view_var.get()
        self.ax.clear()
        self.ax.grid(True, linestyle=":", linewidth=0.5, alpha=0.7)
        self.ax.set_ylabel("Hours")

        if view == "Day":
            xs, ys = self.store.series_by_day()
            self.ax.set_title("Daily Mobile Usage (hours)")
            if xs:
                # Use Matplotlib's date handling for pretty x-ticks
                self.ax.plot(mdates.date2num(xs), ys, marker="o", linewidth=1.8, color="#2563eb")
                self.ax.xaxis.set_major_locator(mdates.AutoDateLocator())
                self.ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(mdates.AutoDateLocator()))
        elif view == "Week":
            xs, ys = self.store.series_by_week()
            self.ax.set_title("Weekly Average Daily Usage (hours)")
            if xs:
                self.ax.plot(range(len(xs)), ys, marker="o", linewidth=1.8, color="#16a34a")
                self.ax.set_xticks(range(len(xs)))
                self.ax.set_xticklabels(xs, rotation=45, ha="right")
        else:  # Month
            xs, ys = self.store.series_by_month()
            self.ax.set_title("Monthly Average Daily Usage (hours)")
            if xs:
                self.ax.plot(range(len(xs)), ys, marker="o", linewidth=1.8, color="#9333ea")
                self.ax.set_xticks(range(len(xs)))
                self.ax.set_xticklabels(xs, rotation=45, ha="right")

        # If no data yet, show a friendly message
        if not (xs if view == "Day" else ys):
            self.ax.text(0.5, 0.5, "No data yet. Add your first entry!", ha="center", va="center", transform=self.ax.transAxes, color="#6b7280")
            self.ax.set_xticks([])

        self.figure.tight_layout()
        self.canvas.draw_idle()


def main() -> None:
    """Entrypoint to init Tk and launch the app."""
    root = tk.Tk()
    store = DataStore(DATA_FILE)
    app = UsageApp(root, store)
    root.mainloop()


if __name__ == "__main__":
    main()
