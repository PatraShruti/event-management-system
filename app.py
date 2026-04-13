from flask import Flask, request, jsonify, send_from_directory
import sqlite3

app = Flask(__name__)

# ===== DATABASE CONNECTION =====
def get_db_connection():
    conn = sqlite3.connect("database.db")
    conn.row_factory = sqlite3.Row
    return conn

# ===== DATABASE INIT =====
def init_db():
    conn = get_db_connection()
    c = conn.cursor()

    # Events table
    c.execute('''
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            date TEXT NOT NULL,
            time TEXT NOT NULL,
            venue TEXT NOT NULL,
            description TEXT NOT NULL,
            total_tickets INTEGER NOT NULL DEFAULT 150
        )
    ''')

    # Tickets table
    c.execute('''
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER,
            event TEXT NOT NULL,
            name TEXT NOT NULL,
            num INTEGER NOT NULL,
            FOREIGN KEY(event_id) REFERENCES events(id)
        )
    ''')

    # Add total_tickets column if missing
    try:
        c.execute("ALTER TABLE events ADD COLUMN total_tickets INTEGER NOT NULL DEFAULT 150")
    except:
        pass

    # Add event_id column if missing
    try:
        c.execute("ALTER TABLE tickets ADD COLUMN event_id INTEGER")
    except:
        pass

    conn.commit()
    conn.close()

# ===== CREATE MISSING EVENTS FROM OLD TICKETS =====
def create_missing_events_from_tickets():
    conn = get_db_connection()
    c = conn.cursor()

    # Find ticket event names not present in events table
    c.execute("""
        SELECT DISTINCT tickets.event
        FROM tickets
        LEFT JOIN events ON tickets.event = events.name
        WHERE events.id IS NULL
    """)
    missing_events = c.fetchall()

    for row in missing_events:
        event_name = row["event"]

        c.execute("""
            INSERT INTO events (name, date, time, venue, description, total_tickets)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            event_name,
            "2026-12-31",              # default date
            "18:00",                   # default time
            "To Be Announced",         # default venue
            "Auto-created from old booking record",
            150
        ))

    conn.commit()
    conn.close()

# ===== FIX OLD BOOKINGS =====
def repair_old_ticket_links():
    conn = get_db_connection()
    c = conn.cursor()

    # Match tickets to event_id using event name
    c.execute("""
        UPDATE tickets
        SET event_id = (
            SELECT events.id
            FROM events
            WHERE events.name = tickets.event
            LIMIT 1
        )
        WHERE event_id IS NULL
    """)

    conn.commit()
    conn.close()

# ===== INITIALIZE =====
init_db()
create_missing_events_from_tickets()
repair_old_ticket_links()

# ===== PAGES =====
@app.route("/")
def home():
    return send_from_directory(".", "index.html")

@app.route("/create")
def create_page():
    return send_from_directory(".", "create.html")

@app.route("/booking")
def booking_page():
    return send_from_directory(".", "booking.html")

# ===== EVENTS =====
@app.route("/events", methods=["GET"])
def get_events():
    create_missing_events_from_tickets()
    repair_old_ticket_links()

    conn = get_db_connection()
    c = conn.cursor()

    c.execute("""
        SELECT e.*,
               COALESCE(SUM(t.num), 0) AS booked
        FROM events e
        LEFT JOIN tickets t ON e.id = t.event_id
        GROUP BY e.id
        HAVING booked < e.total_tickets
        ORDER BY e.id DESC
    """)
    rows = c.fetchall()
    conn.close()

    events = []
    for r in rows:
        remaining = r["total_tickets"] - r["booked"]
        events.append({
            "id": r["id"],
            "name": r["name"],
            "date": r["date"],
            "time": r["time"],
            "venue": r["venue"],
            "description": r["description"],
            "total_tickets": r["total_tickets"],
            "booked": r["booked"],
            "remaining": remaining
        })

    return jsonify(events)

@app.route("/events", methods=["POST"])
def create_event():
    data = request.json

    if not data.get("name") or not data.get("date") or not data.get("time") or not data.get("venue") or not data.get("description"):
        return jsonify({"error": "All fields are required"}), 400

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        INSERT INTO events (name, date, time, venue, description, total_tickets)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        data["name"],
        data["date"],
        data["time"],
        data["venue"],
        data["description"],
        150
    ))
    conn.commit()
    conn.close()

    create_missing_events_from_tickets()
    repair_old_ticket_links()

    return jsonify({"message": "Event created successfully"})

@app.route("/events/<int:id>", methods=["DELETE"])
def delete_event(id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM events WHERE id = ?", (id,))
    c.execute("DELETE FROM tickets WHERE event_id = ?", (id,))
    conn.commit()
    conn.close()

    return jsonify({"message": "Event deleted successfully"})

@app.route("/events/<int:id>", methods=["PUT"])
def update_event(id):
    data = request.json

    if not data.get("name") or not data.get("date") or not data.get("time") or not data.get("venue") or not data.get("description"):
        return jsonify({"error": "All fields are required"}), 400

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("""
        UPDATE events
        SET name = ?, date = ?, time = ?, venue = ?, description = ?
        WHERE id = ?
    """, (
        data["name"],
        data["date"],
        data["time"],
        data["venue"],
        data["description"],
        id
    ))
    conn.commit()
    conn.close()

    create_missing_events_from_tickets()
    repair_old_ticket_links()

    return jsonify({"message": "Event updated successfully"})

# ===== TICKETS =====
@app.route("/tickets", methods=["GET"])
def get_tickets():
    create_missing_events_from_tickets()
    repair_old_ticket_links()

    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM tickets ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()

    tickets = []
    for r in rows:
        tickets.append({
            "event": r["event"],
            "name": r["name"],
            "num": r["num"]
        })

    return jsonify(tickets)

@app.route("/tickets", methods=["POST"])
def book_ticket():
    data = request.json

    if not data.get("event_id") or not data.get("event") or not data.get("name") or not data.get("num"):
        return jsonify({"error": "All booking fields are required"}), 400

    event_id = int(data["event_id"])
    num = int(data["num"])

    conn = get_db_connection()
    c = conn.cursor()

    # Get event info
    c.execute("SELECT total_tickets, name FROM events WHERE id = ?", (event_id,))
    event_row = c.fetchone()

    if not event_row:
        conn.close()
        return jsonify({"error": "Event not found"}), 404

    total_tickets = event_row["total_tickets"]

    # Count booked tickets
    c.execute("SELECT COALESCE(SUM(num), 0) AS booked FROM tickets WHERE event_id = ?", (event_id,))
    booked_row = c.fetchone()
    booked = booked_row["booked"]
    remaining = total_tickets - booked

    if num > remaining:
        conn.close()
        return jsonify({"error": f"Only {remaining} ticket(s) left for this event"}), 400

    c.execute("""
        INSERT INTO tickets (event_id, event, name, num)
        VALUES (?, ?, ?, ?)
    """, (
        event_id,
        data["event"],
        data["name"],
        num
    ))
    conn.commit()
    conn.close()

    return jsonify({"message": "Ticket booked successfully"})

# ===== RUN =====
if __name__ == "__main__":
    app.run(debug=True)