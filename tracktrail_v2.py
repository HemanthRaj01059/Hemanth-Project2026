
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import random
import string
from datetime import date, timedelta

import mysql.connector
from mysql.connector import Error

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure


DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "tracktrail",
}

# ----------------------------------------------------------------------
# THEME
# ----------------------------------------------------------------------
BG_DARK = "#0f172a"        # page background
BG_PANEL = "#1e293b"       # card / panel background
BG_PANEL_LIGHT = "#273449"
FG_TEXT = "#e2e8f0"
FG_MUTED = "#94a3b8"
ACCENT = "#14b8a6"         # teal
ACCENT_2 = "#38bdf8"       # sky blue
WARN = "#f59e0b"
DANGER = "#f87171"
SUCCESS = "#4ade80"

CLASS_INFO = {
    # class_name: (fraction_of_seats, fare_multiplier, color)
    "AC":      (0.3, 1.8, "#38bdf8"),
    "Sleeper": (0.4, 1.2, "#a78bfa"),
    "General": (0.3, 1.0, "#fbbf24"),
}
SEAT_BOOKED_COLOR = "#3f3f46"
SEAT_SELECTED_COLOR = "#4ade80"


def generate_pnr():
    return "TT" + "".join(random.choices(string.ascii_uppercase + string.digits, k=8))


def seat_class_for(seat_num, total_seats):
    """Deterministically maps a seat number to a class based on layout fractions."""
    ac_count = max(1, round(total_seats * CLASS_INFO["AC"][0]))
    sleeper_count = max(1, round(total_seats * CLASS_INFO["Sleeper"][0]))
    if seat_num <= ac_count:
        return "AC"
    elif seat_num <= ac_count + sleeper_count:
        return "Sleeper"
    else:
        return "General"


