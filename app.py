from flask import (
    Flask, render_template, request, redirect, url_for,
    session, jsonify, flash
)
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, date, time, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import os
import uuid
from datetime import datetime

# OPTIONAL: Razorpay
try:
    import razorpay
except ImportError:
    razorpay = None

app = Flask(__name__)
app.secret_key = "super-secret-key"  # change in production
app.config['UPLOAD_FOLDER'] = "static/uploads/turfs"
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5 MB max

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
db_path = os.path.join(BASE_DIR, "turf.db")

app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

# ========== MODELS ==========

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    email = db.Column(db.String(200), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)

    def set_password(self, plain_password):
        self.password_hash = generate_password_hash(plain_password)

    def check_password(self, plain_password):
        return check_password_hash(self.password_hash, plain_password)


class Turf(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    location = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    price_per_hour = db.Column(db.Integer, nullable=False)
    image_url = db.Column(db.String(300))


class Slot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    turf_id = db.Column(db.Integer, db.ForeignKey("turf.id"), nullable=False)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    is_booked = db.Column(db.Boolean, default=False)

    turf = db.relationship("Turf", backref="slots")


class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    turf_id = db.Column(db.Integer, db.ForeignKey("turf.id"), nullable=False)
    slot_id = db.Column(db.Integer, db.ForeignKey("slot.id"), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    payment_status = db.Column(db.String(50), default="Pending")
    razorpay_payment_id = db.Column(db.String(200))
    booked_on = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", backref="bookings")
    turf = db.relationship("Turf", backref="bookings")
    slot = db.relationship("Slot", backref="booking")

# ========== HELPER FUNCTIONS ==========

def current_user():
    if "user_id" in session:
        return User.query.get(session["user_id"])
    return None

def login_required(f):
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please login first.", "warning")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user or not user.is_admin:
            flash("Admin access required.", "danger")
            return redirect(url_for("index"))
        return f(*args, **kwargs)
    return wrapper

# ========== AUTH ROUTES ==========

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if User.query.filter_by(email=email).first():
            flash("Email already registered.", "danger")
            return redirect(url_for("register"))

        user = User(name=name, email=email)
        user.set_password(password)

        # Make first user admin (optional)
        if User.query.count() == 0:
            user.is_admin = True

        db.session.add(user)
        db.session.commit()
        flash("Registered successfully. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]
        user = User.query.filter_by(email=email).first()

        if user and user.check_password(password):
            session["user_id"] = user.id
            flash("Logged in successfully", "success")
            return redirect(url_for("index"))
        else:
            flash("Invalid email or password", "danger")

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out", "info")
    return redirect(url_for("index"))

# ========== USER-FACING ROUTES ==========

@app.route("/")
def index():
    turfs = Turf.query.all()
    return render_template("index.html", turfs=turfs, user=current_user())


@app.route("/turfs", methods=["GET"])
def list_turfs():
    search = request.args.get("search", "").strip()
    location = request.args.get("location", "").strip()
    sort = request.args.get("sort", "")

    turfs_query = Turf.query

    # Search filter
    if search:
        turfs_query = turfs_query.filter(Turf.name.ilike(f"%{search}%"))

    # Location filter
    if location:
        turfs_query = turfs_query.filter(Turf.location.ilike(f"%{location}%"))

    # Sorting
    if sort == "low":
        turfs_query = turfs_query.order_by(Turf.price_per_hour.asc())
    elif sort == "high":
        turfs_query = turfs_query.order_by(Turf.price_per_hour.desc())

    turfs = turfs_query.all()

    # Fetch unique locations for dropdown
    locations = [t[0] for t in db.session.query(Turf.location).distinct()]

    return render_template(
        "turfs.html",
        turfs=turfs,
        locations=locations,
        selected_search=search,
        selected_location=location,
        selected_sort=sort,
        user=current_user()
    )

@app.route("/admin/users", methods=["GET"])
@admin_required
def manage_users():
    users = User.query.all()
    return render_template("admin/manage_users.html", users=users, user=current_user())

@app.route("/admin/user/promote/<int:user_id>")
@admin_required
def promote_user(user_id):
    user = User.query.get_or_404(user_id)

    # Safety: Don't demote yourself
    if user.id == current_user().id:
        flash("You cannot change your own role!", "danger")
        return redirect(url_for("manage_users"))

    user.is_admin = True
    db.session.commit()
    flash(f"{user.name} promoted to Admin!", "success")
    return redirect(url_for("manage_users"))

@app.route("/admin/user/demote/<int:user_id>")
@admin_required
def demote_user(user_id):
    user = User.query.get_or_404(user_id)

    # Prevent removing admin role from yourself
    if user.id == current_user().id:
        flash("You cannot demote yourself!", "danger")
        return redirect(url_for("manage_users"))

    user.is_admin = False
    db.session.commit()
    flash(f"{user.name} demoted to User!", "info")
    return redirect(url_for("manage_users"))

@app.route("/turf/<int:turf_id>", methods=["GET", "POST"])
def turf_detail(turf_id):
    turf = Turf.query.get_or_404(turf_id)

    selected_date = None
    slots = []

    if request.method == "POST":
        date_str = request.form["date"]
        selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        slots = Slot.query.filter_by(turf_id=turf_id, date=selected_date).all()

    return render_template(
        "turf_detail.html",
        turf=turf,
        selected_date=selected_date,
        slots=slots,
        user=current_user()
    )


@app.route("/slots/<int:turf_id>/<date_str>")
def show_slots(turf_id, date_str):
    d = datetime.strptime(date_str, "%Y-%m-%d").date()
    turf = Turf.query.get_or_404(turf_id)
    slots = Slot.query.filter_by(turf_id=turf_id, date=d).all()
    return render_template(
        "slots.html", turf=turf, selected_date=d, slots=slots, user=current_user()
    )

# ========== BOOKING + PAYMENT FLOW ==========

@app.route("/book/<int:slot_id>", methods=["GET", "POST"])
@login_required
def book(slot_id):
    slot = Slot.query.get_or_404(slot_id)
    if slot.is_booked:
        flash("Slot already booked", "danger")
        return redirect(url_for("turf_detail", turf_id=slot.turf_id))

    turf = slot.turf
    user = current_user()
    amount = turf.price_per_hour  # per slot

    if request.method == "POST":
        # For now, assume payment success (no Razorpay)
        slot.is_booked = True
        booking = Booking(
            user_id=user.id,
            turf_id=turf.id,
            slot_id=slot.id,
            amount=amount,
            payment_status="Paid"
        )
        db.session.add(booking)
        db.session.commit()
        flash("Booking confirmed!", "success")
        return redirect(url_for("my_bookings"))

    return render_template("payment.html", slot=slot, turf=turf, amount=amount, user=user)


@app.route("/my_bookings")
@login_required
def my_bookings():
    user = current_user()
    bookings = Booking.query.filter_by(user_id=user.id).order_by(Booking.booked_on.desc()).all()
    return render_template("my_bookings.html", bookings=bookings, user=user, datetime=datetime)

# ========== ADMIN ROUTES ==========

@app.route("/admin")
@admin_required
def admin_dashboard():
    total_users = User.query.count()
    total_turfs = Turf.query.count()
    total_bookings = Booking.query.count()
    return render_template(
        "admin/dashboard.html",
        total_users=total_users,
        total_turfs=total_turfs,
        total_bookings=total_bookings,
        user=current_user()
    )


@app.route("/admin/turfs")
@admin_required
def admin_turfs():
    turfs = Turf.query.all()
    return render_template("admin/manage_turfs.html", turfs=turfs, user=current_user())


@app.route("/admin/turf/add", methods=["GET", "POST"])
@admin_required
def add_turf():
    if request.method == "POST":
        name = request.form["name"]
        location = request.form["location"]
        price = int(request.form["price"])
        description = request.form.get("description")

        image_file = request.files.get("image_file")
        filename = None

        if image_file and image_file.filename != "":
            filename = save_turf_image(image_file)

        turf = Turf(
            name=name,
            location=location,
            price_per_hour=price,
            description=description,
            image_url=f"/static/uploads/turfs/{filename}" if filename else None
        )

        db.session.add(turf)
        db.session.commit()

        flash("Turf added successfully!", "success")
        return redirect(url_for("admin_turfs"))

    return render_template("admin/add_turf.html", user=current_user())


@app.route("/admin/turf/delete/<int:turf_id>")
@admin_required
def delete_turf(turf_id):
    turf = Turf.query.get_or_404(turf_id)
    db.session.delete(turf)
    db.session.commit()
    flash("Turf deleted", "info")
    return redirect(url_for("admin_turfs"))

# ----- Slot generation by date range + time range -----

@app.route("/admin/slots/generate", methods=["GET", "POST"])
@admin_required
def generate_slots():
    turfs = Turf.query.all()
    if request.method == "POST":
        turf_id = int(request.form["turf_id"])
        start_date = datetime.strptime(request.form["start_date"], "%Y-%m-%d").date()
        end_date = datetime.strptime(request.form["end_date"], "%Y-%m-%d").date()
        start_hour = int(request.form["start_hour"])   # e.g. 6
        end_hour = int(request.form["end_hour"])       # e.g. 22
        slot_minutes = int(request.form["slot_minutes"])  # e.g. 60

        current = start_date
        created = 0

        while current <= end_date:
            # time slots between start_hour and end_hour
            t = time(hour=start_hour, minute=0)
            end_time_obj = time(hour=end_hour, minute=0)

            dt = datetime.combine(current, t)
            end_dt = datetime.combine(current, end_time_obj)

            while dt < end_dt:
                slot_start = dt.time()
                slot_end = (dt + timedelta(minutes=slot_minutes)).time()

                # Check if slot already exists
                exists = Slot.query.filter_by(
                    turf_id=turf_id,
                    date=current,
                    start_time=slot_start,
                    end_time=slot_end
                ).first()

                if not exists:
                    new_slot = Slot(
                        turf_id=turf_id,
                        date=current,
                        start_time=slot_start,
                        end_time=slot_end
                    )
                    db.session.add(new_slot)
                    created += 1

                dt += timedelta(minutes=slot_minutes)

            current += timedelta(days=1)

        db.session.commit()
        flash(f"Generated {created} slots.", "success")
        return redirect(url_for("admin_dashboard"))

    return render_template("admin/generate_slots.html", turfs=turfs, user=current_user())

@app.route("/admin/turf/edit/<int:turf_id>", methods=["GET", "POST"])
@admin_required
def edit_turf(turf_id):
    turf = Turf.query.get_or_404(turf_id)

    if request.method == "POST":
        turf.name = request.form["name"]
        turf.location = request.form["location"]
        turf.price_per_hour = int(request.form["price"])
        turf.description = request.form["description"]

        image_file = request.files.get("image_file")

        if image_file and image_file.filename != "":
            filename = save_turf_image(image_file)
            turf.image_url = f"/static/uploads/turfs/{filename}"

        db.session.commit()
        flash("Turf updated!", "success")
        return redirect(url_for("admin_turfs"))

    return render_template("admin/edit_turf.html", turf=turf, user=current_user())

@app.route("/admin/slots/manage", methods=["GET"])
@admin_required
def manage_slots():
    turfs = Turf.query.all()

    selected_turf_id = request.args.get("turf_id", type=int)
    selected_date = request.args.get("date")

    slots = []

    if selected_turf_id:
        q = Slot.query.filter_by(turf_id=selected_turf_id)

        if selected_date:
            d = datetime.strptime(selected_date, "%Y-%m-%d").date()
            q = q.filter_by(date=d)

        slots = q.order_by(Slot.date, Slot.start_time).all()

    return render_template(
        "admin/manage_slots.html",
        turfs=turfs,
        slots=slots,
        selected_turf_id=selected_turf_id,
        selected_date=selected_date,
        user=current_user()
    )

@app.route("/cancel_booking/<int:booking_id>")
@login_required
def cancel_booking(booking_id):
    booking = Booking.query.get_or_404(booking_id)

    if booking.user_id != current_user().id:
        flash("Unauthorized!", "danger")
        return redirect(url_for("my_bookings"))

    # Cannot cancel past slots
    slot_datetime = datetime.combine(booking.slot.date, booking.slot.start_time)
    if slot_datetime < datetime.now():
        flash("Cannot cancel past or ongoing bookings!", "danger")
        return redirect(url_for("my_bookings"))

    # Mark slot as available
    booking.slot.is_booked = False

    # Delete booking
    db.session.delete(booking)
    db.session.commit()

    flash("Booking cancelled successfully!", "info")
    return redirect(url_for("my_bookings"))

@app.route("/admin/slot/delete/<int:slot_id>")
@admin_required
def delete_slot(slot_id):
    slot = Slot.query.get_or_404(slot_id)

    if slot.is_booked:
        flash("Cannot delete a booked slot!", "danger")
        return redirect(url_for("manage_slots", turf_id=slot.turf_id))

    db.session.delete(slot)
    db.session.commit()
    flash("Slot deleted successfully.", "info")

    return redirect(url_for("manage_slots", turf_id=slot.turf_id))


@app.route("/admin/bookings")
@admin_required
def admin_bookings():
    bookings = Booking.query.order_by(Booking.booked_on.desc()).all()
    return render_template("admin/bookings.html", bookings=bookings, user=current_user())

# ========== SIMPLE JSON API ==========

@app.route("/api/turfs")
def api_turfs():
    turfs = Turf.query.all()
    data = [
        {
            "id": t.id,
            "name": t.name,
            "location": t.location,
            "price_per_hour": t.price_per_hour
        }
        for t in turfs
    ]
    return jsonify(data)


@app.route("/api/slots")
def api_slots():
    turf_id = int(request.args.get("turf_id"))
    date_str = request.args.get("date")
    d = datetime.strptime(date_str, "%Y-%m-%d").date()

    slots = Slot.query.filter_by(turf_id=turf_id, date=d, is_booked=False).all()
    data = [
        {
            "id": s.id,
            "date": s.date.isoformat(),
            "start_time": s.start_time.strftime("%H:%M"),
            "end_time": s.end_time.strftime("%H:%M"),
        }
        for s in slots
    ]
    return jsonify(data)


@app.route("/api/book", methods=["POST"])
def api_book():
    json_data = request.json
    user_id = json_data["user_id"]
    slot_id = json_data["slot_id"]

    user = User.query.get(user_id)
    slot = Slot.query.get(slot_id)

    if not user or not slot or slot.is_booked:
        return jsonify({"error": "Invalid or already booked"}), 400

    turf = slot.turf
    amount = turf.price_per_hour

    slot.is_booked = True
    booking = Booking(
        user_id=user.id,
        turf_id=turf.id,
        slot_id=slot.id,
        amount=amount,
        payment_status="Paid"  # for API, assume paid
    )
    db.session.add(booking)
    db.session.commit()
    return jsonify({"status": "success", "booking_id": booking.id})

def save_turf_image(file):
    # Make unique filename
    ext = file.filename.rsplit(".", 1)[-1]
    filename = f"{uuid.uuid4()}.{ext}"

    filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(filepath)

    return filename
# ========== INIT DB ==========

@app.cli.command("init-db")
def init_db():
    db.create_all()
    print("Database initialized.")

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)