# ----------------------------------------------------------------------
# DATABASE LAYER
# ----------------------------------------------------------------------
class Database:
    def __init__(self, config):
        try:
            self.conn = mysql.connector.connect(**config)
        except Error as e:
            messagebox.showerror("Database Connection Error", str(e))
            raise SystemExit
        self._create_schema()
        self._seed_if_empty()

    def _create_schema(self):
        cur = self.conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vehicles (
                id INT AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                vtype VARCHAR(10) NOT NULL,
                source VARCHAR(100) NOT NULL,
                destination VARCHAR(100) NOT NULL,
                departure_time VARCHAR(20) NOT NULL,
                total_seats INT NOT NULL,
                base_fare DECIMAL(10,2) NOT NULL
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS bookings (
                id INT AUTO_INCREMENT PRIMARY KEY,
                pnr VARCHAR(20) UNIQUE NOT NULL,
                vehicle_id INT NOT NULL,
                travel_date DATE NOT NULL,
                passenger_name VARCHAR(100) NOT NULL,
                age INT NOT NULL,
                gender VARCHAR(10) NOT NULL,
                seat_number INT NULL,
                seat_class VARCHAR(10) NULL,
                fare_paid DECIMAL(10,2) NOT NULL DEFAULT 0,
                status VARCHAR(15) NOT NULL,
                waitlist_pos INT NULL,
                booked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (vehicle_id) REFERENCES vehicles(id) ON DELETE CASCADE
            )
        """)
        self.conn.commit()
        cur.close()

    def _seed_if_empty(self):
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*) FROM vehicles")
        if cur.fetchone()[0] == 0:
            vehicles = [
                ("Coastal Express", "TRAIN", "Chennai", "Trichy", "06:30", 30, 450.00),
                ("Highway Rider", "BUS", "Chennai", "Trichy", "22:00", 20, 350.00),
                ("Southern Star", "TRAIN", "Trichy", "Madurai", "09:15", 30, 300.00),
                ("City Link", "BUS", "Trichy", "Bangalore", "20:00", 24, 550.00),
                ("Golden Arrow", "TRAIN", "Bangalore", "Chennai", "14:45", 36, 500.00),
                ("Elite Bus", "Bus", "Bangalore", "Coimbatore", "14:45", 36, 1500.00),
            ]
            cur.executemany(
                """INSERT INTO vehicles (name, vtype, source, destination, departure_time, total_seats, base_fare)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                vehicles,
            )
            self.conn.commit()
        cur.close()

    # ---------- reads ----------
    def get_vehicles(self, source=None, destination=None):
        query = "SELECT id, name, vtype, source, destination, departure_time, total_seats, base_fare FROM vehicles"
        params, conditions = (), []
        if source:
            conditions.append("source = %s"); params += (source,)
        if destination:
            conditions.append("destination = %s"); params += (destination,)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY departure_time"
        cur = self.conn.cursor()
        cur.execute(query, params)
        rows = cur.fetchall()
        cur.close()
        return rows

    def get_all_locations(self):
        cur = self.conn.cursor()
        cur.execute("SELECT DISTINCT source FROM vehicles UNION SELECT DISTINCT destination FROM vehicles")
        rows = sorted(set(r[0] for r in cur.fetchall()))
        cur.close()
        return rows

    def get_vehicle(self, vehicle_id):
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, name, vtype, source, destination, departure_time, total_seats, base_fare "
            "FROM vehicles WHERE id=%s", (vehicle_id,)
        )
        row = cur.fetchone()
        cur.close()
        return row

    def get_booked_seats(self, vehicle_id, travel_date):
        cur = self.conn.cursor()
        cur.execute(
            "SELECT seat_number FROM bookings WHERE vehicle_id=%s AND travel_date=%s AND status='CONFIRMED'",
            (vehicle_id, travel_date),
        )
        rows = {r[0] for r in cur.fetchall()}
        cur.close()
        return rows

    def get_waitlist_count(self, vehicle_id, travel_date):
        cur = self.conn.cursor()
        cur.execute(
            "SELECT COUNT(*) FROM bookings WHERE vehicle_id=%s AND travel_date=%s AND status='WAITLIST'",
            (vehicle_id, travel_date),
        )
        n = cur.fetchone()[0]
        cur.close()
        return n

    def get_booking_by_pnr(self, pnr):
        query = """
            SELECT b.id, b.pnr, v.name, v.vtype, v.source, v.destination, v.departure_time,
                   b.travel_date, b.passenger_name, b.age, b.gender, b.seat_number,
                   b.seat_class, b.fare_paid, b.status, b.waitlist_pos, b.vehicle_id
            FROM bookings b JOIN vehicles v ON v.id = b.vehicle_id
            WHERE b.pnr = %s
        """
        cur = self.conn.cursor()
        cur.execute(query, (pnr,))
        row = cur.fetchone()
        cur.close()
        return row

    def get_dashboard_stats(self):
        cur = self.conn.cursor()
        cur.execute("SELECT COUNT(*), COALESCE(SUM(fare_paid),0) FROM bookings WHERE status='CONFIRMED'")
        confirmed_count, revenue = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM bookings WHERE status='WAITLIST'")
        waitlist_count = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM bookings WHERE status='CANCELLED'")
        cancelled_count = cur.fetchone()[0]
        cur.execute("""
            SELECT v.name, COUNT(*) FROM bookings b
            JOIN vehicles v ON v.id = b.vehicle_id
            WHERE b.status='CONFIRMED'
            GROUP BY v.name ORDER BY COUNT(*) DESC LIMIT 6
        """)
        per_route = cur.fetchall()
        cur.close()
        return {
            "confirmed": confirmed_count,
            "revenue": float(revenue),
            "waitlist": waitlist_count,
            "cancelled": cancelled_count,
            "per_route": per_route,
        }

    # ---------- writes ----------
    def book_seats(self, vehicle_id, travel_date, passenger_name, age, gender, selected_seats, total_seats, base_fare):
        booked_now = self.get_booked_seats(vehicle_id, travel_date)
        results = []
        cur = self.conn.cursor()

        for seat_num in selected_seats:
            pnr = generate_pnr()
            cls = seat_class_for(seat_num, total_seats)
            multiplier = CLASS_INFO[cls][1]
            fare = round(float(base_fare) * multiplier, 2)

            if seat_num not in booked_now:
                cur.execute(
                    """INSERT INTO bookings
                       (pnr, vehicle_id, travel_date, passenger_name, age, gender,
                        seat_number, seat_class, fare_paid, status)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'CONFIRMED')""",
                    (pnr, vehicle_id, travel_date, passenger_name, age, gender, seat_num, cls, fare),
                )
                booked_now.add(seat_num)
                results.append((pnr, seat_num, cls, fare, "CONFIRMED"))
            else:
                pos = self.get_waitlist_count(vehicle_id, travel_date) + 1
                cur.execute(
                    """INSERT INTO bookings
                       (pnr, vehicle_id, travel_date, passenger_name, age, gender,
                        seat_number, seat_class, fare_paid, status, waitlist_pos)
                       VALUES (%s,%s,%s,%s,%s,%s,NULL,%s,%s,'WAITLIST',%s)""",
                    (pnr, vehicle_id, travel_date, passenger_name, age, gender, cls, fare, pos),
                )
                results.append((pnr, None, cls, fare, "WAITLIST"))

        self.conn.commit()
        cur.close()
        return results

    def book_waitlist(self, vehicle_id, travel_date, passenger_name, age, gender, seat_class, base_fare):
        pnr = generate_pnr()
        pos = self.get_waitlist_count(vehicle_id, travel_date) + 1
        multiplier = CLASS_INFO[seat_class][1]
        fare = round(float(base_fare) * multiplier, 2)
        cur = self.conn.cursor()
        cur.execute(
            """INSERT INTO bookings
               (pnr, vehicle_id, travel_date, passenger_name, age, gender,
                seat_number, seat_class, fare_paid, status, waitlist_pos)
               VALUES (%s,%s,%s,%s,%s,%s,NULL,%s,%s,'WAITLIST',%s)""",
            (pnr, vehicle_id, travel_date, passenger_name, age, gender, seat_class, fare, pos),
        )
        self.conn.commit()
        cur.close()
        return pnr

    def cancel_booking(self, pnr):
        cur = self.conn.cursor()
        cur.execute(
            "SELECT id, vehicle_id, travel_date, seat_number, status FROM bookings WHERE pnr=%s", (pnr,)
        )
        row = cur.fetchone()
        if not row:
            cur.close()
            raise ValueError("PNR not found.")
        booking_id, vehicle_id, travel_date, seat_number, status = row
        if status == "CANCELLED":
            cur.close()
            raise ValueError("This booking is already cancelled.")

        cur.execute("UPDATE bookings SET status='CANCELLED' WHERE id=%s", (booking_id,))

        message = "Booking cancelled."
        if status == "CONFIRMED" and seat_number is not None:
            cur.execute(
                """SELECT id, passenger_name FROM bookings
                   WHERE vehicle_id=%s AND travel_date=%s AND status='WAITLIST'
                   ORDER BY waitlist_pos ASC LIMIT 1""",
                (vehicle_id, travel_date),
            )
            wl = cur.fetchone()
            if wl:
                wl_id, wl_name = wl
                cur.execute(
                    "UPDATE bookings SET status='CONFIRMED', seat_number=%s, waitlist_pos=NULL WHERE id=%s",
                    (seat_number, wl_id),
                )
                cur.execute(
                    """UPDATE bookings SET waitlist_pos = waitlist_pos - 1
                       WHERE vehicle_id=%s AND travel_date=%s AND status='WAITLIST'""",
                    (vehicle_id, travel_date),
                )
                message = f"Booking cancelled. Seat {seat_number} auto-promoted to '{wl_name}'."

        self.conn.commit()
        cur.close()
        return message

    def close(self):
        if self.conn and self.conn.is_connected():
            self.conn.close()


# ----------------------------------------------------------------------
# GUI LAYER
# ----------------------------------------------------------------------
class TrackTrailApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("TrackTrail — Railway / Bus Reservation")
        self.geometry("1150x720")
        self.minsize(1000, 640)
        self.configure(bg=BG_DARK)

        self.db = Database(DB_CONFIG)
        self.selected_vehicle_id = None
        self.selected_seats = set()

        self._build_style()
        self._build_header()
        self._build_tabs()
        self.refresh_search()
        self.refresh_dashboard()

    # ---------------- theme / style ----------------
    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        style.configure(".", background=BG_DARK, foreground=FG_TEXT, font=("Segoe UI", 10))
        style.configure("TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_PANEL)
        style.configure("TLabel", background=BG_DARK, foreground=FG_TEXT)
        style.configure("Card.TLabel", background=BG_PANEL, foreground=FG_TEXT)
        style.configure("Muted.TLabel", background=BG_DARK, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background=BG_PANEL, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("Header.TLabel", background=BG_DARK, foreground=FG_TEXT, font=("Segoe UI", 20, "bold"))
        style.configure("SubHeader.TLabel", background=BG_DARK, foreground=ACCENT, font=("Segoe UI", 11))
        style.configure("Stat.TLabel", background=BG_PANEL, foreground=ACCENT_2, font=("Segoe UI", 22, "bold"))

        style.configure("TButton", font=("Segoe UI", 10, "bold"), padding=8,
                         background=ACCENT, foreground="#052e2b", borderwidth=0)
        style.map("TButton", background=[("active", "#0d9488")])

        style.configure("Secondary.TButton", font=("Segoe UI", 10), padding=8,
                         background=BG_PANEL_LIGHT, foreground=FG_TEXT, borderwidth=0)
        style.map("Secondary.TButton", background=[("active", "#334155")])

        style.configure("Danger.TButton", font=("Segoe UI", 10, "bold"), padding=8,
                         background=DANGER, foreground="#450a0a", borderwidth=0)
        style.map("Danger.TButton", background=[("active", "#ef4444")])

        style.configure("TNotebook", background=BG_DARK, borderwidth=0)
        style.configure("TNotebook.Tab", background=BG_PANEL, foreground=FG_MUTED,
                         padding=(16, 10), font=("Segoe UI", 10, "bold"))
        style.map("TNotebook.Tab",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", "#052e2b")])

        style.configure("Treeview", background=BG_PANEL, fieldbackground=BG_PANEL,
                         foreground=FG_TEXT, rowheight=26, borderwidth=0, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background=BG_PANEL_LIGHT, foreground=ACCENT_2,
                         font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", "#052e2b")])

        style.configure("TEntry", fieldbackground=BG_PANEL_LIGHT, foreground=FG_TEXT,
                         insertcolor=FG_TEXT, borderwidth=0, padding=6)
        style.configure("TCombobox", fieldbackground=BG_PANEL_LIGHT, background=BG_PANEL_LIGHT,
                         foreground=FG_TEXT, arrowcolor=FG_TEXT, borderwidth=0, padding=6)
        self.option_add("*TCombobox*Listbox.background", BG_PANEL_LIGHT)
        self.option_add("*TCombobox*Listbox.foreground", FG_TEXT)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)

        style.configure("TLabelframe", background=BG_DARK, foreground=ACCENT_2,
                         font=("Segoe UI", 10, "bold"), borderwidth=0)
        style.configure("TLabelframe.Label", background=BG_DARK, foreground=ACCENT_2,
                         font=("Segoe UI", 10, "bold"))

    def _build_header(self):
        header = tk.Canvas(self, height=78, bg=BG_DARK, highlightthickness=0)
        header.pack(fill="x")
        # simple horizontal gradient using stacked rectangles
        w = 1400
        steps = 60
        c1 = (15, 23, 42)     # BG_DARK
        c2 = (20, 90, 90)     # teal-ish
        for i in range(steps):
            t = i / steps
            r = int(c1[0] + (c2[0] - c1[0]) * t)
            g = int(c1[1] + (c2[1] - c1[1]) * t)
            b = int(c1[2] + (c2[2] - c1[2]) * t)
            color = f"#{r:02x}{g:02x}{b:02x}"
            header.create_rectangle(i * (w / steps), 0, (i + 1) * (w / steps), 78,
                                     fill=color, outline=color)
        header.create_text(24, 26, anchor="w", text="🚆 TrackTrail",
                            fill="#ffffff", font=("Segoe UI", 20, "bold"))
        header.create_text(24, 54, anchor="w", text="Book. Track. Travel.",
                            fill="#cbd5e1", font=("Segoe UI", 10))
        self.header_canvas = header
        header.bind("<Configure>", lambda e: None)

    def _build_tabs(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=15, pady=12)

        self.tab_search = ttk.Frame(self.notebook)
        self.tab_book = ttk.Frame(self.notebook)
        self.tab_manage = ttk.Frame(self.notebook)
        self.tab_dashboard = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_search, text="🔍  Search Routes")
        self.notebook.add(self.tab_book, text="🎟  Book Seats")
        self.notebook.add(self.tab_manage, text="📋  Manage Booking")
        self.notebook.add(self.tab_dashboard, text="📊  Dashboard")

        self._build_search_tab()
        self._build_book_tab()
        self._build_manage_tab()
        self._build_dashboard_tab()

    # ---------------- Tab 1: Search ----------------
    def _build_search_tab(self):
        frame = self.tab_search
        card = ttk.Frame(frame, style="Card.TFrame", padding=15)
        card.pack(fill="x", padx=10, pady=10)

        locations = [""] + self.db.get_all_locations()
        ttk.Label(card, text="From", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.src_var = tk.StringVar()
        ttk.Combobox(card, textvariable=self.src_var, values=locations, width=15).grid(
            row=1, column=0, padx=(0, 15), pady=(2, 0)
        )

        ttk.Label(card, text="To", style="Card.TLabel").grid(row=0, column=1, sticky="w")
        self.dst_var = tk.StringVar()
        ttk.Combobox(card, textvariable=self.dst_var, values=locations, width=15).grid(
            row=1, column=1, padx=(0, 15), pady=(2, 0)
        )

        ttk.Label(card, text="Travel Date", style="Card.TLabel").grid(row=0, column=2, sticky="w")
        today = date.today()
        date_options = [(today + timedelta(days=i)).isoformat() for i in range(14)]
        self.search_date_var = tk.StringVar(value=date_options[0])
        ttk.Combobox(card, textvariable=self.search_date_var, values=date_options,
                     width=15, state="readonly").grid(row=1, column=2, padx=(0, 15), pady=(2, 0))

        ttk.Button(card, text="Search", command=self.refresh_search).grid(row=1, column=3, padx=5)
        ttk.Button(card, text="Show All", style="Secondary.TButton", command=self.clear_search).grid(
            row=1, column=4, padx=5
        )

        cols = ("id", "name", "type", "from", "to", "time", "seats", "avail", "fare")
        self.search_tree = ttk.Treeview(frame, columns=cols, show="headings", height=13)
        headers = {"id": "ID", "name": "Name", "type": "Type", "from": "From", "to": "To",
                   "time": "Departs", "seats": "Total", "avail": "Available", "fare": "Base Fare (₹)"}
        widths = {"id": 40, "name": 160, "type": 60, "from": 100, "to": 100,
                  "time": 80, "seats": 60, "avail": 80, "fare": 100}
        for c in cols:
            self.search_tree.heading(c, text=headers[c])
            self.search_tree.column(c, width=widths[c], anchor="w")
        self.search_tree.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        ttk.Button(frame, text="➡  Book Selected Route", command=self.go_to_booking).pack(
            padx=10, pady=(0, 10), anchor="w"
        )

    def clear_search(self):
        self.src_var.set("")
        self.dst_var.set("")
        self.refresh_search()

    def refresh_search(self):
        for row in self.search_tree.get_children():
            self.search_tree.delete(row)
        src = self.src_var.get().strip() or None
        dst = self.dst_var.get().strip() or None
        travel_date = self.search_date_var.get()
        for vid, name, vtype, source, dest, dep, total, fare in self.db.get_vehicles(src, dst):
            booked = len(self.db.get_booked_seats(vid, travel_date))
            available = total - booked
            self.search_tree.insert(
                "", "end",
                values=(vid, name, vtype, source, dest, dep, total, available, f"{fare:.2f}")
            )

    def go_to_booking(self):
        selected = self.search_tree.selection()
        if not selected:
            messagebox.showinfo("No Selection", "Select a route first.")
            return
        vehicle_id = self.search_tree.item(selected[0])["values"][0]
        self.selected_vehicle_id = vehicle_id
        self.booking_travel_date = self.search_date_var.get()
        self.selected_seats = set()
        self.notebook.select(self.tab_book)
        self.refresh_booking_tab()

    # ---------------- Tab 2: Book Seats ----------------
    def _build_book_tab(self):
        frame = self.tab_book

        info_card = ttk.Frame(frame, style="Card.TFrame", padding=15)
        info_card.pack(fill="x", padx=10, pady=10)
        self.book_info_label = ttk.Label(
            info_card, text="Select a route from Search Routes tab first.", style="Card.TLabel"
        )
        self.book_info_label.pack(anchor="w")

        self.seat_map_frame = ttk.LabelFrame(frame, text="Seat Map (click to select)", padding=12)
        self.seat_map_frame.pack(fill="both", expand=False, padx=10, pady=5)

        legend = ttk.Frame(frame)
        legend.pack(fill="x", padx=10, pady=(4, 0))
        legend_items = [
            (f"AC ×{CLASS_INFO['AC'][1]}", CLASS_INFO["AC"][2]),
            (f"Sleeper ×{CLASS_INFO['Sleeper'][1]}", CLASS_INFO["Sleeper"][2]),
            (f"General ×{CLASS_INFO['General'][1]}", CLASS_INFO["General"][2]),
            ("Selected", SEAT_SELECTED_COLOR),
            ("Booked", SEAT_BOOKED_COLOR),
        ]
        for label, color in legend_items:
            tk.Label(legend, text="  ", bg=color).pack(side="left", padx=(0, 4))
            ttk.Label(legend, text=label, style="Muted.TLabel").pack(side="left", padx=(0, 14))

        form = ttk.LabelFrame(frame, text="Passenger Details", padding=12)
        form.pack(fill="x", padx=10, pady=10)

        ttk.Label(form, text="Name:").grid(row=0, column=0, sticky="w")
        self.pname_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.pname_var, width=20).grid(row=0, column=1, padx=5)

        ttk.Label(form, text="Age:").grid(row=0, column=2, sticky="w", padx=(15, 0))
        self.page_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.page_var, width=6).grid(row=0, column=3, padx=5)

        ttk.Label(form, text="Gender:").grid(row=0, column=4, sticky="w", padx=(15, 0))
        self.pgender_var = tk.StringVar(value="Male")
        ttk.Combobox(form, textvariable=self.pgender_var, values=["Male", "Female", "Other"],
                     state="readonly", width=10).grid(row=0, column=5, padx=5)

        btn_row = ttk.Frame(frame)
        btn_row.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(btn_row, text="✅ Confirm Booking", command=self.confirm_booking).pack(side="left")
        ttk.Button(btn_row, text="🕒 Join Waitlist", style="Secondary.TButton",
                   command=self.join_waitlist).pack(side="left", padx=8)

    def refresh_booking_tab(self):
        for widget in self.seat_map_frame.winfo_children():
            widget.destroy()
        self.selected_seats = set()

        if not self.selected_vehicle_id:
            return
        vehicle = self.db.get_vehicle(self.selected_vehicle_id)
        vid, name, vtype, source, dest, dep, total_seats, base_fare = vehicle
        travel_date = self.booking_travel_date
        booked = self.db.get_booked_seats(vid, travel_date)
        waitlisted = self.db.get_waitlist_count(vid, travel_date)

        self.book_info_label.config(
            text=(
                f"{name}  ({vtype})   |   {source} → {dest}   |   {travel_date} at {dep}\n"
                f"{total_seats - len(booked)} of {total_seats} seats available   |   "
                f"{waitlisted} on waitlist   |   Base fare ₹{base_fare:.2f}"
            )
        )

        cols_per_row = 8
        self.seat_buttons = {}
        for seat_num in range(1, total_seats + 1):
            r = (seat_num - 1) // cols_per_row
            c = (seat_num - 1) % cols_per_row
            cls = seat_class_for(seat_num, total_seats)
            base_color = SEAT_BOOKED_COLOR if seat_num in booked else CLASS_INFO[cls][2]
            btn = tk.Button(
                self.seat_map_frame, text=str(seat_num), width=4, height=2,
                bg=base_color, fg="#0f172a" if seat_num not in booked else "#94a3b8",
                relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
                state="disabled" if seat_num in booked else "normal",
                activebackground=SEAT_SELECTED_COLOR,
                command=lambda s=seat_num, cl=cls: self.toggle_seat(s, cl),
            )
            btn.grid(row=r, column=c, padx=4, pady=4)
            self.seat_buttons[seat_num] = (btn, cls)

    def toggle_seat(self, seat_num, cls):
        btn, _ = self.seat_buttons[seat_num]
        if seat_num in self.selected_seats:
            self.selected_seats.remove(seat_num)
            btn.config(bg=CLASS_INFO[cls][2])
        else:
            self.selected_seats.add(seat_num)
            btn.config(bg=SEAT_SELECTED_COLOR)

    def _validate_passenger(self):
        name = self.pname_var.get().strip()
        if not name:
            messagebox.showerror("Invalid Input", "Passenger name is required.")
            return None
        try:
            age = int(self.page_var.get())
            if age <= 0 or age > 120:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid Input", "Enter a valid age.")
            return None
        return name, age, self.pgender_var.get()

    def confirm_booking(self):
        if not self.selected_vehicle_id:
            messagebox.showinfo("No Route", "Select a route first.")
            return
        if not self.selected_seats:
            messagebox.showinfo("No Seats", "Click at least one seat, or use 'Join Waitlist' instead.")
            return
        validated = self._validate_passenger()
        if not validated:
            return
        name, age, gender = validated

        vehicle = self.db.get_vehicle(self.selected_vehicle_id)
        _, vname, vtype, source, dest, dep, total_seats, base_fare = vehicle

        results = self.db.book_seats(
            self.selected_vehicle_id, self.booking_travel_date, name, age, gender,
            list(self.selected_seats), total_seats, base_fare
        )

        confirmed = [r for r in results if r[4] == "CONFIRMED"]
        if confirmed:
            self.show_eticket(vname, vtype, source, dest, dep, name, age, gender, confirmed)
        waitlisted = [r for r in results if r[4] == "WAITLIST"]
        if waitlisted:
            lines = "\n".join(f"PNR {p}: {cls} — seat taken, moved to WAITLIST" for p, _, cls, _, _ in waitlisted)
            messagebox.showwarning("Some Seats Waitlisted", lines)

        self.pname_var.set("")
        self.page_var.set("")
        self.refresh_booking_tab()
        self.refresh_search()
        self.refresh_dashboard()

    def join_waitlist(self):
        if not self.selected_vehicle_id:
            messagebox.showinfo("No Route", "Select a route first.")
            return
        validated = self._validate_passenger()
        if not validated:
            return
        name, age, gender = validated
        vehicle = self.db.get_vehicle(self.selected_vehicle_id)
        _, vname, vtype, source, dest, dep, total_seats, base_fare = vehicle
        pnr = self.db.book_waitlist(
            self.selected_vehicle_id, self.booking_travel_date, name, age, gender, "General", base_fare
        )
        messagebox.showinfo("Waitlisted", f"Added to waitlist.\nYour PNR: {pnr}")
        self.pname_var.set("")
        self.page_var.set("")
        self.refresh_booking_tab()
        self.refresh_search()
        self.refresh_dashboard()

    def show_eticket(self, vname, vtype, source, dest, dep, name, age, gender, confirmed):
        win = tk.Toplevel(self)
        win.title("E-Ticket")
        win.configure(bg=BG_PANEL)
        win.geometry("420x460")

        tk.Label(win, text="🎫 TrackTrail E-Ticket", bg=BG_PANEL, fg=ACCENT_2,
                 font=("Segoe UI", 14, "bold")).pack(pady=(15, 10))

        text = tk.Text(win, height=20, width=45, bg="#0b1220", fg=FG_TEXT,
                        font=("Consolas", 10), relief="flat")
        text.pack(padx=15, pady=5, fill="both", expand=True)

        lines = [
            f"Vehicle:    {vname} ({vtype})",
            f"Route:      {source} → {dest}",
            f"Date/Time:  {self.booking_travel_date} at {dep}",
            f"Passenger:  {name} ({age}, {gender})",
            "-" * 40,
        ]
        total_fare = 0.0
        for pnr, seat, cls, fare, status in confirmed:
            lines.append(f"PNR: {pnr}")
            lines.append(f"  Seat {seat}  |  {cls}  |  ₹{fare:.2f}")
            total_fare += fare
        lines.append("-" * 40)
        lines.append(f"TOTAL PAID: ₹{total_fare:.2f}")
        content = "\n".join(lines)
        text.insert("1.0", content)
        text.config(state="disabled")

        def save_ticket():
            path = filedialog.asksaveasfilename(
                defaultextension=".txt", initialfile="tracktrail_eticket.txt",
                filetypes=[("Text file", "*.txt")]
            )
            if path:
                with open(path, "w") as f:
                    f.write(content)
                messagebox.showinfo("Saved", f"Ticket saved to {path}")

        ttk.Button(win, text="💾 Save Ticket as .txt", command=save_ticket).pack(pady=10)

    # ---------------- Tab 3: Manage Booking ----------------
    def _build_manage_tab(self):
        frame = self.tab_manage
        card = ttk.Frame(frame, style="Card.TFrame", padding=15)
        card.pack(fill="x", padx=10, pady=10)

        ttk.Label(card, text="Enter PNR:", style="Card.TLabel").pack(side="left")
        self.pnr_var = tk.StringVar()
        ttk.Entry(card, textvariable=self.pnr_var, width=20).pack(side="left", padx=8)
        ttk.Button(card, text="🔎 Lookup", command=self.lookup_pnr).pack(side="left", padx=4)
        ttk.Button(card, text="❌ Cancel Booking", style="Danger.TButton",
                   command=self.cancel_pnr).pack(side="left", padx=4)

        self.pnr_result = tk.Text(frame, height=16, width=90, state="disabled",
                                   font=("Consolas", 10), bg="#0b1220", fg=FG_TEXT,
                                   relief="flat")
        self.pnr_result.pack(fill="both", expand=True, padx=10, pady=10)

    def _show_pnr_text(self, text):
        self.pnr_result.config(state="normal")
        self.pnr_result.delete("1.0", tk.END)
        self.pnr_result.insert(tk.END, text)
        self.pnr_result.config(state="disabled")

    def lookup_pnr(self):
        pnr = self.pnr_var.get().strip()
        if not pnr:
            messagebox.showinfo("Missing PNR", "Enter a PNR to look up.")
            return
        row = self.db.get_booking_by_pnr(pnr)
        if not row:
            self._show_pnr_text("No booking found for that PNR.")
            return
        (_id, pnr, name, vtype, src, dst, dep, travel_date, pname, age, gender,
         seat, seat_class, fare, status, wl_pos, vehicle_id) = row

        text = (
            f"PNR:            {pnr}\n"
            f"Vehicle:        {name} ({vtype})\n"
            f"Route:          {src} → {dst}\n"
            f"Travel Date:    {travel_date}   Departure: {dep}\n"
            f"Passenger:      {pname} ({age}, {gender})\n"
            f"Status:         {status}\n"
        )
        if status == "CONFIRMED":
            text += f"Seat:           {seat}  ({seat_class})\nFare Paid:      ₹{fare:.2f}\n"
        elif status == "WAITLIST":
            text += f"Class:          {seat_class}\nWaitlist Pos.:  {wl_pos}\nFare (on confirm): ₹{fare:.2f}\n"
        self._show_pnr_text(text)

    def cancel_pnr(self):
        pnr = self.pnr_var.get().strip()
        if not pnr:
            messagebox.showinfo("Missing PNR", "Enter a PNR to cancel.")
            return
        try:
            message = self.db.cancel_booking(pnr)
        except ValueError as e:
            messagebox.showerror("Cannot Cancel", str(e))
            return
        messagebox.showinfo("Cancelled", message)
        self.lookup_pnr()
        self.refresh_search()
        self.refresh_dashboard()
        if self.selected_vehicle_id:
            self.refresh_booking_tab()

    # ---------------- Tab 4: Dashboard ----------------
    def _build_dashboard_tab(self):
        frame = self.tab_dashboard

        stats_row = ttk.Frame(frame)
        stats_row.pack(fill="x", padx=10, pady=10)

        self.stat_cards = {}
        for key, label in [("confirmed", "Confirmed Bookings"), ("revenue", "Total Revenue (₹)"),
                            ("waitlist", "On Waitlist"), ("cancelled", "Cancelled")]:
            card = ttk.Frame(stats_row, style="Card.TFrame", padding=15)
            card.pack(side="left", fill="both", expand=True, padx=6)
            value_label = ttk.Label(card, text="0", style="Stat.TLabel")
            value_label.pack(anchor="w")
            ttk.Label(card, text=label, style="CardMuted.TLabel").pack(anchor="w")
            self.stat_cards[key] = value_label

        chart_card = ttk.Frame(frame, style="Card.TFrame", padding=10)
        chart_card.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        self.fig = Figure(figsize=(7, 4), dpi=100, facecolor=BG_PANEL)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=chart_card)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        ttk.Button(frame, text="🔄 Refresh Dashboard", command=self.refresh_dashboard).pack(
            padx=10, pady=(0, 10), anchor="w"
        )

    def refresh_dashboard(self):
        stats = self.db.get_dashboard_stats()
        self.stat_cards["confirmed"].config(text=str(stats["confirmed"]))
        self.stat_cards["revenue"].config(text=f"{stats['revenue']:,.0f}")
        self.stat_cards["waitlist"].config(text=str(stats["waitlist"]))
        self.stat_cards["cancelled"].config(text=str(stats["cancelled"]))

        self.ax.clear()
        self.ax.set_facecolor(BG_PANEL)
        self.fig.patch.set_facecolor(BG_PANEL)

        per_route = stats["per_route"]
        if per_route:
            names = [r[0] for r in per_route]
            counts = [r[1] for r in per_route]
            bars = self.ax.bar(names, counts, color=ACCENT)
            self.ax.set_title("Confirmed Bookings per Route", color=FG_TEXT, fontsize=11)
            self.ax.tick_params(colors=FG_TEXT, labelsize=8)
            for spine in self.ax.spines.values():
                spine.set_color(BG_PANEL_LIGHT)
            self.ax.set_ylabel("Bookings", color=FG_MUTED)
            plt_labels = self.ax.get_xticklabels()
            for lbl in plt_labels:
                lbl.set_rotation(20)
                lbl.set_ha("right")
        else:
            self.ax.text(0.5, 0.5, "No bookings yet", ha="center", va="center",
                          color=FG_MUTED, transform=self.ax.transAxes)
            self.ax.set_xticks([])
            self.ax.set_yticks([])

        self.fig.tight_layout()
        self.canvas.draw()

    def on_close(self):
        self.db.close()
        self.destroy()


if __name__ == "__main__":
    app = TrackTrailApp()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
